"""Provider-agnostic subscription billing with Razorpay, Lemon Squeezy, and Paddle webhook adapters."""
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


def _safe_https_url(value):
    clean = str(value or "").strip()
    return clean if clean.startswith("https://") else ""


def compute_signature(secret, raw_body):
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_signature(raw_body, header_value, secret):
    if not secret or not header_value:
        return False
    provided = str(header_value).strip().removeprefix("sha256=")
    expected = compute_signature(secret, raw_body)
    return constant_time_compare(provided, expected)


def verify_paddle_signature(raw_body, header_value, secret):
    """Verify Paddle's timestamped HMAC-SHA256 header (`ts=...;h1=...`)."""
    if not secret or not header_value:
        return False
    parts = {}
    for item in str(header_value).split(";"):
        if "=" in item:
            k, v = item.split("=", 1)
            parts[k.strip()] = v.strip()
    ts = parts.get("ts", "")
    h1 = parts.get("h1", "")
    if not ts or not h1:
        return False
    signed = ts.encode("utf-8") + b":" + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return constant_time_compare(h1, expected)


def _verify_provider_signature(provider, request, raw_body, secret):
    if provider == "razorpay":
        return verify_signature(raw_body, request.META.get("HTTP_X_RAZORPAY_SIGNATURE", ""), secret)
    if provider == "lemonsqueezy":
        return verify_signature(raw_body, request.META.get("HTTP_X_SIGNATURE", ""), secret)
    if provider == "paddle":
        return verify_paddle_signature(raw_body, request.META.get("HTTP_PADDLE_SIGNATURE", ""), secret)
    return verify_signature(raw_body, request.META.get(SIGNATURE_HEADER, ""), secret)


def _parse_iso(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=dt_timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)
    except ValueError:
        return None


def _normalize_razorpay(payload, request):
    raw_event = str(payload.get("event") or "").strip().lower()
    mapping = {
        "subscription.authenticated": "subscription.updated",
        "subscription.activated": "subscription.activated",
        "subscription.charged": "subscription.updated",
        "subscription.updated": "subscription.updated",
        "subscription.resumed": "subscription.activated",
        "subscription.pending": "subscription.past_due",
        "subscription.halted": "subscription.past_due",
        "subscription.cancelled": "subscription.canceled",
        "subscription.completed": "subscription.canceled",
        "subscription.expired": "subscription.canceled",
    }
    event_type = mapping.get(raw_event, "")
    sub = ((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {}
    notes = sub.get("notes") or {}
    email = str(notes.get("user_email") or notes.get("email") or sub.get("customer_email") or "").strip().lower()
    sub_id = str(sub.get("id") or "")
    event_id = str(
        request.META.get("HTTP_X_RAZORPAY_EVENT_ID")
        or payload.get("event_id")
        or (f"{raw_event}:{sub_id}:{payload.get('created_at', '')}" if sub_id else "")
    ).strip()[:120]
    return {
        "provider": "razorpay",
        "event_id": event_id,
        "event_type": event_type,
        "user_email": email,
        "customer_id": str(sub.get("customer_id") or "")[:120],
        "subscription_id": sub_id[:120],
        "plan": str(notes.get("plan") or "pro").strip().lower(),
        "current_period_end": sub.get("current_end"),
        "cancel_at_period_end": bool(sub.get("ended_at") and event_type != "subscription.canceled"),
    }


def _normalize_lemonsqueezy(payload):
    meta = payload.get("meta") or {}
    raw_event = str(meta.get("event_name") or "").strip().lower()
    mapping = {
        "subscription_created": "subscription.activated",
        "subscription_updated": "subscription.updated",
        "subscription_resumed": "subscription.activated",
        "subscription_past_due": "subscription.past_due",
        "subscription_unpaid": "subscription.past_due",
        "subscription_cancelled": "subscription.canceled",
        "subscription_expired": "subscription.canceled",
    }
    event_type = mapping.get(raw_event, "")
    data = payload.get("data") or {}
    attrs = data.get("attributes") or {}
    custom = meta.get("custom_data") or {}
    email = str(custom.get("user_email") or attrs.get("user_email") or "").strip().lower()
    sub_id = str(data.get("id") or "")
    event_id = str(
        meta.get("event_id")
        or (f"{raw_event}:{sub_id}:{attrs.get('updated_at', '')}" if sub_id else "")
    ).strip()[:120]
    return {
        "provider": "lemonsqueezy",
        "event_id": event_id,
        "event_type": event_type,
        "user_email": email,
        "customer_id": str(attrs.get("customer_id") or "")[:120],
        "subscription_id": sub_id[:120],
        "plan": str(custom.get("plan") or "pro").strip().lower(),
        "current_period_end": attrs.get("renews_at") or attrs.get("ends_at"),
        "cancel_at_period_end": bool(attrs.get("cancelled")),
    }


def _normalize_paddle(payload):
    raw_event = str(payload.get("event_type") or "").strip().lower()
    mapping = {
        "subscription.created": "subscription.activated",
        "subscription.activated": "subscription.activated",
        "subscription.updated": "subscription.updated",
        "subscription.resumed": "subscription.activated",
        "subscription.past_due": "subscription.past_due",
        "subscription.paused": "subscription.canceled",
        "subscription.canceled": "subscription.canceled",
    }
    event_type = mapping.get(raw_event, "")
    data = payload.get("data") or {}
    custom = data.get("custom_data") or {}
    email = str(custom.get("user_email") or (data.get("customer") or {}).get("email") or "").strip().lower()
    period = data.get("current_billing_period") or {}
    scheduled = data.get("scheduled_change") or {}
    return {
        "provider": "paddle",
        "event_id": str(payload.get("event_id") or "").strip()[:120],
        "event_type": event_type,
        "user_email": email,
        "customer_id": str(data.get("customer_id") or "")[:120],
        "subscription_id": str(data.get("id") or "")[:120],
        "plan": str(custom.get("plan") or "pro").strip().lower(),
        "current_period_end": period.get("ends_at"),
        "cancel_at_period_end": scheduled.get("action") == "cancel",
    }


def normalize_webhook_payload(provider, payload, request):
    if provider == "razorpay":
        return _normalize_razorpay(payload, request)
    if provider == "lemonsqueezy":
        return _normalize_lemonsqueezy(payload)
    if provider == "paddle":
        return _normalize_paddle(payload)
    return {
        "provider": str(payload.get("provider") or provider or "external").strip()[:40],
        "event_id": str(payload.get("event_id") or "").strip()[:120],
        "event_type": str(payload.get("event_type") or "").strip()[:80],
        "user_email": str(payload.get("user_email") or "").strip().lower(),
        "customer_id": str(payload.get("customer_id") or "")[:120],
        "subscription_id": str(payload.get("subscription_id") or "")[:120],
        "plan": str(payload.get("plan") or "pro").strip().lower(),
        "current_period_end": payload.get("current_period_end"),
        "cancel_at_period_end": bool(payload.get("cancel_at_period_end")),
    }


def billing_summary(user):
    plan_key = plan_for(user)
    sub = Subscription.objects.filter(user=user).first()
    group_preview = user.groups.filter(name=PRO_GROUP).exists() and not (sub and sub.status == "active" and sub.plan == "pro")
    live = bool(settings.BILLING_WEBHOOK_SECRET and settings.BILLING_PROVIDER != "preview")
    return {
        "planKey": plan_key,
        "plan": PLANS[plan_key],
        "provider": sub.provider if sub else settings.BILLING_PROVIDER,
        "status": sub.status if sub else ("preview" if group_preview else "free"),
        "groupPreview": group_preview,
        "currentPeriodEnd": sub.current_period_end if sub else None,
        "cancelAtPeriodEnd": bool(sub and sub.cancel_at_period_end),
        "liveBillingEnabled": live,
        "checkoutUrl": _safe_https_url(settings.CHECKOUT_URL) if live else "",
        "portalUrl": _safe_https_url(settings.BILLING_PORTAL_URL) if live else "",
    }


@csrf_exempt
@require_POST
def billing_webhook(request):
    """Receive signed subscription lifecycle events from a configured payment provider.

    Rejects all requests when BILLING_WEBHOOK_SECRET is unset (503) or signature is invalid (403).
    """
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        return JsonResponse({"detail": "Billing webhooks are not configured."}, status=503)

    provider = str(settings.BILLING_PROVIDER or "preview").strip().lower()
    raw_body = request.body
    if not _verify_provider_signature(provider, request, raw_body, secret):
        return JsonResponse({"detail": "Invalid webhook signature."}, status=403)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON payload."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Webhook payload must be a JSON object."}, status=400)

    event = normalize_webhook_payload(provider, payload, request)
    event_id = event["event_id"]
    event_type = event["event_type"]
    email = event["user_email"]
    if not event_id or event_type not in VALID_EVENTS or not email:
        return JsonResponse({"detail": "Missing required webhook fields."}, status=400)

    User = get_user_model()
    with transaction.atomic():
        try:
            BillingEvent.objects.create(provider=event["provider"], event_id=event_id, event_type=event_type)
        except IntegrityError:
            return JsonResponse({"ok": True, "duplicate": True})

        user = User.objects.filter(username=email).first()
        if not user:
            return JsonResponse({"ok": True, "ignored": "unknown_user"})

        requested_plan = event["plan"]
        if requested_plan not in VALID_PLANS or requested_plan == "guest":
            requested_plan = "free"

        if event_type == "subscription.canceled":
            status = "canceled"
            plan = "free"
            cancel_at_end = False
        elif event_type == "subscription.past_due":
            status = "past_due"
            plan = requested_plan
            cancel_at_end = event["cancel_at_period_end"]
        else:
            status = "active"
            plan = requested_plan
            cancel_at_end = event["cancel_at_period_end"]

        Subscription.objects.update_or_create(
            user=user,
            defaults={
                "provider": event["provider"],
                "customer_id": event["customer_id"],
                "subscription_id": event["subscription_id"],
                "plan": plan,
                "status": status,
                "current_period_end": _parse_iso(event["current_period_end"]),
                "cancel_at_period_end": cancel_at_end,
            },
        )
    return JsonResponse({"ok": True, "event_type": event_type})
