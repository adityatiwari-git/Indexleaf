"""Tests for Phase A SaaS auth (email verification, password reset) and private S3/R2 storage."""
import io
import re
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import SuspiciousOperation
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from .models import UserVerification
from .storage import S3DocumentStorage
from .tests import EMAIL, PASS, register, submit, token


def extract_link(body, prefix):
    match = re.search(rf"https?://[^/\s]+({re.escape(prefix)}[^\s]+)", body)
    assert match, f"Expected link starting with {prefix} in:\n{body}"
    return match.group(1)


class EmailVerificationAndResetTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()
        self.client = Client(enforce_csrf_checks=True)

    def test_local_register_sends_verification_link_and_confirms_once(self):
        self.assertRedirects(register(self.client, EMAIL), "/")
        self.assertFalse(self.client.get("/api/session/").json()["emailVerified"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [EMAIL])
        verify_path = extract_link(mail.outbox[0].body, "/verify-email/")

        # First open verifies the account.
        response = self.client.get(verify_path)
        self.assertContains(response, "Your email is verified")
        self.assertTrue(self.client.get("/api/session/").json()["emailVerified"])

        # Reusing the same link fails because the token hash includes email_verified.
        reused = self.client.get(verify_path)
        self.assertEqual(reused.status_code, 400)

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_hosted_verification_blocks_login_until_confirmed(self):
        response = register(self.client, EMAIL)
        self.assertContains(response, "Verify your email address")
        self.assertIsNone(self.client.get("/api/session/").json()["id"])

        # Unverified login is refused with a resend option.
        blocked = submit(self.client, "/login/", username=EMAIL, password=PASS)
        self.assertContains(blocked, "Please verify your email address")
        self.assertContains(blocked, "Resend verification email")
        self.assertIsNone(self.client.get("/api/session/").json()["id"])

        # Verify via emailed link, then login succeeds.
        verify_path = extract_link(mail.outbox[0].body, "/verify-email/")
        self.assertContains(self.client.get(verify_path), "Your email is verified")
        self.assertRedirects(submit(self.client, "/login/", username=EMAIL, password=PASS), "/")
        self.assertTrue(UserVerification.objects.get(user__email=EMAIL).email_verified)

    def test_resend_verification_returns_neutral_message_for_unknown_email(self):
        response = submit(self.client, "/verify-email/resend/", email="nobody@example.test")
        self.assertContains(response, "Verification email sent if needed")
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset_is_neutral_and_invalidates_link_after_use(self):
        register(self.client, EMAIL)
        self.client.post("/logout/", HTTP_X_CSRFTOKEN=token(self.client, "/"))
        mail.outbox.clear()

        # Unknown email gives the exact same redirect & sends no email.
        unknown = submit(self.client, "/password-reset/", email="missing@example.test")
        self.assertRedirects(unknown, "/password-reset/done/")
        self.assertEqual(len(mail.outbox), 0)

        # Known email receives a reset link.
        known = submit(self.client, "/password-reset/", email=EMAIL.upper())
        self.assertRedirects(known, "/password-reset/done/")
        self.assertEqual(len(mail.outbox), 1)
        reset_path = extract_link(mail.outbox[0].body, "/password-reset/")

        new_pass = "fresh research bench 9921"
        csrf = token(self.client, reset_path)
        done = self.client.post(reset_path, {"new_password1": new_pass, "new_password2": new_pass}, HTTP_X_CSRFTOKEN=csrf)
        self.assertRedirects(done, "/password-reset/complete/")

        # Reusing the link fails after password change.
        self.assertEqual(self.client.get(reset_path).status_code, 400)

        # Old password fails; new password signs in.
        self.assertContains(submit(self.client, "/login/", username=EMAIL, password=PASS), "incorrect")
        self.assertRedirects(submit(self.client, "/login/", username=EMAIL, password=new_pass), "/")
        self.assertTrue(get_user_model().objects.get(username=EMAIL).check_password(new_pass))


class _FakeClientError(Exception):
    def __init__(self, code="NoSuchKey", status=404):
        super().__init__(code)
        self.response = {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}


class _FakeS3Client:
    def __init__(self):
        self.objects = {}
        self.last_content_type = None

    def put_object(self, *, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = bytes(Body)
        self.last_content_type = ContentType

    def get_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _FakeClientError()
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def head_object(self, *, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise _FakeClientError("404", 404)
        return {"ContentLength": len(self.objects[(Bucket, Key)])}

    def delete_object(self, *, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


class S3DocumentStorageTests(TestCase):
    def test_private_round_trip_and_path_traversal_rejection(self):
        fake = _FakeS3Client()
        store = S3DocumentStorage(client=fake, bucket="indexleaf-test", prefix="pdfs")
        name = "12/paper-abc.pdf"
        self.assertFalse(store.exists(name))

        saved = store.save(name, ContentFile(b"%PDF-1.7 sample"))
        self.assertEqual(saved, name)
        self.assertEqual(fake.last_content_type, "application/pdf")
        self.assertTrue(store.exists(name))
        self.assertEqual(store.size(name), len(b"%PDF-1.7 sample"))
        with store.open(name, "rb") as handle:
            self.assertEqual(handle.read(), b"%PDF-1.7 sample")

        # Never expose public URLs.
        with self.assertRaises(NotImplementedError):
            store.url(name)

        # Reject unsafe paths.
        for bad in ("../secret.pdf", "/leading.pdf", "a\\b.pdf", "a/../../b.pdf", ""):
            with self.assertRaises(SuspiciousOperation):
                store.exists(bad)

        # Delete and verify FileNotFoundError on missing open/size.
        store.delete(name)
        self.assertFalse(store.exists(name))
        with self.assertRaises(FileNotFoundError):
            store.open(name, "rb")
        with self.assertRaises(FileNotFoundError):
            store.size(name)


class AccountRecoveryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)

    @override_settings(REQUIRE_EMAIL_VERIFICATION=True)
    def test_failed_delivery_preserves_account_and_resend_confirms_it(self):
        with patch("backend.accounts.send_mail", side_effect=OSError("offline")):
            response = register(self.client)
            self.assertContains(response, "Your account was created")
            self.assertContains(response, "/verify-email/resend/")
            self.assertEqual(get_user_model().objects.filter(username=EMAIL).count(), 1)
            self.assertIsNone(self.client.get("/api/session/").json()["id"])
            self.assertEqual(submit(self.client, "/verify-email/resend/", email=EMAIL).status_code, 200)
            self.assertEqual(submit(self.client, "/password-reset/", email=EMAIL).status_code, 302)
        submit(self.client, "/verify-email/resend/", email=EMAIL)
        self.assertContains(self.client.get(extract_link(mail.outbox[-1].body, "/verify-email/")), "Your email is verified")

    @override_settings(REQUIRE_EMAIL_VERIFICATION=False)
    def test_zero_deliveries_do_not_block_local_login(self):
        with patch("backend.accounts.send_mail", return_value=0):
            self.assertContains(register(self.client), "Resend verification email")
        self.assertEqual(self.client.get("/api/session/").json()["id"], get_user_model().objects.get(username=EMAIL).pk)

    @override_settings(REGISTRATION_OPEN=False, SIGNUP_CODE="")
    def test_closed_signup_does_not_affect_login(self):
        self.assertEqual(self.client.get("/register/").status_code, 403)
        self.assertEqual(self.client.post("/register/").status_code, 403)
        self.assertEqual(self.client.get("/login/").status_code, 200)

    @override_settings(REGISTRATION_OPEN=True, SIGNUP_CODE="")
    def test_public_signup_without_invitation(self):
        self.assertNotContains(self.client.get("/register/"), "Preview invitation code")
        self.assertEqual(register(self.client).status_code, 302)
