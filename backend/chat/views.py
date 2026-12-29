import io
import re
import warnings
from datetime import timedelta
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import emoji as emoji_utils
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Max, Prefetch
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import (
    AudioAttachment,
    CallSession,
    Conversation,
    ConversationReadState,
    Message,
    MessageAttachment,
    MessageReaction,
    PushSubscription,
    ScheduledMessage,
    UserAvatar,
    UserPresence,
)
from .push_notifications import send_call_notifications, send_message_notifications
from .serializers import ConversationSerializer, MessageSerializer, UserSerializer

MAX_MESSAGE_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_MESSAGE_ATTACHMENTS = 5
MAX_MESSAGE_ATTACHMENT_TOTAL_SIZE = 25 * 1024 * 1024
IMAGE_ATTACHMENT_FORMATS = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}
IMAGE_ATTACHMENT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_ATTACHMENT_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm"}


def validate_message_attachment(upload):
    if upload.size == 0:
        raise ValidationError({"attachments": "Attachments must not be empty."})
    if upload.size > MAX_MESSAGE_ATTACHMENT_SIZE:
        raise ValidationError({"attachments": "Each attachment must be 10 MB or smaller."})

    file_name = PurePosixPath(upload.name.replace("\\", "/")).name
    file_name = "".join(character for character in file_name if character.isprintable()).strip()
    file_name = file_name[:255] or "attachment"
    extension = PurePosixPath(file_name).suffix.lower()
    data = bytes(upload.read())
    image_header = data.startswith((
        b"\xff\xd8\xff",
        b"\x89PNG\r\n\x1a\n",
        b"GIF87a",
        b"GIF89a",
    )) or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")

    if extension in IMAGE_ATTACHMENT_EXTENSIONS or image_header:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                image = Image.open(io.BytesIO(data))
                mime_type = IMAGE_ATTACHMENT_FORMATS.get(image.format)
                if mime_type is None:
                    raise ValidationError({"attachments": "Use a JPEG, PNG, WebP, or GIF image."})
                if image.width * image.height > 20_000_000:
                    raise ValidationError({"attachments": "Images must be 20 megapixels or smaller."})
                image.verify()
        except ValidationError:
            raise
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ValidationError({"attachments": "The selected image is invalid."}) from None
        return file_name, mime_type, data

    if data.startswith(b"\x1a\x45\xdf\xa3"):
        mime_type = "video/webm"
    elif len(data) >= 8 and data[4:8] == b"ftyp":
        mime_type = "video/mp4"
    elif extension in VIDEO_ATTACHMENT_EXTENSIONS or (upload.content_type or "").lower().startswith("video/"):
        raise ValidationError({"attachments": "Use a valid MP4 or WebM video."})
    else:
        mime_type = "application/octet-stream"

    return file_name, mime_type, data


def deliver_scheduled_messages_for(recipient):
    scheduled_messages = (
        ScheduledMessage.objects
        .filter(recipient=recipient, status="pending")
        .select_related("conversation", "sender", "reply_to")
    )
    for scheduled in scheduled_messages:
        if not scheduled.conversation.members.filter(pk=recipient.pk).exists():
            scheduled.status = "cancelled"
            scheduled.save(update_fields=["status"])
            continue

        with transaction.atomic():
            message = Message.objects.create(
                conversation=scheduled.conversation,
                sender=scheduled.sender,
                content=scheduled.content,
                reply_to=scheduled.reply_to,
            )
            payload = MessageSerializer(
                message,
                context={"request": None},
            ).data
            scheduled.status = "delivered"
            scheduled.delivered_at = timezone.now()
            scheduled.save(update_fields=["status", "delivered_at"])

        async_to_sync(get_channel_layer().group_send)(
            f"chat_{scheduled.conversation_id}",
            {"type": "chat.message", "message": payload},
        )
        send_message_notifications(
            scheduled.conversation_id,
            scheduled.sender_id,
            scheduled.content,
        )


def visible_messages_prefetch(user):
    return Prefetch(
        "messages",
        queryset=(
            Message.objects.exclude(hidden_by=user)
            .distinct()
            .select_related("sender", "reply_to", "reply_to__sender")
            .prefetch_related(
                "reactions__user",
                "reply_to__hidden_by",
                Prefetch("audio", queryset=AudioAttachment.objects.defer("audio_data")),
                Prefetch("reply_to__audio", queryset=AudioAttachment.objects.defer("audio_data")),
                Prefetch("attachments", queryset=MessageAttachment.objects.defer("file_data")),
                Prefetch("reply_to__attachments", queryset=MessageAttachment.objects.defer("file_data")),
            )
        ),
        to_attr="_visible_messages",
    )


@api_view(["GET"])
@permission_classes([AllowAny])
def csrf(request):
    return Response({"detail": "CSRF cookie set.", "csrfToken": get_token(request)})


@api_view(["POST"])
@permission_classes([AllowAny])
def register(request):
    username = request.data.get("username", "").strip()
    password = request.data.get("password", "")
    if not username or not password:
        return Response({"detail": "Username and password are required."}, status=400)
    if User.objects.filter(username__iexact=username).exists():
        return Response({"detail": "Username is already taken."}, status=400)
    user = User.objects.create_user(username=username, password=password)
    login(request, user)
    return Response(UserSerializer(user).data, status=201)


@api_view(["POST"])
@permission_classes([AllowAny])
def login_view(request):
    user = authenticate(request, username=request.data.get("username", ""), password=request.data.get("password", ""))
    if user is None:
        return Response({"detail": "Invalid credentials."}, status=400)
    login(request, user)
    return Response(UserSerializer(user).data)


@api_view(["POST"])
def logout_view(request):
    logout(request)
    return Response({"detail": "Logged out."})


@api_view(["GET"])
def me(request):
    if not request.user.is_authenticated:
        return Response({"detail": "Not authenticated."}, status=401)
    return Response(UserSerializer(request.user).data)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_profile(request):
    username = request.data.get("username")
    if not isinstance(username, str) or not username.strip():
        return Response({"detail": "Username is required."}, status=400)
    username = username.strip()
    if len(username) > 150:
        return Response({"detail": "Username must be 150 characters or fewer."}, status=400)
    try:
        User._meta.get_field("username").run_validators(username)
    except DjangoValidationError as error:
        return Response({"detail": " ".join(error.messages)}, status=400)

    password_fields = ("current_password", "new_password", "confirm_password")
    password_values = [request.data.get(field, "") for field in password_fields]
    password_changed = any(password_values)
    user = request.user
    if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
        return Response({"detail": "Username is already taken."}, status=400)

    update_fields = ["username", "first_name"]
    user.username = username
    user.first_name = ""

    if password_changed:
        current_password, new_password, confirm_password = password_values
        if not all(isinstance(value, str) and value for value in password_values):
            return Response({"detail": "Enter your current password and both new password fields."}, status=400)
        if not user.check_password(current_password):
            return Response({"detail": "Current password is incorrect."}, status=400)
        if new_password != confirm_password:
            return Response({"detail": "New passwords do not match."}, status=400)
        try:
            validate_password(new_password, user=user)
        except DjangoValidationError as error:
            return Response({"detail": " ".join(error.messages)}, status=400)
        user.set_password(new_password)
        update_fields.append("password")

    user.save(update_fields=update_fields)
    if password_changed:
        update_session_auth_hash(request, user)
    return Response(UserSerializer(user).data)


@api_view(["PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def update_avatar(request):
    if request.method == "DELETE":
        UserAvatar.objects.filter(user=request.user).delete()
        return Response(UserSerializer(request.user).data)

    upload = request.FILES.get("avatar")
    if upload is None:
        return Response({"detail": "Choose an image to upload."}, status=400)
    if upload.size > 5 * 1024 * 1024:
        return Response({"detail": "Image must be 5 MB or smaller."}, status=400)

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(upload)
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                return Response({"detail": "Upload a JPEG, PNG, or WebP image."}, status=400)
            if image.width * image.height > 20_000_000:
                return Response({"detail": "Image dimensions must be 20 megapixels or smaller."}, status=400)
            if getattr(image, "n_frames", 1) != 1:
                return Response({"detail": "Animated images are not supported."}, status=400)
            image.verify()
            upload.seek(0)
            image = ImageOps.exif_transpose(Image.open(upload))
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return Response({"detail": "The selected file is not a valid supported image."}, status=400)

    image_data = output.getvalue()
    if len(image_data) > 1024 * 1024:
        return Response({"detail": "The processed image is too large. Choose a simpler image."}, status=400)

    UserAvatar.objects.update_or_create(
        user=request.user,
        defaults={"image_data": image_data},
    )
    return Response(UserSerializer(request.user).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_user_avatar(request, user_pk):
    avatar = get_object_or_404(UserAvatar, user_id=user_pk)
    response = HttpResponse(bytes(avatar.image_data), content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=300"
    return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def presence_heartbeat(request):
    UserPresence.objects.update_or_create(
        user=request.user,
        defaults={"last_seen": timezone.now()},
    )
    deliver_scheduled_messages_for(request.user)
    return Response(status=204)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def scheduled_messages(request):
    if request.method == "GET":
        conversation_id = request.query_params.get("conversation_id")
        scheduled = ScheduledMessage.objects.filter(
            sender=request.user,
            status="pending",
        ).select_related("conversation", "recipient", "reply_to").order_by("-created_at")
        if conversation_id:
            scheduled = scheduled.filter(conversation_id=conversation_id)
        return Response([
            {
                "id": item.id,
                "conversation": item.conversation_id,
                "recipient": item.recipient_id,
                "recipient_username": item.recipient.username,
                "content": item.content,
                "reply_to_id": item.reply_to_id,
                "created_at": item.created_at.isoformat(),
            }
            for item in scheduled
        ])

    conversation_id = request.data.get("conversation_id")
    content = request.data.get("content", "").strip()
    reply_to_id = request.data.get("reply_to_id")
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user),
        pk=conversation_id,
    )
    if not content:
        return Response({"detail": "Enter a message to schedule."}, status=400)

    recipient = conversation.members.exclude(pk=request.user.pk).first()
    if recipient is None:
        return Response({"detail": "A recipient is required."}, status=400)

    reply_to = None
    if reply_to_id:
        reply_to = get_object_or_404(
            Message.objects.filter(
                conversation=conversation,
            ).exclude(hidden_by=request.user),
            pk=reply_to_id,
        )

    scheduled = ScheduledMessage.objects.create(
        conversation=conversation,
        sender=request.user,
        recipient=recipient,
        content=content,
        reply_to=reply_to,
    )
    return Response({
        "id": scheduled.id,
        "conversation": scheduled.conversation_id,
        "recipient": scheduled.recipient_id,
        "recipient_username": recipient.username,
        "content": scheduled.content,
        "reply_to_id": scheduled.reply_to_id,
        "created_at": scheduled.created_at.isoformat(),
    }, status=201)


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def cancel_scheduled_message(request, scheduled_pk):
    scheduled = get_object_or_404(
        ScheduledMessage.objects.filter(
            sender=request.user,
            status="pending",
        ),
        pk=scheduled_pk,
    )
    scheduled.status = "cancelled"
    scheduled.save(update_fields=["status"])
    return Response(status=204)


@api_view(["GET"])
@permission_classes([AllowAny])
def push_config(request):
    configured = bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)
    return Response({
        "configured": configured,
        "public_key": settings.VAPID_PUBLIC_KEY if configured else "",
    })


def is_valid_push_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        return False
    try:
        parsed = urlsplit(endpoint)
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False

    allowed_host = (
        hostname == "fcm.googleapis.com"
        or hostname.endswith(".fcm.googleapis.com")
        or hostname == "web.push.apple.com"
        or hostname.endswith(".push.services.mozilla.com")
    )
    return (
        parsed.scheme == "https"
        and allowed_host
        and parsed.username is None
        and parsed.password is None
        and port in (None, 443)
    )


@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
def push_subscriptions(request):
    if request.method == "DELETE":
        endpoint = request.data.get("endpoint")
        if not isinstance(endpoint, str) or not endpoint:
            return Response({"detail": "A subscription endpoint is required."}, status=400)
        PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
        return Response(status=204)

    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return Response({"detail": "Push notifications are not configured on the server."}, status=503)

    endpoint = request.data.get("endpoint")
    keys = request.data.get("keys")
    if not is_valid_push_endpoint(endpoint):
        return Response({"detail": "The push endpoint is invalid or unsupported."}, status=400)
    if not isinstance(keys, dict):
        return Response({"detail": "Push subscription keys are required."}, status=400)
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")
    if (
        not isinstance(p256dh, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{20,255}", p256dh)
        or not isinstance(auth, str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{8,255}", auth)
    ):
        return Response({"detail": "The push subscription keys are invalid."}, status=400)

    subscription, created = PushSubscription.objects.get_or_create(
        endpoint=endpoint,
        defaults={"user": request.user, "p256dh": p256dh, "auth": auth},
    )
    if not created:
        if subscription.user_id != request.user.id:
            return Response({"detail": "This push subscription belongs to another account."}, status=409)
        subscription.p256dh = p256dh
        subscription.auth = auth
        subscription.save(update_fields=["p256dh", "auth", "updated_at"])
    return Response(status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def incoming_calls(request):
    now = timezone.now()
    CallSession.objects.filter(status="ringing", expires_at__lte=now).update(status="ended")
    call = (
        CallSession.objects.filter(
            conversation__members=request.user,
            status="ringing",
            expires_at__gt=now,
        )
        .exclude(caller=request.user)
        .select_related("conversation", "caller")
        .order_by("-created_at")
        .first()
    )
    if call is None:
        return Response({"active": False})
    return Response({
        "active": True,
        "call_id": call.call_id,
        "call_kind": call.call_kind,
        "caller": {"id": call.caller.id, "username": call.caller.username},
        "conversation_id": call.conversation_id,
        "sdp": call.offer_sdp,
        "status": call.status,
    })


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def call_session(request, conversation_pk):
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user),
        pk=conversation_pk,
    )
    now = timezone.now()
    CallSession.objects.filter(
        conversation=conversation,
        status="ringing",
        expires_at__lte=now,
    ).update(status="ended")

    if request.method == "GET":
        call = (
            CallSession.objects.filter(
                conversation=conversation,
                status="ringing",
                expires_at__gt=now,
            )
            .exclude(caller=request.user)
            .select_related("caller")
            .order_by("-created_at")
            .first()
        )
        if call is None:
            return Response({"active": False})
        return Response({
            "active": True,
            "call_id": call.call_id,
            "call_kind": call.call_kind,
            "caller": {
                "id": call.caller.id,
                "username": call.caller.username,
            },
            "conversation_id": conversation.id,
            "sdp": call.offer_sdp,
            "status": call.status,
        })

    call_kind = request.data.get("call_kind")
    call_id = request.data.get("call_id")
    offer_sdp = request.data.get("sdp")
    if call_kind not in {"voice", "video"}:
        return Response({"detail": "Invalid call type."}, status=400)
    if not isinstance(call_id, str) or not call_id:
        return Response({"detail": "Invalid call ID."}, status=400)

    CallSession.objects.filter(
        conversation=conversation,
        status="ringing",
    ).exclude(caller=request.user).update(status="ended")
    CallSession.objects.filter(
        conversation=conversation,
        caller=request.user,
        status="ringing",
    ).update(status="ended")
    call = CallSession.objects.create(
        conversation=conversation,
        caller=request.user,
        call_id=call_id,
        call_kind=call_kind,
        offer_sdp=offer_sdp,
        expires_at=now + timedelta(seconds=45),
    )
    payload = {
        "type": "call_offer",
        "call_id": call.call_id,
        "call_kind": call.call_kind,
        "sender_id": request.user.id,
        "sender_name": request.user.username,
        "conversation_id": conversation.id,
        "sdp": call.offer_sdp,
    }
    async_to_sync(get_channel_layer().group_send)(
        f"chat_{conversation.pk}",
        {"type": "chat.call", "call": payload},
    )
    send_call_notifications(conversation.id, request.user.id, call_kind, call.call_id)
    return Response({
        "active": True,
        "call_id": call.call_id,
        "call_kind": call.call_kind,
        "conversation_id": conversation.id,
    }, status=201)


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def update_call_session(request, conversation_pk, call_id):
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user),
        pk=conversation_pk,
    )
    call = get_object_or_404(
        CallSession.objects.filter(
            conversation=conversation,
            call_id=call_id,
        ),
    )
    if request.method == "DELETE":
        call.status = "ended"
        call.save(update_fields=["status"])
        return Response(status=204)

    call.answer_sdp = request.data.get("sdp")
    call.status = "connected"
    call.save(update_fields=["answer_sdp", "status"])
    return Response({"active": True, "call_id": call.call_id, "status": call.status})




@api_view(["GET"])
@permission_classes([IsAuthenticated])
def conversation_presence(request, conversation_pk):
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user).prefetch_related("members"),
        pk=conversation_pk,
    )
    other_member = next(
        (member for member in conversation.members.all() if member.pk != request.user.pk),
        None,
    )
    if other_member is None:
        return Response({"detail": "No other conversation member was found."}, status=404)

    presence = UserPresence.objects.filter(user=other_member).first()
    last_seen = presence.last_seen if presence else None
    is_online = presence.is_online if presence else False
    return Response({"is_online": is_online, "last_seen": last_seen})


@api_view(["GET"])
def users(request):
    if not request.user.is_authenticated:
        return Response({"detail": "Not authenticated."}, status=401)
    return Response([])


class ConversationViewSet(viewsets.ModelViewSet):
    serializer_class = ConversationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return (
            Conversation.objects.filter(members=self.request.user)
            .prefetch_related("members", "members__presence", visible_messages_prefetch(self.request.user))
            .distinct()
        )

    def perform_create(self, serializer):
        conversation = serializer.save()
        conversation.members.add(self.request.user)

    def destroy(self, request, *args, **kwargs):
        conversation = self.get_object()
        conversation.members.remove(request.user)
        if conversation.members.count() == 0:
            conversation.delete()
        return Response(status=204)

    @action(detail=False, methods=["post"])
    def direct(self, request):
        try:
            other = User.objects.get(id=request.data.get("user_id"))
        except (User.DoesNotExist, TypeError, ValueError):
            return Response({"detail": "User not found."}, status=404)

        conversation = None
        for item in Conversation.objects.filter(members=request.user).filter(members=other).distinct():
            if item.members.count() == 2:
                conversation = item
                break
        if conversation is None:
            conversation = Conversation.objects.create()
            conversation.members.add(request.user, other)
        conversation = Conversation.objects.prefetch_related(
            "members",
            "members__presence",
            visible_messages_prefetch(request.user),
        ).get(pk=conversation.pk)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


class MessageViewSet(viewsets.ModelViewSet):
    serializer_class = MessageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        conversation_id = self.kwargs.get("conversation_pk")
        return (
            Message.objects.filter(conversation_id=conversation_id, conversation__members=self.request.user)
            .exclude(hidden_by=self.request.user)
            .distinct()
            .select_related("sender", "reply_to", "reply_to__sender")
            .prefetch_related(
                "reactions__user",
                "reply_to__hidden_by",
                Prefetch("audio", queryset=AudioAttachment.objects.defer("audio_data")),
                Prefetch("reply_to__audio", queryset=AudioAttachment.objects.defer("audio_data")),
                Prefetch("attachments", queryset=MessageAttachment.objects.defer("file_data")),
                Prefetch("reply_to__attachments", queryset=MessageAttachment.objects.defer("file_data")),
            )
        )

    def perform_create(self, serializer):
        conversation = Conversation.objects.get(id=self.kwargs["conversation_pk"], members=self.request.user)
        reply_to = serializer.validated_data.get("reply_to")
        if reply_to is not None and reply_to.conversation_id != conversation.id:
            raise ValidationError({"reply_to_id": "Replies must reference a message in this conversation."})
        message = serializer.save(sender=self.request.user, conversation=conversation)
        send_message_notifications(conversation.id, self.request.user.id, message.content)

    def perform_update(self, serializer):
        if serializer.instance.sender_id != self.request.user.id:
            raise PermissionDenied("You can only edit your own messages.")

        message = serializer.save(edited_at=timezone.now())
        payload = MessageSerializer(message, context={"request": self.request}).data
        async_to_sync(get_channel_layer().group_send)(
            f"chat_{message.conversation_id}",
            {"type": "chat.message_update", "message": payload},
        )

    def perform_destroy(self, instance):
        if instance.sender_id != self.request.user.id:
            raise PermissionDenied("You can only delete your own messages.")

        message_id = instance.id
        conversation_id = instance.conversation_id
        instance.delete()
        async_to_sync(get_channel_layer().group_send)(
            f"chat_{conversation_id}",
            {"type": "chat.message_delete", "message_id": message_id},
        )

    def hide(self, request, conversation_pk=None, pk=None):
        message = self.get_object()
        message.hidden_by.add(request.user)
        return Response(status=204)

    def mark_read(self, request, conversation_pk=None):
        conversation = get_object_or_404(Conversation.objects.filter(members=request.user), pk=conversation_pk)
        last_read_message_id = (
            Message.objects.filter(conversation=conversation).aggregate(last_read_id=Max("id"))["last_read_id"] or 0
        )
        read_state, _ = ConversationReadState.objects.get_or_create(
            conversation=conversation,
            user=request.user,
            defaults={"last_read_message_id": last_read_message_id},
        )
        ConversationReadState.objects.filter(
            pk=read_state.pk,
            last_read_message_id__lt=last_read_message_id,
        ).update(last_read_message_id=last_read_message_id)
        return Response(status=204)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def search_messages(request):
    query = request.query_params.get("q", "").strip()
    if not query:
        return Response({"detail": "Enter a search term."}, status=400)
    if len(query) > 100:
        return Response({"detail": "Search terms must be 100 characters or fewer."}, status=400)

    messages = (
        Message.objects.filter(conversation__members=request.user, content__icontains=query)
        .exclude(hidden_by=request.user)
        .distinct()
        .select_related("sender", "reply_to", "reply_to__sender")
        .prefetch_related(
            "reactions__user",
            "reply_to__hidden_by",
            Prefetch("audio", queryset=AudioAttachment.objects.defer("audio_data")),
            Prefetch("reply_to__audio", queryset=AudioAttachment.objects.defer("audio_data")),
            Prefetch("attachments", queryset=MessageAttachment.objects.defer("file_data")),
            Prefetch("reply_to__attachments", queryset=MessageAttachment.objects.defer("file_data")),
        )
        .order_by("-created_at")[:20]
    )
    return Response(MessageSerializer(messages, many=True, context={"request": request}).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_audio_message(request, conversation_pk):
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user),
        pk=conversation_pk,
    )
    upload = request.FILES.get("audio")
    if upload is None:
        return Response({"detail": "Record an audio message first."}, status=400)
    if upload.size == 0 or upload.size > 5 * 1024 * 1024:
        return Response({"detail": "Audio must be larger than 0 bytes and no more than 5 MB."}, status=400)

    mime_type = (upload.content_type or "").lower()
    mime_base = mime_type.split(";", 1)[0].strip()
    header = upload.read(12)
    upload.seek(0)
    valid_headers = {
        "audio/webm": header.startswith(b"\x1a\x45\xdf\xa3"),
        "audio/ogg": header.startswith(b"OggS"),
        "audio/mp4": len(header) >= 8 and header[4:8] == b"ftyp",
        "audio/aac": len(header) >= 2 and header[0] == 0xFF and header[1] & 0xF6 == 0xF0,
    }
    if mime_base not in valid_headers or not valid_headers[mime_base]:
        return Response({"detail": "Audio must be a supported WebM, Ogg, MP4, or AAC recording."}, status=400)

    try:
        duration_ms = int(request.data.get("duration_ms", ""))
    except (TypeError, ValueError):
        return Response({"detail": "Audio duration is required."}, status=400)
    if not 0 < duration_ms <= 120_000:
        return Response({"detail": "Audio messages must be no longer than 2 minutes."}, status=400)

    reply_to = None
    reply_to_id = request.data.get("reply_to_id")
    if reply_to_id:
        reply_to = get_object_or_404(
            Message.objects.filter(conversation=conversation).exclude(hidden_by=request.user),
            pk=reply_to_id,
        )

    with transaction.atomic():
        message = Message.objects.create(
            conversation=conversation,
            sender=request.user,
            content="",
            reply_to=reply_to,
        )
        AudioAttachment.objects.create(
            message=message,
            audio_data=bytes(upload.read()),
            mime_type=mime_base,
            duration_ms=duration_ms,
        )

    payload = MessageSerializer(message, context={"request": request}).data
    async_to_sync(get_channel_layer().group_send)(
        f"chat_{conversation.pk}",
        {"type": "chat.message", "message": payload},
    )
    send_message_notifications(conversation.pk, request.user.pk, "🎙️ Voice message")
    return Response(payload, status=201)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_message_attachments(request, conversation_pk):
    conversation = get_object_or_404(
        Conversation.objects.filter(members=request.user),
        pk=conversation_pk,
    )
    uploads = request.FILES.getlist("attachments")
    if not uploads:
        raise ValidationError({"attachments": "Choose at least one attachment."})
    if len(uploads) > MAX_MESSAGE_ATTACHMENTS:
        raise ValidationError({"attachments": "Send up to 5 attachments at a time."})
    if sum(upload.size for upload in uploads) > MAX_MESSAGE_ATTACHMENT_TOTAL_SIZE:
        raise ValidationError({"attachments": "Attachments must total 25 MB or less."})

    reply_to = None
    reply_to_id = request.data.get("reply_to_id")
    if reply_to_id:
        reply_to = get_object_or_404(
            Message.objects.filter(conversation=conversation).exclude(hidden_by=request.user),
            pk=reply_to_id,
        )

    validated_uploads = [validate_message_attachment(upload) for upload in uploads]
    content = request.data.get("content", "")
    if not isinstance(content, str):
        raise ValidationError({"content": "Message captions must be text."})
    content = content.strip()
    with transaction.atomic():
        message = Message.objects.create(
            conversation=conversation,
            sender=request.user,
            content=content,
            reply_to=reply_to,
        )
        MessageAttachment.objects.bulk_create([
            MessageAttachment(
                message=message,
                file_name=file_name,
                mime_type=mime_type,
                file_size=len(data),
                file_data=data,
            )
            for file_name, mime_type, data in validated_uploads
        ])

    payload = MessageSerializer(message, context={"request": request}).data
    async_to_sync(get_channel_layer().group_send)(
        f"chat_{conversation.pk}",
        {"type": "chat.message", "message": payload},
    )
    send_message_notifications(
        conversation.pk,
        request.user.pk,
        content or "📎 Attachment",
    )
    return Response(payload, status=201)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_message_attachment(request, conversation_pk, pk, attachment_pk):
    attachment = get_object_or_404(
        MessageAttachment.objects.filter(
            message_id=pk,
            message__conversation_id=conversation_pk,
            message__conversation__members=request.user,
        ).exclude(message__hidden_by=request.user),
        pk=attachment_pk,
    )
    response = HttpResponse(bytes(attachment.file_data), content_type=attachment.mime_type)
    if attachment.mime_type.startswith(("image/", "video/")):
        response["Content-Disposition"] = "inline"
    else:
        response["Content-Disposition"] = content_disposition_header(True, attachment.file_name)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def get_audio_message(request, conversation_pk, pk):
    message = get_object_or_404(
        Message.objects.filter(conversation_id=conversation_pk, conversation__members=request.user)
        .exclude(hidden_by=request.user),
        pk=pk,
    )
    attachment = get_object_or_404(AudioAttachment, message=message)
    audio_data = bytes(attachment.audio_data)
    total_length = len(audio_data)
    response_data = audio_data
    status_code = 200
    range_header = request.headers.get("Range", "")
    range_unit, separator, requested_range = range_header.partition("=")

    if separator and range_unit.strip().lower() == "bytes" and "," not in requested_range:
        start_text, range_separator, end_text = requested_range.strip().partition("-")
        if (
            range_separator
            and (start_text or end_text)
            and (not start_text or start_text.isdigit())
            and (not end_text or end_text.isdigit())
        ):
            if not start_text:
                suffix_length = int(end_text)
                start = max(total_length - suffix_length, 0)
                end = total_length - 1
            else:
                start = int(start_text)
                end = min(int(end_text), total_length - 1) if end_text else total_length - 1

            if start >= total_length or start > end:
                response_data = b""
                status_code = 416
            else:
                response_data = audio_data[start:end + 1]
                status_code = 206
        else:
            start = end = None

        if status_code == 416:
            range_content = f"bytes */{total_length}"
        elif status_code == 206:
            range_content = f"bytes {start}-{end}/{total_length}"
        else:
            range_content = None
    else:
        range_content = None

    response = HttpResponse(response_data, status=status_code, content_type=attachment.mime_type)
    response["Accept-Ranges"] = "bytes"
    response["Content-Length"] = str(len(response_data))
    if range_content:
        response["Content-Range"] = range_content
    response["Cache-Control"] = "private, max-age=300"
    response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["POST"])
def message_reactions(request, conversation_pk, message_pk):
    message = get_object_or_404(
        Message.objects.filter(conversation__members=request.user),
        pk=message_pk,
        conversation_id=conversation_pk,
    )
    emoji = request.data.get("emoji")
    if not isinstance(emoji, str) or not emoji_utils.is_emoji(emoji):
        return Response({"detail": "Choose one valid emoji."}, status=400)

    reaction, created = MessageReaction.objects.get_or_create(
        message=message,
        user=request.user,
        defaults={"emoji": emoji},
    )
    if not created:
        if reaction.emoji == emoji:
            reaction.delete()
        else:
            reaction.emoji = emoji
            reaction.save(update_fields=["emoji"])

    reactions = MessageSerializer(message, context={"request": request}).data["reactions"]
    async_to_sync(get_channel_layer().group_send)(
        f"chat_{conversation_pk}",
        {
            "type": "chat.reactions",
            "message_id": message.id,
            "reactions": reactions,
        },
    )
    return Response({"reactions": reactions})


@api_view(["GET"])
def search_user(request):
    if not request.user.is_authenticated:
        return Response({"detail": "Not authenticated."}, status=401)

    username = request.query_params.get("username", "").strip()
    if not username:
        return Response({"detail": "Enter a username."}, status=400)
    if request.query_params.get("prefix") == "true":
        if len(username) < 2:
            return Response({"detail": "Enter at least 2 characters."}, status=400)
        matches = (
            User.objects.exclude(id=request.user.id)
            .filter(username__istartswith=username)
            .order_by("username", "pk")[:10]
        )
        return Response(UserSerializer(matches, many=True).data)

    matches = User.objects.exclude(id=request.user.id).filter(username__iexact=username).order_by("pk")
    person = matches.filter(username=username).first() or matches.first()
    if person is None:
        return Response({"detail": "Username not found."}, status=404)
    return Response(UserSerializer(person).data)
