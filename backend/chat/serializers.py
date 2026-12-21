from django.contrib.auth.models import User
from rest_framework import serializers

from .models import AudioAttachment, Conversation, ConversationReadState, Message, UserAvatar, UserEncryptionKey

class UserSerializer(serializers.ModelSerializer):
    display_name = serializers.SerializerMethodField()
    avatar_updated_at = serializers.SerializerMethodField()
    encryption_public_key = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "display_name", "avatar_updated_at", "encryption_public_key"]

    def get_display_name(self, obj):
        return obj.username

    def get_avatar_updated_at(self, obj):
        cache = self.context.setdefault("_avatar_updated_at_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = UserAvatar.objects.filter(user_id=obj.pk).values_list("updated_at", flat=True).first()
        return cache[obj.pk]

    def get_encryption_public_key(self, obj):
        cache = self.context.setdefault("_encryption_public_key_cache", {})
        if obj.pk not in cache:
            cache[obj.pk] = UserEncryptionKey.objects.filter(user_id=obj.pk).values_list("public_key_jwk", flat=True).first()
        return cache[obj.pk]

class MessageSerializer(serializers.ModelSerializer):
    content = serializers.CharField(allow_blank=True)
    sender = UserSerializer(read_only=True)
    is_read = serializers.SerializerMethodField()
    reactions = serializers.SerializerMethodField()
    reply_to = serializers.SerializerMethodField()
    audio_url = serializers.SerializerMethodField()
    audio_duration_ms = serializers.SerializerMethodField()
    reply_to_id = serializers.PrimaryKeyRelatedField(
        queryset=Message.objects.all(),
        source="reply_to",
        required=False,
        allow_null=True,
        write_only=True,
    )

    class Meta:
        model = Message
        fields = [
            "id",
            "conversation",
            "sender",
            "content",
            "encrypted",
            "encryption_iv",
            "created_at",
            "edited_at",
            "is_read",
            "reactions",
            "reply_to",
            "reply_to_id",
            "audio_url",
            "audio_duration_ms",
        ]
        read_only_fields = ["id", "conversation", "sender", "created_at", "edited_at", "is_read", "reactions", "reply_to"]

    def validate(self, attrs):
        if self.instance is not None and "reply_to" in attrs:
            raise serializers.ValidationError({"reply_to_id": "A reply target cannot be changed."})
        return attrs

    @staticmethod
    def get_audio_attachment(obj):
        if "audio" not in obj._state.fields_cache:
            obj._state.fields_cache["audio"] = (
                AudioAttachment.objects.defer("audio_data").filter(message_id=obj.pk).first()
            )
        return obj._state.fields_cache["audio"]

    def get_audio_url(self, obj):
        if self.get_audio_attachment(obj) is None:
            return None
        return f"/api/conversations/{obj.conversation_id}/messages/{obj.pk}/audio/"

    def get_audio_duration_ms(self, obj):
        attachment = self.get_audio_attachment(obj)
        return attachment.duration_ms if attachment else None

    def get_reply_to(self, obj):
        if obj.reply_to is None:
            return None
        request = self.context.get("request")
        if request is not None and request.user.is_authenticated:
            if request.user.pk in {user.pk for user in obj.reply_to.hidden_by.all()}:
                return None
        reply_audio = self.get_audio_attachment(obj.reply_to)
        return {
            "id": obj.reply_to_id,
            "sender": UserSerializer(obj.reply_to.sender, context=self.context).data,
            "content": obj.reply_to.content,
            "encrypted": obj.reply_to.encrypted,
            "encryption_iv": obj.reply_to.encryption_iv,
            "audio_url": (
                f"/api/conversations/{obj.reply_to.conversation_id}/messages/{obj.reply_to_id}/audio/"
                if reply_audio else None
            ),
            "audio_duration_ms": reply_audio.duration_ms if reply_audio else None,
        }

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
    messages = serializers.SerializerMethodField()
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
        return (
            obj.messages.filter(id__gt=last_read_message_id)
            .exclude(sender=request.user)
            .exclude(hidden_by=request.user)
            .distinct()
            .count()
        )

    def get_messages(self, obj):
        request = self.context.get("request")
        messages = getattr(obj, "_visible_messages", None)
        if messages is None:
            messages = obj.messages.all()
            if request is not None and request.user.is_authenticated:
                messages = messages.exclude(hidden_by=request.user)
        return MessageSerializer(messages, many=True, context=self.context).data
