"""Tests for Phase B SaaS pages, account export/deletion, and signed billing webhooks."""
import io
import json
from datetime import timedelta
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from .billing import compute_signature
from .models import BillingEvent, CheckoutSession, Library, Paper, PendingDocumentDeletion, Review, Subscription, UnmatchedBillingEvent
from .plans import PLANS, plan_for
from .tests import EMAIL, KEY, PASS, change, paper, pdf, register, token


class PublicPagesTests(TestCase):
    def test_public_welcome_pricing_and_legal_pages_render(self):
        c = Client()
        self.assertContains(c.get("/welcome/"), "Drop your research papers")
        pricing = c.get("/pricing/")
        self.assertContains(pricing, str(PLANS["free"]["papers"]))
        self.assertContains(pricing, str(PLANS["starter"]["papers"]))
        self.assertContains(pricing, str(PLANS["pro"]["papers"]))
        self.assertContains(pricing, str(PLANS["researcher"]["papers"]))
        self.assertContains(pricing, "₹19")
        self.assertContains(pricing, "₹79")
        self.assertContains(pricing, "₹149")
        self.assertContains(c.get("/terms/"), "Draft template")
        self.assertContains(c.get("/privacy/"), "Draft template")


class AccountSettingsExportDeleteTests(TransactionTestCase):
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

        with zipfile.ZipFile(io.BytesIO(b"".join(res.streaming_content))) as zf:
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
        ok = self.a.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=csrf)
        self.assertContains(ok, "Your account has been deleted")
        self.assertFalse(get_user_model().objects.filter(username=EMAIL).exists())
        self.assertEqual(list(Path(self.dir.name).rglob("*.pdf")), [])
        self.assertIsNone(self.a.get("/api/session/").json()["id"])

        # Account B is completely untouched.
        self.assertEqual(self.b.get("/api/library/").json()["papers"][0]["title"], "Keep me")


    def export(self):
        response = self.a.post("/account/export/", HTTP_X_CSRFTOKEN=token(self.a, "/account/"))
        self.assertEqual(response.status_code, 200)
        return b"".join(response.streaming_content)

    def restore(self, content):
        return self.b.post("/account/restore/", {"archive": SimpleUploadedFile("account.zip", content)},
                           HTTP_X_CSRFTOKEN=token(self.b, "/account/"))

    def test_round_trip_pdf_text_notes_comparison_and_review_links(self):
        other = dict(paper("Second"), id=str(uuid4()))
        project = {"id": str(uuid4()), "name": "Pair", "paperIds": [KEY, other["id"]], "phrase": "lens"}
        prefs = {"view": "grid", "sample": False, "ignored": [], "sampleFolders": [], "myFolders": ["Notes"],
                 "projects": [project]}
        r = change(self.a, papers=[paper("First"), other], uploads={KEY: pdf()}, settings=prefs)
        self.assertEqual(r.status_code, 200)
        review_id = f"rev-{uuid4()}"
        data = {"id": review_id, "title": "Review", "records": [{"id": "record", "paperId": KEY, "studyId": "s"}],
                "studies": [{"id": "s"}], "evidence": {"record": {"fields": {"sample": "52"}}}}
        Review.objects.create(library=Library.objects.get(owner__username=EMAIL), key=review_id, title="Review", data=data)
        content = self.export()
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            self.assertEqual(z.read(f"pdfs/{KEY}.pdf"), pdf().read())
            self.assertEqual(json.loads(z.read("library.json"))["format"], "Indexleaf-1")
        self.assertContains(self.restore(content), "Library restored")
        shelf = Library.objects.get(owner__username="other@example.test")
        self.assertEqual(shelf.preferences, prefs)
        record = shelf.papers.get(key=KEY)
        self.assertEqual(record.details["notes"], paper("First")["notes"])
        self.assertEqual(record.details["pages"], paper("First")["pages"])
        with record.document.open() as stored:
            self.assertEqual(stored.read(), pdf().read())
        self.assertEqual(shelf.reviews.get(key=review_id).data, data)
        self.assertEqual(self.restore(content).status_code, 400)
        self.assertEqual(shelf.papers.count(), 2)

    @override_settings(STORAGES={"default": {"BACKEND": "backend.storage.DatabaseStorage"}})
    def test_database_backed_document_survives_restore_and_source_deletion(self):
        change(self.a, papers=[paper("Stored")], uploads={KEY: pdf()})
        self.assertContains(self.restore(self.export()), "Library restored")
        response = self.a.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=token(self.a, "/account/"))
        self.assertEqual(response.status_code, 200)
        with Paper.objects.get(key=KEY).document.open() as stored:
            self.assertEqual(stored.read(), pdf().read())
        self.assertFalse(PendingDocumentDeletion.objects.exists())

    def test_corrupt_second_file_rolls_back_database_and_first_file(self):
        other = dict(paper("Second"), id=str(uuid4()))
        change(self.a, papers=[paper("First"), other], uploads={KEY: pdf(), other["id"]: pdf()})
        archive = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.export())) as src, zipfile.ZipFile(archive, "w") as dst:
            for name in src.namelist():
                dst.writestr(name, b"invalid" if other["id"] in name else src.read(name))
        before = set(Path(self.dir.name).rglob("*.pdf"))
        self.assertEqual(self.restore(archive.getvalue()).status_code, 400)
        self.assertFalse(Paper.objects.filter(library__owner__username="other@example.test").exists())
        self.assertEqual(before, set(Path(self.dir.name).rglob("*.pdf")))
        self.assertEqual(self.restore(b"not a ZIP").status_code, 400)

    def test_restore_preserves_comparisons_with_trashed_and_erased_papers(self):
        trash = dict(paper("Trashed"), id=str(uuid4()))
        erased = dict(paper("Erased"), id=str(uuid4()))
        project = {"id": str(uuid4()), "name": "Archive",
                   "paperIds": [KEY, trash["id"], erased["id"]], "phrase": "sample"}
        prefs = {"view": "grid", "sample": False, "ignored": [], "sampleFolders": [],
                 "myFolders": [], "projects": [project]}
        self.assertEqual(change(self.a, papers=[paper("Keep"), trash, erased], settings=prefs).status_code, 200)
        self.assertEqual(change(self.a, 1, papers=[dict(trash, trashed=True)], remove=[erased["id"]]).status_code, 200)
        self.assertContains(self.restore(self.export()), "Library restored")
        data = self.b.get("/api/library/").json()
        self.assertEqual(data["settings"]["projects"], [project])
        self.assertEqual({p["id"]: p["trashed"] for p in data["papers"]}, {KEY: False, trash["id"]: True})

    def test_rolled_back_upload_is_queued_when_external_delete_fails(self):
        bad_project = {"id": str(uuid4()), "name": "Missing", "paperIds": [KEY, str(uuid4())], "phrase": ""}
        prefs = {"view": "grid", "sample": False, "ignored": [], "sampleFolders": [],
                 "myFolders": [], "projects": [bad_project]}
        with patch.object(default_storage, "delete", side_effect=OSError("offline")):
            result = change(self.a, papers=[paper("First")], uploads={KEY: pdf()}, settings=prefs)
        self.assertEqual(result.status_code, 400)
        self.assertFalse(Paper.objects.filter(key=KEY).exists())
        pending = PendingDocumentDeletion.objects.get()
        self.assertTrue(default_storage.exists(pending.name))
        call_command("retry_pdf_deletions", stdout=io.StringIO())
        self.assertFalse(default_storage.exists(pending.name))

    def test_unavailable_attachment_does_not_offer_partial_backup(self):
        change(self.a, papers=[paper("First")], uploads={KEY: pdf()})
        with patch.object(default_storage, "open", side_effect=OSError("unavailable")):
            r = self.a.post("/account/export/", HTTP_X_CSRFTOKEN=token(self.a, "/account/"))
        self.assertContains(r, "Backup incomplete", status_code=503)
        self.assertFalse(r.has_header("Content-Disposition"))

    def test_storage_failure_is_persisted_and_can_be_retried(self):
        change(self.a, papers=[paper("First")], uploads={KEY: pdf()})
        key = Paper.objects.get(key=KEY).document.name
        with patch.object(default_storage, "delete", side_effect=OSError("offline")):
            r = self.a.post("/account/delete/", {"password": PASS}, HTTP_X_CSRFTOKEN=token(self.a, "/account/"))
        self.assertContains(r, "pending removal", status_code=202)
        self.assertTrue(default_storage.exists(key))
        self.assertTrue(PendingDocumentDeletion.objects.filter(pk=key).exists())
        call_command("retry_pdf_deletions", stdout=io.StringIO())
        self.assertFalse(default_storage.exists(key))
        self.assertFalse(PendingDocumentDeletion.objects.exists())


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

    @override_settings(BILLING_WEBHOOK_SECRET="whsec_test_secret_123456", BILLING_PROVIDER="custom")
    def test_webhook_verifies_signature_is_idempotent_and_updates_plan(self):
        # Missing or bad signature is rejected with 403.
        raw = json.dumps({"event_id": "evt_1", "event_type": "subscription.activated", "user_email": EMAIL}).encode()
        self.assertEqual(self.client.post("/api/billing/webhook/", data=raw, content_type="application/json").status_code, 403)
        self.assertEqual(self._signed_post({"event_id": "evt_1", "event_type": "subscription.activated", "user_email": EMAIL}, secret="wrong").status_code, 403)
        self.assertEqual(plan_for(self.user), "free")

        # Valid activation via server-created CheckoutSession upgrades user to Pro.
        session = CheckoutSession.objects.create(
            reference="ilc_phase_b_1", user=self.user, provider="paddle", plan="pro",
            status="pending", expires_at=timezone.now() + timedelta(minutes=30),
        )
        activate = {
            "event_id": "evt_activate_1",
            "event_type": "subscription.activated",
            "provider": "paddle",
            "account_ref": session.reference,
            "user_email": EMAIL,
            "customer_id": "ctm_123",
            "subscription_id": "sub_123",
            "plan": "pro",
            "current_period_end": (timezone.now() + timedelta(days=30)).isoformat(),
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

        # Cancellation matches the linked subscription ID even without account_ref.
        cancel = {
            "event_id": "evt_cancel_1",
            "event_type": "subscription.canceled",
            "provider": "paddle",
            "subscription_id": "sub_123",
            "user_email": EMAIL,
        }
        r3 = self._signed_post(cancel)
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(plan_for(self.user), "free")
        self.assertEqual(Subscription.objects.get(user=self.user).status, "canceled")

        # First purchase without a checkout reference is recorded safely without creating or upgrading an account.
        unknown = {"event_id": "evt_unknown_1", "event_type": "subscription.activated", "user_email": "ghost@example.test"}
        r4 = self._signed_post(unknown)
        self.assertEqual(r4.status_code, 200)
        self.assertEqual(r4.json().get("ignored"), "missing_checkout_ref")
        self.assertTrue(UnmatchedBillingEvent.objects.filter(event_id="evt_unknown_1", reason="missing_checkout_ref").exists())
        self.assertFalse(get_user_model().objects.filter(username="ghost@example.test").exists())
