"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path

from chat import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/auth/csrf/", views.csrf),
    path("api/auth/register/", views.register),
    path("api/auth/login/", views.login_view),
    path("api/auth/logout/", views.logout_view),
    path("api/auth/me/", views.me),
    path("api/auth/profile/", views.update_profile),
    path("api/auth/avatar/", views.update_avatar),
    path("api/auth/presence/", views.presence_heartbeat),
    path("api/push/config/", views.push_config),
    path("api/push/subscriptions/", views.push_subscriptions),
    path("api/scheduled-messages/", views.scheduled_messages),
    path("api/scheduled-messages/<int:scheduled_pk>/", views.cancel_scheduled_message),
    path("api/calls/incoming/", views.incoming_calls),
    path("api/calls/<int:conversation_pk>/", views.call_session),
    path("api/calls/<int:conversation_pk>/<str:call_id>/", views.update_call_session),
    path("api/users/", views.users),
    path("api/users/search/", views.search_user),
    path("api/users/<int:user_pk>/avatar/", views.get_user_avatar),
    path("api/messages/search/", views.search_messages),
    path("api/conversations/", views.ConversationViewSet.as_view({"get": "list", "post": "create"})),
    path("api/conversations/direct/", views.ConversationViewSet.as_view({"post": "direct"})),
    path("api/conversations/<int:conversation_pk>/presence/", views.conversation_presence),
    path("api/conversations/<int:pk>/", views.ConversationViewSet.as_view({"get": "retrieve", "delete": "destroy"})),
    path("api/conversations/<int:conversation_pk>/audio/", views.send_audio_message),
    path("api/conversations/<int:conversation_pk>/attachments/", views.send_message_attachments),
    path("api/conversations/<int:conversation_pk>/messages/<int:pk>/audio/", views.get_audio_message),
    path("api/conversations/<int:conversation_pk>/messages/<int:pk>/attachments/<int:attachment_pk>/", views.get_message_attachment),
    path("api/conversations/<int:conversation_pk>/messages/read/", views.MessageViewSet.as_view({"post": "mark_read"})),
    path("api/conversations/<int:conversation_pk>/messages/<int:pk>/", views.MessageViewSet.as_view({"patch": "partial_update", "delete": "destroy"})),
    path("api/conversations/<int:conversation_pk>/messages/<int:pk>/hide/", views.MessageViewSet.as_view({"post": "hide"})),
    path("api/conversations/<int:conversation_pk>/messages/<int:message_pk>/reactions/", views.message_reactions),
    path("api/conversations/<int:conversation_pk>/messages/", views.MessageViewSet.as_view({"get": "list", "post": "create"})),
]
