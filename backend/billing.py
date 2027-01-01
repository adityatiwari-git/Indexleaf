"""Provider-agnostic subscription billing with Razorpay, Lemon Squeezy, and Paddle webhook adapters."""
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from . import razorpay
from .models import BillingEvent, CheckoutSession, Subscription, UnmatchedBillingEvent
from .plans import PAID_PLANS, PLAN_GROUPS, PLANS, has_reports, plan_for, subscription_active

SIGNATURE_HEADER = "HTTP_X_INDEXLEAF_SIGNATURE"
# Hosted redirect links may only carry account_ref when the provider documents URL -> webhook metadata round-trip.
# Razorpay Payment Pages and Paddle static links require server-created checkout APIs and stay disabled here.
HOSTED_CHECKOUT_METADATA_PARAMS = {
    "lemonsqueezy": "checkout[custom][account_ref]",
}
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


def _checkout_ttl():
    minutes = int(getattr(settings, "CHECKOUT_SESSION_TTL_MINUTES", 30))
    return timedelta(minutes=max(1, minutes))


def checkout_url(plan="pro"):
    provider = str(settings.BILLING_PROVIDER or "preview").strip().lower()
    if not settings.BILLING_WEBHOOK_SECRET or provider not in HOSTED_CHECKOUT_METADATA_PARAMS:
        return ""
    tier = str(plan or "pro").strip().lower()
    if tier not in PAID_PLANS:
        return ""
    if provider == "lemonsqueezy" and not settings.LEMONSQUEEZY_VARIANTS.get(tier):
        return ""
    tier_urls = getattr(settings, "CHECKOUT_URLS", {}) or {}
    candidate = tier_urls.get(tier) or (settings.CHECKOUT_URL if tier == "pro" else "")
    return _safe_https_url(candidate)


def checkout_urls():
    if razorpay.configured():
        return {tier: "/account/billing/checkout/" for tier in PAID_PLANS if razorpay.available(tier)}
    return {tier: url for tier in PAID_PLANS if (url := checkout_url(tier))}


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


def expire_stale_checkouts(user=None, now=None):
    """Safely expire overdue pending checkout sessions (including legacy null-expiry rows)."""
    cutoff = now or timezone.now()
    qs = CheckoutSession.objects.filter(status="pending").filter(
        Q(expires_at__lte=cutoff) | Q(expires_at__isnull=True, created_at__lte=cutoff - _checkout_ttl())
    )
    if user is not None:
        qs = qs.filter(user=user)
    # API-created mandates must be closed by the provider. A delayed webhook
    # after the local timer must not allow the reader to pay a second time.
    qs.filter(provider="razorpay", subscription_id="").update(
        status="review", note="Check Razorpay before releasing incomplete creation.", updated_at=cutoff)
    qs = qs.exclude(provider="razorpay")
    return qs.update(status="expired", note="Checkout expired before confirmation.", updated_at=cutoff)


def build_checkout_url(base_url, reference, provider=None):
    """Append the provider's documented metadata parameter for account_ref to a validated HTTPS URL."""
    active_provider = str(provider if provider is not None else settings.BILLING_PROVIDER or "").strip().lower()
    param = HOSTED_CHECKOUT_METADATA_PARAMS.get(active_provider)
    safe = _safe_https_url(base_url)
    if not safe or not param:
        return ""
    parts = urlsplit(safe)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in (param, "account_ref")]
    query.append((param, reference))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def unresolved_checkout_session(user, now=None):
    """Return the user's active pending CheckoutSession after expiring any overdue attempts."""
    expire_stale_checkouts(user, now)
    return CheckoutSession.objects.filter(user=user, status="pending").order_by("-created_at", "-pk").first()


def review_checkout_session(user):
    """Return any CheckoutSession awaiting operator reconciliation for user."""
    return CheckoutSession.objects.filter(user=user, status="review").order_by("-updated_at", "-pk").first()


def checkout_eligibility(user, now=None):
    """Single source of truth for whether a user can start, resume, review, or manage a Pro subscription."""
    cutoff = now or timezone.now()
    expire_stale_checkouts(user, cutoff)
    sub = Subscription.objects.filter(user=user).first()
    review = review_checkout_session(user)
    if sub and sub.provider not in ("", "preview"):
        if sub.status == "active" and subscription_active(sub):
            return {"state": "active", "canStart": False, "pendingSession": None, "reviewSession": review, "subscription": sub}
        if sub.status == "active" and has_external_subscription(sub):
            # Our access window ended, but the provider has not confirmed cancellation.
            return {"state": "renewal_pending", "canStart": False, "pendingSession": None,
                    "reviewSession": review, "subscription": sub}
        if sub.status in ("paused", "past_due", "pending"):
            return {"state": sub.status, "canStart": False, "pendingSession": None, "reviewSession": review, "subscription": sub}
    if review:
        return {"state": "review", "canStart": False, "pendingSession": None, "reviewSession": review, "subscription": sub}
    pending = CheckoutSession.objects.filter(user=user, status="pending").order_by("-created_at", "-pk").first()
    if pending:
        return {"state": "pending", "canStart": False, "pendingSession": pending, "reviewSession": None, "subscription": sub}
    if not checkout_urls():
        return {"state": "disabled", "canStart": False, "pendingSession": None, "reviewSession": None, "subscription": sub}
    return {"state": "eligible", "canStart": True, "pendingSession": None, "reviewSession": None, "subscription": sub}


def create_checkout_session(user, plan="pro"):
    """Create a pending server-side CheckoutSession bound strictly to the authenticated user."""
    state, session, target = start_or_resume_checkout(user, plan=plan)
    if state != "created":
        return None, ""
    return session, target


def start_or_resume_checkout(user, plan="pro"):
    """Atomically create one payable CheckoutSession or return the blocking state."""
    tier = str(plan or "pro").strip().lower()
    now = timezone.now()
    try:
        with transaction.atomic():
            # Lock User row first so concurrent checkout and deletion requests serialize cleanly.
            get_user_model().objects.select_for_update().get(pk=user.pk)
            eligibility = checkout_eligibility(user, now)
            if eligibility["state"] == "pending":
                return "pending", eligibility["pendingSession"], ""
            if eligibility["state"] == "review":
                return "review", eligibility["reviewSession"], ""
            if eligibility["state"] != "eligible":
                return eligibility["state"], None, ""
            base = checkout_urls().get(tier)
            if tier not in PAID_PLANS or not base:
                return "disabled", None, ""
            provider = str(settings.BILLING_PROVIDER or "preview").strip().lower()
            reference = f"ilc_{secrets.token_urlsafe(24)}"
            session = CheckoutSession.objects.create(
                reference=reference,
                user=user,
                provider=provider,
                plan=tier,
                status="pending",
                expires_at=now + _checkout_ttl(),
            )
            if provider != "razorpay":
                return "created", session, build_checkout_url(base, reference, provider)
        # External requests must not hold the database transaction open.
        try:
            return "created", session, razorpay.start(session)
        except razorpay.GatewayError:
            session.refresh_from_db()
            return session.status, session, ""
    except IntegrityError:
        pending = unresolved_checkout_session(user, now)
        if pending:
            return "pending", pending, ""
        return "disabled", None, ""


@transaction.atomic
def cancel_pending_checkout(user, reference=""):
    """Cancel only an unresolved pending checkout owned by user; never cancels a paid subscription."""
    get_user_model().objects.select_for_update().get(pk=user.pk)
    expire_stale_checkouts(user)
    qs = CheckoutSession.objects.select_for_update().filter(user=user, status="pending")
    if reference:
        qs = qs.filter(reference=reference)
    session = qs.order_by("-created_at", "-pk").first()
    if not session or session.provider == "razorpay":
        return None
    session.status = "canceled"
    session.note = "Checkout canceled before completion."
    session.save(update_fields=["status", "note", "updated_at"])
    return session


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
        "native": payload if razorpay.configured() else None,
        "occurred_at": payload.get("created_at") or (payload.get("payload") or {}).get("created_at"),
        "raw_status": sub.get("status"),
        "event_id": event_id,
        "event_type": event_type,
        "account_ref": _extract_account_ref(notes),
        "user_email": email,
        "customer_id": str(sub.get("customer_id") or "")[:120],
        "subscription_id": sub_id[:120],
        "plan": str(notes.get("plan") or "").strip().lower(),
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
        "variant_id": str(attrs.get("variant_id") or "").strip(),
        "test_mode": attrs.get("test_mode"),
        "occurred_at": attrs.get("updated_at"),
        "raw_status": attrs.get("status"),
        "grace_end": attrs.get("ends_at") if raw_event != "subscription_expired" else None,
        "event_id": event_id,
        "event_type": event_type,
        "account_ref": _extract_account_ref(custom),
        "user_email": email,
        "customer_id": str(attrs.get("customer_id") or "")[:120],
        "subscription_id": sub_id[:120],
        "plan": str(custom.get("plan") or "").strip().lower(),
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
        "plan": str(custom.get("plan") or "").strip().lower(),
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
        "plan": str(payload.get("plan") or "").strip().lower(),
        "current_period_end": payload.get("current_period_end"),
        "cancel_at_period_end": bool(payload.get("cancel_at_period_end")),
    }


def billing_summary(user):
    eligibility = checkout_eligibility(user)
    plan_key = plan_for(user)
    sub = eligibility["subscription"]
    group_preview = user.groups.filter(name__in=PLAN_GROUPS.values()).exists() and not (
        subscription_active(sub) and sub.plan in PAID_PLANS
    )
    status = sub.status if sub else "free"
    if status == "active" and not subscription_active(sub):
        status = "expired"
    urls = checkout_urls()
    checkout = checkout_url("pro")
    latest_checkout = CheckoutSession.objects.filter(user=user).order_by("-created_at", "-pk").first()
    pending_checkout = eligibility["pendingSession"]
    return {
        "planKey": plan_key,
        "plan": PLANS[plan_key],
        "provider": sub.provider if sub else settings.BILLING_PROVIDER,
        "subscriptionId": sub.subscription_id if sub else "",
        "status": "preview" if group_preview else status,
        "groupPreview": group_preview,
        "currentPeriodEnd": sub.current_period_end if sub else None,
        "cancelAtPeriodEnd": bool(sub and sub.cancel_at_period_end),
        "hasExternalSubscription": has_external_subscription(sub),
        "razorpayManaged": bool(sub and sub.provider == "razorpay" and has_external_subscription(sub)),
        "canStopRenewal": bool(sub and sub.provider == "razorpay" and has_external_subscription(sub)
                               and not sub.cancel_at_period_end and razorpay.configured()),
        "liveBillingEnabled": bool(urls),
        "checkoutUrl": checkout,
        "checkoutUrls": urls,
        "paidPlans": PAID_PLANS,
        "hasReports": has_reports(plan_key),
        "checkoutState": eligibility["state"],
        "canStartCheckout": eligibility["canStart"],
        "pendingCheckout": pending_checkout,
        "reviewCheckout": eligibility["reviewSession"],
        "portalUrl": _safe_https_url(settings.BILLING_PORTAL_URL) if settings.BILLING_PROVIDER != "preview" else "",
        "latestCheckout": latest_checkout,
    }


def _record_unmatched(event, reason, *, checkout_session=None, mark_review=False, event_time=None):
    """Record a minimal non-PII reconciliation entry, deduplicate replays, and flag review when needed."""
    _, created = BillingEvent.objects.get_or_create(
        provider=event["provider"], event_id=event["event_id"], defaults={"event_type": event["event_type"]}
    )
    if not created:
        return JsonResponse({"ok": True, "duplicate": True})

    account_ref = str(event.get("account_ref") or "")[:64]
    sub_id = str(event.get("subscription_id") or "")[:120]
    existing_same = bool(
        account_ref and UnmatchedBillingEvent.objects.filter(
            provider=event["provider"],
            event_type=event["event_type"],
            subscription_id=sub_id,
            account_ref=account_ref,
        ).exists()
    )
    if not existing_same:
        UnmatchedBillingEvent.objects.get_or_create(
            provider=event["provider"], event_id=event["event_id"],
            defaults={
                "event_type": event["event_type"],
                "subscription_id": sub_id,
                "account_ref": account_ref,
                "reason": reason[:60],
            },
        )

    if mark_review and checkout_session and checkout_session.status not in ("confirmed", "mismatched"):
        changed = []
        if checkout_session.status != "review":
            checkout_session.status = "review"
            changed.append("status")
        if sub_id and not checkout_session.subscription_id:
            checkout_session.subscription_id = sub_id
            changed.append("subscription_id")
        if event.get("user_email") and not checkout_session.checkout_email:
            checkout_session.checkout_email = str(event["user_email"])[:254]
            changed.append("checkout_email")
        if event_time and (not checkout_session.last_event_at or event_time >= checkout_session.last_event_at):
            checkout_session.last_event_at = event_time
            changed.append("last_event_at")
        note = "Payment activation needs review before any further checkout."
        if checkout_session.note != note:
            checkout_session.note = note
            changed.append("note")
        if changed:
            changed.append("updated_at")
            checkout_session.save(update_fields=changed)

    return JsonResponse({"ok": True, "ignored": reason})


@transaction.atomic
def resolve_checkout_review(reference, resolution, *, note="", period_end=None):
    """Explicitly resolve a CheckoutSession in `review` state (release for retry or confirm plan)."""
    if resolution not in ("release", "confirm"):
        raise ValueError("Resolution must be 'release' or 'confirm'.")
    hint = CheckoutSession.objects.filter(reference=reference).values("user_id").first()
    if not hint:
        raise ValueError("Checkout reference not found.")
    user = get_user_model().objects.select_for_update().get(pk=hint["user_id"])
    session = CheckoutSession.objects.select_for_update().get(reference=reference, user=user)
    if session.status != "review":
        raise ValueError(f"Checkout session is '{session.status}', not 'review'.")

    if resolution == "release":
        session.status = "failed"
        session.note = (note or "Reviewed and released for retry.")[:240]
        session.save(update_fields=["status", "note", "updated_at"])
        return session

    previous = Subscription.objects.select_for_update().filter(user=user).first()
    if not session.subscription_id or session.plan not in PAID_PLANS:
        raise ValueError("A verified paid tier and provider subscription ID are required.")
    if Subscription.objects.filter(provider=session.provider, subscription_id=session.subscription_id).exclude(user=user).exists():
        raise ValueError("The subscription is already linked to another account.")
    if has_external_subscription(previous):
        raise ValueError("User already has a current subscription; release the conflicting attempt instead.")

    end = _parse_iso(period_end) if period_end else (timezone.now() + timedelta(days=30))
    if not end or end <= timezone.now():
        raise ValueError("Provide a future period_end timestamp.")
    Subscription.objects.update_or_create(
        user=user,
        defaults={
            "provider": session.provider,
            "customer_id": "",
            "subscription_id": session.subscription_id,
            "plan": session.plan,
            "status": "active",
            "current_period_end": end,
            "cancel_at_period_end": False,
            "last_event_at": timezone.now(),
        },
    )
    session.status = "confirmed"
    session.note = (note or "Reviewed and confirmed manually.")[:240]
    session.save(update_fields=["status", "note", "updated_at"])
    return session


@csrf_exempt
@require_POST
def billing_webhook(request):
    """Receive signed subscription lifecycle events from a configured payment provider.

    Rejects requests when BILLING_WEBHOOK_SECRET is unset (503), header is malformed (400),
    or signature / Paddle timestamp is invalid (403).
    """
    secret = settings.BILLING_WEBHOOK_SECRET
    if not secret or settings.BILLING_PROVIDER == "preview":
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
    if event["provider"] == "lemonsqueezy" and event.get("test_mode") is not settings.LEMONSQUEEZY_TEST_MODE:
        return JsonResponse({"detail": "Billing environment does not match this event."}, status=400)
    event_time = _parse_iso(event.get("occurred_at"))
    if event.get("native") and (not event_time or event_time > timezone.now() + timedelta(minutes=5)):
        return JsonResponse({"detail": "Missing or invalid event time."}, status=400)
    if event.get("occurred_at") and not event_time:
        return JsonResponse({"detail": "Invalid event time."}, status=400)
    if event["current_period_end"] and not _parse_iso(event["current_period_end"]):
        return JsonResponse({"detail": "Invalid subscription period."}, status=400)
    try:
        return apply_event(event, event_time)
    except IntegrityError:
        # Two first-purchase callbacks can race while locking different account rows.
        if event["subscription_id"] and Subscription.objects.filter(
                provider=event["provider"], subscription_id=event["subscription_id"]).exists():
            return apply_event(event, event_time)
        raise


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
        if event.get("native"):
            return ("paused", previous.current_period_end if previous and previous.status in ("active", "paused") else None,
                    bool(previous and previous.cancel_at_period_end))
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
    now = timezone.now()

    if provider == "razorpay" and key and not account_ref:
        # Razorpay may omit notes even when the mandate was authorized earlier.
        account_ref = CheckoutSession.objects.filter(provider=provider, subscription_id=key).values_list(
            "reference", flat=True).first() or ""
        event["account_ref"] = account_ref

    # Renewals omit checkout metadata and match via the established (provider, subscription_id).
    linked_hint = Subscription.objects.filter(provider=provider, subscription_id=key).values("user_id").first() if key else None
    session_hint = CheckoutSession.objects.filter(reference=account_ref).values("user_id").first() if account_ref else None

    if linked_hint and session_hint and session_hint["user_id"] != linked_hint["user_id"]:
        res = _record_unmatched(event, "account_mismatch")
        if not json.loads(res.content).get("duplicate"):
            CheckoutSession.objects.filter(reference=account_ref).update(
                status="failed", note="Subscription already linked to another account.", updated_at=now
            )
        return res

    target_user_id = (linked_hint or session_hint or {}).get("user_id")
    if not target_user_id:
        # Never assign a first purchase using email alone.
        reason = "unknown_checkout_ref" if account_ref else "missing_checkout_ref"
        return _record_unmatched(event, reason)

    # Lock User row first so account deletion, checkout creation, and webhooks share one lock order.
    user = get_user_model().objects.select_for_update().filter(pk=target_user_id).first()
    if not user:
        return _record_unmatched(event, "unknown_checkout_ref" if account_ref else "missing_checkout_ref")

    linked = Subscription.objects.select_for_update().filter(provider=provider, subscription_id=key).first() if key else None
    checkout_session = (
        CheckoutSession.objects.select_for_update().filter(reference=account_ref, user=user).first()
        if account_ref else None
    )

    if linked and linked.user_id != user.pk:
        return _record_unmatched(event, "account_mismatch")
    if not checkout_session and not linked:
        return _record_unmatched(event, "unknown_checkout_ref")
    is_activation = event["event_type"] == "subscription.activated" or (
        event["event_type"] == "subscription.updated" and str(event.get("raw_status")).lower() in
        {"active", "trialing", "on_trial"}
    )
    if not key:
        return _record_unmatched(event, "missing_subscription_id", checkout_session=checkout_session,
                                 mark_review=is_activation, event_time=event_time)
    if checkout_session:
        if checkout_session.provider not in ("", "preview") and checkout_session.provider != provider:
            return _record_unmatched(event, "provider_mismatch", checkout_session=checkout_session, mark_review=is_activation, event_time=event_time)
        if checkout_session.subscription_id and key and checkout_session.subscription_id != key:
            return _record_unmatched(event, "conflicting_checkout_ref", checkout_session=checkout_session, mark_review=is_activation, event_time=event_time)
        if not linked and event["plan"] and event["plan"] != checkout_session.plan:
            return _record_unmatched(event, "plan_mismatch", checkout_session=checkout_session, mark_review=is_activation, event_time=event_time)
        if not linked:
            if not event.get("native") and checkout_session.status == "pending" and (
                (checkout_session.expires_at and checkout_session.expires_at <= now)
                or (checkout_session.expires_at is None and checkout_session.created_at <= now - _checkout_ttl())
            ):
                checkout_session.status = "expired"
                checkout_session.note = "Checkout expired before confirmation."
                checkout_session.save(update_fields=["status", "note", "updated_at"])
            if checkout_session.status == "expired":
                return _record_unmatched(event, "expired_checkout_ref", checkout_session=checkout_session, mark_review=is_activation, event_time=event_time)
            if checkout_session.status == "canceled":
                return _record_unmatched(event, "canceled_checkout_ref", checkout_session=checkout_session, mark_review=is_activation, event_time=event_time)
            if checkout_session.status == "review":
                return _record_unmatched(event, "payment_under_review", checkout_session=checkout_session, mark_review=True, event_time=event_time)

    previous = Subscription.objects.select_for_update().filter(user=user).first()
    if previous and (previous.provider != provider or (key and previous.subscription_id and previous.subscription_id != key)):
        if has_external_subscription(previous):
            return _record_unmatched(
                event,
                "competing_subscription",
                checkout_session=checkout_session,
                mark_review=is_activation,
                event_time=event_time,
            )

    if not linked and checkout_session and checkout_session.status in ("failed", "confirmed", "mismatched"):
        return _record_unmatched(event, "closed_checkout_ref", checkout_session=checkout_session,
                                 mark_review=is_activation, event_time=event_time)

    if event.get("native"):
        if not checkout_session or not checkout_session.subscription_id or (
                checkout_session.subscription_id != key):
            return _record_unmatched(event, "unbound_subscription")
        if linked and linked.status == "canceled":
            return JsonResponse({"ok": True, "ignored": "already_canceled"})
        if (linked and linked.last_event_at and event_time < linked.last_event_at
                or checkout_session.last_event_at and event_time < checkout_session.last_event_at):
            return JsonResponse({"ok": True, "ignored": "stale"})
        reason = razorpay.check_event(event, event["native"], checkout_session, linked,
                                      _parse_iso(event.get("current_period_end")))
        if reason == "awaiting_charge":
            return JsonResponse({"ok": True, "ignored": reason})
        if reason:
            return _record_unmatched(event, reason, checkout_session=checkout_session,
                                     mark_review=True, event_time=event_time)

    # Only the subscription's provider-issued variant identifies the product purchased.
    # A custom field or the tier selected before redirect cannot prove that purchase.
    if provider == "lemonsqueezy":
        variant = event.get("variant_id", "")
        product = next((tier for tier, value in settings.LEMONSQUEEZY_VARIANTS.items()
                        if value and str(value) == variant and tier in PAID_PLANS), None)
        status, end, _ = subscription_state(event, linked)
        if status in ("active", "pending") and (
            not product or (not linked and checkout_session.plan != product)
        ):
            return _record_unmatched(event, "plan_mismatch", checkout_session=checkout_session,
                                     mark_review=status == "active", event_time=event_time)
        if status == "active" and not end:
            return _record_unmatched(event, "missing_period_end", checkout_session=checkout_session,
                                     mark_review=True, event_time=event_time)
        event["plan"] = product or (linked.plan if linked else checkout_session.plan)

    _, created = BillingEvent.objects.get_or_create(
        provider=provider, event_id=event["event_id"], defaults={"event_type": event["event_type"]}
    )
    if not created:
        return JsonResponse({"ok": True, "duplicate": True})

    if checkout_session and checkout_session.last_event_at and (not event_time or event_time < checkout_session.last_event_at):
        return JsonResponse({"ok": True, "ignored": "stale"})

    email_mismatch = bool(
        checkout_session and email and email != (user.email or user.username).strip().lower()
    )

    if previous:
        different = previous.provider != provider or (key and previous.subscription_id and previous.subscription_id != key)
        bound_replacement = (different and event.get("native") and checkout_session
                             and checkout_session.status == "pending" and checkout_session.subscription_id == key)
        last = previous.last_event_at
        if not bound_replacement and last and (not event_time or event_time < last):
            return JsonResponse({"ok": True, "ignored": "stale"})
        if different:
            if not is_activation and not bound_replacement:
                return JsonResponse({"ok": True, "ignored": "unrelated_subscription"})
            previous = None

    status, end, scheduled = subscription_state(event, previous)
    # Razorpay can deliver authentication and activation with the same second timestamp.
    if previous and status == "pending" and previous.status == "active" and event["event_type"] == "subscription.pending":
        return JsonResponse({"ok": True, "ignored": "already_active"})
    if previous and previous.status == "canceled" and status != "canceled":
        if (previous.last_event_at and previous.last_event_at == event_time) or (
                not event_time and event["event_type"] == "subscription.updated"):
            return JsonResponse({"ok": True, "ignored": "stale"})

    # Keep abandoning/failing a new unactivated checkout distinct from canceling a paid subscription.
    active_previous = bool(previous and previous.status == "active" and subscription_active(previous))
    if (checkout_session and not linked and not active_previous and checkout_session.status == "pending"
            and (status == "canceled" or (status == "past_due" and provider != "razorpay"))):
        if email:
            checkout_session.checkout_email = email[:254]
        if key:
            checkout_session.subscription_id = key[:120]
        if event_time:
            checkout_session.last_event_at = event_time
        checkout_session.status = "canceled" if status == "canceled" else "failed"
        checkout_session.note = (
            "Checkout was canceled before activation."
            if status == "canceled" else "Payment failed before activation."
        )
        checkout_session.save(update_fields=["checkout_email", "subscription_id", "last_event_at", "note", "status", "updated_at"])
        return JsonResponse({"ok": True, "event_type": event["event_type"], "checkoutStatus": checkout_session.status})

    allowed_plans = ("free", *PAID_PLANS)
    if provider == "lemonsqueezy" and event["plan"] in allowed_plans:
        plan = event["plan"]
    elif checkout_session:
        plan = checkout_session.plan if checkout_session.plan in allowed_plans else "free"
    elif event["plan"] in allowed_plans:
        plan = event["plan"]
    else:
        plan = previous.plan if previous and previous.plan in allowed_plans else "free"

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
        if event_time:
            checkout_session.last_event_at = event_time
        if email_mismatch:
            checkout_session.note = "Checkout email differed from account email; matched by server account reference."
        if status == "active":
            checkout_session.status = "mismatched" if email_mismatch else "confirmed"
        elif status == "pending":
            checkout_session.status = "pending"
        elif status in ("past_due", "canceled", "paused") and checkout_session.status == "pending":
            checkout_session.status = "canceled" if status == "canceled" else "failed"
        checkout_session.save(update_fields=["checkout_email", "subscription_id", "last_event_at", "note", "status", "updated_at"])

    response = {"ok": True, "event_type": event["event_type"]}
    if email_mismatch:
        response["emailMismatch"] = True
    return JsonResponse(response)
