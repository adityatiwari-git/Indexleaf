"""Search engines should see the public guides and never the private library."""
from xml.etree.ElementTree import fromstring
from django.test import TestCase, override_settings


@override_settings(ALLOWED_HOSTS=["testserver"], HOSTED=True, REGISTRATION_OPEN=True,
                   POLICY_APPROVED=True, SIGNUP_CODE="")
class PublicSearchTests(TestCase):
    def test_sitemap_links_match_canonical_html_without_tracking_parameters(self):
        robots = self.client.get("/robots.txt")
        self.assertContains(robots, "Sitemap: https://testserver/sitemap.xml")
        result = self.client.get("/sitemap.xml")
        self.assertEqual(result["Content-Type"], "application/xml")
        paths = ("welcome", "compare-research-papers", "research-paper-analysis", "pricing",
                 "about", "contact", "terms", "privacy", "refunds")
        urls = [node.text for node in fromstring(result.content).findall("{*}url/{*}loc")]
        self.assertCountEqual(urls, [f"https://testserver/{path}/" for path in paths])
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(f"/{path}/?utm_source=instagram")
                self.assertNotIn("X-Robots-Tag", response)
                self.assertContains(response, '<meta name="description"')
                self.assertContains(response, f'<link rel="canonical" href="https://testserver/{path}/">')

    def test_previews_and_sandboxes_stay_out_of_search(self):
        for case in ({"HOSTED": False}, {"SIGNUP_CODE": "invitation-code"},
                     {"REGISTRATION_OPEN": False}, {"POLICY_APPROVED": False},
                     {"BILLING_PROVIDER": "razorpay", "RAZORPAY_MODE": "test"}):
            with self.subTest(case=case), override_settings(**case):
                self.assertNotContains(self.client.get("/robots.txt"), "Sitemap:")
                self.assertNotContains(self.client.get("/sitemap.xml"), "<loc>")
                page = self.client.get("/compare-research-papers/")
                self.assertEqual(page["X-Robots-Tag"], "noindex")
                self.assertNotContains(page, 'rel="canonical"')

    def test_private_endpoints_and_guest_workspace_are_excluded(self):
        for path in ("/?guest=1", "/api/session/", "/api/library/", "/login/", "/password-reset/",
                     "/healthz/", "/account/", "/account/billing/status/", "/does-not-exist/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path)["X-Robots-Tag"], "noindex")

    def test_examples_and_download_are_specific_public_resources(self):
        for name in ("Field-A", "Field-B"):
            response = self.client.get(f"/examples/{name}.pdf")
            self.assertEqual(response["Content-Type"], "application/pdf")
            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF-"))
            self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.assertEqual(self.client.get("/examples/Field-C.pdf").status_code, 404)
        csv = self.client.get("/downloads/comparison-matrix.csv")
        self.assertIn(b"Research question", b"".join(csv.streaming_content))
