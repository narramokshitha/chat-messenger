import json

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .models import Conversation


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
