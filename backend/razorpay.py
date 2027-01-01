"""Razorpay Subscriptions. Only the server selects an account, plan, amount and duration."""
import base64
from datetime import timedelta
from http.client import HTTPSConnection, HTTPException
import json
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .models import CheckoutSession, Subscription
from .plans import PLANS

PROVIDER = "razorpay"
CYCLES = 12
TERMINAL = {"expired", "cancelled", "completed"}


class GatewayError(Exception):
    """An inconclusive response must never release the account for a second charge."""


def configured():
    return bool(settings.BILLING_PROVIDER == PROVIDER and settings.RAZORPAY_KEY_ID
                and settings.RAZORPAY_KEY_SECRET and settings.BILLING_WEBHOOK_SECRET)


def available(tier):
    return bool(configured() and settings.RAZORPAY_CHECKOUT and settings.RAZORPAY_PLANS.get(tier))


def api(method, path, body=None):
    """Call only Razorpay over HTTPS, without following redirects or logging credentials."""
    if not configured():
        raise GatewayError()
    token = f"{settings.RAZORPAY_KEY_ID}:{settings.RAZORPAY_KEY_SECRET}".encode()
    client = HTTPSConnection("api.razorpay.com", timeout=8)
    try:
        client.request(method, "/v1/" + path, None if body is None else json.dumps(body).encode(),
                       {"Authorization": "Basic " + base64.b64encode(token).decode(),
                        "Content-Type": "application/json", "Accept": "application/json"})
        response = client.getresponse()
        if response.status not in (200, 201):
            raise GatewayError()
        result = json.loads(response.read(256 * 1024 + 1))
        if not isinstance(result, dict):
            raise GatewayError()
        return result
    except (OSError, HTTPException, ValueError, RecursionError) as exc:
        raise GatewayError() from exc
    finally:
        client.close()


def verify_plan(tier):
    key = settings.RAZORPAY_PLANS.get(tier)
    if not key or not re.fullmatch(r"plan_[A-Za-z0-9]+", key):
        raise GatewayError()
    plan = api("GET", "plans/" + key)
    item = plan.get("item")
    if (plan.get("id") != key or plan.get("period") != "daily" or plan.get("interval") != 30
            or not isinstance(item, dict) or item.get("currency") != "INR"
            or item.get("amount") != PLANS[tier]["priceInr"] * 100):
        raise GatewayError()
    return key


def _subscription_path(key):
    if not re.fullmatch(r"sub_[A-Za-z0-9]{1,100}", key):
        raise GatewayError()
    return "subscriptions/" + key


def _checkout_link(result, session):
    link = result.get("short_url")
    if (not isinstance(link, str) or not re.fullmatch(r"https://rzp\.io/[A-Za-z0-9_/-]+", link)
            or urlsplit(link).hostname != "rzp.io" or result.get("status") != "created"
            or result.get("id") != session.subscription_id or result.get("quantity") != 1
            or result.get("total_count") != CYCLES
            or result.get("plan_id") != settings.RAZORPAY_PLANS.get(session.plan)
            or not isinstance(result.get("notes"), dict)
            or result["notes"].get("account_ref") != session.reference):
        raise GatewayError()
    return link


def start(session):
    # The caller committed the unique pending reservation before making any API calls.
    # A failed read cannot have created a mandate. A failed POST may have done so.
    row = CheckoutSession.objects.filter(pk=session.pk, status="pending", subscription_id="")
    try:
        plan_id = verify_plan(session.plan)
    except GatewayError:
        row.update(status="failed", note="Could not verify the plan before checkout.", updated_at=timezone.now())
        raise
    try:
        result = api("POST", "subscriptions", {
            "plan_id": plan_id, "quantity": 1, "total_count": CYCLES,
            "customer_notify": True, "expire_by": int(session.expires_at.timestamp()),
            "notes": {"account_ref": session.reference, "plan": session.plan},
        })
        session.subscription_id = str(result.get("id") or "")
        _subscription_path(session.subscription_id)
        target = _checkout_link(result, session)
    except GatewayError:
        row.update(status="review", note="Verify creation with Razorpay before retrying.", updated_at=timezone.now())
        raise
    if row.update(subscription_id=session.subscription_id, updated_at=timezone.now()) != 1:
        raise GatewayError()
    return target


def resume(session):
    if not available(session.plan) or not session.subscription_id:
        raise GatewayError()
    result = api("GET", _subscription_path(session.subscription_id))
    if result.get("id") == session.subscription_id and result.get("status") in ("expired", "cancelled"):
        CheckoutSession.objects.filter(pk=session.pk, status="pending").update(
            status="expired" if result["status"] == "expired" else "canceled", updated_at=timezone.now())
        return ""
    if session.expires_at <= timezone.now():
        raise GatewayError()
    target = _checkout_link(result, session)
    return target if CheckoutSession.objects.filter(pk=session.pk, status="pending").exists() else ""


def cancel_attempt(session):
    """Confirm remote closure before allowing another checkout or account deletion."""
    path = _subscription_path(session.subscription_id)
    result = api("GET", path)
    if result.get("id") != session.subscription_id:
        raise GatewayError()
    if result.get("status") == "created":
        result = api("POST", path + "/cancel", {"cancel_at_cycle_end": False})
    if result.get("id") != session.subscription_id or result.get("status") not in ("cancelled", "expired"):
        raise GatewayError()
    CheckoutSession.objects.filter(pk=session.pk, status="pending").update(
        status="canceled" if result["status"] == "cancelled" else "expired",
        note="Provider confirmed checkout closure.", updated_at=timezone.now())


def stop_renewal(user, key):
    sub = Subscription.objects.filter(user=user, provider=PROVIDER, subscription_id=key).first()
    if not sub or sub.status == "canceled" or sub.cancel_at_period_end:
        return
    path = _subscription_path(key)
    at_end = sub.status == "active" and sub.current_period_end and sub.current_period_end > timezone.now()
    result = api("POST", path + "/cancel", {"cancel_at_cycle_end": bool(at_end)})
    if result.get("id") != key or result.get("status") not in (TERMINAL | ({"active"} if at_end else set())):
        raise GatewayError()
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=user.pk)
        qs = Subscription.objects.select_for_update().filter(pk=sub.pk, provider=PROVIDER, subscription_id=key)
        current = qs.first()
        if not current or current.status == "canceled":
            return
        if current.status == "active" and current.current_period_end and current.current_period_end > timezone.now():
            qs.update(cancel_at_period_end=True, updated_at=timezone.now())
        elif result.get("status") in TERMINAL:
            qs.update(status="canceled", plan="free", cancel_at_period_end=False, updated_at=timezone.now())
        else:
            raise GatewayError()


def check_event(event, payload, session, previous, end):
    """Classify a signed event against the saved provider ID and the configured product."""
    entity = payload["payload"]["subscription"]["entity"]
    if not session or not session.subscription_id or session.subscription_id != event["subscription_id"]:
        return "unbound_subscription"
    event["plan"] = session.plan
    kind = payload.get("event")
    if kind in {"subscription.cancelled", "subscription.expired"}:
        return ""
    if not entity.get("plan_id") or entity["plan_id"] != settings.RAZORPAY_PLANS.get(session.plan):
        return "plan_mismatch"
    if kind in {"subscription.pending", "subscription.halted", "subscription.paused"}:
        return ""
    payment_container = payload["payload"].get("payment") or {}
    if not isinstance(payment_container, dict):
        return "invalid_payment"
    payment = payment_container.get("entity") or {}
    if not isinstance(payment, dict):
        return "invalid_payment"
    if kind == "subscription.completed" and not payment:
        if previous and previous.status == "active" and previous.current_period_end:
            event["grace_end"] = previous.current_period_end.isoformat()
        return ""
    if (kind == "subscription.resumed" and not payment and previous and previous.status == "paused"
            and previous.current_period_end and previous.current_period_end > timezone.now()
            and entity.get("status") == "active"):
        event["current_period_end"] = previous.current_period_end.isoformat()
        event["cancel_at_period_end"] = previous.cancel_at_period_end
        return ""
    if not payment or kind == "subscription.authenticated":
        # Authentication may only represent a mandate. Wait for the actual charge.
        return "awaiting_charge" if kind != "subscription.charged" else "missing_payment"
    if (payment.get("currency") != "INR" or payment.get("amount") != PLANS[session.plan]["priceInr"] * 100
            or payment.get("status") != "captured" or not payment.get("id") or entity.get("quantity") != 1
            or entity.get("status") not in ("active", "completed") or payment.get("amount_refunded", 0)):
        return "unverified_charge"
    if not end or end <= timezone.now() or end > timezone.now() + timedelta(days=32):
        return "invalid_period"
    if kind == "subscription.completed" or entity["status"] == "completed":
        event["event_type"] = "subscription.canceled"
        event["grace_end"] = end.isoformat()
    else:
        event["event_type"] = "subscription.activated"
        event["cancel_at_period_end"] = bool(previous and previous.cancel_at_period_end)
    return ""
