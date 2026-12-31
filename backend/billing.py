"""Provider-agnostic subscription billing with Razorpay, Lemon Squeezy, and Paddle webhook adapters."""
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timezone as dt_timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .models import BillingEvent, CheckoutSession, Subscription
from .plans import PLANS, PRO_GROUP, plan_for, subscription_active

SIGNATURE_HEADER = "HTTP_X_INDEXLEAF_SIGNATURE"
VALID_EVENTS = {
    "subscription.activated",
    "subscription.pending",
    "subscription.paused",
    "subscription.updated",
    "subscription.past_due",
    "subscription.canceled",
}


def _safe_https_url(value):
    clean = str(value or "").strip()
    try:
        URLValidator(schemes=["https"])(clean)
    except ValidationError:
        return ""
    return clean


def checkout_url():
    if not settings.BILLING_WEBHOOK_SECRET or settings.BILLING_PROVIDER not in (
            "razorpay", "lemonsqueezy", "paddle", "custom"):
        return ""
    return _safe_https_url(settings.CHECKOUT_URL)


def has_external_subscription(sub):
    """Return True when an external subscription may still generate charges or require cancellation."""
    if not sub or sub.provider in ("", "preview"):
        return False
    if sub.status in ("pending", "paused", "past_due"):
        return True
    if sub.status == "active":
        if sub.cancel_at_period_end and not subscription_active(sub):
            return False
        return True
    return False


def build_checkout_url(base_url, reference):
    """Append the server-generated account reference to a validated HTTPS checkout URL."""
    safe = _safe_https_url(base_url)
    if not safe:
        return ""
    parts = urlsplit(safe)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "account_ref"]
    query.append(("account_ref", reference))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def create_checkout_session(user):
    """Create a pending server-side CheckoutSession bound strictly to the authenticated user."""
    base = checkout_url()
    if not base:
        return None, ""
    reference = f"ilc_{secrets.token_urlsafe(24)}"
    session = CheckoutSession.objects.create(
        reference=reference,
        user=user,
        provider=str(settings.BILLING_PROVIDER or "preview").strip().lower(),
        plan="pro",
        status="pending",
    )
    return session, build_checkout_url(base, reference)


def compute_signature(secret, raw_body):
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_signature(raw_body, header_value, secret):
    if not secret or not header_value:
        return False
    provided = str(header_value).strip().removeprefix("sha256=")
    expected = compute_signature(secret, raw_body)
    return constant_time_compare(provided, expected)


def _check_paddle_signature(raw_body, header_value, secret, *, now=None, tolerance=None):
    """Verify Paddle's `ts=...;h1=...` header, supporting rotated h1 values and timestamp freshness.

    Per official Paddle SDK guidance, default timestamp tolerance is 5 seconds.
    Paddle signs every delivery retry with a fresh `ts`; event ordering uses `occurred_at`.
    """
    if not secret or not header_value:
        return False, 403, "Invalid webhook signature."

    ts_values = []
    signatures = []
    for item in str(header_value).split(";"):
        token = item.strip()
        if not token:
            continue
        if "=" not in token:
            return False, 400, "Malformed webhook signature."
        k, v = token.split("=", 1)
        key = k.strip()
        val = v.strip()
        if key == "ts":
            ts_values.append(val)
        elif key == "h1":
            if not val:
                return False, 400, "Malformed webhook signature."
            signatures.append(val)

    if len(ts_values) != 1 or not signatures:
        return False, 400, "Malformed webhook signature."
    ts = ts_values[0]
    if not ts.isascii() or not ts.isdigit():
        return False, 400, "Malformed webhook signature."

    signed = ts.encode("utf-8") + b":" + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not any(constant_time_compare(sig, expected) for sig in signatures):
        return False, 403, "Invalid webhook signature."

    event_ts = int(ts)
    current_ts = int(timezone.now().timestamp()) if now is None else int(now)
    window = int(getattr(settings, "PADDLE_WEBHOOK_TOLERANCE", 5)) if tolerance is None else int(tolerance)
    if current_ts - event_ts > window:
        return False, 403, "Webhook timestamp expired."
    if event_ts - current_ts > window:
        return False, 403, "Webhook timestamp is in the future."
    return True, 200, ""


def verify_paddle_signature(raw_body, header_value, secret, *, now=None, tolerance=None):
    """Verify Paddle's timestamped HMAC-SHA256 header (`ts=...;h1=...`)."""
    ok, _, _ = _check_paddle_signature(raw_body, header_value, secret, now=now, tolerance=tolerance)
    return ok


def _check_provider_signature(provider, request, raw_body, secret):
    if provider == "razorpay":
        ok = verify_signature(raw_body, request.META.get("HTTP_X_RAZORPAY_SIGNATURE", ""), secret)
        return (True, 200, "") if ok else (False, 403, "Invalid webhook signature.")
    if provider == "lemonsqueezy":
        ok = verify_signature(raw_body, request.META.get("HTTP_X_SIGNATURE", ""), secret)
        return (True, 200, "") if ok else (False, 403, "Invalid webhook signature.")
    if provider == "paddle":
        return _check_paddle_signature(raw_body, request.META.get("HTTP_PADDLE_SIGNATURE", ""), secret)
    ok = verify_signature(raw_body, request.META.get(SIGNATURE_HEADER, ""), secret)
    return (True, 200, "") if ok else (False, 403, "Invalid webhook signature.")


def _parse_iso(value):
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=dt_timezone.utc)
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _extract_account_ref(mapping):
    if not isinstance(mapping, dict):
        return ""
    return str(
        mapping.get("account_ref")
        or mapping.get("checkout_ref")
        or mapping.get("client_reference_id")
        or ""
    ).strip()[:64]


def _normalize_razorpay(payload, request):
    raw_event = str(payload.get("event") or "").strip().lower()
    mapping = {
        "subscription.authenticated": "subscription.pending",
        "subscription.paused": "subscription.paused",
        "subscription.activated": "subscription.activated",
        "subscription.charged": "subscription.activated",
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
        "occurred_at": payload.get("created_at"),
        "raw_status": sub.get("status"),
        "event_id": event_id,
        "event_type": event_type,
        "account_ref": _extract_account_ref(notes),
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
        "subscription_paused": "subscription.paused",
        "subscription_unpaused": "subscription.activated",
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
        "occurred_at": attrs.get("updated_at"),
        "raw_status": attrs.get("status"),
        "grace_end": attrs.get("ends_at") if raw_event != "subscription_expired" else None,
        "event_id": event_id,
        "event_type": event_type,
        "account_ref": _extract_account_ref(custom),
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
        "subscription.paused": "subscription.paused",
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
        "occurred_at": payload.get("occurred_at"),
        "raw_status": data.get("status"),
        "event_id": str(payload.get("event_id") or "").strip()[:120],
        "event_type": event_type,
        "account_ref": _extract_account_ref(custom),
        "user_email": email,
        "customer_id": str(data.get("customer_id") or "")[:120],
        "subscription_id": str(data.get("id") or "")[:120],
        "plan": str(custom.get("plan") or "pro").strip().lower(),
        "current_period_end": period.get("ends_at") or scheduled.get("effective_at"),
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
        "occurred_at": payload.get("occurred_at"),
        "raw_status": payload.get("status"),
        "provider": str(payload.get("provider") or provider or "external").strip()[:40],
        "event_id": str(payload.get("event_id") or "").strip()[:120],
        "event_type": str(payload.get("event_type") or "").strip()[:80],
        "account_ref": _extract_account_ref(payload),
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
    group_preview = user.groups.filter(name=PRO_GROUP).exists() and not (subscription_active(sub) and sub.plan == "pro")
    status = sub.status if sub else "free"
    if status == "active" and not subscription_active(sub):
        status = "expired"
    checkout = checkout_url()
    latest_checkout = CheckoutSession.objects.filter(user=user).order_by("-created_at", "-pk").first()
    return {
        "planKey": plan_key,
        "plan": PLANS[plan_key],
        "provider": sub.provider if sub else settings.BILLING_PROVIDER,
        "status": "preview" if group_preview else status,
        "groupPreview": group_preview,
        "currentPeriodEnd": sub.current_period_end if sub else None,
        "cancelAtPeriodEnd": bool(sub and sub.cancel_at_period_end),
        "hasExternalSubscription": has_external_subscription(sub),
        "liveBillingEnabled": bool(checkout),
        "checkoutUrl": checkout,
        "portalUrl": _safe_https_url(settings.BILLING_PORTAL_URL) if settings.BILLING_PROVIDER != "preview" else "",
        "latestCheckout": latest_checkout,
    }


@csrf_exempt
@require_POST
def billing_webhook(request):
    """Receive signed subscription lifecycle events from a configured payment provider.

    Rejects requests when BILLING_WEBHOOK_SECRET is unset (503), header is malformed (400),
    or signature / Paddle timestamp is invalid (403).
    """
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret:
        return JsonResponse({"detail": "Billing webhooks are not configured."}, status=503)

    provider = str(settings.BILLING_PROVIDER or "preview").strip().lower()
    raw_body = request.body
    ok, error_status, error_detail = _check_provider_signature(provider, request, raw_body, secret)
    if not ok:
        return JsonResponse({"detail": error_detail}, status=error_status)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return JsonResponse({"detail": "Invalid JSON payload."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Webhook payload must be a JSON object."}, status=400)

    try:
        event = normalize_webhook_payload(provider, payload, request)
    except (TypeError, AttributeError, ValueError):
        return JsonResponse({"detail": "Invalid provider event."}, status=400)
    if not event["event_id"] or event["event_type"] not in VALID_EVENTS:
        return JsonResponse({"detail": "Missing event ID or unsupported event."}, status=400)
    event_time = _parse_iso(event.get("occurred_at"))
    if event.get("occurred_at") and not event_time:
        return JsonResponse({"detail": "Invalid event time."}, status=400)
    if event["current_period_end"] and not _parse_iso(event["current_period_end"]):
        return JsonResponse({"detail": "Invalid subscription period."}, status=400)
    return apply_event(event, event_time)


def subscription_state(event, previous):
    """Distinguish a cancellation request from the date access actually ends."""
    kind = event["event_type"]
    raw = str(event.get("raw_status") or "").lower()
    end = _parse_iso(event["current_period_end"])
    scheduled = event["cancel_at_period_end"]
    if kind == "subscription.canceled" or (kind == "subscription.updated" and raw in {
            "canceled", "cancelled", "expired", "completed"}):
        grace = _parse_iso(event.get("grace_end"))
        if grace and grace > timezone.now() and raw != "expired":
            return "active", grace, True
        return "canceled", end, False
    if kind == "subscription.pending":
        return "pending", end, False
    if kind == "subscription.paused":
        return "paused", end, False
    if kind == "subscription.past_due":
        return "past_due", end, False

    if raw in {"pending", "halted", "past_due", "unpaid"}:
        return "past_due", end, False
    if raw == "paused":
        return "paused", end, False
    if raw and raw not in {"active", "trialing", "on_trial"}:
        return "pending", end, False
    if kind == "subscription.updated" and not raw:
        # A generic metadata update without status is not evidence of a new payment.
        if previous:
            return previous.status, end or previous.current_period_end, scheduled or previous.cancel_at_period_end
        return "pending", end, scheduled
    if event["provider"] == "lemonsqueezy" and scheduled:
        end = _parse_iso(event.get("grace_end")) or end
    return "active", end or (previous and previous.current_period_end), scheduled


@transaction.atomic
def apply_event(event, event_time):
    provider = event["provider"]
    key = event["subscription_id"]
    account_ref = str(event.get("account_ref") or "").strip()
    email = event["user_email"]
    # Renewals may omit checkout metadata. Prefer the already linked subscription.
    linked = Subscription.objects.filter(provider=provider, subscription_id=key).first() if key else None
    checkout_session = (
        CheckoutSession.objects.select_for_update().filter(reference=account_ref).first()
        if account_ref else None
    )

    if account_ref and not checkout_session and not linked:
        _, created = BillingEvent.objects.get_or_create(
            event_id=event["event_id"], defaults={"provider": provider, "event_type": event["event_type"]}
        )
        if not created:
            return JsonResponse({"ok": True, "duplicate": True})
        return JsonResponse({"ok": True, "ignored": "unknown_checkout_ref"})

    if linked and checkout_session and checkout_session.user_id != linked.user_id:
        _, created = BillingEvent.objects.get_or_create(
            event_id=event["event_id"], defaults={"provider": provider, "event_type": event["event_type"]}
        )
        if not created:
            return JsonResponse({"ok": True, "duplicate": True})
        checkout_session.status = "failed"
        checkout_session.note = "Subscription already linked to another account."
        checkout_session.save(update_fields=["status", "note", "updated_at"])
        return JsonResponse({"ok": True, "ignored": "account_mismatch"})

    if checkout_session and checkout_session.provider not in ("", "preview") and checkout_session.provider != provider:
        _, created = BillingEvent.objects.get_or_create(
            event_id=event["event_id"], defaults={"provider": provider, "event_type": event["event_type"]}
        )
        if not created:
            return JsonResponse({"ok": True, "duplicate": True})
        return JsonResponse({"ok": True, "ignored": "provider_mismatch"})

    if not linked and not checkout_session and not email:
        return JsonResponse({"detail": "Missing subscriber."}, status=400)

    users = get_user_model().objects.select_for_update()
    if linked:
        user = users.filter(pk=linked.user_id).first()
    elif checkout_session:
        user = users.filter(pk=checkout_session.user_id).first()
    else:
        user = users.filter(username=email).first()
    if not user:
        return JsonResponse({"ok": True, "ignored": "unknown_user"})

    _, created = BillingEvent.objects.get_or_create(
        event_id=event["event_id"], defaults={"provider": provider, "event_type": event["event_type"]}
    )
    if not created:
        return JsonResponse({"ok": True, "duplicate": True})

    email_mismatch = bool(
        checkout_session and email and email != (user.email or user.username).strip().lower()
    )

    previous = Subscription.objects.select_for_update().filter(user=user).first()
    if previous:
        last = previous.last_event_at
        if last and (not event_time or event_time < last):
            return JsonResponse({"ok": True, "ignored": "stale"})
        if previous.provider != provider or (key and previous.subscription_id and previous.subscription_id != key):
            if event["event_type"] != "subscription.activated":
                return JsonResponse({"ok": True, "ignored": "unrelated_subscription"})
            previous = None

    status, end, scheduled = subscription_state(event, previous)
    # Razorpay can deliver authentication and activation with the same second timestamp.
    if previous and status == "pending" and previous.status == "active" and event["event_type"] == "subscription.pending":
        return JsonResponse({"ok": True, "ignored": "already_active"})
    if previous and previous.status == "canceled" and status == "active":
        if (previous.last_event_at and previous.last_event_at == event_time) or (
                not event_time and event["event_type"] == "subscription.updated"):
            return JsonResponse({"ok": True, "ignored": "stale"})

    plan = event["plan"] if event["plan"] in ("free", "pro") else "free"
    Subscription.objects.update_or_create(
        user=user,
        defaults={
            "provider": provider,
            "customer_id": event["customer_id"] or (previous.customer_id if previous else ""),
            "subscription_id": key or (previous.subscription_id if previous else ""),
            "plan": "free" if status == "canceled" else plan,
            "status": status,
            "current_period_end": end,
            "cancel_at_period_end": scheduled,
            "last_event_at": event_time,
        },
    )

    if checkout_session:
        if email:
            checkout_session.checkout_email = email[:254]
        if key:
            checkout_session.subscription_id = key[:120]
        if email_mismatch:
            checkout_session.note = "Checkout email differed from account email; matched by server account reference."
        if status == "active":
            checkout_session.status = "mismatched" if email_mismatch else "confirmed"
        elif status == "pending":
            checkout_session.status = "pending"
        elif status in ("past_due", "canceled") and checkout_session.status == "pending":
            checkout_session.status = "failed"
        checkout_session.save(update_fields=["checkout_email", "subscription_id", "note", "status", "updated_at"])

    response = {"ok": True, "event_type": event["event_type"]}
    if email_mismatch:
        response["emailMismatch"] = True
    return JsonResponse(response)
