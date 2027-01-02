"""Tests for billing adapters, checkout binding, duplicate prevention, deletion safety, and durable status."""
import hashlib
import hmac
import importlib
import io
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from .backups import read_manifest
from .billing import checkout_url, compute_signature, resolve_checkout_review, start_or_resume_checkout
from .models import BillingEvent, CheckoutSession, Library, Paper, PendingDocumentDeletion, Review, Subscription, UnmatchedBillingEvent
from .plans import PLANS, has_reports, plan_for
from .tests import EMAIL, PASS, register, token


TEST_VARIANTS = {"starter": "101", "pro": "102", "researcher": "103"}


def _paddle_sig(secret, ts, raw_body):
    digest = hmac.new(secret.encode("utf-8"), ts.encode("utf-8") + b":" + raw_body, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={digest}"


def _make_checkout(user, provider, reference, *, status="pending", plan="pro", minutes=30):
    return CheckoutSession.objects.create(
        reference=reference,
        user=user,
        provider=provider,
        plan=plan,
        status=status,
        expires_at=timezone.now() + timedelta(minutes=minutes),
    )


class ProviderBillingAdapterTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client()

    @override_settings(BILLING_PROVIDER="razorpay", BILLING_WEBHOOK_SECRET="rzp_whsec_test")
    def test_razorpay_webhook_activation_replay_and_cancellation(self):
        session = _make_checkout(self.user, "razorpay", "ilc_rzp_adapter")
        payload = {
            "event": "subscription.activated",
            "created_at": 1798600000,
            "payload": {
                "subscription": {
                    "entity": {
                        "id": "sub_rzp_1",
                        "customer_id": "cust_rzp_1",
                        "current_end": int((timezone.now() + timedelta(days=30)).timestamp()),
                        "notes": {"account_ref": session.reference, "user_email": EMAIL, "plan": "pro"},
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

        cancel_payload = {
            **payload,
            "event": "subscription.cancelled",
            "payload": {"subscription": {"entity": {"id": "sub_rzp_1"}}},
        }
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

    @override_settings(LEMONSQUEEZY_VARIANTS=TEST_VARIANTS, BILLING_PROVIDER="lemonsqueezy", BILLING_WEBHOOK_SECRET="ls_whsec_test")
    def test_lemonsqueezy_webhook_activation_and_cancellation(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_ls_adapter")
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "event_id": "ls_evt_1",
                "custom_data": {"account_ref": session.reference, "user_email": EMAIL, "plan": "pro"},
            },
            "data": {
                "id": "sub_ls_1",
                "attributes": {"variant_id": 102, "test_mode": False,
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

        # Subsequent expiry works by (provider, subscription_id) without custom_data.
        payload["meta"] = {"event_name": "subscription_expired", "event_id": "ls_evt_2"}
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
        session = _make_checkout(self.user, "paddle", "ilc_pdl_adapter")
        now_ts = str(int(timezone.now().timestamp()))
        payload = {
            "event_id": "pdl_evt_1",
            "event_type": "subscription.activated",
            "data": {
                "id": "sub_pdl_1",
                "customer_id": "ctm_pdl_1",
                "custom_data": {"account_ref": session.reference, "user_email": EMAIL, "plan": "pro"},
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
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_whsec_test", now_ts, raw),
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")

        cancel = {
            "event_id": "pdl_evt_2",
            "event_type": "subscription.canceled",
            "data": {"id": "sub_pdl_1"},
        }
        raw2 = json.dumps(cancel).encode("utf-8")
        self.client.post(
            "/api/billing/webhook/",
            data=raw2,
            content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_whsec_test", now_ts, raw2),
        )
        self.assertEqual(plan_for(self.user), "free")


class BillingLinksTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)
        register(self.client, EMAIL)

    def test_checkout_link_hidden_in_preview_mode(self):
        self.assertNotContains(self.client.get("/account/"), "Choose a plan")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")
        csrf = token(self.client, "/account/")
        res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(res, "/account/billing/status/")
        self.assertContains(self.client.get("/account/billing/status/"), "Billing preview")

    @override_settings(
        BILLING_PROVIDER="razorpay",
        BILLING_WEBHOOK_SECRET="rzp_whsec_live",
        CHECKOUT_URL="https://rzp.io/l/indexleaf-pro",
    )
    def test_static_razorpay_link_stays_disabled_without_verified_metadata_round_trip(self):
        self.assertNotContains(self.client.get("/account/"), "Choose a plan")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")
        csrf = token(self.client, "/account/")
        res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(res, "/account/billing/status/")
        self.assertEqual(CheckoutSession.objects.count(), 0)

    @override_settings(
        BILLING_PROVIDER="paddle",
        BILLING_WEBHOOK_SECRET="pdl_whsec_live",
        CHECKOUT_URL="https://buy.paddle.com/pro",
    )
    def test_static_paddle_link_stays_disabled_without_server_checkout(self):
        self.assertNotContains(self.client.get("/account/"), "Choose a plan")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")

    @override_settings(
        LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
        BILLING_PROVIDER="lemonsqueezy",
        BILLING_WEBHOOK_SECRET="ls_whsec_live",
        CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
        BILLING_PORTAL_URL="https://app.lemonsqueezy.com/my-orders",
    )
    def test_lemonsqueezy_checkout_uses_documented_custom_data_param(self):
        self.assertContains(self.client.get("/account/"), "Choose a plan")
        self.assertContains(self.client.get("/pricing/"), "/account/billing/checkout/")
        csrf = token(self.client, "/account/")
        checkout_res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(checkout_res.status_code, 302)
        target = urlsplit(checkout_res["Location"])
        self.assertEqual(
            f"{target.scheme}://{target.netloc}{target.path}",
            "https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
        )
        ref = parse_qs(target.query).get("checkout[custom][account_ref]", [""])[0]
        self.assertTrue(ref.startswith("ilc_"))
        session = CheckoutSession.objects.get(reference=ref, provider="lemonsqueezy", status="pending")
        self.assertIsNotNone(session.expires_at)

        user = get_user_model().objects.get(username=EMAIL)
        Subscription.objects.create(user=user, provider="lemonsqueezy", plan="pro", status="active")
        self.assertContains(self.client.get("/account/"), "https://app.lemonsqueezy.com/my-orders")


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
            signature = _paddle_sig(secret, str(int(timezone.now().timestamp())), raw)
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

    @override_settings(LEMONSQUEEZY_VARIANTS=TEST_VARIANTS, BILLING_PROVIDER="lemonsqueezy", BILLING_WEBHOOK_SECRET="only-for-tests", CHECKOUT_URL="")
    def test_secret_without_checkout_is_preview(self):
        self.assertNotContains(self.client.get("/pricing/"), "Subscriptions open")
        self.assertNotContains(self.client.get("/account/"), "Choose a plan")

    def test_razorpay_auth_activation_pause_and_resume(self):
        session = _make_checkout(self.user, "razorpay", "ilc_rzp_life")
        for i, (stage, expected) in enumerate([("authenticated", "free"), ("activated", "pro"),
                                               ("paused", "free"), ("resumed", "pro")]):
            notes = {"account_ref": session.reference, "user_email": EMAIL} if i == 0 else {}
            entity = {"id": "sub_123", "notes": notes, "current_end": int(self.future.timestamp())}
            payload = {"event": "subscription." + stage, "created_at": int(self.now.timestamp()) + i,
                       "payload": {"subscription": {"entity": entity}}}
            self.deliver("razorpay", payload, stage)
            self.assertEqual(plan_for(self.user), expected, stage)

    def test_late_authentication_does_not_undo_activation(self):
        session = _make_checkout(self.user, "razorpay", "ilc_rzp_late")
        for i, stage in enumerate(("activated", "authenticated")):
            notes = {"account_ref": session.reference, "user_email": EMAIL} if i == 0 else {}
            self.deliver("razorpay", {
                "event": "subscription." + stage, "created_at": int(self.now.timestamp()),
                "payload": {"subscription": {"entity": {"id": "sub_123", "notes": notes}}},
            }, stage)
        self.assertEqual(plan_for(self.user), "pro")

    @override_settings(LEMONSQUEEZY_VARIANTS=TEST_VARIANTS)
    def test_lemonsqueezy_access_continues_until_actual_expiry(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_ls_life")
        for i, stage in enumerate(["created", "cancelled", "expired"]):
            meta = {"event_name": "subscription_" + stage, "event_id": stage}
            if i == 0:
                meta["custom_data"] = {"account_ref": session.reference, "user_email": EMAIL}
            attrs = {"variant_id": 102, "test_mode": False, "user_email": EMAIL, "cancelled": i > 0, "ends_at": self.future.isoformat(),
                     "renews_at": (self.future + timedelta(days=30)).isoformat(),
                     "updated_at": (self.now + timedelta(seconds=i)).isoformat()}
            payload = {"meta": meta, "data": {"id": "sub_1", "attributes": attrs}}
            self.deliver("lemonsqueezy", payload, stage)
            if stage == "cancelled":
                sub = Subscription.objects.get(user=self.user)
                self.assertTrue(sub.cancel_at_period_end)
                self.assertEqual(sub.current_period_end, self.future)
            self.assertEqual(plan_for(self.user), "free" if stage == "expired" else "pro")

    def test_paddle_out_of_order_updates_and_canceled_status(self):
        session = _make_checkout(self.user, "paddle", "ilc_pdl_life")

        def send(tag, kind, status, offset, with_ref=False):
            custom = {"account_ref": session.reference, "user_email": EMAIL} if with_ref else {}
            payload = {"event_id": tag, "event_type": "subscription." + kind,
                       "occurred_at": (self.now + timedelta(seconds=offset)).isoformat(),
                       "data": {"id": "sub_2", "status": status, "custom_data": custom,
                                "current_billing_period": {"ends_at": self.future.isoformat()}}}
            return self.deliver("paddle", payload, tag)

        send("a", "activated", "active", 1, with_ref=True)
        send("c", "canceled", "canceled", 3)
        self.assertEqual(send("b", "updated", "active", 2)["ignored"], "stale")
        self.assertEqual(plan_for(self.user), "free")
        send("d", "updated", "canceled", 4)
        self.assertEqual(plan_for(self.user), "free")


@override_settings(BILLING_PROVIDER="paddle", BILLING_WEBHOOK_SECRET="pdl_fresh_secret", PADDLE_WEBHOOK_TOLERANCE=5)
class PaddleSignatureFreshnessTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.session = _make_checkout(self.user, "paddle", "ilc_pdl_fresh")
        self.client = Client()
        self.now = timezone.now()

    def _payload(self, event_id, event_type="subscription.activated", offset=0):
        return json.dumps({
            "event_id": event_id,
            "event_type": event_type,
            "occurred_at": (self.now + timedelta(seconds=offset)).isoformat(),
            "data": {
                "id": "sub_pdl_fresh",
                "status": "active" if event_type == "subscription.activated" else "canceled",
                "custom_data": {"account_ref": self.session.reference, "user_email": EMAIL, "plan": "pro"},
                "current_billing_period": {"ends_at": (self.now + timedelta(days=30)).isoformat()},
            },
        }).encode("utf-8")

    def test_expired_future_and_malformed_paddle_headers_are_rejected(self):
        raw = self._payload("pdl_ts_1")
        expired_ts = str(int(self.now.timestamp()) - 10)
        res_exp = self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_fresh_secret", expired_ts, raw),
        )
        self.assertEqual(res_exp.status_code, 403)
        self.assertIn("expired", res_exp.json()["detail"].lower())

        future_ts = str(int(self.now.timestamp()) + 10)
        res_fut = self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_fresh_secret", future_ts, raw),
        )
        self.assertEqual(res_fut.status_code, 403)
        self.assertIn("future", res_fut.json()["detail"].lower())

        for bad_header in ("ts=notanint;h1=abc", "h1=abc", "ts=12345", "badpair", "ts=1;ts=2;h1=abc"):
            bad = self.client.post(
                "/api/billing/webhook/", data=raw, content_type="application/json",
                HTTP_PADDLE_SIGNATURE=bad_header,
            )
            self.assertEqual(bad.status_code, 400, bad_header)
        self.assertEqual(plan_for(self.user), "free")

    def test_rotated_h1_duplicate_and_delayed_delivery(self):
        raw = self._payload("pdl_rot_1", offset=5)
        now_ts = str(int(self.now.timestamp()))
        valid_sig = hmac.new(b"pdl_fresh_secret", now_ts.encode() + b":" + raw, hashlib.sha256).hexdigest()
        rotated = f"ts={now_ts};h1=0000deadbeef;h1={valid_sig}"
        res = self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", HTTP_PADDLE_SIGNATURE=rotated)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")

        dup = self.client.post("/api/billing/webhook/", data=raw, content_type="application/json", HTTP_PADDLE_SIGNATURE=rotated)
        self.assertTrue(dup.json().get("duplicate"))

        # Paddle signs retries with a fresh `ts`; older `occurred_at` must be ignored as stale.
        delayed = self._payload("pdl_rot_old", event_type="subscription.canceled", offset=1)
        delayed_res = self.client.post(
            "/api/billing/webhook/", data=delayed, content_type="application/json",
            HTTP_PADDLE_SIGNATURE=_paddle_sig("pdl_fresh_secret", now_ts, delayed),
        )
        self.assertEqual(delayed_res.status_code, 200)
        self.assertEqual(delayed_res.json().get("ignored"), "stale")
        self.assertEqual(plan_for(self.user), "pro")


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_bind_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
    BILLING_PORTAL_URL="https://app.lemonsqueezy.com/my-orders",
)
class FirstPurchaseBindingTests(TestCase):
    """Fix 1: never credit a first purchase from email alone; require a valid server reference."""

    def setUp(self):
        cache.clear()
        self.buyer = get_user_model().objects.create_user(username="buyer@example.test", email="buyer@example.test", password=PASS)
        self.other = get_user_model().objects.create_user(username="other@example.test", email="other@example.test", password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.buyer)

    def _post_ls(self, event_id, event_name="subscription_created", *, sub_id="sub_ls_bind",
                 email="other@example.test", custom_data=None, offset=0):
        payload = {
            "meta": {"event_name": event_name, "event_id": event_id, "custom_data": custom_data or {}},
            "data": {
                "id": sub_id,
                "attributes": {"variant_id": 102, "test_mode": False,
                    "user_email": email,
                    "renews_at": (timezone.now() + timedelta(days=30)).isoformat(),
                    "updated_at": (timezone.now() + timedelta(seconds=offset)).isoformat(),
                },
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        return self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_bind_secret", raw),
        )

    def test_valid_ref_with_other_users_email_upgrades_only_ref_owner(self):
        csrf = token(self.client, "/account/")
        start = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        ref = parse_qs(urlsplit(start["Location"]).query)["checkout[custom][account_ref]"][0]

        res = self._post_ls("ls_bind_mismatch", custom_data={"account_ref": ref, "user_email": "other@example.test"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json().get("emailMismatch"))
        self.assertEqual(plan_for(self.buyer), "pro")
        self.assertEqual(plan_for(self.other), "free")
        session = CheckoutSession.objects.get(reference=ref)
        self.assertEqual(session.status, "mismatched")
        self.assertContains(self.client.get(f"/account/billing/status/?attempt={ref}"), "different checkout email")

    def test_missing_ref_with_other_users_email_upgrades_neither_and_logs_reconciliation(self):
        _make_checkout(self.buyer, "lemonsqueezy", "ilc_buyer_pending")
        res = self._post_ls("ls_bind_missing", email="other@example.test", custom_data={})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("ignored"), "missing_checkout_ref")
        self.assertEqual(plan_for(self.buyer), "free")
        self.assertEqual(plan_for(self.other), "free")
        case = UnmatchedBillingEvent.objects.get(event_id="ls_bind_missing")
        self.assertEqual(case.reason, "missing_checkout_ref")
        # Duplicate replay must not create a second reconciliation row.
        dup = self._post_ls("ls_bind_missing", email="other@example.test", custom_data={})
        self.assertTrue(dup.json().get("duplicate"))
        self.assertEqual(UnmatchedBillingEvent.objects.count(), 1)

    def test_unknown_expired_canceled_plan_mismatch_and_conflicting_refs_upgrade_neither(self):
        unknown = self._post_ls("ls_bad_unknown", custom_data={"account_ref": "ilc_does_not_exist"})
        self.assertEqual(unknown.json().get("ignored"), "unknown_checkout_ref")

        expired = _make_checkout(self.buyer, "lemonsqueezy", "ilc_expired_ref", minutes=-5)
        res_exp = self._post_ls("ls_bad_expired", custom_data={"account_ref": expired.reference})
        self.assertEqual(res_exp.json().get("ignored"), "expired_checkout_ref")

        canceled = _make_checkout(self.buyer, "lemonsqueezy", "ilc_canceled_ref", status="canceled")
        res_can = self._post_ls("ls_bad_canceled", custom_data={"account_ref": canceled.reference})
        self.assertEqual(res_can.json().get("ignored"), "canceled_checkout_ref")

        active_ref = _make_checkout(self.buyer, "lemonsqueezy", "ilc_plan_ref")
        res_plan = self._post_ls("ls_bad_plan", custom_data={"account_ref": active_ref.reference, "plan": "free"})
        self.assertEqual(res_plan.json().get("ignored"), "plan_mismatch")

        # Mark one subscription ID onto an existing session and try reusing it with another sub_id.
        used = _make_checkout(self.buyer, "lemonsqueezy", "ilc_conflict_ref", status="confirmed")
        used.subscription_id = "sub_original"
        used.save(update_fields=["subscription_id"])
        res_conf = self._post_ls("ls_bad_conflict", sub_id="sub_other", custom_data={"account_ref": used.reference})
        self.assertEqual(res_conf.json().get("ignored"), "conflicting_checkout_ref")

        self.assertEqual(plan_for(self.buyer), "free")
        self.assertEqual(plan_for(self.other), "free")

    def test_cross_account_linked_subscription_is_rejected(self):
        Subscription.objects.create(user=self.other, provider="lemonsqueezy", subscription_id="sub_taken", plan="pro", status="active")
        session = _make_checkout(self.buyer, "lemonsqueezy", "ilc_buyer_cross")
        res = self._post_ls("ls_cross_1", sub_id="sub_taken", custom_data={"account_ref": session.reference})
        self.assertEqual(res.json().get("ignored"), "account_mismatch")
        session.refresh_from_db()
        self.assertEqual(session.status, "failed")
        self.assertEqual(plan_for(self.buyer), "free")

    def test_established_renewal_works_without_account_ref(self):
        Subscription.objects.create(
            user=self.buyer, provider="lemonsqueezy", subscription_id="sub_renew_1",
            plan="pro", status="active", current_period_end=timezone.now() + timedelta(days=5),
        )
        res = self._post_ls("ls_renew_evt", event_name="subscription_updated", sub_id="sub_renew_1", custom_data={})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.buyer), "pro")


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_dup_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
    BILLING_PORTAL_URL="https://app.lemonsqueezy.com/my-orders",
)
class DuplicateCheckoutPreventionTests(TransactionTestCase):
    """Fix 2: single eligibility rule across UI, POST handler, and database constraint."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def test_active_scheduled_cancel_and_paused_subscribers_cannot_start_new_checkout(self):
        sub = Subscription.objects.create(
            user=self.user, provider="lemonsqueezy", subscription_id="sub_active",
            plan="pro", status="active", current_period_end=timezone.now() + timedelta(days=15),
        )
        for status, cancel_end in (("active", False), ("active", True), ("paused", False)):
            sub.status = status
            sub.cancel_at_period_end = cancel_end
            sub.save()
            self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")
            self.assertNotContains(self.client.get("/account/"), "Choose a plan")
            csrf = token(self.client, "/account/")
            res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
            self.assertRedirects(res, "/account/billing/status/")
            self.assertEqual(CheckoutSession.objects.count(), 0)

    def test_repeated_clicks_and_db_constraint_prevent_duplicate_pending_sessions(self):
        csrf = token(self.client, "/account/")
        first = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(CheckoutSession.objects.filter(user=self.user, status="pending").count(), 1)
        pending = CheckoutSession.objects.get(user=self.user, status="pending")

        # Pricing and Account no longer show Upgrade; direct POST redirects to the existing pending attempt.
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")
        second = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(second, f"/account/billing/status/?attempt={pending.reference}")
        self.assertEqual(CheckoutSession.objects.filter(user=self.user).count(), 1)

        state, resumed, url = start_or_resume_checkout(self.user)
        self.assertEqual((state, resumed.reference, url), ("pending", pending.reference, ""))

        # DB-level partial unique constraint backs up application locking on SQLite and PostgreSQL.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                _make_checkout(self.user, "lemonsqueezy", "ilc_db_dup")

    def test_retry_allowed_after_verified_cancel_or_expiry(self):
        _make_checkout(self.user, "lemonsqueezy", "ilc_old_exp", minutes=-10)
        self.assertContains(self.client.get("/pricing/"), "Upgrade to Pro")
        csrf = token(self.client, "/account/")
        res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(CheckoutSession.objects.filter(user=self.user, status="expired").count(), 1)
        self.assertEqual(CheckoutSession.objects.filter(user=self.user, status="pending").count(), 1)


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_del_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
    BILLING_PORTAL_URL="https://app.lemonsqueezy.com/my-orders",
)
class AccountDeletionSubscriptionWarningTests(TestCase):
    """Fix 3: block deletion during unresolved checkout and warn for external subscriptions."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.other = get_user_model().objects.create_user(username="bystander@example.test", email="bystander@example.test", password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def test_pending_checkout_warns_blocks_deletion_until_canceled_and_handles_late_webhook(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_pending_del")
        page = self.client.get("/account/")
        self.assertContains(page, "Payment confirmation pending")
        self.assertContains(page, f"/account/billing/status/?attempt={session.reference}")

        csrf = token(self.client, "/account/")
        blocked = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(blocked, "Payment confirmation pending", status_code=409)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

        # Cancel abandoned checkout, then delete cleanly.
        cancel_res = self.client.post("/account/billing/cancel/", {"attempt": session.reference}, HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(cancel_res, f"/account/billing/status/?attempt={session.reference}")
        deleted = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(deleted, "Your account has been deleted")
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

        # Late webhook for closed account must never recreate it or upgrade another user.
        payload = {
            "meta": {
                "event_name": "subscription_created",
                "event_id": "ls_late_after_delete",
                "custom_data": {"account_ref": session.reference, "user_email": "bystander@example.test"},
            },
            "data": {"id": "sub_late_1", "attributes": {"variant_id": 102, "test_mode": False, "user_email": "bystander@example.test"}},
        }
        raw = json.dumps(payload).encode("utf-8")
        late = Client().post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_del_secret", raw),
        )
        self.assertEqual(late.status_code, 200)
        self.assertEqual(late.json().get("ignored"), "unknown_checkout_ref")
        self.assertFalse(get_user_model().objects.filter(username=EMAIL).exists())
        self.assertEqual(plan_for(self.other), "free")

    def test_expired_pending_checkout_does_not_block_deletion(self):
        _make_checkout(self.user, "lemonsqueezy", "ilc_exp_del", minutes=-10)
        csrf = token(self.client, "/account/")
        res = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_active_external_subscription_warns_and_requires_acknowledgement(self):
        Subscription.objects.create(
            user=self.user, provider="paddle", plan="pro", status="active",
            current_period_end=timezone.now() + timedelta(days=20),
        )
        page = self.client.get("/account/")
        self.assertContains(page, "does <strong>not</strong> automatically cancel")
        self.assertContains(page, "https://app.lemonsqueezy.com/my-orders")
        self.assertContains(page, "confirm_subscription_cancel")

        csrf = token(self.client, "/account/")
        blocked = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(blocked, "Subscription confirmation required", status_code=400)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

        confirmed = self.client.post(
            "/account/delete/", {"password": PASS, "confirm_subscription_cancel": "yes"}, HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertContains(confirmed, "Your account has been deleted")
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_expired_canceled_subscription_allows_normal_deletion(self):
        Subscription.objects.create(
            user=self.user, provider="paddle", plan="pro", status="active",
            cancel_at_period_end=True, current_period_end=timezone.now() - timedelta(days=1),
        )
        csrf = token(self.client, "/account/")
        res = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(PendingDocumentDeletion.objects.exists())
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_status_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
)
class DurableCheckoutStatusTests(TestCase):
    """Fix 4: checkout status survives refresh, new tab, and re-login; URL params never override state."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.other = get_user_model().objects.create_user(username="foreign@example.test", email="foreign@example.test", password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def _webhook(self, event_id, event_name, ref, *, sub_id="sub_stat", offset=0):
        payload = {
            "meta": {"event_name": event_name, "event_id": event_id, "custom_data": {"account_ref": ref}},
            "data": {
                "id": sub_id,
                "attributes": {"variant_id": 102, "test_mode": False,
                    "renews_at": (timezone.now() + timedelta(days=30)).isoformat(),
                    "updated_at": (timezone.now() + timedelta(seconds=offset)).isoformat(),
                },
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        return self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_status_secret", raw),
        )

    def test_cancel_survives_refresh_new_tab_and_relogin_and_differs_from_paid_cancel(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_stat_cancel")
        csrf = token(self.client, "/account/")
        self.client.post("/account/billing/cancel/", {"attempt": session.reference}, HTTP_X_CSRFTOKEN=csrf)

        for url in (
            f"/account/billing/status/?attempt={session.reference}",
            "/account/billing/status/",
            "/account/billing/status/?state=confirmed",
        ):
            self.assertContains(self.client.get(url), "Checkout canceled before activation")

        fresh = Client(enforce_csrf_checks=True)
        fresh.force_login(self.user)
        self.assertContains(fresh.get("/account/billing/status/"), "Checkout canceled before activation")
        self.assertFalse(Subscription.objects.filter(user=self.user).exists())

    def test_spoofed_query_params_and_foreign_attempts_cannot_alter_status(self):
        own = _make_checkout(self.user, "lemonsqueezy", "ilc_stat_own")
        foreign = _make_checkout(self.other, "lemonsqueezy", "ilc_stat_foreign", status="confirmed")
        res = self.client.get(f"/account/billing/status/?attempt={foreign.reference}&state=confirmed")
        self.assertContains(res, "Pending confirmation")
        self.assertNotContains(res, "Pro is active")

        failed_spoof = self.client.get(f"/account/billing/status/?attempt={own.reference}&state=failed")
        self.assertContains(failed_spoof, "Pending confirmation")

    def test_delayed_activation_succeeds_and_older_event_is_ignored(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_stat_order")
        ok = self._webhook("evt_stat_ok", "subscription_created", session.reference, offset=10)
        self.assertEqual(ok.status_code, 200)
        self.assertContains(self.client.get(f"/account/billing/status/?attempt={session.reference}"), "Pro is active")

        older = self._webhook("evt_stat_old", "subscription_past_due", session.reference, offset=2)
        self.assertEqual(older.json().get("ignored"), "stale")
        self.assertContains(self.client.get(f"/account/billing/status/?attempt={session.reference}"), "Pro is active")

    def test_account_page_uses_mobile_safe_restore_layout(self):
        page = self.client.get("/account/")
        self.assertContains(page, 'class="account-wrap"')
        self.assertContains(page, 'class="file-form"')
        self.assertContains(page, 'id="restore-archive"')
        self.assertNotContains(page, "body {overflow-x:hidden")


class MigrationUpgradeTests(TransactionTestCase):
    """Follow-up Issue 2: safe 0007 -> 0008 and null-expiry 0008 -> 0009 upgrades on SQLite and PostgreSQL."""

    def _migrate_to(self, target_name):
        executor = MigrationExecutor(connection)
        executor.migrate([("backend", target_name)])
        return executor

    def test_upgrade_from_0007_backfills_expiry_deduplicates_pending_and_preserves_final_rows(self):
        self.addCleanup(self._migrate_to, "0010_subscription_identity")
        exec_0007 = self._migrate_to("0007_checkout_sessions")
        old_apps = exec_0007.loader.project_state([("backend", "0007_checkout_sessions")]).apps
        User = old_apps.get_model("auth", "User")
        LegacyCheckout = old_apps.get_model("backend", "CheckoutSession")

        now = timezone.now()
        two_days_ago = now - timedelta(days=2)

        user_a = User.objects.create(username="mig_a@example.test", email="mig_a@example.test")
        user_b = User.objects.create(username="mig_b@example.test", email="mig_b@example.test")
        user_c = User.objects.create(username="mig_c@example.test", email="mig_c@example.test")
        user_d = User.objects.create(username="mig_d@example.test", email="mig_d@example.test")

        # User A: one 2-day-old pending + one recent valid pending.
        a_old = LegacyCheckout.objects.create(user=user_a, reference="ilc_mig_a_old", provider="lemonsqueezy", status="pending")
        LegacyCheckout.objects.filter(pk=a_old.pk).update(created_at=two_days_ago)
        a_new = LegacyCheckout.objects.create(user=user_a, reference="ilc_mig_a_new", provider="lemonsqueezy", status="pending")
        LegacyCheckout.objects.filter(pk=a_new.pk).update(created_at=now - timedelta(minutes=5))

        # User B: single 2-day-old pending row.
        b_old = LegacyCheckout.objects.create(user=user_b, reference="ilc_mig_b_old", provider="lemonsqueezy", status="pending")
        LegacyCheckout.objects.filter(pk=b_old.pk).update(created_at=two_days_ago)

        # User C: two recent valid pending rows (newest must win deterministically).
        c_first = LegacyCheckout.objects.create(user=user_c, reference="ilc_mig_c_1", provider="lemonsqueezy", status="pending")
        LegacyCheckout.objects.filter(pk=c_first.pk).update(created_at=now - timedelta(minutes=10))
        c_second = LegacyCheckout.objects.create(user=user_c, reference="ilc_mig_c_2", provider="lemonsqueezy", status="pending")
        LegacyCheckout.objects.filter(pk=c_second.pk).update(created_at=now - timedelta(minutes=2))

        # User D: final rows remain untouched.
        LegacyCheckout.objects.create(user=user_d, reference="ilc_mig_d_ok", provider="lemonsqueezy", status="confirmed")
        LegacyCheckout.objects.create(user=user_d, reference="ilc_mig_d_fail", provider="lemonsqueezy", status="failed")

        # Upgrade 0007 -> 0008 (must NOT fail on one_pending_checkout_per_user).
        self._migrate_to("0008_checkout_hardening")
        exec_0008 = MigrationExecutor(connection)
        apps_0008 = exec_0008.loader.project_state([("backend", "0008_checkout_hardening")]).apps
        Row = apps_0008.get_model("backend", "CheckoutSession")

        self.assertEqual(Row.objects.get(reference="ilc_mig_a_old").status, "expired")
        self.assertIsNotNone(Row.objects.get(reference="ilc_mig_a_old").expires_at)
        self.assertEqual(Row.objects.get(reference="ilc_mig_a_new").status, "pending")
        self.assertIsNotNone(Row.objects.get(reference="ilc_mig_a_new").expires_at)

        self.assertEqual(Row.objects.get(reference="ilc_mig_b_old").status, "expired")
        self.assertIsNotNone(Row.objects.get(reference="ilc_mig_b_old").expires_at)

        self.assertEqual(Row.objects.get(reference="ilc_mig_c_1").status, "expired")
        self.assertEqual(Row.objects.get(reference="ilc_mig_c_2").status, "pending")

        self.assertEqual(Row.objects.get(reference="ilc_mig_d_ok").status, "confirmed")
        self.assertEqual(Row.objects.get(reference="ilc_mig_d_fail").status, "failed")

        # Simulate an already-applied 0008 database with a null-expiry old pending row, then run 0009.
        b_row = Row.objects.get(reference="ilc_mig_b_old")
        Row.objects.filter(pk=b_row.pk).update(status="pending", expires_at=None, created_at=two_days_ago, note="")
        self._migrate_to("0009_checkout_review_and_expiry")

        repaired = CheckoutSession.objects.get(reference="ilc_mig_b_old")
        self.assertEqual(repaired.status, "expired")
        self.assertIsNotNone(repaired.expires_at)

    def test_0009_backfill_is_idempotent_when_run_twice(self):
        mod = importlib.import_module("backend.migrations.0009_checkout_review_and_expiry")
        user = get_user_model().objects.create_user(username="mig_idem@example.test", email="mig_idem@example.test")
        row = CheckoutSession.objects.create(reference="ilc_idem_null", user=user, provider="lemonsqueezy", status="pending")
        CheckoutSession.objects.filter(pk=row.pk).update(expires_at=None, created_at=timezone.now() - timedelta(days=1))
        from django.apps import apps
        with connection.schema_editor() as editor:
            mod.reconcile_null_expiry_pending_checkouts(apps, editor)
            mod.reconcile_null_expiry_pending_checkouts(apps, editor)
        row.refresh_from_db()
        self.assertEqual(row.status, "expired")
        self.assertIsNotNone(row.expires_at)


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_compete_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
    BILLING_PORTAL_URL="https://app.lemonsqueezy.com/my-orders",
)
class CompetingActivationTests(TestCase):
    """Follow-up Issue 3: keep retry subscription B active when old failed attempt A later activates."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.now = timezone.now()

    def _ls_event(self, event_id, event_name, sub_id, *, ref="", offset=0):
        meta = {"event_name": event_name, "event_id": event_id}
        if ref:
            meta["custom_data"] = {"account_ref": ref}
        payload = {
            "meta": meta,
            "data": {
                "id": sub_id,
                "attributes": {"variant_id": 102, "test_mode": False,
                    "user_email": EMAIL,
                    "renews_at": (self.now + timedelta(days=30)).isoformat(),
                    "updated_at": (self.now + timedelta(seconds=offset)).isoformat(),
                },
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        return self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_compete_secret", raw),
        )

    def test_late_activation_for_failed_attempt_a_never_replaces_active_subscription_b(self):
        attempt_a = _make_checkout(self.user, "lemonsqueezy", "ilc_comp_a")
        self.assertEqual(self._ls_event("evt_a_fail", "subscription_past_due", "sub_A", ref=attempt_a.reference, offset=1).status_code, 200)
        attempt_a.refresh_from_db()
        self.assertEqual(attempt_a.status, "failed")

        attempt_b = _make_checkout(self.user, "lemonsqueezy", "ilc_comp_b")
        self.assertEqual(self._ls_event("evt_b_ok", "subscription_created", "sub_B", ref=attempt_b.reference, offset=2).status_code, 200)
        self.assertEqual(Subscription.objects.get(user=self.user).subscription_id, "sub_B")

        # Late activation for A must NOT overwrite B or mark A confirmed.
        conflict = self._ls_event("evt_a_late_ok", "subscription_created", "sub_A", ref=attempt_a.reference, offset=3)
        self.assertEqual(conflict.json().get("ignored"), "competing_subscription")
        self.assertEqual(Subscription.objects.get(user=self.user).subscription_id, "sub_B")
        attempt_a.refresh_from_db()
        attempt_b.refresh_from_db()
        self.assertEqual(attempt_a.status, "review")
        self.assertEqual(attempt_b.status, "confirmed")
        self.assertEqual(UnmatchedBillingEvent.objects.filter(reason="competing_subscription").count(), 1)

        # Duplicate replay creates no second reconciliation record.
        dup = self._ls_event("evt_a_late_ok", "subscription_created", "sub_A", ref=attempt_a.reference, offset=3)
        self.assertTrue(dup.json().get("duplicate"))
        self.assertEqual(UnmatchedBillingEvent.objects.filter(reason="competing_subscription").count(), 1)

        # Renewal for B without checkout metadata still succeeds!
        renew = self._ls_event("evt_b_renew", "subscription_updated", "sub_B", offset=4)
        self.assertEqual(renew.status_code, 200)
        self.assertEqual(renew.json().get("event_type"), "subscription.updated")
        self.assertEqual(plan_for(self.user), "pro")

        # Resolving A as confirm while B is active is refused; releasing works cleanly.
        with self.assertRaises(ValueError):
            resolve_checkout_review(attempt_a.reference, "confirm")
        resolve_checkout_review(attempt_a.reference, "release")
        attempt_a.refresh_from_db()
        self.assertEqual(attempt_a.status, "failed")

    def test_legitimate_repurchase_after_completed_cancellation_succeeds(self):
        first = _make_checkout(self.user, "lemonsqueezy", "ilc_rep_1")
        self._ls_event("evt_rep_1", "subscription_created", "sub_old", ref=first.reference, offset=1)
        self._ls_event("evt_rep_cancel", "subscription_expired", "sub_old", offset=2)
        self.assertEqual(plan_for(self.user), "free")

        second = _make_checkout(self.user, "lemonsqueezy", "ilc_rep_2")
        res = self._ls_event("evt_rep_2", "subscription_created", "sub_new", ref=second.reference, offset=3)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")
        self.assertEqual(Subscription.objects.get(user=self.user).subscription_id, "sub_new")


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_review_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
    CONTACT_EMAIL="support@indexleaf.test",
)
class PaymentUnderReviewTests(TestCase):
    """Follow-up Issue 4: late activation after expiry or cancellation shows Payment under review and blocks repayment."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def _activate(self, event_id, ref, sub_id, occurred_at):
        payload = {
            "meta": {"event_name": "subscription_created", "event_id": event_id, "custom_data": {"account_ref": ref}},
            "data": {
                "id": sub_id,
                "attributes": {"variant_id": 102, "test_mode": False,
                    "user_email": EMAIL,
                    "renews_at": (timezone.now() + timedelta(days=30)).isoformat(),
                    "updated_at": occurred_at.isoformat(),
                },
            },
        }
        raw = json.dumps(payload).encode("utf-8")
        return self.client.post(
            "/api/billing/webhook/", data=raw, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_review_secret", raw),
        )

    def test_late_activation_after_expiry_flags_review_blocks_checkout_and_deletion_and_resolves(self):
        start = timezone.now() - timedelta(minutes=36)
        session = CheckoutSession.objects.create(
            reference="ilc_late_exp", user=self.user, provider="lemonsqueezy", plan="pro",
            status="pending", expires_at=start + timedelta(minutes=30),
        )
        CheckoutSession.objects.filter(pk=session.pk).update(created_at=start)

        res = self._activate("evt_late_exp_1", session.reference, "sub_late_exp", start + timedelta(minutes=26))
        self.assertEqual(res.json().get("ignored"), "expired_checkout_ref")
        # Repeated event (same ID or new ID) creates no second reconciliation record.
        self.assertTrue(self._activate("evt_late_exp_1", session.reference, "sub_late_exp", start + timedelta(minutes=26)).json().get("duplicate"))
        self._activate("evt_late_exp_2", session.reference, "sub_late_exp", start + timedelta(minutes=27))
        self.assertEqual(UnmatchedBillingEvent.objects.filter(account_ref=session.reference).count(), 1)

        self.assertEqual(plan_for(self.user), "free")
        session.refresh_from_db()
        self.assertEqual(session.status, "review")

        # Blocked across pricing, account, status, direct checkout POST, and deletion.
        self.assertContains(self.client.get("/pricing/"), "Payment under review")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")
        self.assertContains(self.client.get("/account/"), "Payment under review")
        self.assertNotContains(self.client.get("/account/"), "Choose a plan")
        status_page = self.client.get(f"/account/billing/status/?attempt={session.reference}")
        self.assertContains(status_page, "Payment under review")
        self.assertContains(status_page, "support@indexleaf.test")
        self.assertNotContains(status_page, "Try again")

        csrf = token(self.client, "/account/")
        post_res = self.client.post("/account/billing/checkout/", HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(post_res, f"/account/billing/status/?attempt={session.reference}")
        self.assertEqual(CheckoutSession.objects.filter(user=self.user).count(), 1)

        del_res = self.client.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(del_res, "Payment under review", status_code=409)

        # Operator resolves via management command -> confirm Pro activates cleanly.
        out = io.StringIO()
        call_command("resolve_billing_review", session.reference, resolution="confirm", note="Verified charge", stdout=out)
        self.assertEqual(plan_for(self.user), "pro")
        session.refresh_from_db()
        self.assertEqual(session.status, "confirmed")

    def test_late_activation_after_cancel_flags_review_and_release_allows_retry(self):
        session = _make_checkout(self.user, "lemonsqueezy", "ilc_late_can")
        csrf = token(self.client, "/account/")
        self.client.post("/account/billing/cancel/", {"attempt": session.reference}, HTTP_X_CSRFTOKEN=csrf)
        res = self._activate("evt_late_can_1", session.reference, "sub_late_can", timezone.now())
        self.assertEqual(res.json().get("ignored"), "canceled_checkout_ref")
        self.assertEqual(plan_for(self.user), "free")
        session.refresh_from_db()
        self.assertEqual(session.status, "review")
        self.assertNotContains(self.client.get("/pricing/"), "Upgrade to Pro")

        call_command("resolve_billing_review", session.reference, resolution="release", stdout=io.StringIO())
        session.refresh_from_db()
        self.assertEqual(session.status, "failed")
        self.assertContains(self.client.get("/pricing/"), "Upgrade to Pro")


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_attempt_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-monthly",
)
class SelectedAttemptStatusTests(TestCase):
    """Follow-up Issue 5: viewing canceled attempt A shows A's canceled result alongside current Pro plan from B."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.other = get_user_model().objects.create_user(username="other_att@example.test", email="other_att@example.test", password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def test_canceled_attempt_a_shows_canceled_alongside_active_pro_from_b(self):
        attempt_a = _make_checkout(self.user, "lemonsqueezy", "ilc_att_a")
        csrf = token(self.client, "/account/")
        self.client.post("/account/billing/cancel/", {"attempt": attempt_a.reference}, HTTP_X_CSRFTOKEN=csrf)

        attempt_b = _make_checkout(self.user, "lemonsqueezy", "ilc_att_b")
        payload = {
            "meta": {"event_name": "subscription_created", "event_id": "evt_att_b", "custom_data": {"account_ref": attempt_b.reference}},
            "data": {"id": "sub_att_b", "attributes": {"variant_id": 102, "test_mode": False, "renews_at": (timezone.now() + timedelta(days=30)).isoformat()}},
        }
        raw = json.dumps(payload).encode("utf-8")
        self.assertEqual(
            self.client.post("/api/billing/webhook/", data=raw, content_type="application/json",
                             HTTP_X_SIGNATURE=compute_signature("ls_attempt_secret", raw)).status_code,
            200,
        )

        # Viewing A shows A's canceled status AND the current active Pro plan.
        for c in (self.client, Client(enforce_csrf_checks=True)):
            c.force_login(self.user)
            page_a = c.get(f"/account/billing/status/?attempt={attempt_a.reference}&state=confirmed")
            self.assertContains(page_a, "Checkout canceled before activation")
            self.assertContains(page_a, attempt_a.reference)
            self.assertContains(page_a, "Current plan:</strong> Pro (active subscription)")
            self.assertNotContains(page_a, "Choose a plan")

            page_b = c.get(f"/account/billing/status/?attempt={attempt_b.reference}&state=failed")
            self.assertContains(page_b, "Pro is active")

        # Foreign attempt reference never leaks another user's state.
        foreign = _make_checkout(self.other, "lemonsqueezy", "ilc_att_foreign", status="canceled")
        res_foreign = self.client.get(f"/account/billing/status/?attempt={foreign.reference}&state=failed")
        self.assertContains(res_foreign, "Pro is active")
        self.assertNotContains(res_foreign, foreign.reference)


@override_settings(
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    BILLING_PROVIDER="lemonsqueezy",
    BILLING_WEBHOOK_SECRET="ls_tier_secret",
    CHECKOUT_URL="https://indexleaf.lemonsqueezy.com/checkout/buy/pro-30d",
    CHECKOUT_URLS={
        "starter": "https://indexleaf.lemonsqueezy.com/checkout/buy/starter-30d",
        "pro": "https://indexleaf.lemonsqueezy.com/checkout/buy/pro-30d",
        "researcher": "https://indexleaf.lemonsqueezy.com/checkout/buy/researcher-30d",
    },
)
class ProTierSeriesTests(TestCase):
    """Multi-tier 30-day plans: Starter (₹19), Pro (₹79), Researcher (₹149)."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.shelf = Library.objects.create(owner=self.user)
        self.keys = []
        for idx in range(25):
            key = f"00000000-0000-4000-8000-{idx:012d}"
            self.keys.append(key)
            Paper.objects.create(
                library=self.shelf,
                key=key,
                details={
                    "id": key, "title": f"Paper {idx}", "authors": "A. Author", "year": "2026",
                    "journal": "Journal", "doi": "", "pmid": "", "abstract": "Summary text",
                    "status": "Unread", "added": idx, "sample": False, "star": False,
                    "trashed": False, "folder": "", "source": "", "attachment": "",
                    "question": "", "method": "", "findings": "", "limits": "", "notes": "",
                },
            )
        self.review = Review.objects.create(
            library=self.shelf,
            key="rev-22222222-2222-4222-8222-222222222222",
            title="Tier test review",
            data={"id": "rev-22222222-2222-4222-8222-222222222222", "title": "Tier test review", "records": []},
        )

    def _headers(self):
        return {
            "HTTP_X_CSRFTOKEN": token(self.client, "/account/"),
            "HTTP_X_INDEXLEAF_USER": str(self.user.pk),
        }

    def test_setplan_switches_between_all_tiers_and_enforces_report_and_compare_limits(self):
        self.assertEqual(PLANS["starter"]["priceInr"], 19)
        self.assertEqual(PLANS["pro"]["priceInr"], 79)
        self.assertEqual(PLANS["researcher"]["priceInr"], 149)

        call_command("setplan", EMAIL, "starter", stdout=io.StringIO())
        self.assertEqual(plan_for(self.user), "starter")
        self.assertFalse(has_reports("starter"))
        headers = self._headers()
        self.assertEqual(self.client.post("/api/reports/comparison/", {"paper": self.keys[:2]}, **headers).status_code, 403)
        self.assertEqual(self.client.post(f"/api/reviews/{self.review.key}/report/", **headers).status_code, 403)

        call_command("setplan", EMAIL, "pro", stdout=io.StringIO())
        self.assertEqual(plan_for(self.user), "pro")
        self.assertTrue(has_reports("pro"))
        self.assertEqual(self.client.post("/api/reports/comparison/", {"paper": self.keys[:2]}, **headers).status_code, 200)
        self.assertEqual(self.client.post("/api/reports/comparison/", {"paper": self.keys[:21]}, **headers).status_code, 400)
        self.assertEqual(self.client.post(f"/api/reviews/{self.review.key}/report/", **headers).status_code, 200)

        call_command("setplan", EMAIL, "researcher", stdout=io.StringIO())
        self.assertEqual(plan_for(self.user), "researcher")
        self.assertEqual(self.user.groups.count(), 1)
        self.assertEqual(self.client.post("/api/reports/comparison/", {"paper": self.keys[:25]}, **headers).status_code, 200)
        self.assertEqual(self.client.post(f"/api/reviews/{self.review.key}/report/", **headers).status_code, 200)

        call_command("setplan", EMAIL, "free", stdout=io.StringIO())
        self.assertEqual(plan_for(self.user), "free")
        self.assertEqual(self.user.groups.count(), 0)

    def test_per_tier_checkout_routing_and_no_fallback_for_non_pro_tiers(self):
        with override_settings(CHECKOUT_URLS={"starter": "", "pro": "https://indexleaf.lemonsqueezy.com/checkout/buy/pro-30d", "researcher": ""}):
            self.assertEqual(checkout_url("starter"), "")
            self.assertEqual(checkout_url("researcher"), "")
            self.assertTrue(checkout_url("pro").endswith("/pro-30d"))

        state, session, target = start_or_resume_checkout(self.user, plan="researcher")
        self.assertEqual(state, "created")
        self.assertEqual(session.plan, "researcher")
        self.assertIn("/researcher-30d", target)
        self.assertEqual(parse_qs(urlsplit(target).query)["checkout[custom][account_ref]"][0], session.reference)

        # Webhook reporting a mismatched plan must never silently activate Researcher via a Starter/Pro event.
        mismatch = {
            "meta": {
                "event_name": "subscription_created",
                "event_id": "evt_tier_mismatch",
                "custom_data": {"account_ref": session.reference, "plan": "starter"},
            },
            "data": {"id": "sub_tier_1", "attributes": {"variant_id": 101, "test_mode": False, "renews_at": (timezone.now() + timedelta(days=30)).isoformat()}},
        }
        raw_bad = json.dumps(mismatch).encode("utf-8")
        res_bad = self.client.post(
            "/api/billing/webhook/", data=raw_bad, content_type="application/json",
            HTTP_X_SIGNATURE=compute_signature("ls_tier_secret", raw_bad),
        )
        self.assertEqual(res_bad.json().get("ignored"), "plan_mismatch")
        self.assertEqual(plan_for(self.user), "free")
        session.refresh_from_db()
        self.assertEqual(session.status, "review")

        # Manual release then matching Researcher activation updates plan and billing status page.
        resolve_checkout_review(session.reference, "release")
        state2, session2, target2 = start_or_resume_checkout(self.user, plan="starter")
        self.assertEqual(state2, "created")
        self.assertEqual(session2.plan, "starter")
        self.assertIn("/starter-30d", target2)
        ok = {
            "meta": {
                "event_name": "subscription_created",
                "event_id": "evt_tier_starter_ok",
                "custom_data": {"account_ref": session2.reference, "plan": "starter"},
            },
            "data": {"id": "sub_tier_2", "attributes": {"variant_id": 101, "test_mode": False, "renews_at": (timezone.now() + timedelta(days=30)).isoformat()}},
        }
        raw_ok = json.dumps(ok).encode("utf-8")
        self.assertEqual(
            self.client.post("/api/billing/webhook/", data=raw_ok, content_type="application/json",
                             HTTP_X_SIGNATURE=compute_signature("ls_tier_secret", raw_ok)).status_code,
            200,
        )
        self.assertEqual(plan_for(self.user), "starter")
        self.assertContains(self.client.get(f"/account/billing/status/?attempt={session2.reference}"), "Starter is active")

    def test_researcher_backup_manifest_allows_over_500_papers(self):
        import zipfile as zf_mod
        buf = io.BytesIO()
        papers = [
            {
                "id": f"10000000-0000-4000-8000-{i:012d}", "title": f"P{i}", "status": "Unread",
                "added": i, "sample": False, "star": False, "trashed": False,
            }
            for i in range(600)
        ]
        manifest = {
            "accountFormat": "Indexleaf-Account-2",
            "format": "Indexleaf-1",
            "pdfIds": [],
            "reviewIds": [],
            "settings": {"view": "grid", "sample": False, "myFolders": [], "sampleFolders": [], "ignored": []},
            "papers": papers,
        }
        with zf_mod.ZipFile(buf, "w") as archive:
            archive.writestr("library.json", json.dumps(manifest))
            archive.writestr("README.txt", "Indexleaf backup")
        buf.seek(0)
        with zf_mod.ZipFile(buf, "r") as archive:
            parsed, pdfs, reviews = read_manifest(archive, PLANS["researcher"])
        self.assertEqual(len(parsed["papers"]), 600)
        self.assertEqual(pdfs, set())
        self.assertEqual(reviews, [])


@override_settings(
    BILLING_PROVIDER="lemonsqueezy", BILLING_WEBHOOK_SECRET="local-fixture",
    LEMONSQUEEZY_VARIANTS=TEST_VARIANTS,
    CHECKOUT_URLS={"researcher": "https://example.test/checkout/researcher"},
)
class VerifiedTierTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL)
        self.client.force_login(self.user)
        self.session = _make_checkout(self.user, "lemonsqueezy", "ilc_local", plan="researcher")
        self.now = timezone.now()

    def deliver(self, event_id, *, variant=103, status="active", ref=True, test_mode=False, end=True,
                name="subscription_created", key="sub_new"):
        payload = {
            "meta": {"event_id": str(event_id), "event_name": name,
                     "custom_data": {"account_ref": self.session.reference} if ref else {}},
            "data": {"id": key, "attributes": {
                "status": status, "variant_id": variant, "test_mode": test_mode,
                "updated_at": (self.now + timedelta(seconds=event_id)).isoformat(),
                "renews_at": (self.now + timedelta(days=30)).isoformat() if end else None,
            }},
        }
        raw = json.dumps(payload).encode()
        return self.client.post("/api/billing/webhook/", data=raw, content_type="application/json",
                                HTTP_X_SIGNATURE=compute_signature("local-fixture", raw))

    @override_settings(LEMONSQUEEZY_VARIANTS={})
    def test_missing_mapping_disables_checkout_and_activation(self):
        self.assertEqual(checkout_url("researcher"), "")
        self.assertEqual(self.deliver(1).json()["ignored"], "plan_mismatch")
        self.assertEqual(plan_for(self.user), "free")

    def test_wrong_product_without_custom_plan_goes_to_review(self):
        self.assertEqual(self.deliver(1, variant=101).json()["ignored"], "plan_mismatch")
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "review")
        self.assertEqual(plan_for(self.user), "free")
        resolve_checkout_review(self.session.reference, "release")
        self.assertEqual(self.deliver(2).json()["ignored"], "closed_checkout_ref")
        self.assertEqual(plan_for(self.user), "free")

    @override_settings(LEMONSQUEEZY_TEST_MODE=True)
    def test_sandbox_is_labeled_and_rejects_live_events(self):
        page = self.client.get("/pricing/")
        self.assertContains(page, "Test checkout only")
        self.assertNotContains(page, "Subscriptions open")
        self.assertEqual(self.deliver(1).status_code, 400)
        self.assertFalse(Subscription.objects.exists())
        self.assertEqual(self.deliver(2, test_mode=True).status_code, 200)
        self.assertEqual(plan_for(self.user), "researcher")

    def test_no_test_events_or_open_ended_paid_access(self):
        self.assertEqual(self.deliver(1, test_mode=True).status_code, 400)
        self.assertEqual(self.deliver(2, end=False).json()["ignored"], "missing_period_end")
        self.assertFalse(Subscription.objects.exists())

    def test_missing_provider_identity_never_grants_access(self):
        self.assertEqual(self.deliver(1, key="").json()["ignored"], "missing_subscription_id")
        self.assertFalse(Subscription.objects.exists())
        with self.assertRaises(ValueError):
            resolve_checkout_review(self.session.reference, "confirm")

    def test_subscription_status_and_verified_plan_win_over_historical_attempt(self):
        self.assertEqual(self.deliver(1).status_code, 200)
        self.assertEqual(plan_for(self.user), "researcher")
        url = f"/account/billing/status/?attempt={self.session.reference}"
        self.assertEqual(self.deliver(2, variant=101, name="subscription_updated").status_code, 200)
        self.assertEqual(plan_for(self.user), "starter")
        self.assertContains(self.client.get(url), "Starter is active")
        self.deliver(3, ref=False, status="paused", name="subscription_paused")
        self.assertContains(self.client.get(url), "Your subscription is paused")
        self.deliver(4, ref=False, status="expired", name="subscription_expired")
        self.assertContains(self.client.get(url), "Your paid subscription has ended")
        self.assertNotContains(self.client.get(url), "Free is active")

    def test_missed_renewal_does_not_offer_a_second_subscription(self):
        self.deliver(1)
        Subscription.objects.update(current_period_end=self.now - timedelta(minutes=1))
        self.assertEqual(plan_for(self.user), "free")
        self.assertEqual(start_or_resume_checkout(self.user, "researcher")[0], "renewal_pending")
        self.assertContains(self.client.get("/account/billing/status/"), "Renewal confirmation needed")
        self.assertFalse(CheckoutSession.objects.filter(status="pending").exists())

    def test_provider_events_and_subscriptions_have_independent_namespaces(self):
        BillingEvent.objects.create(provider="paddle", event_id="1", event_type="subscription.activated")
        self.assertEqual(self.deliver(1).status_code, 200)
        self.assertEqual(BillingEvent.objects.filter(event_id="1").count(), 2)
        second = get_user_model().objects.create_user(username="other@example.test")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Subscription.objects.create(user=second, provider="lemonsqueezy", subscription_id="sub_new")
        Subscription.objects.create(user=second, provider="paddle", subscription_id="sub_new")
