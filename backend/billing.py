"""Provider-agnostic subscription billing state and signed HMAC-SHA256 webhook endpoint."""
import hashlib
import hmac
import json
from datetime import datetime, timezone as dt_timezone
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import BillingEvent, Subscription
from .plans import PLANS, PRO_GROUP, plan_for

SIGNATURE_HEADER = "HTTP_X_INDEXLEAF_SIGNATURE"
VALID_PLANS = tuple(PLANS.keys())
VALID_EVENTS = {
    "subscription.activated",
    "subscription.updated",
    "subscription.past_due",
    "subscription.canceled",
}


def compute_signature(secret, raw_body):
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_signature(raw_body, header_value, secret):
    if not secret or not header_value:
        return False
    provided = str(header_value).strip().removeprefix("sha256=")
    expected = compute_signature(secret, raw_body)
    return constant_time_compare(provided, expected)


def _parse_iso(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)
    except ValueError:
        return None


def billing_summary(user):
    plan_key = plan_for(user)
    sub = Subscription.objects.filter(user=user).first()
    group_preview = user.groups.filter(name=PRO_GROUP).exists() and not (sub and sub.status == "active" and sub.plan == "pro")
    return {
        "planKey": plan_key,
        "plan": PLANS[plan_key],
        "provider": sub.provider if sub else settings.BILLING_PROVIDER,
        "status": sub.status if sub else ("preview" if group_preview else "free"),
        "groupPreview": group_preview,
        "currentPeriodEnd": sub.current_period_end if sub else None,
        "cancelAtPeriodEnd": bool(sub and sub.cancel_at_period_end),
        "liveBillingEnabled": bool(settings.BILLING_WEBHOOK_SECRET and settings.BILLING_PROVIDER != "preview"),
    }


@csrf_exempt
@require_POST
def billing_webhook(request):
    """Receive signed subscription lifecycle events from a configured payment provider adapter.

    Rejects all requests when BILLING_WEBHOOK_SECRET is unset (503) or signature is invalid (403).
    """
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        return JsonResponse({"detail": "Billing webhooks are not configured."}, status=503)

    raw_body = request.body
    if not verify_signature(raw_body, request.META.get(SIGNATURE_HEADER, ""), secret):
        return JsonResponse({"detail": "Invalid webhook signature."}, status=403)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON payload."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Webhook payload must be a JSON object."}, status=400)

    event_id = str(payload.get("event_id") or "").strip()[:120]
    event_type = str(payload.get("event_type") or "").strip()[:80]
    provider = str(payload.get("provider") or settings.BILLING_PROVIDER or "external").strip()[:40]
    email = str(payload.get("user_email") or "").strip().lower()
    if not event_id or event_type not in VALID_EVENTS or not email:
        return JsonResponse({"detail": "Missing required webhook fields."}, status=400)

    User = get_user_model()
    with transaction.atomic():
        try:
            BillingEvent.objects.create(provider=provider, event_id=event_id, event_type=event_type)
        except IntegrityError:
            return JsonResponse({"ok": True, "duplicate": True})

        user = User.objects.filter(username=email).first()
        if not user:
            return JsonResponse({"ok": True, "ignored": "unknown_user"})

        requested_plan = str(payload.get("plan") or "pro").strip().lower()
        if requested_plan not in VALID_PLANS or requested_plan == "guest":
            requested_plan = "free"

        if event_type == "subscription.canceled":
            status = "canceled"
            plan = "free"
            cancel_at_end = False
        elif event_type == "subscription.past_due":
            status = "past_due"
            plan = requested_plan
            cancel_at_end = bool(payload.get("cancel_at_period_end"))
        else:
            status = "active"
            plan = requested_plan
            cancel_at_end = bool(payload.get("cancel_at_period_end"))

        Subscription.objects.update_or_create(
            user=user,
            defaults={
                "provider": provider,
                "customer_id": str(payload.get("customer_id") or "")[:120],
                "subscription_id": str(payload.get("subscription_id") or "")[:120],
                "plan": plan,
                "status": status,
                "current_period_end": _parse_iso(payload.get("current_period_end")),
                "cancel_at_period_end": cancel_at_end,
            },
        )
    return JsonResponse({"ok": True, "event_type": event_type})
