import json
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from .models import Conversation, Message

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
        if data.get("type") == "typing":
            await self.channel_layer.group_send(
                self.room_group_name,
                {"type": "chat.typing", "user_id": self.scope["user"].id},
            )
            return

        content = data.get("content", "").strip()
        if content:
            message = await self.create_message(content)
            await self.channel_layer.group_send(self.room_group_name, {"type": "chat.message", "message": message})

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

    @database_sync_to_async
    def is_member(self):
        return Conversation.objects.filter(id=self.conversation_id, members=self.scope["user"]).exists()

    @database_sync_to_async
    def create_message(self, content):
        conversation = Conversation.objects.get(id=self.conversation_id)
        message = Message.objects.create(conversation=conversation, sender=self.scope["user"], content=content)
        return {"id": message.id, "conversation": conversation.id, "sender": {"id": message.sender.id, "username": message.sender.username, "first_name": message.sender.first_name, "last_name": message.sender.last_name}, "content": message.content, "created_at": message.created_at.isoformat(), "reactions": []}
