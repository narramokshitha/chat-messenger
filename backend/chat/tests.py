import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from django.contrib import admin
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .consumers import ChatConsumer
from .models import Conversation, Message, MessageReaction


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
    def test_member_can_send_and_other_member_can_read_message(self):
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

        recipient_client = Client()
        recipient_client.force_login(recipient)
        response = recipient_client.get(f"/api/conversations/{conversation.id}/messages/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["content"], "Hello")
        self.assertEqual(response.json()[0]["sender"]["id"], sender.id)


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


class ChatAdminTests(TestCase):
    def test_superuser_can_manage_users_but_cannot_browse_chat_content(self):
        admin_user = User.objects.create_superuser(username="admin", password="admin-password")
        client = Client()
        client.force_login(admin_user)

        response = client.get("/admin/auth/user/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(Conversation, admin.site._registry)
        self.assertNotIn(Message, admin.site._registry)
