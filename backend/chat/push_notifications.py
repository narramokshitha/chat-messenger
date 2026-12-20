import json
import logging

from django.conf import settings
from django.contrib.auth.models import User
from pywebpush import WebPushException, webpush
from requests.exceptions import RequestException

from .models import PushSubscription

logger = logging.getLogger(__name__)


def send_call_notifications(conversation_id, sender_id, call_kind):
    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return

    sender_name = User.objects.filter(pk=sender_id).values_list("username", flat=True).first()
    if sender_name is None:
        return

    payload = json.dumps({
        "title": f"Incoming {call_kind} call",
        "body": f"{sender_name} is calling",
        "tag": f"call-{conversation_id}",
        "url": f"/?conversation={conversation_id}",
    })
    subscriptions = (
        PushSubscription.objects
        .filter(user__conversations__id=conversation_id)
        .exclude(user_id=sender_id)
        .distinct()
    )
    send_payload_to_subscriptions(subscriptions, payload)


def send_message_notifications(conversation_id, sender_id, content):
    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return

    sender_name = User.objects.filter(pk=sender_id).values_list("username", flat=True).first()
    if sender_name is None:
        return

    body = content.strip() or "Sent you a voice message."
    if len(body) > 160:
        body = f"{body[:157]}..."
    payload = json.dumps({
        "title": f"New message from {sender_name}",
        "body": body,
        "tag": f"conversation-{conversation_id}",
        "url": f"/?conversation={conversation_id}",
    })
    subscriptions = (
        PushSubscription.objects
        .filter(user__conversations__id=conversation_id)
        .exclude(user_id=sender_id)
        .distinct()
    )
    send_payload_to_subscriptions(subscriptions, payload)


def send_payload_to_subscriptions(subscriptions, payload):
    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return

    for subscription in subscriptions:
        try:
            webpush(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {
                        "p256dh": subscription.p256dh,
                        "auth": subscription.auth,
                    },
                },
                data=payload,
                vapid_private_key=settings.VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.VAPID_CLAIMS_EMAIL},
                ttl=3600,
                timeout=5,
            )
        except WebPushException as error:
            status_code = error.response.status_code if error.response is not None else None
            if status_code in (404, 410):
                subscription.delete()
            else:
                logger.warning(
                    "Push delivery failed for subscription %s (HTTP %s).",
                    subscription.pk,
                    status_code or "unknown",
                )
        except (RequestException, ValueError) as error:
            logger.warning(
                "Push delivery failed for subscription %s (%s).",
                subscription.pk,
                type(error).__name__,
            )
