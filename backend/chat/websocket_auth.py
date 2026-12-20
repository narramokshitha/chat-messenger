from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.signing import BadSignature, SignatureExpired


@database_sync_to_async
def get_user(user_id):
    try:
        return get_user_model().objects.get(id=user_id)
    except get_user_model().DoesNotExist:
        return None


class WebSocketTicketAuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        query = parse_qs(scope["query_string"].decode("utf-8"))
        ticket = query.get("ticket", [None])[0]
        if ticket:
            try:
                payload = signing.loads(ticket, salt="chat.websocket", max_age=60)
            except (BadSignature, SignatureExpired):
                payload = None

            if payload is not None:
                user = await get_user(payload["user_id"])
                if user is not None:
                    scope = {
                        **scope,
                        "user": user,
                        "websocket_ticket_conversation_id": payload["conversation_id"],
                    }

        return await self.app(scope, receive, send)
