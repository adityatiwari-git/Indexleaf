"""Exercise more than one client and the optional database-backed PDF store."""
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.db import OperationalError
from django.test import Client, TestCase, override_settings

from .models import Paper, StoredDocument
from .tests import KEY, PASS, change, paper, pdf, submit


class SessionUpdates(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="reader@example.test")
        self.first = Client(enforce_csrf_checks=True)
        self.second = Client(enforce_csrf_checks=True)
        self.first.force_login(self.user)
        self.second.force_login(self.user)

    def test_two_sessions_detect_a_change_and_reject_stale_writes(self):
        before = self.second.get("/api/session/").json()
        self.assertEqual(before, {"id": self.user.pk, "plan": "free", "revision": 0, "emailVerified": False})
        change(self.first, papers=[paper("Garden study")])
        check = self.second.get("/api/session/")
        self.assertEqual(check.json()["revision"], 1)
        self.assertIn("no-store", check["Cache-Control"])
        self.assertEqual(change(self.second, 0, papers=[paper("Old edit")]).status_code, 409)
        latest = self.second.get("/api/library/").json()
        self.assertEqual(latest["papers"][0]["title"], "Garden study")
        updated = dict(latest["papers"][0], notes="Second reviewer")
        self.assertEqual(change(self.second, latest["revision"], papers=[updated]).status_code, 200)
        self.assertEqual(self.first.get("/api/session/").json()["revision"], 2)
        self.assertEqual(self.first.get("/api/library/").json()["papers"][0]["notes"], "Second reviewer")
        self.assertEqual(Client().get("/api/session/").json(), {"id": None})

    def test_health_check_does_not_disclose_database_errors(self):
        self.assertEqual(self.first.get("/healthz/").json(), {"ready": True})
        with patch("backend.urls.Library.objects.exists", side_effect=OperationalError("private")):
            failed = self.first.get("/healthz/")
        self.assertEqual(failed.status_code, 503)
        self.assertEqual(failed.json(), {"ready": False})


@override_settings(HOSTED=True, STORAGES={"default": {"BACKEND": "backend.storage.DatabaseStorage"}})
class PrivateFiles(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="storage@example.test")
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)
        self.path = f"/api/documents/{KEY}/"

    def test_fresh_session_and_empty_disk_can_read_saved_pdf(self):
        saved = change(self.client, papers=[paper("First")], uploads={KEY: pdf()})
        self.assertEqual(saved.status_code, 200)
        name = Paper.objects.get().document.name
        self.assertTrue(default_storage.exists(name))
        self.assertEqual(default_storage.size(name), pdf().size)
        with TemporaryDirectory() as empty, self.settings(MEDIA_ROOT=empty):
            other = Client()
            self.assertEqual(other.get(self.path).status_code, 403)
            other.force_login(get_user_model().objects.create_user(username="stranger@example.test"))
            self.assertEqual(other.get(self.path).status_code, 404)
            other.force_login(self.user)
            response = other.get(self.path)
            self.assertEqual(b"".join(response.streaming_content), pdf().read())
        self.assertEqual(change(self.client, 1, remove=[KEY]).status_code, 200)
        self.assertFalse(StoredDocument.objects.exists())

    def test_database_rollback_leaves_no_orphan_pdf(self):
        bad_project = {"id": KEY, "name": "Review", "paperIds": [KEY, "00000000-0000-0000-0000-000000000001"], "phrase": ""}
        prefs = {"sample": False, "view": "grid", "sampleFolders": [], "myFolders": [],
                 "ignored": [], "projects": [bad_project]}
        result = change(self.client, papers=[paper("First")], uploads={KEY: pdf()}, settings=prefs)
        self.assertEqual(result.status_code, 400)
        self.assertFalse(StoredDocument.objects.exists())
        self.assertFalse(Paper.objects.exists())

    @override_settings(SIGNUP_CODE="sample-invitation-for-tests")
    def test_invitation_is_only_used_for_preview_registration(self):
        cache.clear()
        new = Client(enforce_csrf_checks=True)
        fields = {"username": "student@example.test", "password1": PASS, "password2": PASS}
        failed = submit(new, "/register/", **fields, invitation="wrong")
        self.assertContains(failed, "Check the preview invitation")
        self.assertIsNone(new.get("/api/session/").json()["id"])
        self.assertRedirects(submit(new, "/register/", **fields, invitation="sample-invitation-for-tests"), "/")
        self.assertNotContains(new.get("/"), "sample-invitation-for-tests")
