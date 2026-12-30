"""Exercise real CSRF checks, session transitions and library ownership."""
import json
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.utils import timezone

PASS = "practice archives 8145"
EMAIL = "reader@example.test"
KEY = str(uuid4())


def token(client, page):
    response = client.get(page)
    return re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', response.content.decode())[1]


def submit(client, page, **data):
    return client.post(page, data, HTTP_X_CSRFTOKEN=token(client, page))


def register(client, email=EMAIL, password=PASS):
    return submit(client, "/register/", username=email, password1=password, password2=password)


def paper(title):
    return {"id": KEY, "title": title, "status": "Unread", "added": 1,
            "notes": "Private field notes", "pages": ["First page", "Second page"]}


def change(client, revision=0, uploads=None, **changes):
    data = {"changes": json.dumps({"revision": revision, **changes}), **(uploads or {})}
    return client.post(
        "/api/library/", data, HTTP_X_CSRFTOKEN=token(client, "/"))


def pdf():
    content = (settings.BASE_DIR / "examples" / "Field-A.pdf").read_bytes()
    return SimpleUploadedFile("Field-A.pdf", content, "application/pdf")


class Accounts(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client(enforce_csrf_checks=True)

    def test_sign_up_signs_in_and_hashes_password(self):
        self.assertRedirects(register(self.client, EMAIL.upper()), "/")
        user = get_user_model().objects.get(username=EMAIL)
        self.assertEqual(user.email, EMAIL)
        self.assertNotEqual(user.password, PASS)
        self.assertTrue(user.check_password(PASS))
        self.assertEqual(self.client.get("/api/session/").json()["id"], user.pk)
        self.assertTrue(self.client.cookies[settings.SESSION_COOKIE_NAME]["httponly"])

    def test_duplicate_email_and_short_password(self):
        self.assertContains(register(self.client, password="tiny"), "too short")
        register(self.client)
        other = Client(enforce_csrf_checks=True)
        self.assertContains(register(other, EMAIL.upper()), "registered")
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertIsNone(other.get("/api/session/").json()["id"])

    def test_register_password_confirmation(self):
        response = submit(self.client, "/register/", username=EMAIL, password1=PASS, password2="wrong")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(get_user_model().objects.exists())

    def test_login_logout_and_revoked_cookie(self):
        register(self.client)
        previous = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        self.assertEqual(self.client.post("/logout/").status_code, 403)
        self.assertRedirects(self.client.post("/logout/", HTTP_X_CSRFTOKEN=token(self.client, "/")), "/")
        old = Client()
        old.cookies[settings.SESSION_COOKIE_NAME] = previous
        self.assertEqual(old.get("/api/library/").status_code, 403)
        self.assertContains(submit(self.client, "/login/", username=EMAIL, password="wrong"), "incorrect")
        self.assertRedirects(submit(self.client, "/login/", username=EMAIL.upper(), password=PASS), "/")

    def test_expired_session_returns_to_guest(self):
        register(self.client)
        Session.objects.update(expire_date=timezone.now())
        self.assertEqual(self.client.get("/api/library/").status_code, 403)
        self.assertContains(self.client.get("/"), 'data-user-id=""')
        self.assertIsNone(self.client.get("/api/session/").json()["id"])

    def test_guests_have_no_access_to_account_data(self):
        self.assertContains(self.client.get("/"), 'data-user-id=""')
        for path in ["/api/library/", f"/api/documents/{KEY}/"]:
            self.assertEqual(self.client.get(path).status_code, 403)
        for path in ["/data/indexleaf.sqlite3", "/data/session.key", "/documents/", "/js/"]:
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_csrf_for_anonymous_and_signed_in_writes(self):
        for path in ["/login/", "/register/"]:
            self.assertEqual(self.client.post(path).status_code, 403)
        register(self.client)
        self.assertEqual(self.client.post("/api/library/").status_code, 403)

    def test_rate_limit(self):
        for i in range(12):
            self.assertEqual(submit(self.client, "/login/", username="bad").status_code, 200)
        self.assertEqual(submit(self.client, "/login/", username="bad").status_code, 429)


class Libraries(TestCase):
    def setUp(self):
        cache.clear()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.media = override_settings(MEDIA_ROOT=self.directory.name)
        self.media.enable()
        self.addCleanup(self.media.disable)
        self.a = Client(enforce_csrf_checks=True)
        self.b = Client(enforce_csrf_checks=True)
        register(self.a)
        register(self.b, "another@example.test")
        self.url = "/api/documents/" + KEY + "/"

    def test_different_accounts_can_use_the_same_key_without_sharing(self):
        self.assertEqual(change(self.a, papers=[paper("A")], uploads={KEY: pdf()}).status_code, 200)
        self.assertEqual(self.b.get("/api/library/").json()["papers"], [])
        self.assertEqual(self.b.get(self.url).status_code, 404)
        self.assertEqual(change(self.b, papers=[paper("B")]).status_code, 200)
        self.assertEqual(change(self.b, 1, remove=[KEY]).status_code, 200)
        self.assertEqual(self.a.get("/api/library/").json()["papers"][0]["title"], "A")
        self.assertEqual(self.b.get(self.url).status_code, 404)
        response = self.a.get(self.url)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), pdf().read())
        self.assertTrue(response.closed)

    def test_edit_preserves_attachment_and_delete_cleans_up(self):
        change(self.a, papers=[paper("First")], uploads={KEY: pdf()})
        change(self.a, 1, papers=[paper("Edited")])
        self.assertTrue(self.a.get("/api/library/").json()["papers"][0]["pdf"])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(change(self.a, 2, remove=[KEY]).status_code, 200)
        self.assertEqual(self.a.get(self.url).status_code, 404)
        self.assertEqual(list(Path(self.directory.name).rglob("*.pdf")), [])

    def test_replacing_pdf_removes_only_the_previous_file(self):
        change(self.a, papers=[paper("First")], uploads={KEY: pdf()})
        content = (settings.BASE_DIR / "examples" / "Field-B.pdf").read_bytes()
        replacement = SimpleUploadedFile("Field-B.pdf", content, "application/pdf")
        with self.captureOnCommitCallbacks(execute=True):
            result = change(self.a, 1, papers=[paper("Second")], uploads={KEY: replacement})
            self.assertEqual(result.status_code, 200)
        self.assertEqual(len(list(Path(self.directory.name).rglob("*.pdf"))), 1)
        response = self.a.get(self.url)
        self.assertEqual(b"".join(response.streaming_content), content)
        self.assertTrue(response.closed)

    def test_an_open_tab_cannot_load_a_different_account(self):
        old_id = self.a.get("/api/session/").json()["id"]
        change(self.b, papers=[paper("Second library")], uploads={KEY: pdf()})
        for url in ["/api/library/", self.url]:
            self.assertEqual(self.b.get(url, HTTP_X_INDEXLEAF_USER=str(old_id)).status_code, 403)

    def test_stale_revision_is_rejected(self):
        self.assertEqual(change(self.a, papers=[paper("Original")]).status_code, 200)
        self.assertEqual(change(self.a, papers=[paper("Stale")]).status_code, 409)
        self.assertEqual(self.a.get("/api/library/").json()["papers"][0]["title"], "Original")

    def test_invalid_upload_and_duplicate_keys_leave_no_partial_data(self):
        bad = SimpleUploadedFile("bad.pdf", b"plain text")
        self.assertEqual(change(self.a, papers=[paper("Bad")], uploads={KEY: bad}).status_code, 400)
        self.assertEqual(change(self.a, papers=[paper("X"), paper("Y")]).status_code, 400)
        self.assertEqual(self.a.get("/api/library/").json()["revision"], 0)

    def test_settings_never_cross_accounts(self):
        prefs = {"sample": False, "view": "list", "myFolders": ["Thesis"], "sampleFolders": [], "ignored": []}
        self.assertEqual(change(self.a, settings=prefs).status_code, 200)
        self.assertEqual(self.a.get("/api/library/").json()["settings"], prefs)
        self.assertEqual(self.b.get("/api/library/").json()["settings"], {})

    def test_sample_ids_and_untrusted_paper_fields(self):
        bad = dict(paper("Invalid"), id='"><img>')
        self.assertEqual(change(self.a, papers=[bad]).status_code, 400)
        sample = dict(paper("Sample"), id="example-1", sample=True, pdf=True)
        self.assertEqual(change(self.a, papers=[sample]).status_code, 200)
        self.assertFalse(self.a.get("/api/library/").json()["papers"][0]["pdf"])
