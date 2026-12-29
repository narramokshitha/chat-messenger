import io
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.utils import timezone
from PIL import Image

from .consumers import ChatConsumer
from .models import (
    AudioAttachment,
    CallSession,
    Conversation,
    Message,
    MessageAttachment,
    MessageReaction,
    PushSubscription,
    ScheduledMessage,
    UserAvatar,
    UserPresence,
)
from .push_notifications import send_message_notifications


class SessionCookieTests(TestCase):
    def test_login_sets_a_persistent_httponly_session_cookie(self):
        User.objects.create_user(username="alice", password="password")
        response = self.client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "alice", "password": "password"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        session_cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertEqual(int(session_cookie["max-age"]), settings.SESSION_COOKIE_AGE)
        self.assertTrue(session_cookie["httponly"])


class ScheduledMessageApiTests(TestCase):
    def setUp(self):
        self.sender = User.objects.create_user(username="sender", password="password")
        self.recipient = User.objects.create_user(username="recipient", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.sender, self.recipient)
        self.sender_client = Client()
        self.sender_client.force_login(self.sender)
        self.recipient_client = Client()
        self.recipient_client.force_login(self.recipient)

    def test_scheduled_message_waits_then_delivers_when_recipient_checks_in(self):
        create_response = self.sender_client.post(
            "/api/scheduled-messages/",
            data=json.dumps({
                "conversation_id": self.conversation.id,
                "content": "See you when you are online",
            }),
            content_type="application/json",
        )
        self.assertEqual(create_response.status_code, 201)
        scheduled_id = create_response.json()["id"]
        scheduled = ScheduledMessage.objects.get(id=scheduled_id)
        self.assertEqual(scheduled.status, "pending")
        self.assertFalse(
            Message.objects.filter(
                conversation=self.conversation,
                content="See you when you are online",
            ).exists(),
        )

        list_response = self.sender_client.get(
            f"/api/scheduled-messages/?conversation_id={self.conversation.id}"
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(len(list_response.json()), 1)

        heartbeat_response = self.recipient_client.post(
            "/api/auth/presence/",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(heartbeat_response.status_code, 204)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, "delivered")
        self.assertTrue(
            Message.objects.filter(
                conversation=self.conversation,
                sender=self.sender,
                content="See you when you are online",
            ).exists(),
        )

    def test_sender_can_cancel_scheduled_message(self):
        scheduled = ScheduledMessage.objects.create(
            conversation=self.conversation,
            sender=self.sender,
            recipient=self.recipient,
            content="Cancel me",
        )
        response = self.sender_client.delete(
            f"/api/scheduled-messages/{scheduled.id}/"
        )
        self.assertEqual(response.status_code, 204)
        scheduled.refresh_from_db()
        self.assertEqual(scheduled.status, "cancelled")


class PushSubscriptionApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)

    def post_subscription(self, client=None, endpoint="https://fcm.googleapis.com/fcm/send/subscription"):
        return (client or self.alice_client).post(
            "/api/push/subscriptions/",
            data=json.dumps({
                "endpoint": endpoint,
                "keys": {"p256dh": "A" * 87, "auth": "B" * 22},
            }),
            content_type="application/json",
        )

    @override_settings(VAPID_PUBLIC_KEY="public-key", VAPID_PRIVATE_KEY="private-key")
    def test_authenticated_user_can_register_and_remove_a_subscription(self):
        response = self.post_subscription()
        self.assertEqual(response.status_code, 201)
        subscription = PushSubscription.objects.get(user=self.alice)
        self.assertEqual(subscription.endpoint, "https://fcm.googleapis.com/fcm/send/subscription")

        response = self.alice_client.delete(
            "/api/push/subscriptions/",
            data=json.dumps({"endpoint": subscription.endpoint}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 204)
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(VAPID_PUBLIC_KEY="public-key", VAPID_PRIVATE_KEY="private-key")
    def test_subscription_rejects_non_push_service_endpoints(self):
        response = self.post_subscription(endpoint="https://example.com/callback")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(VAPID_PUBLIC_KEY="public-key", VAPID_PRIVATE_KEY="private-key")
    def test_subscription_cannot_be_reassigned_from_another_account(self):
        endpoint = "https://fcm.googleapis.com/fcm/send/bob"
        subscription = PushSubscription.objects.create(
            user=self.bob,
            endpoint=endpoint,
            p256dh="B" * 87,
            auth="C" * 22,
        )

        response = self.post_subscription(endpoint=endpoint)

        self.assertEqual(response.status_code, 409)
        subscription.refresh_from_db()
        self.assertEqual(subscription.user_id, self.bob.id)

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    def test_subscription_requires_server_vapid_configuration(self):
        response = self.post_subscription()
        self.assertEqual(response.status_code, 503)
        self.assertFalse(PushSubscription.objects.exists())

    @override_settings(VAPID_PUBLIC_KEY="public-key", VAPID_PRIVATE_KEY="private-key")
    def test_user_can_only_remove_their_own_subscription(self):
        subscription = PushSubscription.objects.create(
            user=self.bob,
            endpoint="https://fcm.googleapis.com/fcm/send/bob",
            p256dh="A" * 87,
            auth="B" * 22,
        )
        response = self.alice_client.delete(
            "/api/push/subscriptions/",
            data=json.dumps({"endpoint": subscription.endpoint}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 204)
        self.assertTrue(PushSubscription.objects.filter(pk=subscription.pk).exists())


class CallSessionApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.eve = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.alice, self.bob)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        self.eve_client = Client()
        self.eve_client.force_login(self.eve)

    def test_recipient_polls_active_call_offer(self):
        create_response = self.alice_client.post(
            f"/api/calls/{self.conversation.id}/",
            data=json.dumps({
                "call_id": "call-123",
                "call_kind": "video",
                "sdp": {"type": "offer", "sdp": "offer-data"},
            }),
            content_type="application/json",
        )
        self.assertEqual(create_response.status_code, 201)

        poll_response = self.bob_client.get(f"/api/calls/{self.conversation.id}/")
        self.assertEqual(poll_response.status_code, 200)
        self.assertTrue(poll_response.json()["active"])
        self.assertEqual(poll_response.json()["call_id"], "call-123")
        self.assertEqual(poll_response.json()["caller"]["username"], "alice")
        self.assertEqual(poll_response.json()["sdp"]["type"], "offer")

        self.assertFalse(
            self.alice_client.get(f"/api/calls/{self.conversation.id}/").json()["active"]
        )
        self.assertEqual(
            self.eve_client.get(f"/api/calls/{self.conversation.id}/").status_code,
            404,
        )

    def test_global_incoming_call_endpoint_does_not_require_active_conversation(self):
        create_response = self.alice_client.post(
            f"/api/calls/{self.conversation.id}/",
            data=json.dumps({
                "call_id": "call-global",
                "call_kind": "voice",
                "sdp": {"type": "offer", "sdp": "offer-data"},
            }),
            content_type="application/json",
        )
        self.assertEqual(create_response.status_code, 201)

        poll_response = self.bob_client.get("/api/calls/incoming/")
        self.assertEqual(poll_response.status_code, 200)
        self.assertTrue(poll_response.json()["active"])
        self.assertEqual(poll_response.json()["call_id"], "call-global")

    def test_answer_and_end_call_session(self):
        call = CallSession.objects.create(
            conversation=self.conversation,
            caller=self.alice,
            call_id="call-456",
            call_kind="voice",
            offer_sdp={"type": "offer", "sdp": "offer-data"},
            expires_at=timezone.now() + timedelta(seconds=45),
        )

        answer_response = self.bob_client.patch(
            f"/api/calls/{self.conversation.id}/{call.call_id}/",
            data=json.dumps({"sdp": {"type": "answer", "sdp": "answer-data"}}),
            content_type="application/json",
        )
        self.assertEqual(answer_response.status_code, 200)
        call.refresh_from_db()
        self.assertEqual(call.status, "connected")
        self.assertEqual(call.answer_sdp["type"], "answer")

        end_response = self.bob_client.delete(
            f"/api/calls/{self.conversation.id}/{call.call_id}/",
        )
        self.assertEqual(end_response.status_code, 204)
        call.refresh_from_db()
        self.assertEqual(call.status, "ended")


class PushDeliveryTests(TestCase):
    @override_settings(
        VAPID_PUBLIC_KEY="public-key",
        VAPID_PRIVATE_KEY="private-key",
        VAPID_CLAIMS_EMAIL="mailto:admin@example.com",
    )
    @patch("chat.push_notifications.webpush")
    def test_message_notification_is_sent_to_other_conversation_members(self, mock_webpush):
        sender = User.objects.create_user(username="alice", password="password")
        recipient = User.objects.create_user(username="bob", password="password")
        conversation = Conversation.objects.create()
        conversation.members.add(sender, recipient)
        recipient_subscription = PushSubscription.objects.create(
            user=recipient,
            endpoint="https://fcm.googleapis.com/fcm/send/bob",
            p256dh="A" * 87,
            auth="B" * 22,
        )
        PushSubscription.objects.create(
            user=sender,
            endpoint="https://fcm.googleapis.com/fcm/send/alice",
            p256dh="C" * 87,
            auth="D" * 22,
        )

        send_message_notifications(conversation.pk, sender.pk, "Hello")

        mock_webpush.assert_called_once()
        call = mock_webpush.call_args.kwargs
        self.assertEqual(call["subscription_info"]["endpoint"], recipient_subscription.endpoint)
        self.assertEqual(json.loads(call["data"])["body"], "Hello")
        self.assertEqual(call["vapid_private_key"], "private-key")

class PresenceApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.eve = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.alice, self.bob)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.eve_client = Client()
        self.eve_client.force_login(self.eve)

    def test_member_can_see_online_and_last_seen_for_conversation_partner(self):
        UserPresence.objects.create(
            user=self.bob,
            last_seen=timezone.now() - timedelta(seconds=29),
        )

        response = self.alice_client.get(f"/api/conversations/{self.conversation.id}/presence/")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["is_online"])
        self.assertIsNotNone(response.json()["last_seen"])

        conversations_response = self.alice_client.get("/api/conversations/")
        self.assertTrue(conversations_response.json()[0]["other_member_online"])

        UserPresence.objects.filter(user=self.bob).update(
            last_seen=timezone.now() - timedelta(seconds=31),
        )
        response = self.alice_client.get(f"/api/conversations/{self.conversation.id}/presence/")
        self.assertFalse(response.json()["is_online"])
        conversations_response = self.alice_client.get("/api/conversations/")
        self.assertFalse(conversations_response.json()[0]["other_member_online"])

    def test_presence_is_limited_to_conversation_members(self):
        response = self.eve_client.get(f"/api/conversations/{self.conversation.id}/presence/")
        self.assertEqual(response.status_code, 404)

    def test_authenticated_user_heartbeat_updates_last_seen(self):
        response = self.alice_client.post("/api/auth/presence/")

        self.assertEqual(response.status_code, 204)
        self.assertTrue(UserPresence.objects.filter(user=self.alice, last_seen__gte=timezone.now() - timedelta(seconds=5)).exists())


class AvatarApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="avatar-user", password="password")
        self.client.force_login(self.user)

    def upload_png(self):
        image_buffer = io.BytesIO()
        Image.new("RGBA", (24, 16), (20, 90, 150, 128)).save(image_buffer, format="PNG")
        upload = SimpleUploadedFile("avatar.png", image_buffer.getvalue(), content_type="image/png")
        body = encode_multipart(BOUNDARY, {"avatar": upload})
        return self.client.put(
            "/api/auth/avatar/",
            data=body,
            content_type=MULTIPART_CONTENT,
        )

    def test_upload_stores_normalized_image_and_avatar_endpoint_returns_it(self):
        response = self.upload_png()

        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.json()["avatar_updated_at"])
        avatar = UserAvatar.objects.get(user=self.user)
        with Image.open(io.BytesIO(bytes(avatar.image_data))) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (24, 16))

        response = self.client.get(f"/api/users/{self.user.pk}/avatar/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")

    def test_invalid_image_is_rejected(self):
        body = encode_multipart(
            BOUNDARY,
            {"avatar": SimpleUploadedFile("avatar.png", b"not an image", content_type="image/png")},
        )

        response = self.client.put(
            "/api/auth/avatar/",
            data=body,
            content_type=MULTIPART_CONTENT,
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(UserAvatar.objects.filter(user=self.user).exists())

    def test_user_can_remove_avatar(self):
        self.upload_png()

        response = self.client.delete("/api/auth/avatar/")

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["avatar_updated_at"])
        self.assertFalse(UserAvatar.objects.filter(user=self.user).exists())


@override_settings(CSRF_TRUSTED_ORIGINS=["https://frontend.example"])
class ConversationCsrfTests(TestCase):
    def test_csrf_response_token_allows_cross_origin_conversation_creation(self):
        user = User.objects.create_user(username="alice", password="password")
        other_user = User.objects.create_user(username="bob", password="password")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)

        csrf_response = client.get("/api/auth/csrf/")
        self.assertEqual(csrf_response.status_code, 200)
        csrf_token = csrf_response.json()["csrfToken"]

        response = client.post(
            "/api/conversations/direct/",
            data=json.dumps({"user_id": other_user.id}),
            content_type="application/json",
            HTTP_ORIGIN="https://frontend.example",
            HTTP_X_CSRFTOKEN=csrf_token,
        )

        self.assertEqual(response.status_code, 200)
        member_ids = [member["id"] for member in response.json()["members"]]
        self.assertCountEqual(member_ids, [user.id, other_user.id])


class MessageApiTests(TestCase):
    @patch("chat.views.send_message_notifications")
    def test_member_can_send_and_other_member_can_read_message(self, mock_notify):
        sender = User.objects.create_user(username="alice", password="password")
        recipient = User.objects.create_user(username="bob", password="password")
        conversation = Conversation.objects.create()
        conversation.members.add(sender, recipient)

        sender_client = Client()
        sender_client.force_login(sender)
        response = sender_client.post(
            f"/api/conversations/{conversation.id}/messages/",
            data=json.dumps({"content": "Hello"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["conversation"], conversation.id)
        mock_notify.assert_called_once_with(conversation.id, sender.id, "Hello")

        recipient_client = Client()
        recipient_client.force_login(recipient)
        response = recipient_client.get(f"/api/conversations/{conversation.id}/messages/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["content"], "Hello")
        self.assertEqual(response.json()[0]["sender"]["id"], sender.id)


class MessageAttachmentApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.eve = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.alice, self.bob)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        self.eve_client = Client()
        self.eve_client.force_login(self.eve)

    def upload_attachments(self, uploads, client=None, **data):
        return (client or self.alice_client).post(
            f"/api/conversations/{self.conversation.pk}/attachments/",
            data={"attachments": uploads, **data},
            content_type=MULTIPART_CONTENT,
        )

    @patch("chat.views.send_message_notifications")
    def test_member_can_send_view_and_download_attachments(self, mock_notify):
        image_buffer = io.BytesIO()
        Image.new("RGB", (4, 3), "blue").save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()
        uploads = [
            SimpleUploadedFile("photo.png", image_bytes, content_type="image/png"),
            SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain"),
            SimpleUploadedFile("clip.webm", b"\x1a\x45\xdf\xa3video-data", content_type="video/webm"),
        ]

        response = self.upload_attachments(uploads, content="Look at these")

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload["content"], "Look at these")
        self.assertEqual(
            [item["name"] for item in payload["attachments"]],
            ["photo.png", "notes.txt", "clip.webm"],
        )
        self.assertEqual(payload["attachments"][0]["mime_type"], "image/png")
        self.assertEqual(payload["attachments"][1]["mime_type"], "application/octet-stream")
        self.assertEqual(payload["attachments"][2]["mime_type"], "video/webm")
        self.assertEqual(MessageAttachment.objects.filter(message_id=payload["id"]).count(), 3)
        mock_notify.assert_called_once_with(self.conversation.pk, self.alice.pk, "Look at these")

        history = self.bob_client.get(f"/api/conversations/{self.conversation.pk}/messages/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()[0]["attachments"]), 3)

        image_response = self.bob_client.get(payload["attachments"][0]["url"])
        self.assertEqual(image_response.status_code, 200)
        self.assertEqual(image_response["Content-Type"], "image/png")
        self.assertEqual(image_response["Content-Disposition"], "inline")
        self.assertEqual(image_response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(image_response.content, image_bytes)

        file_response = self.bob_client.get(payload["attachments"][1]["url"])
        self.assertEqual(file_response["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", file_response["Content-Disposition"])
        self.assertEqual(file_response.content, b"hello")
        video_response = self.bob_client.get(payload["attachments"][2]["url"])
        self.assertEqual(video_response["Content-Type"], "video/webm")
        self.assertEqual(video_response["Content-Disposition"], "inline")
        self.assertEqual(self.eve_client.get(payload["attachments"][0]["url"]).status_code, 404)

    def test_invalid_images_and_empty_uploads_are_rejected(self):
        invalid_image = SimpleUploadedFile("broken.png", b"not an image", content_type="image/png")
        invalid_response = self.upload_attachments([invalid_image])
        self.assertEqual(invalid_response.status_code, 400)
        self.assertFalse(Message.objects.filter(conversation=self.conversation).exists())

        empty_response = self.upload_attachments([])
        self.assertEqual(empty_response.status_code, 400)
        self.assertFalse(Message.objects.filter(conversation=self.conversation).exists())

    @patch("chat.views.send_message_notifications")
    def test_attachment_only_message_and_attachment_count_limit(self, mock_notify):
        response = self.upload_attachments([
            SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain"),
        ])

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["content"], "")
        mock_notify.assert_called_once_with(self.conversation.pk, self.alice.pk, "📎 Attachment")

        too_many = [
            SimpleUploadedFile(f"file-{index}.txt", b"x", content_type="text/plain")
            for index in range(6)
        ]
        limited_response = self.upload_attachments(too_many)
        self.assertEqual(limited_response.status_code, 400)
        self.assertEqual(Message.objects.filter(conversation=self.conversation).count(), 1)


class AudioMessageApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.eve = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.alice, self.bob)
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)
        self.eve_client = Client()
        self.eve_client.force_login(self.eve)

    def upload_audio(self, client=None, duration_ms="1500", content=None, mime_type="audio/webm;codecs=opus"):
        if content is None:
            content = b"\x1a\x45\xdf\xa3voice-data"
        upload = SimpleUploadedFile("voice.webm", content, content_type=mime_type)
        return (client or self.alice_client).post(
            f"/api/conversations/{self.conversation.pk}/audio/",
            data={"audio": upload, "duration_ms": duration_ms},
            content_type=MULTIPART_CONTENT,
        )

    def test_member_can_send_and_play_audio_message(self):
        response = self.upload_audio()

        self.assertEqual(response.status_code, 201)
        payload = response.json()
        self.assertEqual(payload["content"], "")
        self.assertEqual(payload["audio_duration_ms"], 1500)
        self.assertIn(f"/messages/{payload['id']}/audio/", payload["audio_url"])
        self.assertTrue(AudioAttachment.objects.filter(message_id=payload["id"]).exists())

        history = self.bob_client.get(f"/api/conversations/{self.conversation.pk}/messages/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()[0]["audio_url"], payload["audio_url"])
        self.assertEqual(history.json()[0]["audio_duration_ms"], 1500)

        playback = self.bob_client.get(payload["audio_url"])
        self.assertEqual(playback.status_code, 200)
        self.assertEqual(playback["Content-Type"], "audio/webm")
        self.assertEqual(playback.content, b"\x1a\x45\xdf\xa3voice-data")
        self.assertEqual(self.eve_client.get(payload["audio_url"]).status_code, 404)

    def test_audio_playback_supports_byte_ranges(self):
        upload_response = self.upload_audio()
        audio_url = upload_response.json()["audio_url"]
        audio_length = len(b"\x1a\x45\xdf\xa3voice-data")

        partial = self.bob_client.get(audio_url, HTTP_RANGE="bytes=4-8")
        self.assertEqual(partial.status_code, 206)
        self.assertEqual(partial.content, b"voice")
        self.assertEqual(partial["Content-Range"], f"bytes 4-8/{audio_length}")
        self.assertEqual(partial["Accept-Ranges"], "bytes")

        suffix = self.bob_client.get(audio_url, HTTP_RANGE="bytes=-4")
        self.assertEqual(suffix.status_code, 206)
        self.assertEqual(suffix.content, b"data")
        self.assertEqual(suffix["Content-Range"], f"bytes {audio_length - 4}-{audio_length - 1}/{audio_length}")

        unavailable = self.bob_client.get(audio_url, HTTP_RANGE=f"bytes={audio_length}-")
        self.assertEqual(unavailable.status_code, 416)
        self.assertEqual(unavailable["Content-Range"], f"bytes */{audio_length}")

    def test_audio_messages_can_be_replied_to(self):
        audio_response = self.upload_audio()
        audio_message_id = audio_response.json()["id"]

        reply_response = self.bob_client.post(
            f"/api/conversations/{self.conversation.pk}/messages/",
            data=json.dumps({"content": "I heard it", "reply_to_id": audio_message_id}),
            content_type="application/json",
        )

        self.assertEqual(reply_response.status_code, 201)
        self.assertEqual(
            reply_response.json()["reply_to"]["audio_url"],
            audio_response.json()["audio_url"],
        )

    def test_audio_upload_rejects_bad_media_and_duration(self):
        bad_media = self.upload_audio(content=b"not an audio file")
        self.assertEqual(bad_media.status_code, 400)

        too_long = self.upload_audio(duration_ms="120001")
        self.assertEqual(too_long.status_code, 400)

        self.assertEqual(Message.objects.count(), 0)


class MessageFeatureApiTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(username="alice", password="password")
        self.bob = User.objects.create_user(username="bob", password="password")
        self.eve = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.alice, self.bob)
        self.message = Message.objects.create(
            conversation=self.conversation,
            sender=self.alice,
            content="Original message",
        )
        self.alice_client = Client()
        self.alice_client.force_login(self.alice)
        self.bob_client = Client()
        self.bob_client.force_login(self.bob)

    def message_url(self, message_id):
        return f"/api/conversations/{self.conversation.id}/messages/{message_id}/"

    def test_member_can_reply_to_message_in_same_conversation(self):
        response = self.bob_client.post(
            f"/api/conversations/{self.conversation.id}/messages/",
            data=json.dumps({"content": "A reply", "reply_to_id": self.message.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["reply_to"]["id"], self.message.id)
        self.assertEqual(response.json()["reply_to"]["content"], "Original message")

    def test_reply_cannot_reference_message_in_another_conversation(self):
        other_conversation = Conversation.objects.create()
        other_conversation.members.add(self.alice, self.eve)
        other_message = Message.objects.create(
            conversation=other_conversation,
            sender=self.eve,
            content="Other conversation",
        )

        response = self.alice_client.post(
            f"/api/conversations/{self.conversation.id}/messages/",
            data=json.dumps({"content": "Invalid reply", "reply_to_id": other_message.id}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(self.conversation.messages.filter(content="Invalid reply").exists())

    def test_only_message_sender_can_edit_and_edit_time_is_returned(self):
        response = self.alice_client.patch(
            self.message_url(self.message.id),
            data=json.dumps({"content": "Edited message"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["content"], "Edited message")
        self.assertIsNotNone(response.json()["edited_at"])

        response = self.bob_client.patch(
            self.message_url(self.message.id),
            data=json.dumps({"content": "Unauthorized edit"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)
        self.message.refresh_from_db()
        self.assertEqual(self.message.content, "Edited message")

    def test_member_can_hide_message_for_self_without_deleting_it(self):
        response = self.bob_client.post(f"{self.message_url(self.message.id)}hide/")

        self.assertEqual(response.status_code, 204)
        hidden_messages = self.bob_client.get(
            f"/api/conversations/{self.conversation.id}/messages/",
        )
        visible_messages = self.alice_client.get(
            f"/api/conversations/{self.conversation.id}/messages/",
        )
        self.assertEqual(hidden_messages.json(), [])
        self.assertEqual(len(visible_messages.json()), 1)
        self.assertTrue(Message.objects.filter(pk=self.message.id).exists())
        conversation_response = self.bob_client.get("/api/conversations/")
        self.assertEqual(conversation_response.json()[0]["messages"], [])

    def test_only_sender_can_delete_message_for_everyone(self):
        response = self.bob_client.delete(self.message_url(self.message.id))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Message.objects.filter(pk=self.message.id).exists())

        response = self.alice_client.delete(self.message_url(self.message.id))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Message.objects.filter(pk=self.message.id).exists())

    def test_message_search_is_limited_to_visible_member_messages(self):
        match = Message.objects.create(
            conversation=self.conversation,
            sender=self.bob,
            content="Searchable phrase",
        )
        other_conversation = Conversation.objects.create()
        other_conversation.members.add(self.eve)
        Message.objects.create(
            conversation=other_conversation,
            sender=self.eve,
            content="Searchable phrase",
        )

        response = self.alice_client.get("/api/messages/search/?q=Searchable")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([message["id"] for message in response.json()], [match.id])

        self.alice_client.post(f"{self.message_url(match.id)}hide/")

        response = self.alice_client.get("/api/messages/search/?q=Searchable")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

        response = self.bob_client.get("/api/messages/search/?q=Searchable")
        self.assertEqual([message["id"] for message in response.json()], [match.id])

    def test_profile_update_renames_username(self):
        response = self.alice_client.patch(
            "/api/auth/profile/",
            data=json.dumps({"username": "alice-new"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "alice-new")
        self.assertEqual(response.json()["display_name"], "alice-new")
        self.assertEqual(self.alice_client.get("/api/auth/me/").json()["username"], "alice-new")
        self.assertEqual(User.objects.get(pk=self.alice.pk).first_name, "")

        renamed_client = Client()
        login_response = renamed_client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "alice-new", "password": "password"}),
            content_type="application/json",
        )
        self.assertEqual(login_response.status_code, 200)
        old_username_response = Client().post(
            "/api/auth/login/",
            data=json.dumps({"username": "alice", "password": "password"}),
            content_type="application/json",
        )
        self.assertEqual(old_username_response.status_code, 400)

    def test_profile_update_rejects_username_already_in_use(self):
        response = self.alice_client.patch(
            "/api/auth/profile/",
            data=json.dumps({"username": "bob"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Username is already taken.")

    def test_exact_user_search_is_case_insensitive(self):
        response = self.alice_client.get("/api/users/search/?username=BOB")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["username"], "bob")
        self.assertEqual(response.json()["display_name"], "bob")

    def test_prefix_user_search_returns_case_insensitive_matches(self):
        User.objects.create_user(username="Bobby", password="password")
        User.objects.create_user(username="bobcat", password="password")

        response = self.alice_client.get("/api/users/search/?username=BO&prefix=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {person["username"].lower() for person in response.json()},
            {"bob", "bobby", "bobcat"},
        )

    def test_registration_rejects_username_that_only_differs_by_case(self):
        response = Client().post(
            "/api/auth/register/",
            data=json.dumps({"username": "BOB", "password": "another-password"}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Username is already taken.")

    def test_profile_update_can_change_password_without_ending_current_session(self):
        response = self.alice_client.patch(
            "/api/auth/profile/",
            data=json.dumps({
                "username": "alice-new",
                "current_password": "password",
                "new_password": "A-strong-new-password-7",
                "confirm_password": "A-strong-new-password-7",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password("A-strong-new-password-7"))
        self.assertEqual(self.alice_client.get("/api/auth/me/").status_code, 200)

    def test_profile_update_rejects_incorrect_current_password(self):
        response = self.alice_client.patch(
            "/api/auth/profile/",
            data=json.dumps({
                "username": "alice-new",
                "current_password": "incorrect",
                "new_password": "A-strong-new-password-7",
                "confirm_password": "A-strong-new-password-7",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Current password is incorrect.")
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password("password"))

    def test_profile_update_rejects_mismatched_new_passwords(self):
        response = self.alice_client.patch(
            "/api/auth/profile/",
            data=json.dumps({
                "username": "alice-new",
                "current_password": "password",
                "new_password": "A-strong-new-password-7",
                "confirm_password": "A-different-password-8",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "New passwords do not match.")


class MessageReactionApiTests(TestCase):
    def setUp(self):
        self.sender = User.objects.create_user(username="alice", password="password")
        self.recipient = User.objects.create_user(username="bob", password="password")
        self.outsider = User.objects.create_user(username="eve", password="password")
        self.conversation = Conversation.objects.create()
        self.conversation.members.add(self.sender, self.recipient)
        self.message = Message.objects.create(
            conversation=self.conversation,
            sender=self.sender,
            content="Hello",
        )
        self.sender_client = Client()
        self.sender_client.force_login(self.sender)

    def react(self, client, emoji):
        return client.post(
            f"/api/conversations/{self.conversation.id}/messages/{self.message.id}/reactions/",
            data=json.dumps({"emoji": emoji}),
            content_type="application/json",
        )

    def test_member_can_add_change_and_toggle_off_their_reaction(self):
        response = self.react(self.sender_client, "❤️")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reactions"], [{
            "emoji": "❤️",
            "count": 1,
            "user_ids": [self.sender.id],
            "reacted_by_me": True,
        }])

        response = self.react(self.sender_client, "👍")
        self.assertEqual(response.json()["reactions"][0]["emoji"], "👍")
        self.assertEqual(MessageReaction.objects.filter(message=self.message).count(), 1)

        response = self.react(self.sender_client, "👍")
        self.assertEqual(response.json()["reactions"], [])
        self.assertFalse(MessageReaction.objects.filter(message=self.message).exists())

    def test_reaction_summary_marks_the_current_user(self):
        self.react(self.sender_client, "😂")
        recipient_client = Client()
        recipient_client.force_login(self.recipient)

        response = recipient_client.get(f"/api/conversations/{self.conversation.id}/messages/")

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()[0]["reactions"][0]["reacted_by_me"])

    def test_member_can_react_with_skin_tone_flag_and_compound_emoji(self):
        for emoji in ("💥", "👍🏽", "🇺🇸", "👨‍👩‍👧‍👦"):
            with self.subTest(emoji=emoji):
                response = self.react(self.sender_client, emoji)

                self.assertEqual(response.status_code, 200)
                self.assertEqual(MessageReaction.objects.get(message=self.message).emoji, emoji)

    def test_non_member_cannot_react_and_invalid_emoji_is_rejected(self):
        outsider_client = Client()
        outsider_client.force_login(self.outsider)

        response = self.react(outsider_client, "❤️")
        self.assertEqual(response.status_code, 404)

        for emoji in ("hello", "😂👍", ""):
            with self.subTest(emoji=emoji):
                response = self.react(self.sender_client, emoji)
                self.assertEqual(response.status_code, 400)
        self.assertFalse(MessageReaction.objects.filter(message=self.message).exists())


class UnreadMessageApiTests(TestCase):
    def test_unread_count_clears_after_member_marks_conversation_read(self):
        sender = User.objects.create_user(username="alice", password="password")
        recipient = User.objects.create_user(username="bob", password="password")
        conversation = Conversation.objects.create()
        conversation.members.add(sender, recipient)
        Message.objects.create(conversation=conversation, sender=sender, content="Hello")
        Message.objects.create(conversation=conversation, sender=recipient, content="Hi")

        client = Client()
        client.force_login(recipient)

        response = client.get("/api/conversations/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["unread_count"], 1)

        sender_client = Client()
        sender_client.force_login(sender)
        response = sender_client.get(f"/api/conversations/{conversation.id}/messages/")
        sender_message = next(message for message in response.json() if message["sender"]["id"] == sender.id)
        self.assertFalse(sender_message["is_read"])

        response = client.post(
            f"/api/conversations/{conversation.id}/messages/read/",
            data=json.dumps({}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 204)

        response = client.get("/api/conversations/")
        self.assertEqual(response.json()[0]["unread_count"], 0)
        response = sender_client.get(f"/api/conversations/{conversation.id}/messages/")
        sender_message = next(message for message in response.json() if message["sender"]["id"] == sender.id)
        self.assertTrue(sender_message["is_read"])

    def test_non_member_cannot_mark_conversation_read(self):
        sender = User.objects.create_user(username="alice", password="password")
        recipient = User.objects.create_user(username="bob", password="password")
        outsider = User.objects.create_user(username="eve", password="password")
        conversation = Conversation.objects.create()
        conversation.members.add(sender, recipient)

        client = Client()
        client.force_login(outsider)
        response = client.post(
            f"/api/conversations/{conversation.id}/messages/read/",
            data=json.dumps({}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 404)


class TypingConsumerTests(IsolatedAsyncioTestCase):
    @patch("chat.consumers.send_call_notifications")
    async def test_call_offer_triggers_push_notification(self, mock_notify):
        consumer = ChatConsumer()
        consumer.scope = {"user": SimpleNamespace(id=7, username="alice")}
        consumer.conversation_id = 3
        consumer.room_group_name = "chat_3"
        consumer.channel_layer = SimpleNamespace(group_send=AsyncMock())
        consumer.create_call_session = lambda *args: None

        await consumer.receive(json.dumps({
            "type": "call_offer",
            "call_id": "call-123",
            "call_kind": "video",
            "sdp": {"type": "offer", "sdp": "offer-data"},
        }))

        mock_notify.assert_called_once_with(3, 7, "video", "call-123")

    async def test_call_signals_are_relayed_to_other_members_only(self):
        consumer = ChatConsumer()
        consumer.scope = {"user": SimpleNamespace(id=7, username="alice")}
        consumer.conversation_id = 3
        consumer.room_group_name = "chat_3"
        consumer.channel_layer = SimpleNamespace(group_send=AsyncMock())
        consumer.send = AsyncMock()
        consumer.create_call_session = lambda *args: None

        await consumer.receive(json.dumps({
            "type": "call_offer",
            "call_id": "call-123",
            "call_kind": "video",
            "sdp": {"type": "offer", "sdp": "offer-data"},
        }))

        consumer.channel_layer.group_send.assert_awaited_once()
        event = consumer.channel_layer.group_send.await_args.args[1]
        self.assertEqual(event["type"], "chat.call")
        self.assertEqual(event["call"]["sender_id"], 7)
        await consumer.chat_call({"call": {
            "type": "call_offer",
            "call_id": "call-123",
            "call_kind": "video",
            "sender_id": 8,
        }})
        consumer.send.assert_awaited_once()

    async def test_typing_events_are_broadcast_without_creating_a_message(self):
        consumer = ChatConsumer()
        consumer.scope = {"user": SimpleNamespace(id=7)}
        consumer.room_group_name = "chat_3"
        consumer.channel_layer = SimpleNamespace(group_send=AsyncMock())
        consumer.create_message = AsyncMock()

        await consumer.receive(json.dumps({"type": "typing"}))

        consumer.channel_layer.group_send.assert_awaited_once_with(
            "chat_3",
            {"type": "chat.typing", "user_id": 7},
        )
        consumer.create_message.assert_not_awaited()

    @patch("chat.consumers.send_message_notifications")
    async def test_created_websocket_message_triggers_push_notifications(self, mock_notify):
        consumer = ChatConsumer()
        consumer.scope = {"user": SimpleNamespace(id=7)}
        consumer.room_group_name = "chat_3"
        consumer.channel_layer = SimpleNamespace(group_send=AsyncMock())
        consumer.create_message = AsyncMock(return_value={
            "id": 11,
            "conversation": 3,
            "content": "Hello",
        })

        await consumer.receive(json.dumps({"content": "Hello"}))

        mock_notify.assert_called_once_with(3, 7, "Hello")

    async def test_typing_event_is_sent_to_the_websocket(self):
        consumer = ChatConsumer()
        consumer.send = AsyncMock()

        await consumer.chat_typing({"user_id": 7})

        consumer.send.assert_awaited_once_with(
            text_data=json.dumps({"type": "typing", "user_id": 7}),
        )

    async def test_reaction_events_are_sent_to_the_websocket(self):
        consumer = ChatConsumer()
        consumer.send = AsyncMock()
        event = {
            "message_id": 3,
            "reactions": [{"emoji": "❤️", "count": 1, "user_ids": [7]}],
        }

        await consumer.chat_reactions(event)

        consumer.send.assert_awaited_once_with(
            text_data=json.dumps({"type": "reaction", **event}),
        )

    async def test_message_update_events_are_sent_to_the_websocket(self):
        consumer = ChatConsumer()
        consumer.send = AsyncMock()
        message = {"id": 3, "content": "Edited"}

        await consumer.chat_message_update({"message": message})

        consumer.send.assert_awaited_once_with(
            text_data=json.dumps({"type": "message_update", "message": message}),
        )

    async def test_message_delete_events_are_sent_to_the_websocket(self):
        consumer = ChatConsumer()
        consumer.send = AsyncMock()

        await consumer.chat_message_delete({"message_id": 3})

        consumer.send.assert_awaited_once_with(
            text_data=json.dumps({"type": "message_delete", "message_id": 3}),
        )


class ChatAdminTests(TestCase):
    def test_superuser_can_manage_users_but_cannot_browse_chat_content(self):
        admin_user = User.objects.create_superuser(username="admin", password="admin-password")
        client = Client()
        client.force_login(admin_user)

        response = client.get("/admin/auth/user/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(Conversation, admin.site._registry)
        self.assertNotIn(Message, admin.site._registry)
