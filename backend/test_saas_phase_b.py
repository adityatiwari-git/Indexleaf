"""Tests for Phase B SaaS pages, account export/deletion, and signed billing webhooks."""
import io
import json
import tempfile
import zipfile
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from .billing import compute_signature
from .models import BillingEvent, Library, Paper, Review, Subscription
from .plans import PLANS, plan_for
from .tests import EMAIL, KEY, PASS, change, paper, pdf, register, token


class PublicPagesTests(TestCase):
    def test_public_welcome_pricing_and_legal_pages_render(self):
        c = Client()
        self.assertContains(c.get("/welcome/"), "Drop your research papers")
        pricing = c.get("/pricing/")
        self.assertContains(pricing, str(PLANS["free"]["papers"]))
        self.assertContains(pricing, str(PLANS["pro"]["papers"]))
        self.assertContains(pricing, "₹39")
        self.assertContains(c.get("/terms/"), "Draft template")
        self.assertContains(c.get("/privacy/"), "Draft template")


class AccountSettingsExportDeleteTests(TestCase):
    def setUp(self):
        cache.clear()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.media = override_settings(MEDIA_ROOT=self.dir.name)
        self.media.enable()
        self.addCleanup(self.media.disable)
        self.a = Client(enforce_csrf_checks=True)
        self.b = Client(enforce_csrf_checks=True)
        register(self.a, EMAIL)
        register(self.b, "other@example.test")

    def test_account_settings_requires_login(self):
        self.assertRedirects(Client().get("/account/"), "/login/?next=/account/")
        res = self.a.get("/account/")
        self.assertContains(res, EMAIL)
        self.assertContains(res, "Not verified yet")

    def test_full_account_export_zip_is_isolated_per_account(self):
        change(self.a, papers=[paper("Alpha paper")], uploads={KEY: pdf()})
        change(self.b, papers=[paper("Beta secret paper")])
        shelf_a = Library.objects.get(owner__email=EMAIL)
        Review.objects.create(
            library=shelf_a,
            key="rev-11111111-1111-4111-8111-111111111111",
            title="Alpha review",
            data={"id": "rev-11111111-1111-4111-8111-111111111111", "title": "Alpha review", "records": []},
        )
        csrf = token(self.a, "/account/")
        res = self.a.post("/account/export/", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "application/zip")

        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            names = set(zf.namelist())
            self.assertIn("library.json", names)
            self.assertIn("README.txt", names)
            self.assertIn("reviews/rev-11111111-1111-4111-8111-111111111111.json", names)
            lib = json.loads(zf.read("library.json"))
            self.assertEqual([p["title"] for p in lib["papers"]], ["Alpha paper"])
            rev = json.loads(zf.read("reviews/rev-11111111-1111-4111-8111-111111111111.json"))
            self.assertEqual(rev["format"], "Indexleaf-Review-1")
            self.assertEqual(rev["review"]["title"], "Alpha review")

    def test_account_delete_checks_password_cleans_pdfs_and_preserves_other_users(self):
        change(self.a, papers=[paper("Delete me")], uploads={KEY: pdf()})
        change(self.b, papers=[paper("Keep me")])
        csrf = token(self.a, "/account/")

        # Wrong password refuses deletion.
        bad = self.a.post("/account/delete/", {"password": "wrong password"}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(bad, "Incorrect password", status_code=400)
        self.assertTrue(get_user_model().objects.filter(username=EMAIL).exists())

        # Valid password deletes user, library, papers, and PDF file on commit.
        with self.captureOnCommitCallbacks(execute=True):
            ok = self.a.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(ok, "Your account has been deleted")
        self.assertFalse(get_user_model().objects.filter(username=EMAIL).exists())
        self.assertEqual(list(Path(self.dir.name).rglob("*.pdf")), [])
        self.assertIsNone(self.a.get("/api/session/").json()["id"])

        # Account B is completely untouched.
        self.assertEqual(self.b.get("/api/library/").json()["papers"][0]["title"], "Keep me")


class BillingWebhookTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASS)
        self.client = Client()

    def _signed_post(self, payload, secret="whsec_test_secret_123456"):
        raw = json.dumps(payload).encode("utf-8")
        sig = compute_signature(secret, raw)
        return self.client.post(
            "/api/billing/webhook/",
            data=raw,
            content_type="application/json",
            HTTP_X_INDEXLEAF_SIGNATURE=sig,
        )

    def test_webhook_rejects_when_unconfigured(self):
        res = self._signed_post({"event_id": "evt_0", "event_type": "subscription.activated", "user_email": EMAIL})
        self.assertEqual(res.status_code, 503)

    @override_settings(BILLING_WEBHOOK_SECRET="whsec_test_secret_123456", BILLING_PROVIDER="paddle")
    def test_webhook_verifies_signature_is_idempotent_and_updates_plan(self):
        # Missing or bad signature is rejected with 403.
        raw = json.dumps({"event_id": "evt_1", "event_type": "subscription.activated", "user_email": EMAIL}).encode()
        self.assertEqual(self.client.post("/api/billing/webhook/", data=raw, content_type="application/json").status_code, 403)
        self.assertEqual(self._signed_post({"event_id": "evt_1", "event_type": "subscription.activated", "user_email": EMAIL}, secret="wrong").status_code, 403)
        self.assertEqual(plan_for(self.user), "free")

        # Valid activation upgrades user to Pro.
        activate = {
            "event_id": "evt_activate_1",
            "event_type": "subscription.activated",
            "provider": "paddle",
            "user_email": EMAIL,
            "customer_id": "ctm_123",
            "subscription_id": "sub_123",
            "plan": "pro",
            "current_period_end": "2027-01-30T00:00:00Z",
        }
        r1 = self._signed_post(activate)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(plan_for(self.user), "pro")
        self.assertEqual(Subscription.objects.get(user=self.user).subscription_id, "sub_123")

        # Replaying the exact same event_id is a safe idempotent no-op.
        r2 = self._signed_post(activate)
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json().get("duplicate"))
        self.assertEqual(BillingEvent.objects.count(), 1)

        # Cancellation downgrades back to Free.
        cancel = {
            "event_id": "evt_cancel_1",
            "event_type": "subscription.canceled",
            "provider": "paddle",
            "user_email": EMAIL,
        }
        r3 = self._signed_post(cancel)
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(plan_for(self.user), "free")
        self.assertEqual(Subscription.objects.get(user=self.user).status, "canceled")

        # Unknown user event is acknowledged safely without creating an account.
        unknown = {"event_id": "evt_unknown_1", "event_type": "subscription.activated", "user_email": "ghost@example.test"}
        r4 = self._signed_post(unknown)
        self.assertEqual(r4.status_code, 200)
        self.assertEqual(r4.json().get("ignored"), "unknown_user")
        self.assertFalse(get_user_model().objects.filter(username="ghost@example.test").exists())
