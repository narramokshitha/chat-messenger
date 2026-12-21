import json
from datetime import timedelta
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils import timezone
from .models import AudioAttachment, CallSession, Conversation, Message, UserAvatar
from .push_notifications import send_call_notifications, send_message_notifications


def avatar_updated_at(user):
    updated_at = UserAvatar.objects.filter(user_id=user.pk).values_list("updated_at", flat=True).first()
    return updated_at.isoformat() if updated_at else None

class ChatConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.conversation_id = self.scope["url_route"]["kwargs"]["conversation_id"]
        self.room_group_name = f"chat_{self.conversation_id}"
        if not self.scope["user"].is_authenticated:
            await self.close()
            return
        if not await self.is_member():
            await self.close()
            return
        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    async def receive(self, text_data):
        data = json.loads(text_data)
        call_type = data.get("type")
        if call_type in {
            "call_offer",
            "call_answer",
            "call_ice",
            "call_end",
            "call_busy",
        }:
            kind = data.get("call_kind")
            call_id = data.get("call_id")
            if call_type == "call_offer" and kind not in {"voice", "video"}:
                await self.send(text_data=json.dumps({
                    "type": "call_error",
                    "detail": "Invalid call type.",
                }))
                return
            if not isinstance(call_id, str) or not call_id:
                await self.send(text_data=json.dumps({
                    "type": "call_error",
                    "detail": "Invalid call ID.",
                }))
                return
            if call_type == "call_offer":
                await database_sync_to_async(self.create_call_session)(
                    call_id,
                    kind,
                    data.get("sdp"),
                )
            elif call_type == "call_answer":
                await database_sync_to_async(self.update_call_session_answer)(
                    call_id,
                    data.get("sdp"),
                )
            elif call_type in {"call_end", "call_busy"}:
                await database_sync_to_async(self.end_call_session)(call_id)
            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "chat.call",
                    "call": {
                        "type": call_type,
                        "call_id": call_id,
                        "call_kind": kind,
                        "sender_id": self.scope["user"].id,
                        "sender_name": self.scope["user"].username,
                        "conversation_id": self.conversation_id,
                        "sdp": data.get("sdp"),
                        "candidate": data.get("candidate"),
                        "reason": data.get("reason"),
                    },
                },
            )
            if call_type == "call_offer":
                await database_sync_to_async(send_call_notifications)(
                    self.conversation_id,
                    self.scope["user"].id,
                    kind,
                    call_id,
                )
            return

        if data.get("type") == "typing":
            await self.channel_layer.group_send(
                self.room_group_name,
                {"type": "chat.typing", "user_id": self.scope["user"].id},
            )
            return

        content = data.get("content", "").strip()
        if content:
            message = await self.create_message(
                content,
                data.get("reply_to_id"),
                data.get("encrypted", False),
                data.get("encryption_iv", ""),
            )
            if message.get("type") == "error":
                await self.send(text_data=json.dumps(message))
                return
            await self.channel_layer.group_send(self.room_group_name, {"type": "chat.message", "message": message})
            await database_sync_to_async(send_message_notifications)(
                message["conversation"],
                self.scope["user"].id,
                "Encrypted message" if message.get("encrypted", False) else message["content"],
            )

    async def chat_typing(self, event):
        await self.send(text_data=json.dumps({"type": "typing", "user_id": event["user_id"]}))

    async def chat_message(self, event):
        await self.send(text_data=json.dumps(event["message"]))

    async def chat_reactions(self, event):
        await self.send(
            text_data=json.dumps({
                "type": "reaction",
                "message_id": event["message_id"],
                "reactions": event["reactions"],
            })
        )

    async def chat_message_update(self, event):
        await self.send(text_data=json.dumps({"type": "message_update", "message": event["message"]}))

    async def chat_message_delete(self, event):
        await self.send(text_data=json.dumps({"type": "message_delete", "message_id": event["message_id"]}))

    async def chat_call(self, event):
        call = event["call"]
        if call["sender_id"] == self.scope["user"].id:
            return
        await self.send(text_data=json.dumps(call))

    @database_sync_to_async
    def create_call_session(self, call_id, call_kind, offer_sdp):
        conversation = Conversation.objects.get(id=self.conversation_id)
        CallSession.objects.filter(
            conversation=conversation,
            status="ringing",
        ).exclude(caller=self.scope["user"]).update(status="ended")
        CallSession.objects.filter(
            conversation=conversation,
            caller=self.scope["user"],
            status="ringing",
        ).update(status="ended")
        return CallSession.objects.update_or_create(
            call_id=call_id,
            defaults={
                "conversation": conversation,
                "caller": self.scope["user"],
                "call_kind": call_kind,
                "offer_sdp": offer_sdp,
                "answer_sdp": None,
                "status": "ringing",
                "expires_at": timezone.now() + timedelta(seconds=60),
            },
        )[0]

    @database_sync_to_async
    def update_call_session_answer(self, call_id, answer_sdp):
        CallSession.objects.filter(call_id=call_id).update(
            answer_sdp=answer_sdp,
            status="connected",
        )

    @database_sync_to_async
    def end_call_session(self, call_id):
        CallSession.objects.filter(call_id=call_id).update(status="ended")

    @database_sync_to_async
    def is_member(self):
        return Conversation.objects.filter(id=self.conversation_id, members=self.scope["user"]).exists()

    @database_sync_to_async
    def create_message(self, content, reply_to_id=None, encrypted=False, encryption_iv=""):
        conversation = Conversation.objects.get(id=self.conversation_id)
        reply_to = None
        if reply_to_id is not None:
            try:
                reply_to = Message.objects.select_related("sender").get(
                    id=reply_to_id,
                    conversation=conversation,
                )
            except (Message.DoesNotExist, TypeError, ValueError):
                return {"type": "error", "detail": "Reply target not found in this conversation."}

        message = Message.objects.create(
            conversation=conversation,
            sender=self.scope["user"],
            content=content,
            encrypted=encrypted,
            encryption_iv=encryption_iv if encrypted else "",
            reply_to=reply_to,
        )
        sender = message.sender
        reply_audio = (
            AudioAttachment.objects.filter(message=reply_to).values("duration_ms").first()
            if reply_to else None
        )
        return {
            "id": message.id,
            "conversation": conversation.id,
            "sender": {
                "id": sender.id,
                "username": sender.username,
                "first_name": sender.first_name,
                "last_name": sender.last_name,
                "display_name": sender.username,
                "avatar_updated_at": avatar_updated_at(sender),
            },
            "content": message.content,
            "encrypted": message.encrypted,
            "encryption_iv": message.encryption_iv,
            "created_at": message.created_at.isoformat(),
            "edited_at": None,
            "reply_to": {
                "id": reply_to.id,
                "sender": {
                    "id": reply_to.sender.id,
                    "username": reply_to.sender.username,
                    "first_name": reply_to.sender.first_name,
                    "last_name": reply_to.sender.last_name,
                    "display_name": reply_to.sender.username,
                    "avatar_updated_at": avatar_updated_at(reply_to.sender),
                },
                "content": reply_to.content,
                "encrypted": reply_to.encrypted,
                "encryption_iv": reply_to.encryption_iv,
                "audio_url": (
                    f"/api/conversations/{conversation.id}/messages/{reply_to.id}/audio/"
                    if reply_audio else None
                ),
                "audio_duration_ms": reply_audio["duration_ms"] if reply_audio else None,
            } if reply_to else None,
            "reactions": [],
        }
