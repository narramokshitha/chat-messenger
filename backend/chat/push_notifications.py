import json
import logging

from django.conf import settings
from django.contrib.auth.models import User
from pywebpush import WebPushException, webpush
from requests.exceptions import RequestException

from .models import PushSubscription

logger = logging.getLogger(__name__)


def send_call_notifications(conversation_id, sender_id, call_kind, call_id=None):
    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return

    sender_name = User.objects.filter(pk=sender_id).values_list("username", flat=True).first()
    if sender_name is None:
        return

    payload = json.dumps({
        "title": f"Incoming {call_kind} call",
        "body": f"{sender_name} is calling",
        "tag": f"call-{conversation_id}",
        "url": f"/?conversation={conversation_id}&incomingCall={call_id or ''}",
        "kind": "incoming-call",
        "callId": call_id or "",
        "conversationId": conversation_id,
    })
    subscriptions = (
        PushSubscription.objects
        .filter(user__conversations__id=conversation_id)
        .exclude(user_id=sender_id)
        .distinct()
    )
    return send_payload_to_subscriptions(subscriptions, payload)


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
    return send_payload_to_subscriptions(subscriptions, payload)


def send_payload_to_subscriptions(subscriptions, payload):
    if not settings.VAPID_PUBLIC_KEY or not settings.VAPID_PRIVATE_KEY:
        return {"delivered": 0, "failed": 0, "removed": 0, "error": "Push notifications are not configured."}

    try:
        vapid_claims = {"sub": settings.VAPID_CLAIMS_EMAIL}
        if not vapid_claims["sub"].startswith(("mailto:", "https://")):
            vapid_claims["sub"] = f"mailto:{vapid_claims['sub']}"
    except Exception as error:
        return {
            "delivered": 0,
            "failed": 0,
            "removed": 0,
            "error": f"Push configuration is invalid: {type(error).__name__}.",
        }

    delivered = 0
    failed = 0
    removed = 0
    last_error = None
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
                vapid_claims=vapid_claims,
                ttl=3600,
                timeout=5,
            )
            delivered += 1
        except WebPushException as error:
            status_code = error.response.status_code if error.response is not None else None
            if status_code in (404, 410):
                subscription.delete()
                removed += 1
            else:
                failed += 1
                last_error = f"Push delivery failed with HTTP {status_code or 'unknown'}."
                logger.warning(
                    "Push delivery failed for subscription %s (HTTP %s).",
                    subscription.pk,
                    status_code or "unknown",
                )
        except (RequestException, ValueError) as error:
            failed += 1
            last_error = f"Push delivery failed: {type(error).__name__}."
            logger.warning(
                "Push delivery failed for subscription %s (%s).",
                subscription.pk,
                type(error).__name__,
            )
        except Exception as error:
            failed += 1
            last_error = f"Push delivery failed: {type(error).__name__}."
            logger.exception(
                "Unexpected push delivery failure for subscription %s.",
                subscription.pk,
            )
    return {
        "delivered": delivered,
        "failed": failed,
        "removed": removed,
        "error": last_error,
    }
