from datetime import timedelta

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    name = models.CharField(max_length=255, blank=True)
    members = models.ManyToManyField(User, related_name="conversations")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name or ", ".join(user.username for user in self.members.all())


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="messages")
    content = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    reply_to = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replies")
    hidden_by = models.ManyToManyField(User, related_name="hidden_messages", blank=True)

    class Meta:
        ordering = ["created_at"]


class AudioAttachment(models.Model):
    message = models.OneToOneField(Message, on_delete=models.CASCADE, related_name="audio")
    audio_data = models.BinaryField()
    mime_type = models.CharField(max_length=100)
    duration_ms = models.PositiveIntegerField()


class MessageAttachment(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="attachments")
    file_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=127)
    file_size = models.PositiveIntegerField()
    file_data = models.BinaryField()


class MessageReaction(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="message_reactions")
    emoji = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["message", "user"], name="unique_message_reaction_per_user"),
        ]


class ConversationReadState(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="read_states")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="conversation_read_states")
    last_read_message_id = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["conversation", "user"], name="unique_conversation_read_state"),
        ]


class UserPresence(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="presence")
    last_seen = models.DateTimeField()

    @property
    def is_online(self):
        return self.last_seen >= timezone.now() - timedelta(seconds=30)


class UserAvatar(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="avatar")
    image_data = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)


class PushSubscription(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=2048, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class CallSession(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="call_sessions")
    caller = models.ForeignKey(User, on_delete=models.CASCADE, related_name="started_calls")
    call_id = models.CharField(max_length=64, unique=True)
    call_kind = models.CharField(max_length=16)
    offer_sdp = models.JSONField(null=True, blank=True)
    answer_sdp = models.JSONField(null=True, blank=True)
    status = models.CharField(max_length=16, default="ringing")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()


class ScheduledMessage(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="scheduled_messages")
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="scheduled_messages")
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name="received_scheduled_messages")
    content = models.TextField()
    reply_to = models.ForeignKey(
        Message,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="scheduled_replies",
    )
    status = models.CharField(max_length=16, default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
