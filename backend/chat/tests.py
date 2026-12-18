import json

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings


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
