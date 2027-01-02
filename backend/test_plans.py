"""Check actual permissions through the HTTP endpoints, including unsupported UI actions."""
from io import StringIO
from uuid import uuid4
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext

from .models import Library, Paper
from .tests import change, paper, pdf, token


def new_papers(n):
    return [dict(paper(f"Paper {i}"), id=str(uuid4())) for i in range(n)]


def prefs(projects):
    return {"sample": False, "view": "grid", "sampleFolders": [], "myFolders": [],
            "ignored": [], "projects": projects}


def project(rows):
    return {"id": str(uuid4()), "name": "Ecology", "paperIds": [p["id"] for p in rows],
            "phrase": "second"}


class PlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(username="test@example.test", email="test@example.test")

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def set_plan(self, plan):
        call_command("setplan", self.user.email, plan, stdout=StringIO())

    def library(self):
        return self.client.get("/api/library/").json()

    def report(self, rows, phrase="second"):
        return self.client.post("/api/reports/comparison/",
                                {"paper": [p["id"] for p in rows], "phrase": phrase},
                                HTTP_X_CSRFTOKEN=token(self.client, "/"))

    def test_limits_and_group_membership_are_server_controlled(self):
        self.assertEqual(Client().get("/").context["access"]["current"], "guest")
        access = self.client.get("/").context["access"]
        self.assertEqual(access["current"], "free")
        self.assertEqual([(p["papers"], p["compare"]) for p in access["plans"].values()],
                         [(3, 2), (30, 4), (75, 6), (500, 20), (2000, 40)])
        self.set_plan("starter")
        self.assertEqual(self.client.get("/").context["access"]["current"], "starter")
        self.set_plan("pro")
        self.assertEqual(self.client.get("/").context["access"]["current"], "pro")
        self.set_plan("researcher")
        self.assertEqual(self.client.get("/").context["access"]["current"], "researcher")
        self.set_plan("free")
        self.assertEqual(self.client.get("/").context["access"]["current"], "free")

    def test_quota_is_atomic_ignores_samples_and_counts_trash(self):
        rows = new_papers(30)
        rows[0]["trashed"] = True
        sample = dict(paper("Practice"), id="example-0", sample=True)
        self.assertEqual(change(self.client, papers=[sample, *rows]).status_code, 200)
        failed = change(self.client, 1, papers=new_papers(2), remove=[rows[0]["id"]], plan="pro")
        self.assertEqual(failed.status_code, 400)
        self.assertEqual(failed.json()["code"], "paper_limit")
        self.assertEqual(len(self.library()["papers"]), 31)
        self.assertEqual(self.library()["revision"], 1)
        self.assertEqual(change(self.client, 1, papers=new_papers(1), remove=[rows[0]["id"]]).status_code, 200)

    def test_samples_cannot_be_used_as_personal_pdf_slots(self):
        item = dict(paper("Example"), sample=True, id="example-4")
        self.assertEqual(change(self.client, papers=[item], uploads={item["id"]: pdf()}).status_code, 400)
        self.assertEqual(change(self.client, papers=[dict(item, id="example-12")]).status_code, 400)

    def test_earlier_libraries_stay_readable_and_editable_after_downgrade(self):
        rows = new_papers(31)
        self.set_plan("pro")
        settings = prefs([project(rows[:5])])
        self.assertEqual(change(self.client, papers=rows, settings=settings).status_code, 200)
        self.set_plan("free")
        self.assertEqual(change(self.client, 1, papers=new_papers(1)).status_code, 400)
        rows[0]["notes"] = "Still editable"
        self.assertEqual(change(self.client, 1, papers=[rows[0]], settings=settings).status_code, 200)
        self.assertEqual(len(self.library()["papers"]), 31)
        self.assertEqual(self.library()["settings"], settings)
        self.assertEqual(change(self.client, 2, remove=[rows[0]["id"]]).status_code, 200)

    def test_pro_cap(self):
        self.set_plan("pro")
        rows = new_papers(500)
        self.assertEqual(change(self.client, papers=rows).status_code, 200)
        self.assertEqual(change(self.client, 1, papers=new_papers(1)).status_code, 400)
        self.assertEqual(len(self.library()["papers"]), 500)

    def test_researcher_bulk_import_and_collection_move(self):
        self.set_plan("researcher")
        rows = new_papers(2000)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(change(self.client, papers=rows).status_code, 200)
        writes = [q for q in queries if q["sql"].startswith('INSERT INTO "backend_paper"')]
        self.assertLessEqual(len(writes), 12)
        changed = [dict(row, folder="Selected") for row in rows[:250]]
        self.assertEqual(change(self.client, 1, papers=changed).status_code, 200)
        self.assertEqual(change(self.client, 1, papers=rows).status_code, 409)
        data = self.library()
        self.assertEqual(data["revision"], 2)
        self.assertEqual(len(data["papers"]), 2000)
        self.assertEqual(sum(p.get("folder") == "Selected" for p in data["papers"]), 250)

    def test_projects_validate_ownership_and_comparison_size(self):
        rows = new_papers(5)
        self.assertEqual(change(self.client, papers=rows).status_code, 200)
        for invalid in [rows, [rows[0]] * 2, new_papers(2), [rows[0]]]:
            self.assertEqual(change(self.client, 1, settings=prefs([project(invalid)])).status_code, 400)
        settings = prefs([project(rows[:4])])
        self.assertEqual(change(self.client, 1, settings=settings).status_code, 200)
        older = prefs([])
        del older["projects"]
        self.assertEqual(change(self.client, 2, settings=older).status_code, 200)
        self.assertEqual(self.library()["settings"], settings)
        self.assertEqual(change(self.client, 3, settings=prefs([])).status_code, 200)
        self.assertEqual(self.library()["settings"]["projects"], [])

    def test_comparison_report_checks_plan_before_reading(self):
        rows = new_papers(2)
        self.assertEqual(change(self.client, papers=rows).status_code, 200)
        self.assertEqual(self.report(rows).status_code, 403)
        self.assertEqual(Client().post("/api/reports/comparison/").status_code, 403)
        self.set_plan("pro")
        self.assertEqual(self.client.post("/api/reports/comparison/").status_code, 403)
        self.assertEqual(self.report([rows[0]]).status_code, 400)
        self.assertEqual(self.report([rows[0]] * 2).status_code, 400)
        self.assertEqual(self.report(new_papers(21)).status_code, 400)
        self.assertEqual(self.report(rows).status_code, 200)

    def test_report_only_uses_active_owned_papers(self):
        rows = new_papers(3)
        rows[2]["trashed"] = True
        self.set_plan("pro")
        change(self.client, papers=rows)
        other = get_user_model().objects.create_user(username="other@example.test")
        hidden = paper("Private title")
        Paper.objects.create(library=Library.objects.create(owner=other), key=hidden["id"],
                             details=dict(hidden, trashed=False))
        self.assertEqual(self.report([rows[0], hidden]).status_code, 404)
        self.assertEqual(self.report(rows).status_code, 404)

    def test_report_preserves_paper_order_escapes_notes_and_labels_matches(self):
        self.set_plan("pro")
        rows = new_papers(2)
        rows[0]["notes"] = "<script>doSomething()</script>"
        rows[1]["pages"] = []
        rows[1]["abstract"] = "A second visit"
        rows[1]["openalex"] = "W1000"
        change(self.client, papers=rows)
        response = self.report(rows[::-1])
        self.assertContains(response, "&lt;script&gt;")
        self.assertNotContains(response, "<script>")
        self.assertContains(response, "Page 2")
        self.assertContains(response, "Abstract")
        self.assertContains(response, "OpenAlex W1000")
        self.assertContains(response, "<mark>Second</mark>")
        self.assertLess(response.content.index(b"Paper 1"), response.content.index(b"Paper 0"))
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
