"""One allowlist for public search results, canonical links and the sitemap."""
from xml.etree.ElementTree import Element, SubElement, tostring

from django.conf import settings
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.http import require_safe


PAGES = {
    "welcome": "Organise your research library, compare studies and keep track of evidence for a literature review. Try two PDFs in your browser without signing up.",
    "compare-papers": "Compare two research papers side by side for free. Find matching passages by page, record methods and limitations, and download your notes as CSV.",
    "paper-analysis": "Learn how to analyse a research paper with a worked example, page references and a downloadable comparison matrix for your literature review.",
    "pricing": "Compare Indexleaf library sizes, paper comparison limits, exports and plan prices.",
    "about": "Learn how Indexleaf helps readers organise citations, compare papers and review evidence.",
    "contact": "Contact Indexleaf support about your library, subscriptions or account.",
    "terms": "Read the terms for using Indexleaf and managing your account.",
    "privacy": "Learn where Indexleaf stores your PDFs and notes, how to export them and how to delete your account.",
    "refunds": "How to stop Indexleaf subscription renewals and request a refund.",
}


def published():
    return (settings.HOSTED and settings.POLICY_APPROVED and settings.REGISTRATION_OPEN
            and not settings.SIGNUP_CODE
            and not (settings.BILLING_PROVIDER == "razorpay" and settings.RAZORPAY_MODE == "test")
            and not (settings.BILLING_PROVIDER == "lemonsqueezy" and settings.LEMONSQUEEZY_TEST_MODE))


def absolute(name):
    # Hosted settings require a single, exact hostname. Never reflect the query string.
    return f"https://{settings.ALLOWED_HOSTS[0]}{reverse(name)}"


def metadata(request):
    name = request.resolver_match.url_name
    if name not in PAGES:
        return {}
    return {"description": PAGES[name], "canonical": absolute(name) if published() else ""}


def search_headers(get_response):
    def middleware(request):
        response = get_response(request)
        name = getattr(request.resolver_match, "url_name", None)
        public = name in PAGES or name in ("sitemap", "robots")
        if not public or not published() or response.status_code != 200:
            response["X-Robots-Tag"] = "noindex"
        return response
    return middleware


@require_safe
def sitemap(request):
    root = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    if published():
        for name in PAGES:
            SubElement(SubElement(root, "url"), "loc").text = absolute(name)
    return HttpResponse(tostring(root, encoding="utf-8", xml_declaration=True), content_type="application/xml")


@require_safe
def robots(request):
    # Allow crawlers to see noindex headers. Authentication protects actual records.
    content = "User-agent: *\nDisallow:\n"
    if published():
        content += f"Sitemap: {absolute('sitemap')}\n"
    return HttpResponse(content, content_type="text/plain")
