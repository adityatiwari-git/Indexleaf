"""Optional Chromium regression checks. Run: python run.py test backend.browser_smoke"""
import io
import json
import os
import tempfile
from zipfile import ZipFile

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import LiveServerTestCase, override_settings
from playwright.sync_api import expect, sync_playwright

from .plans import PRO_GROUP


@override_settings(STATIC_URL="/static/", MEDIA_URL="/test-media/")
class ResearchWorkflow(LiveServerTestCase):
    host = "127.0.0.1"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=directory.name))
        self.email = "browser@example.test"
        self.password = "Test reading desk 5042"
        user = get_user_model().objects.create_user(username=self.email, email=self.email, password=self.password)
        user.groups.add(Group.objects.create(name=PRO_GROUP))
        engine = self.enterContext(sync_playwright())
        browser = engine.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None)
        self.addCleanup(browser.close)
        self.page = browser.new_page(accept_downloads=True)
        self.page.set_default_timeout(10000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def click(self, action, item=None):
        target = f'button[data-do="{action}"]'
        if item:
            target += f'[data-id="{item}"]'
        self.page.locator(target).first.click()

    def download(self, action):
        with self.page.expect_download() as download:
            self.click(action)
        return download.value.path().read_bytes()

    def test_guest_pico_draft_on_mobile(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.live_server_url)
        page.locator("#topbar [data-do=menu]").click()
        self.click("nav", "reviews")
        self.click("load-demo-guest")
        page.fill('[name="inclusion"]', "Keep this new criterion")
        page.select_option("#rev-q-mode", "structured")
        page.fill('[name="pico_outcome"]', "Completion")
        page.select_option("#rev-q-mode", "plain")
        page.select_option("#rev-q-mode", "structured")
        expect(page.locator('[name="inclusion"]')).to_have_value("Keep this new criterion")
        expect(page.locator('[name="pico_outcome"]')).to_have_value("Completion")
        self.click("rev-tab", "screening")
        expect(page.locator('[name="inclusion"]')).to_have_value("Keep this new criterion")
        page.select_option("#rev-q-mode", "plain")
        page.click("#rev-setup-form .primary")
        page.select_option("#rev-q-mode", "structured")
        expect(page.locator('[name="pico_outcome"]')).to_have_value("Completion")
        page.click('#rev-setup-form [type="reset"]')
        expect(page.locator("#rev-pico")).to_be_hidden()
        self.click("rev-tab", "screening")
        expect(page.locator("#rev-filter")).to_be_visible()
        self.assertEqual(self.errors, [])

    def test_signed_in_pdf_comparison_review_and_archive(self):
        page = self.page
        page.goto(self.live_server_url + "/login/")
        page.fill('[name="username"]', self.email)
        page.fill('[name="password"]', self.password)
        page.click('button[type="submit"]')
        page.wait_for_selector("#search")
        self.click("add")
        page.set_input_files("#files", [settings.BASE_DIR / "examples" / f"Field-{letter}.pdf" for letter in "AB"])
        expect(page.locator(".paper")).to_have_count(2, timeout=20000)
        self.click("open")
        self.click("notes")
        page.fill('#notes-form [name="notes"]', "Verified observation")
        page.click("#notes-form .primary")
        expect(page.locator("dialog")).not_to_be_visible()
        self.click("export")
        self.assertEqual(self.download("bib").count(b"@"), 2)
        self.click("nav", "compare")
        for item in page.locator("[data-pick]").all():
            item.check()
        self.click("make-table")
        page.locator("#find-text input").fill("canopy")
        page.locator("#find-text input").press("Enter")
        expect(page.locator(".matrix")).to_contain_text("Page")
        self.click("save-project")
        page.fill('#project-form [name="name"]', "Canopy comparison")
        page.click("#project-form .primary")
        expect(page.locator("dialog")).not_to_be_visible()
        self.assertIn(b"Verified observation", self.download("report"))
        self.click("nav", "reviews")
        self.click("rev-demo")
        self.click("rev-tab", "evidence")
        page.locator('[data-rev-col="metric"]').check()
        page.locator('[data-ev-field="metric"]').first.fill("Measured outcome")
        page.locator('[data-ev-field="metric"]').first.press("Tab")
        self.click("rev-tab", "report")
        expect(page.locator(".rev-diagram")).to_be_visible()
        self.assertIn(b"Measured outcome", self.download("rev-report-pro"))
        self.assertEqual(json.loads(self.download("export"))["format"], "Indexleaf-Review-1")
        self.click("rev-back")
        self.click("rev-open")
        self.click("rev-tab", "evidence")
        expect(page.locator('[data-ev-field="metric"]').first).to_have_value("Measured outcome")
        page.goto(self.live_server_url + "/account/")
        with page.expect_download() as result:
            page.click('form[action="/account/export/"] button')
        with ZipFile(io.BytesIO(result.value.path().read_bytes())) as archive:
            manifest = json.loads(archive.read("library.json"))
            self.assertEqual(len(manifest["pdfIds"]), 2)
            self.assertEqual(len(manifest["reviewIds"]), 1)
            self.assertEqual(manifest["settings"]["projects"][0]["phrase"], "canopy")
        self.assertEqual(self.errors, [])
