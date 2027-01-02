"""Backend tests for review workspace ownership, optimistic locking, PRISMA counts, backup restore, and Pro report."""
import json
from unittest.mock import patch
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import Client, TestCase
from . import discovery, reviews
from .models import Library, Paper, Review
from .plans import PRO_GROUP
from .tests import register, token


def sample_review(key="rev-11111111-1111-4111-8111-111111111111", title="Demo Review"):
    # Exact 12 -> 2 dupes -> 10 -> 3 excl -> 7 -> 1 unavail -> 6 -> 2 excl -> 4 reports / 3 studies.
    records = []
    for i in range(12):
        records.append({
            "id": f"rec-{i}", "paperId": None, "title": f"Record {i}",
            "authors": "Author A", "year": "2023", "journal": "Mock J",
            "doi": f"10.9999/t.{i}", "pmid": "", "openalex": "", "source": "DB",
            "searchIds": ["srch-1"], "duplicateOf": None, "otherRemoved": False,
            "taDecision": "", "retrievalStatus": "", "ftDecision": "", "ftReason": "",
            "ftNote": "", "screenNotes": "", "reviewFlag": "", "studyId": None,
        })
    records[1]["duplicateOf"] = "rec-0"
    records[4]["duplicateOf"] = "rec-2"
    for i in (0, 2, 3, 5, 6, 10, 11):
        records[i]["taDecision"] = "include"
    for i in (7, 8, 9):
        records[i]["taDecision"] = "exclude"
    records[10]["retrievalStatus"] = "unavailable"
    for i in (0, 2, 3, 5, 6, 11):
        records[i]["retrievalStatus"] = "retrieved"
    for i in (0, 2, 3, 5):
        records[i]["ftDecision"] = "include"
    records[6]["ftDecision"] = "exclude"
    records[6]["ftReason"] = "Wrong outcome"
    records[11]["ftDecision"] = "exclude"
    records[11]["ftReason"] = "Insufficient detail or protocol only"
    records[2]["studyId"] = "std-1"
    records[3]["studyId"] = "std-1"
    return {
        "id": key, "title": title, "question": "Do reminders work?", "isExample": False,
        "searches": [{"id": "srch-1", "source": "DB", "query": "reminders", "at": "2026-11-15T09:00:00Z",
                      "totalFound": 12, "displayedCount": 12, "importedCount": 12, "partial": False}],
        "occurrences": [{"id": "occ-1", "searchId": "srch-1", "recordId": "rec-0", "source": "DB", "title": "Record 0"}],
        "records": records,
        "studies": [{"id": "std-1", "label": "Shared cohort"}],
        "decisionHistory": [],
        "evidence": {"rec-0": {"sourceType": "abstract", "excerpt": "Sample excerpt", "fields": {"design": "RCT", "method": "Email", "outcome": "Completion"}}},
        "customFields": [],
        "hiddenColumns": [],
    }


class ReviewApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = Client(enforce_csrf_checks=True)
        self.b = Client(enforce_csrf_checks=True)
        self.guest = Client(enforce_csrf_checks=True)
        register(self.a, "reader-a@example.test")
        register(self.b, "reader-b@example.test")

    def post_json(self, client, url, payload, method="post"):
        csrf = token(client, "/")
        fn = getattr(client, method)
        return fn(url, data=json.dumps(payload), content_type="application/json", HTTP_X_CSRFTOKEN=csrf)

    def test_guest_cannot_access_reviews_api(self):
        self.assertEqual(self.guest.get("/api/reviews/").status_code, 403)
        self.assertEqual(self.guest.post("/api/reviews/", data="{}", content_type="application/json").status_code, 403)

    def test_create_read_update_conflict_and_delete_preserves_library_papers(self):
        self.assertEqual(self.a.get("/api/reviews/").status_code, 200)
        shelf = Library.objects.get(owner__email="reader-a@example.test")
        Paper.objects.create(library=shelf, key="11111111-1111-4111-8111-111111111111",
                             details={"id": "11111111-1111-4111-8111-111111111111", "title": "Kept"})
        rv = sample_review()
        res = self.post_json(self.a, "/api/reviews/", {"review": rv})
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["revision"], 1)

        # Account B cannot read, update, or delete Account A's review.
        self.assertEqual(self.b.get(f"/api/reviews/{rv['id']}/").status_code, 404)
        self.assertEqual(self.post_json(self.b, f"/api/reviews/{rv['id']}/", {"review": rv, "revision": 1}, "put").status_code, 404)

        # Stale revision returns 409 without overwriting.
        stale = self.post_json(self.a, f"/api/reviews/{rv['id']}/", {"review": {**rv, "title": "Stale"}, "revision": 0}, "put")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.a.get(f"/api/reviews/{rv['id']}/").json()["review"]["title"], "Demo Review")

        # Deleting the review leaves Library papers intact.
        self.assertEqual(self.post_json(self.a, f"/api/reviews/{rv['id']}/", {"revision": 1}, "delete").status_code, 200)
        self.assertEqual(Paper.objects.filter(library=shelf).count(), 1)

    def test_malformed_records_fail_before_saving_or_restoring(self):
        rv = sample_review()
        for invalid in ({"notes": "bad\x00text"}, {"records": [None]}, {"records": [{"id": "1"}, {"id": "1"}]},
                        {"records": [{"id": "1", "beforeMerge": {"searchIds": [{}]}}]},
                        {"studies": ["cohort"]}, {"evidence": {"rec-0": {"fields": []}}},
                        {"records": [{"id": "1", "taDecision": "exclude", "ftDecision": "include"}]},
                        {"records": [{"id": "2", "taDecision": "include", "ftDecision": "exclude"}]},
                        {"records": [{"id": "3", "retrievalStatus": "unavailable",
                                      "taDecision": "include", "ftDecision": "include"}]}):
            with self.subTest(invalid=invalid):
                data = {**rv, **invalid}
                self.assertEqual(self.post_json(self.a, "/api/reviews/", {"review": data}).status_code, 400)
                backup = {"format": reviews.BACKUP_FORMAT, "review": data}
                self.assertEqual(self.post_json(self.a, "/api/reviews/restore/", backup).status_code, 400)
        self.assertEqual(self.post_json(self.a, "/api/reviews/", []).status_code, 400)
        self.assertEqual(self.a.get("/api/reviews/").json(), {"reviews": []})

    def test_stale_delete_and_stale_report_protect_other_tab_edits(self):
        rv = sample_review()
        url = f"/api/reviews/{rv['id']}/"
        self.post_json(self.a, "/api/reviews/", {"review": rv})
        Group.objects.create(name=PRO_GROUP).user_set.add(Library.objects.get().owner)
        self.assertEqual(self.post_json(self.a, url, {"review": {**rv, "title": "New"}, "revision": 1},
                                        "put").json()["revision"], 2)
        self.assertEqual(self.post_json(self.a, url, {}, "delete").status_code, 400)
        self.assertEqual(self.post_json(self.a, url, {"revision": 1}, "delete").status_code, 409)
        self.assertEqual(self.post_json(self.a, url + "report/", {"revision": 1}).status_code, 409)
        self.assertEqual(self.a.get(url).json()["review"]["title"], "New")

    def test_report_keeps_pico_sources_and_additional_evidence(self):
        rv = sample_review()
        rv.update(questionMode="structured", structured={"population": "Grad students"},
                  customFields=[{"key": "custom_support", "label": "Funding source"}])
        rv["evidence"]["rec-0"].update(sourceType="pdf",
            fields={"custom_support": "A < B", "metric": "Completion time"})
        self.post_json(self.a, "/api/reviews/", {"review": rv})
        Group.objects.create(name=PRO_GROUP).user_set.add(Library.objects.get().owner)
        report = self.post_json(self.a, f"/api/reviews/{rv['id']}/report/", {"revision": 1})
        for value in ("Grad students", "PDF (page unspecified)", "Funding source", "A &lt; B",
                      "Completion time", "Shared cohort"):
            self.assertContains(report, value)
        self.assertNotContains(report, "no billing active")

    def test_restore_remaps_keep_both_decisions_and_pending_retrieval(self):
        rv = sample_review()
        rv["dismissedPairs"] = ["rec-0|rec-6"]
        rv["records"][0].update(retrievalStatus="sought", ftDecision="")
        restored = self.post_json(self.a, "/api/reviews/restore/",
                                  {"format": reviews.BACKUP_FORMAT, "review": rv}).json()["review"]
        self.assertEqual(restored["dismissedPairs"], [
            "|".join(sorted(restored["records"][i]["id"] for i in (0, 6)))])
        self.assertEqual(self.a.get("/api/reviews/").json()["reviews"][0]["flow"]["ftPending"], 1)

    def test_prisma_flow_reconciliation_and_pro_report_permission(self):
        rv = sample_review()
        flow = reviews.compute_flow(rv)
        self.assertEqual(flow["identified"], 12)
        self.assertEqual(flow["duplicatesRemoved"], 2)
        self.assertEqual(flow["screenedTotal"], 10)
        self.assertEqual(flow["taScreenedDecided"], 10)
        self.assertEqual(flow["taExcluded"], 3)
        self.assertEqual(flow["reportsSought"], 7)
        self.assertEqual(flow["reportsUnavailable"], 1)
        self.assertEqual(flow["ftAssessed"], 6)
        self.assertEqual(flow["ftScreenedDecided"], 6)
        self.assertEqual(flow["ftExcluded"], 2)
        self.assertEqual(flow["includedReports"], 4)
        self.assertEqual(flow["includedStudies"], 3)
        self.assertFalse(flow["isDraft"])

        self.post_json(self.a, "/api/reviews/", {"review": rv})
        # Free account cannot download Pro report.
        self.assertEqual(self.post_json(self.a, f"/api/reviews/{rv['id']}/report/", {}).status_code, 403)

        # Upgrade Account A to Pro preview group and verify printable HTML report escapes content.
        group, _ = Group.objects.get_or_create(name=PRO_GROUP)
        shelf = Library.objects.get(owner__email="reader-a@example.test")
        shelf.owner.groups.add(group)
        report = self.post_json(self.a, f"/api/reviews/{rv['id']}/report/", {})
        self.assertEqual(report.status_code, 200)
        body = report.content.decode("utf-8")
        self.assertIn("PRISMA 2020", body)
        self.assertIn("4 reports representing 3 distinct studies", body)
        self.assertIn("10 decided, 0 awaiting screening/unsure", body)
        self.assertIn("6 decided, 0 awaiting decision/unsure", body)

    def test_restore_backup_remaps_ids_and_clears_foreign_paper_links(self):
        rv = sample_review()
        rv["records"][0]["paperId"] = "foreign-paper-id"
        rv["records"][0]["beforeMerge"] = {
            "paperId": "foreign-source", "searchIds": ["srch-1"], "missing": ["doi", "abstract"],
            "hasPdf": False, "pageCount": 0,
        }
        rv["decisionHistory"] = [{
            "id": "hist-old-1",
            "recordId": "rec-2",
            "stage": "ft",
            "from": "include",
            "to": "exclude",
            "reason": "Wrong outcome",
            "prevState": {"studyId": "std-1", "duplicateOf": "rec-1", "ftDecision": "include", "retrievalStatus": "retrieved", "ftNote": "Keep note"},
            "at": "2026-11-15T10:00:00Z",
        }]
        res = self.post_json(self.b, "/api/reviews/restore/", {"format": "Indexleaf-Review-1", "review": rv})
        self.assertEqual(res.status_code, 201)
        restored = res.json()["review"]
        self.assertNotEqual(restored["id"], rv["id"])
        self.assertTrue(all(r["paperId"] is None for r in restored["records"]))
        original = restored["records"][0]["beforeMerge"]
        self.assertIsNone(original["paperId"])
        self.assertEqual(original["searchIds"], [restored["searches"][0]["id"]])
        new_study_id = restored["studies"][0]["id"]
        restored_hist = restored["decisionHistory"][0]
        self.assertNotEqual(restored_hist["id"], "hist-old-1")
        self.assertEqual(restored_hist["prevState"]["studyId"], new_study_id)
        self.assertEqual(restored_hist["prevState"]["ftNote"], "Keep note")
        self.assertNotEqual(restored_hist["prevState"]["duplicateOf"], "rec-1")
        self.assertEqual(restored["evidence"][restored["records"][0]["id"]]["excerpt"], "Sample excerpt")
        flow = reviews.compute_flow(restored)
        self.assertEqual(flow["includedReports"], 4)
        self.assertEqual(flow["includedStudies"], 3)
        self.assertEqual(flow["duplicatesRemoved"], 2)
        self.assertEqual(Review.objects.filter(library__owner__email="reader-b@example.test").count(), 1)

    @patch("backend.discovery.fetch")
    def test_search_with_meta_reports_provider_total_and_partial_flag(self, fetch):
        fetch.return_value = json.dumps({
            "meta": {"count": 420},
            "results": [{"title": "One result", "id": "https://openalex.org/W1"}],
        })
        result = discovery.search_with_meta("openalex", "library")
        self.assertEqual(result["total"], 420)
        self.assertTrue(result["partial"])
        self.assertEqual(len(result["papers"]), 1)


class ReviewCompletionTests(TestCase):
    def test_coverage_recomputed_for_old_backups_and_zero_eligible_studies(self):
        self.assertTrue(reviews.compute_flow({"records": []})["isDraft"])
        run = {"totalFound": 10, "displayedCount": 10, "importedCount": 1, "partial": False}
        review = {"records": [{"id": "one", "taDecision": "exclude"}], "searches": [run]}
        partial = reviews.compute_flow(review)
        self.assertTrue(partial["isDraft"])
        self.assertTrue(partial["warnings"])
        run.update(totalFound=1, displayedCount=1)
        self.assertFalse(reviews.compute_flow(review)["isDraft"])
        run["totalFound"] = None
        self.assertTrue(reviews.compute_flow(review)["isDraft"])
