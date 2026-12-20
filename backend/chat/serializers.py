from django.contrib.auth.models import User
from rest_framework import serializers

from .models import Conversation, ConversationReadState, Message

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name"]

class MessageSerializer(serializers.ModelSerializer):
    sender = UserSerializer(read_only=True)
    is_read = serializers.SerializerMethodField()
    reactions = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ["id", "conversation", "sender", "content", "created_at", "is_read", "reactions"]
        read_only_fields = ["id", "conversation", "sender", "created_at", "is_read", "reactions"]

    def get_reactions(self, obj):
        request = self.context.get("request")
        user_id = request.user.id if request is not None and request.user.is_authenticated else None
        grouped = {}
        for reaction in obj.reactions.all():
            summary = grouped.setdefault(
                reaction.emoji,
                {"emoji": reaction.emoji, "count": 0, "user_ids": []},
            )
            summary["count"] += 1
            summary["user_ids"].append(reaction.user_id)
        return [
            {**summary, "reacted_by_me": user_id in summary["user_ids"]}
            for summary in grouped.values()
        ]

    def get_is_read(self, obj):
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated or obj.sender_id != request.user.id:
            return False

        read_states_by_conversation = self.context.setdefault("_read_states_by_conversation", {})
        if obj.conversation_id not in read_states_by_conversation:
            read_states_by_conversation[obj.conversation_id] = list(
                ConversationReadState.objects.filter(conversation=obj.conversation)
                .exclude(user=request.user)
                .values_list("last_read_message_id", flat=True)
            )
        return any(last_read_id >= obj.id for last_read_id in read_states_by_conversation[obj.conversation_id])

class ConversationSerializer(serializers.ModelSerializer):
    members = UserSerializer(many=True, read_only=True)
    messages = MessageSerializer(many=True, read_only=True)
    unread_count = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ["id", "name", "members", "messages", "unread_count", "created_at"]
        read_only_fields = ["id", "created_at"]

    def get_unread_count(self, obj):
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return 0

        last_read_message_id = (
            ConversationReadState.objects.filter(conversation=obj, user=request.user)
            .values_list("last_read_message_id", flat=True)
            .first()
            or 0
        )
        return obj.messages.filter(id__gt=last_read_message_id).exclude(sender=request.user).count()
