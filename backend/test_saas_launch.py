"""Tests for Razorpay, Lemon Squeezy, and Paddle webhook adapters and safe checkout/portal links."""
import hashlib
import hmac
import json
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from .billing import compute_signature
from .models import BillingEvent, Subscription
from .plans import plan_for
from .tests import EMAIL, PASS, register


def _paddle_sig(secret, ts, raw_body):
    digest = hmac.new(secret.encode("utf-8"), ts.encode("utf-8") + b":" + raw_body, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={digest}"


class ProviderBillingAdapterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client()

    @override_settings(BILLING_PROVIDER="razorpay", BILLING_WEBHOOK_SECRET="rzp_whsec_test")
    def test_razorpay_webhook_activation_replay_and_cancellation(self):
        payload = {
            "event": "subscription.activated",
            "created_at": 1798600000,
            "payload": {
                "subscription": {
                    "entity": {
                        "id": "sub_rzp_1",
                        "customer_id": "cust_rzp_1",
                        "current_end": int((timezone.now() + timedelta(days=30)).timestamp()),
                        "notes": {"user_email": EMAIL, "plan": "pro"},
                    }
                }
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        # Wrong header fails closed.
        self.assertEqual(self.client.post("/api/billing/webhook/", data=raw, content_type="application/json").status_code, 403)
        headers = {
            "HTTP_X_RAZORPAY_SIGNATURE": compute_signature("rzp_whsec_test", raw),
            "HTTP_X_RAZORPAY_EVENT_ID": "rzp_evt_1",
        }
        res = self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", **headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")
        self.assertEqual(Subscription.objects.get(user=self.user).provider, "razorpay")

        replay = self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", **headers)
        self.assertTrue(replay.json().get("duplicate"))
        self.assertEqual(BillingEvent.objects.count(), 1)

        cancel_payload = {**payload, "event": "subscription.cancelled"}
        cancel_raw = json.dumps(cancel_payload).encode("utf-8")
        res2 = self.client.post(
            "/api/billing/webhook/",
            data=cancel_raw,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=compute_signature("rzp_whsec_test", cancel_raw),
            HTTP_X_RAZORPAY_EVENT_ID="rzp_evt_2",
        )
        self.assertEqual(res2.status_code, 200)
        self.assertEqual(plan_for(self.user), "free")

    @override_settings(BILLING_PROVIDER="lemonsqueezy", BILLING_WEBHOOK_SECRET="ls_whsec_test")
    def test_lemonsqueezy_webhook_activation_and_cancellation(self):
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "event_id": "ls_evt_1",
                "custom_data": {"user_email": EMAIL, "plan": "pro"},
            },
            "data": {
                "id": "sub_ls_1",
                "attributes": {
                    "customer_id": "cust_ls_1",
                    "user_email": EMAIL,
                    "renews_at": (timezone.now() + timedelta(days=30)).isoformat(),
                    "cancelled": False,
                },
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        res = self.client.post(
            "/api/billing/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_whsec_test", raw),
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")

        payload["meta"]["event_name"] = "subscription_expired"
        payload["meta"]["event_id"] = "ls_evt_2"
        raw2 = json.dumps(payload).encode("utf-8")
        self.client.post(
            "/api/billing/webhook/",
            data=raw2,
            content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_whsec_test", raw2),
        )
        self.assertEqual(plan_for(self.user), "free")

    @override_settings(BILLING_PROVIDER="paddle", BILLING_WEBHOOK_SECRET="pdl_whsec_test")
    def test_paddle_timestamped_signature_and_events(self):
        payload = {
            "event_id": "pdl_evt_1",
            "event_type": "subscription.activated",
            "data": {
                "id": "sub_pdl_1",
                "customer_id": "ctm_pdl_1",
                "custom_data": {"user_email": EMAIL, "plan": "pro"},
                "current_billing_period": {"ends_at": (timezone.now() + timedelta(days=30)).isoformat()},
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        self.assertEqual(
            self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", HTTP_PADDLE_SIGNATURE="ts=123;h1=bad").status_code,
            403,
        )
        res = self.client.post(
            "/api/billing/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_whsec_test", "1798600000", raw),
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")

        cancel = {**payload, "event_id": "pdl_evt_2", "event_type": "subscription.canceled"}
        raw2 = json.dumps(cancel).encode("utf-8")
        self.client.post(
            "/api/billing/webhook/",
            data=raw2,
            content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_whsec_test", "1798600100", raw2),
        )
        self.assertEqual(plan_for(self.user), "free")


class BillingLinksTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        register(self.client, EMAIL)

    def test_checkout_link_hidden_in_preview_mode(self):
        self.assertNotContains(self.client.get("/account/"), "Upgrade to Pro")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")

    @override_settings(
        BILLING_PROVIDER="razorpay",
        BILLING_WEBHOOK_SECRET="rzp_whsec_live",
        CHECKOUT_URL="https://rzp.io/l/indexleaf-pro",
        BILLING_PORTAL_URL="https://dashboard.razorpay.com/portal",
    )
    def test_https_checkout_and_portal_links_appear_when_configured(self):
        self.assertContains(self.client.get("/account/"), "https://rzp.io/l/indexleaf-pro")
        self.assertContains(self.client.get("/pricing/"), "https://rzp.io/l/indexleaf-pro")

        user = get_user_model().objects.get(username=EMAIL)
        Subscription.objects.create(user=user, provider="razorpay", plan="pro", status="active")
        self.assertContains(self.client.get("/account/"), "https://dashboard.razorpay.com/portal")


class SubscriptionLifecycleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL)
        self.client.force_login(self.user)
        self.now = timezone.now()
        self.future = self.now + timedelta(days=10)

    def deliver(self, provider, payload, event_id):
        raw = json.dumps(payload).encode()
        secret = "local-fixture-only"
        if provider == "paddle":
            signature = _paddle_sig(secret, str(int(self.now.timestamp())), raw)
            headers = {"HTTP_PADDLE_SIGNATURE": signature}
        elif provider == "razorpay":
            headers = {"HTTP_X_RAZORPAY_SIGNATURE": compute_signature(secret, raw),
                       "HTTP_X_RAZORPAY_EVENT_ID": event_id}
        else:
            headers = {"HTTP_X_SIGNATURE": compute_signature(secret, raw)}
        with override_settings(BILLING_PROVIDER=provider, BILLING_WEBHOOK_SECRET=secret):
            result = self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", **headers)
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()

    def test_due_cancellation_expires_even_without_a_final_webhook(self):
        sub = Subscription.objects.create(user=self.user, provider="paddle", status="active", plan="pro",
                                          current_period_end=self.future, cancel_at_period_end=True)
        self.assertContains(self.client.get("/account/"), "Access ends")
        self.assertNotContains(self.client.get("/account/"), "Renews")
        self.assertEqual(plan_for(self.user), "pro")
        sub.current_period_end = self.now - timedelta(seconds=1)
        sub.save()
        self.assertEqual(plan_for(self.user), "free")
        self.assertNotContains(self.client.get("/account/"), "Renews")

    @override_settings(BILLING_PROVIDER="razorpay", BILLING_WEBHOOK_SECRET="only-for-tests", CHECKOUT_URL="")
    def test_secret_without_checkout_is_preview(self):
        self.assertNotContains(self.client.get("/pricing/"), "Subscriptions open")
        self.assertNotContains(self.client.get("/account/"), "Upgrade to Pro")

    def test_razorpay_auth_activation_pause_and_resume(self):
        for i, (stage, expected) in enumerate([("authenticated", "free"), ("activated", "pro"),
                                               ("paused", "free"), ("resumed", "pro")]):
            entity = {"id": "sub_123", "notes": {"user_email": EMAIL} if i == 0 else {},
                      "current_end": int(self.future.timestamp())}
            payload = {"event": "subscription." + stage, "created_at": int(self.now.timestamp()) + i,
                       "payload": {"subscription": {"entity": entity}}}
            self.deliver("razorpay", payload, stage)
            self.assertEqual(plan_for(self.user), expected, stage)

    def test_late_authentication_does_not_undo_activation(self):
        for stage in ("activated", "authenticated"):
            self.deliver("razorpay", {
                "event": "subscription." + stage, "created_at": int(self.now.timestamp()),
                "payload": {"subscription": {"entity": {"id": "sub_123", "notes": {"user_email": EMAIL}}}},
            }, stage)
        self.assertEqual(plan_for(self.user), "pro")

    def test_lemonsqueezy_access_continues_until_actual_expiry(self):
        for i, stage in enumerate(["created", "cancelled", "expired"]):
            attrs = {"user_email": EMAIL, "cancelled": i > 0, "ends_at": self.future.isoformat(),
                     "renews_at": (self.future + timedelta(days=30)).isoformat(),
                     "updated_at": (self.now + timedelta(seconds=i)).isoformat()}
            payload = {"meta": {"event_name": "subscription_" + stage, "event_id": stage},
                       "data": {"id": "sub_1", "attributes": attrs}}
            self.deliver("lemonsqueezy", payload, stage)
            if stage == "cancelled":
                sub = Subscription.objects.get(user=self.user)
                self.assertTrue(sub.cancel_at_period_end)
                self.assertEqual(sub.current_period_end, self.future)
            self.assertEqual(plan_for(self.user), "free" if stage == "expired" else "pro")

    def test_paddle_out_of_order_updates_and_canceled_status(self):
        def send(tag, kind, status, offset):
            payload = {"event_id": tag, "event_type": "subscription." + kind,
                       "occurred_at": (self.now + timedelta(seconds=offset)).isoformat(),
                       "data": {"id": "sub_2", "status": status, "custom_data": {"user_email": EMAIL},
                                "current_billing_period": {"ends_at": self.future.isoformat()}}}
            return self.deliver("paddle", payload, tag)

        send("a", "activated", "active", 1)
        send("c", "canceled", "canceled", 3)
        self.assertEqual(send("b", "updated", "active", 2)["ignored"], "stale")
        self.assertEqual(plan_for(self.user), "free")
        send("d", "updated", "canceled", 4)
        self.assertEqual(plan_for(self.user), "free")
