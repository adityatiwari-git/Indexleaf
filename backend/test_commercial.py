"""Commercial regressions. Mock only the network, exercise DB transactions and signed HTTP events."""
from datetime import timedelta
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from . import razorpay
from .accounts import client_address
from .billing import compute_signature, expire_stale_checkouts
from .models import CheckoutSession, Subscription, UserVerification
from .plans import plan_for
from .tests import EMAIL, PASS

START = "/account/billing/checkout/"
STATUS = "/account/billing/status/"
STOP = "/account/billing/stop/"
CANCEL = "/account/billing/cancel/"
RESUME = "/account/billing/resume/"
WEBHOOK = "/api/billing/webhook/"
PLAN = {"id": "plan_Pro1", "period": "daily", "interval": 30, "item": {"currency": "INR", "amount": 7900}}
KEY = "sub_Reference001"


@override_settings(BILLING_PROVIDER="razorpay", BILLING_WEBHOOK_SECRET="hook-for-tests",
                   RAZORPAY_KEY_ID="rzp_test_fixture", RAZORPAY_KEY_SECRET="secret-for-tests",
                   RAZORPAY_CHECKOUT=True, RAZORPAY_PLANS={"pro": PLAN["id"]})
class CheckoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        UserVerification.objects.create(user=cls.user, email_verified=True)

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user)
        self.gateway = self.enterContext(patch("backend.razorpay.api", side_effect=self.reply))
        self.end = int((timezone.now() + timedelta(days=30)).timestamp())
        self.counter = 0

    def reply(self, method, path, data=None):
        if path == "plans/" + PLAN["id"]:
            return PLAN
        if path == "subscriptions":
            self.assertEqual(method, "POST")
            self.upstream = {**data, "id": KEY, "status": "created", "short_url": "https://rzp.io/rzp/demo1"}
            return self.upstream
        if path == "subscriptions/" + KEY:
            return self.upstream
        if path == "subscriptions/" + KEY + "/cancel":
            return {"id": KEY, "status": "active" if data["cancel_at_cycle_end"] else "cancelled"}
        self.fail("Unexpected gateway request")

    def start(self):
        response = self.client.post(START, {"plan": "pro", "amount": "1"})
        self.assertEqual(response.url, "https://rzp.io/rzp/demo1")
        self.session = CheckoutSession.objects.get()
        self.assertEqual(self.session.subscription_id, KEY)
        self.assertEqual(self.upstream["notes"], {"account_ref": self.session.reference, "plan": "pro"})
        self.assertEqual(self.upstream["total_count"], 12)
        self.assertEqual(self.upstream["expire_by"], int(self.session.expires_at.timestamp()))

    def event(self, kind="charged", *, amount=7900, key=KEY, plan=PLAN["id"], status="active", ref=False,
              stamp=None, end=None, valid=True, eid=None):
        self.counter += 1
        sub = {"id": key, "status": status, "plan_id": plan, "quantity": 1,
               "current_end": self.end if end is None else end}
        if ref:
            sub["notes"] = self.upstream["notes"]
        payload = {"subscription": {"entity": sub}}
        if amount is not None:
            payload["payment"] = {"entity": {"id": "pay_invoice", "status": "captured", "amount": amount,
                                              "currency": "INR"}}
        body = json.dumps({"event": "subscription." + kind,
                           "created_at": stamp or int(timezone.now().timestamp()) + self.counter,
                           "payload": payload}).encode()
        return self.client.post(WEBHOOK, data=body, content_type="application/json",
                                HTTP_X_RAZORPAY_EVENT_ID=eid or str(self.counter),
                                HTTP_X_RAZORPAY_SIGNATURE=compute_signature("hook-for-tests", body) if valid else "bad")

    def test_checkout_resume_repeat_and_confirmed_remote_close(self):
        self.start()
        self.assertContains(self.client.get("/pricing/"), "Test checkout only")
        self.assertNotContains(self.client.get("/pricing/"), "US$")
        self.assertEqual(self.client.post(START, {"plan": "pro"}).url, STATUS + "?attempt=" + self.session.reference)
        self.assertEqual(self.gateway.call_count, 2)
        self.assertEqual(plan_for(self.user), "free")
        form = {"attempt": self.session.reference}
        self.assertEqual(self.client.post(RESUME, form).url, self.upstream["short_url"])
        self.client.post(CANCEL, form)
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "canceled")
        self.assertEqual(self.gateway.call_args.args[-1], {"cancel_at_cycle_end": False})

    def test_unverified_user_and_cross_account_requests(self):
        other = get_user_model().objects.create_user(username="other@example.test")
        visitor = Client()
        visitor.force_login(other)
        self.assertEqual(visitor.post(START, {"plan": "pro"}).url, "/verify-email/resend/")
        self.gateway.assert_not_called()
        self.start()
        self.event()
        self.gateway.reset_mock()
        for path in [RESUME, CANCEL, STOP]:
            visitor.post(path, {"attempt": self.session.reference, "confirm": "yes", "subscription": KEY})
        self.gateway.assert_not_called()
        self.assertEqual(plan_for(other), "free")

    def test_wrong_price_wrong_frequency_and_unconfigured_tier_fail_closed(self):
        self.client.post(START, {"plan": "researcher"})
        self.gateway.assert_not_called()
        for wrong in ({"interval": 1}, {"period": "monthly"}, {"item": {"amount": 19, "currency": "INR"}}):
            self.gateway.side_effect = None
            self.gateway.return_value = {**PLAN, **wrong}
            self.client.post(START, {"plan": "pro"})
        self.assertEqual(CheckoutSession.objects.filter(status="failed").count(), 3)
        self.assertTrue(all(c.args[0] == "GET" for c in self.gateway.call_args_list))

    def test_rejected_link_or_uncertain_creation_does_not_open_another_checkout(self):
        self.gateway.side_effect = [PLAN, razorpay.GatewayError()]
        self.client.post(START, {"plan": "pro"})
        self.assertEqual(CheckoutSession.objects.get().status, "review")
        self.client.post(START, {"plan": "pro"})
        self.assertEqual(self.gateway.call_count, 2)
        with self.assertRaises(razorpay.GatewayError):
            razorpay._checkout_link({"short_url": "https://rzp.io.invalid/rzp/demo"}, CheckoutSession.objects.get())

    def test_no_access_until_captured_and_retries_are_safe(self):
        self.start()
        self.assertEqual(self.event(valid=False).status_code, 403)
        self.event("authenticated", amount=None, status="authenticated", ref=True)
        self.event("activated", amount=None)
        self.assertEqual(plan_for(self.user), "free")
        self.event("pending", amount=None, status="pending")
        self.client.post(START, {"plan": "pro"})
        self.assertEqual(self.gateway.call_count, 2)
        self.event(eid="charge")
        self.assertEqual(plan_for(self.user), "pro")
        self.assertTrue(self.event(eid="charge").json()["duplicate"])
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, "confirmed")

    def test_pause_and_resume_never_extend_paid_time(self):
        self.start()
        self.event()
        self.event("paused", status="paused", amount=None, end=self.end+9000)
        self.assertEqual(plan_for(self.user), "free")
        self.event("resumed", amount=None, end=self.end+9000)
        self.assertEqual(plan_for(self.user), "pro")
        self.assertEqual(int(Subscription.objects.get().current_period_end.timestamp()), self.end)

    def test_incorrect_amount_blocks_access_and_new_attempts(self):
        self.start()
        self.assertEqual(self.event(amount=1900).json()["ignored"], "unverified_charge")
        self.assertFalse(Subscription.objects.exists())
        self.assertEqual(CheckoutSession.objects.get().status, "review")

    def test_mismatched_plan_or_missing_period_never_grants_access(self):
        self.start()
        self.assertEqual(self.event(plan="plan_other").json()["ignored"], "plan_mismatch")
        self.assertEqual(plan_for(self.user), "free")

    def test_repurchase_is_distinct_and_can_be_cancelled_after_plan_rotation(self):
        Subscription.objects.create(user=self.user, provider="razorpay", status="canceled",
                                    subscription_id="sub_Previous", last_event_at=timezone.now())
        self.start()
        self.event("pending", amount=None, status="pending")
        self.assertEqual(Subscription.objects.get().subscription_id, KEY)
        with override_settings(RAZORPAY_PLANS={"pro": "plan_New"}):
            self.event("cancelled", amount=None, status="cancelled")
        self.assertEqual(Subscription.objects.get().status, "canceled")
        self.assertFalse(CheckoutSession.objects.filter(status="pending").exists())

    def test_missing_period_and_unauthorized_subscription_id(self):
        self.start()
        self.event(key="sub_Unknown")
        self.assertEqual(self.event(end=0).json()["ignored"], "invalid_period")
        self.assertEqual(plan_for(self.user), "free")

    def test_abandoned_reservation_needs_verification(self):
        session = CheckoutSession.objects.create(user=self.user, provider="razorpay", reference="ilc_reference",
                                                  expires_at=timezone.now()-timedelta(minutes=1))
        expire_stale_checkouts(self.user)
        session.refresh_from_db()
        self.assertEqual(session.status, "review")

    def test_final_charge_and_delayed_activation_preserve_last_paid_period(self):
        self.start()
        self.event("completed", status="completed")
        self.event("authenticated", status="authenticated", amount=None)
        self.assertEqual(plan_for(self.user), "pro")
        self.assertTrue(Subscription.objects.get().cancel_at_period_end)

    def test_stop_renewal_is_owner_scoped_and_deletion_cannot_orphan_payments(self):
        self.start()
        self.event()
        deleted = self.client.post("/account/delete/", {"password": PASS, "confirm_subscription_cancel": "yes"})
        self.assertEqual(deleted.status_code, 409)
        self.assertEqual(self.client.post(STOP, {"subscription": KEY}).status_code, 400)
        self.assertEqual(self.client.post(STOP, {"subscription": KEY, "confirm": "yes"}).url, STATUS)
        self.assertEqual(self.gateway.call_args.args[-1], {"cancel_at_cycle_end": True})
        self.event("updated", amount=None)
        self.assertTrue(Subscription.objects.get().cancel_at_period_end)
        self.assertEqual(plan_for(self.user), "pro")

    def test_pending_cancellation_timeout_does_not_release_checkout(self):
        self.start()
        self.gateway.side_effect = razorpay.GatewayError()
        self.assertEqual(self.client.post(CANCEL, {"attempt": self.session.reference}).status_code, 503)
        self.assertEqual(CheckoutSession.objects.get().status, "pending")


class PublicSetupTests(TestCase):
    @override_settings(HOSTED=True, REGISTRATION_OPEN=False)
    def test_public_home_and_private_guest_workspace_are_distinct(self):
        self.assertRedirects(self.client.get("/"), "/welcome/")
        self.assertContains(self.client.get("/?guest=1"), "library-access")
        self.assertNotContains(self.client.get("/welcome/"), 'href="/register/"')
        self.assertNotContains(self.client.get("/pricing/"), 'href="/register/"')

    @override_settings(TRUST_LOCAL_PROXY=True)
    def test_client_ip_from_single_local_proxy_only(self):
        factory = RequestFactory()
        forwarded = {"HTTP_X_FORWARDED_FOR": "192.0.2.17"}
        self.assertEqual(client_address(factory.get("/", **forwarded)), "192.0.2.17")
        self.assertEqual(client_address(factory.get("/", REMOTE_ADDR="192.0.2.1", **forwarded)), "192.0.2.1")
        self.assertEqual(client_address(factory.get("/", HTTP_X_FORWARDED_FOR="192.0.2.5, 192.0.2.1")), "127.0.0.1")
        with override_settings(TRUST_LOCAL_PROXY=False):
            self.assertEqual(client_address(factory.get("/", **forwarded)), "127.0.0.1")

    @override_settings(POLICY_APPROVED=True, OPERATOR_NAME="Test Operator", CONTACT_EMAIL="help@example.org")
    def test_operator_and_public_policy_pages(self):
        for path in ["/terms/", "/privacy/", "/contact/", "/about/", "/refunds/"]:
            page = self.client.get(path)
            self.assertContains(page, "help@example.org")
            self.assertContains(page, "Test Operator")
            self.assertNotContains(page, "Draft template")

    def test_local_defaults_never_pass_launch_check(self):
        with self.assertRaises(CommandError):
            call_command("launch_check", stdout=StringIO())
