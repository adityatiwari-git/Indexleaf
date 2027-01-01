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

    def test_public_example_search_and_mobile_guide(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(self.live_server_url + "/compare-research-papers/")
        page.click("#quick-demo")
        expect(page.locator("#quick-papers article")).to_have_count(2)
        expect(page.locator("#quick-papers article").first).to_contain_text("Page 2")
        expect(page.locator("#quick-papers article").last).to_contain_text("Page 1")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.fill("#quick-term", "rain")
        page.press("#quick-term", "Enter")
        expect(page.locator("#quick-papers article").first).to_contain_text("No exact matches")
        expect(page.locator("#quick-papers article").last.locator("mark")).to_have_text("rain")
        page.click("#quick-clear")
        expect(page.locator("#quick-desk")).to_be_hidden()
        page.goto(self.live_server_url + "/research-paper-analysis/")
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assertEqual(self.errors, [])

    def test_welcome_pdf_drop_picker_and_csv_are_local(self):
        page = self.page
        requests = []
        page.on("request", lambda req: requests.append((req.method, req.url)))
        page.goto(self.live_server_url + "/welcome/")
        page.wait_for_selector("#quick-files:enabled")
        first, second = [settings.BASE_DIR / "examples" / f"Field-{letter}.pdf" for letter in "AB"]
        with page.expect_file_chooser() as chooser:
            page.locator("#quick-files").click()
        chooser.value.set_files({"name": "Field A", "mimeType": "application/pdf", "buffer": first.read_bytes()})
        expect(page.locator("#quick-papers h3")).to_have_count(1)
        note = page.get_by_label("Paper A Findings")
        note.fill("Own private note")
        page.set_input_files("#quick-files", {"name": "empty.pdf", "mimeType": "application/pdf", "buffer": b""})
        expect(page.locator("#quick-message")).to_contain_text("PDF is empty")
        data = page.evaluate_handle("""bytes => {
            const transfer = new DataTransfer()
            transfer.items.add(new File([new Uint8Array(bytes)], 'Field-B.pdf', {type:'application/pdf'}))
            return transfer
        }""", list(second.read_bytes()))
        page.dispatch_event("#quick", "drop", {"dataTransfer": data})
        expect(page.locator("#quick-papers h3")).to_have_count(2)
        expect(note).to_have_value("Own private note")
        page.fill("#quick-term", "canopy")
        page.press("#quick-term", "Enter")
        expect(page.locator("#quick-papers mark")).to_have_count(3)
        with page.expect_download() as result:
            page.click("#quick-export")
        self.assertIn("Own private note", result.value.path().read_text(encoding="utf-8"))
        self.assertFalse(any(method != "GET" or "/api/" in url or "canopy" in url
                             or not url.startswith(self.live_server_url + "/") for method, url in requests), requests)
        page.reload()
        expect(page.locator("#quick-desk")).to_be_hidden()
        self.assertEqual(self.errors, [])

    def test_guest_import_on_mobile_without_native_uuid(self):
        page = self.page
        page.set_viewport_size({"width": 390, "height": 844})
        page.add_init_script("Object.defineProperty(crypto, 'randomUUID', {value: undefined})")
        page.goto(self.live_server_url + "/?guest=1")
        self.click("add")
        with page.expect_file_chooser() as chooser:
            page.locator("#files").click()
        chooser.value.set_files(settings.BASE_DIR / "examples" / "Field-A.pdf")
        expect(page.locator(".paper")).to_have_count(1)
        page.reload()
        expect(page.locator(".paper")).to_have_count(1)
        self.assertEqual(self.errors, [])
