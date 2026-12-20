from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.db.models import Max
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from rest_framework import viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from .models import (
    SUPPORTED_REACTIONS,
    Conversation,
    ConversationReadState,
    Message,
    MessageReaction,
)
from .serializers import ConversationSerializer, MessageSerializer, UserSerializer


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
    if User.objects.filter(username=username).exists():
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
            .prefetch_related("members", "messages__sender", "messages__reactions__user")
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
            "messages__sender",
            "messages__reactions__user",
        ).get(pk=conversation.pk)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


class MessageViewSet(viewsets.ModelViewSet):
    serializer_class = MessageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        conversation_id = self.kwargs.get("conversation_pk")
        return (
            Message.objects.filter(conversation_id=conversation_id, conversation__members=self.request.user)
            .select_related("sender")
            .prefetch_related("reactions__user")
        )

    def perform_create(self, serializer):
        conversation = Conversation.objects.get(id=self.kwargs["conversation_pk"], members=self.request.user)
        serializer.save(sender=self.request.user, conversation=conversation)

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


@api_view(["POST"])
def message_reactions(request, conversation_pk, message_pk):
    message = get_object_or_404(
        Message.objects.filter(conversation__members=request.user),
        pk=message_pk,
        conversation_id=conversation_pk,
    )
    emoji = request.data.get("emoji")
    if not isinstance(emoji, str) or emoji not in SUPPORTED_REACTIONS:
        return Response({"detail": "Choose a supported reaction."}, status=400)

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

    try:
        person = User.objects.exclude(id=request.user.id).get(username=username)
    except User.DoesNotExist:
        return Response({"detail": "Username not found."}, status=404)

    return Response(UserSerializer(person).data)
