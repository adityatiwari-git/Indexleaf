"""Small, fictional provider responses. The test suite makes no network requests."""
import json
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase

from . import discovery
from .models import Library
from .tests import change, token

ARTICLE = b"""<PubmedArticleSet>
<PubmedArticle>
  <MedlineCitation><PMID>82</PMID>
    <Article><ArticleTitle>Two <i>library</i> surveys</ArticleTitle>
      <Journal><Title>Reading</Title>
        <JournalIssue><PubDate><MedlineDate>2021 Summer</MedlineDate></PubDate></JournalIssue>
      </Journal>
      <AuthorList><Author><ForeName>Ana</ForeName><LastName>Roy</LastName></Author>
        <Author><CollectiveName>Survey Group</CollectiveName></Author></AuthorList>
      <Abstract><AbstractText Label="Aim">Count books.</AbstractText>
        <AbstractText Label="Results">A &amp; B.</AbstractText></Abstract>
    </Article>
  </MedlineCitation>
  <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1234/ABC</ArticleId></ArticleIdList></PubmedData>
</PubmedArticle>
<PubmedArticle>
  <MedlineCitation><PMID>81</PMID><Article><ArticleTitle>Public libraries</ArticleTitle></Article></MedlineCitation>
</PubmedArticle>
</PubmedArticleSet>"""

WORK = {
    "title": "Two library surveys", "publication_year": 2021,
    "id": "https://openalex.org/W1000", "doi": "https://doi.org/10.1234/abc",
    "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/82/"},
    "primary_location": {"source": {"display_name": "Reading"}},
    "authorships": [{"author": {"display_name": "Ana Roy"}}],
    "abstract_inverted_index": {"books": [1, 4], "and": [2], "Old": [0], "new": [3]},
}


class Providers(SimpleTestCase):
    @patch("backend.discovery.fetch")
    def test_pubmed_search_keeps_relevance_order_and_structured_fields(self, fetch):
        fetch.side_effect = [b'{"esearchresult":{"idlist":["81","82"]}}', ARTICLE]
        papers = discovery.search("pubmed", "library surveys")
        self.assertEqual([p["pmid"] for p in papers], ["81", "82"])
        self.assertEqual(fetch.call_args_list[0].args[2]["retmax"], 10)
        self.assertEqual(fetch.call_args.args[2]["id"], "81,82")
        self.assertEqual(papers[1], {
            "title": "Two library surveys", "journal": "Reading", "authors": "Ana Roy; Survey Group",
            "year": "2021", "doi": "10.1234/abc", "pmid": "82", "source": "PubMed",
            "abstract": "Aim: Count books.\n\nResults: A & B.",
        })

    @patch("backend.discovery.fetch")
    def test_no_pubmed_match_skips_second_call_and_pmid_skips_first(self, fetch):
        fetch.return_value = b'{"esearchresult":{"idlist":[]}}'
        self.assertEqual(discovery.search("pubmed", "no matches"), [])
        fetch.assert_called_once()
        fetch.return_value = ARTICLE
        self.assertEqual(discovery.search("pubmed", "PMID: 82")[0]["pmid"], "82")
        self.assertEqual(fetch.call_count, 2)

    @patch("backend.discovery.fetch")
    def test_crossref_title_search_strips_markup_and_ignores_untitled_records(self, fetch):
        record = {"title": ["A <i>reading</i> list"], "container-title": ["Our Library"],
                  "abstract": "<jats:p>One.</jats:p><jats:p>Two &amp; three.</jats:p>",
                  "published": {"date-parts": [[2019, 7]]}, "DOI": "10.1234/Test",
                  "author": [{"family": "Roy", "given": "Ana"}, {"name": "The Readers"}]}
        fetch.return_value = json.dumps({"message": {"items": [{}, record]}})
        self.assertEqual(discovery.search("crossref", "reading list"), [{
            "source": "Crossref", "title": "A reading list", "authors": "Ana Roy; The Readers",
            "year": "2019", "journal": "Our Library", "doi": "10.1234/test", "abstract": "One. Two & three.",
        }])
        self.assertEqual(fetch.call_args.args[2]["query.title"], "reading list")
        fetch.return_value = json.dumps({"message": record})
        discovery.search("crossref", "https://doi.org/10.1234/TesT")
        self.assertEqual(fetch.call_args.args[1], "https://api.crossref.org/works/10.1234/test")

    @patch("backend.discovery.fetch")
    def test_crossref_full_title_match_comes_before_partial_hits(self, fetch):
        titles = ["Comment on reading lists", "Reference lists", "Reading lists in schools", "Reading lists"]
        items = [{"title": [text]} for text in titles]
        fetch.return_value = json.dumps({"message": {"items": items}})
        papers = discovery.search("crossref", "reading lists")
        self.assertEqual([p["title"] for p in papers], [titles[3], titles[2], titles[0], titles[1]])

    @patch("backend.discovery.fetch")
    def test_openalex_reconstructs_words_and_preserves_links(self, fetch):
        fetch.return_value = json.dumps({"results": [WORK, {"title": "A second paper"}]})
        first, second = discovery.search("openalex", "reading")
        self.assertEqual(first["abstract"], "Old books and new books")
        self.assertEqual((first["pmid"], first["doi"], first["openalex"]), ("82", "10.1234/abc", "W1000"))
        self.assertEqual(second["abstract"], "")
        fetch.return_value = json.dumps(WORK)
        self.assertEqual(discovery.search("openalex", "W1000"), [first])
        self.assertEqual(discovery.search("openalex", "doi:10.1234/abc"), [first])
        self.assertTrue(fetch.call_args.args[1].endswith("/works/https://doi.org/10.1234/abc"))

    @patch("backend.discovery.fetch")
    def test_malformed_data_and_timeouts_never_echo_query_or_credentials(self, fetch):
        for failure, status in [(b"private", 502), (TimeoutError("private"), 503)]:
            fetch.side_effect = [failure]
            with self.assertRaises(discovery.SearchError) as exc:
                discovery.search("pubmed", "private")
            self.assertEqual(exc.exception.status, status)
            self.assertNotIn("private", str(exc.exception))

    @patch.dict("os.environ", {"INDEXLEAF_CONTACT_EMAIL": "operator@example.test",
                              "OPENALEX_API_KEY": "test-only", "NCBI_API_KEY": ""})
    @patch.dict(discovery.next_call, dict.fromkeys(discovery.SOURCES, 0))
    @patch("backend.discovery.build_opener")
    def test_only_the_selected_provider_receives_an_encoded_query(self, opener):
        send = opener.return_value.open
        send.return_value = BytesIO(b'{"results":[]}')
        term = "Reading & school?rows=99"
        self.assertEqual(discovery.search("openalex", term), [])
        request = send.call_args.args[0]
        self.assertEqual(request.host, "api.openalex.org")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["search"], [term])
        self.assertNotIn("test-only", request.full_url)
        self.assertEqual(request.get_header("Authorization"), "Bearer test-only")
        send.return_value = BytesIO(b'{"message":{"items":[]}}')
        discovery.search("crossref", "https://example.test/path")
        request = send.call_args.args[0]
        self.assertEqual(request.host, "api.crossref.org")
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["mailto"], ["operator@example.test"])

    @patch.dict(discovery.next_call, dict.fromkeys(discovery.SOURCES, 0))
    @patch("backend.discovery.build_opener")
    def test_rate_limit_honours_retry_after_and_bounds_response_size(self, opener):
        send = opener.return_value.open
        send.side_effect = [HTTPError("private", 429, "private", {"Retry-After": "45"}, None),
                            BytesIO(b"too large")]
        for _ in range(2):
            with self.assertRaises(discovery.SearchError) as exc:
                discovery.search("crossref", "example")
            self.assertEqual(exc.exception.status, 429)
        self.assertEqual(send.call_count, 1)
        with patch.object(discovery, "MAX_BYTES", 5), self.assertRaisesMessage(discovery.SearchError, "too large"):
            discovery.search("openalex", "example")


class OnlineSearch(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client = Client(enforce_csrf_checks=True)
        self.user = get_user_model().objects.create_user(username="reader@example.test")
        self.client.force_login(self.user)
        self.headers = {"HTTP_X_CSRFTOKEN": token(self.client, "/"), "HTTP_X_INDEXLEAF_USER": str(self.user.pk)}
        self.data = {"source": "openalex", "query": "Library surveys"}

    def post(self, data):
        return self.client.post("/api/search/", data, content_type="application/json", **self.headers)

    @patch("backend.discovery.search_with_meta")
    def test_guest_get_missing_csrf_stale_tab_and_invalid_queries_never_reach_service(self, search):
        self.assertEqual(Client().post("/api/search/", self.data).status_code, 403)
        self.assertEqual(self.client.get("/api/search/").status_code, 405)
        self.assertEqual(self.client.post("/api/search/", self.data, content_type="application/json").status_code, 403)
        for invalid in [{"source": "example.test"}, {"query": " "}, {"query": ["x"]}, {"query": "a"*241}]:
            self.assertEqual(self.post({**self.data, **invalid}).status_code, 400)
        self.headers["HTTP_X_INDEXLEAF_USER"] = "wrong"
        self.assertEqual(self.post(self.data).status_code, 403)
        search.assert_not_called()

    @patch("backend.discovery.fetch", return_value=json.dumps({"results": [WORK]}))
    def test_search_has_no_write_side_effect_and_import_uses_account_storage(self, fetch):
        response = self.client.post("/api/search/", "source=openalex&query=Library+surveys",
                                    content_type="application/x-www-form-urlencoded", **self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertFalse(Library.objects.exists())
        record = response.json()["papers"][0]
        record.update(id=str(uuid4()), status="Unread", added=1)
        self.assertEqual(change(self.client, papers=[record]).status_code, 200)
        saved = self.client.get("/api/library/").json()["papers"][0]
        self.assertEqual(saved["openalex"], "W1000")
        self.assertFalse(saved["pdf"])
        self.client.force_login(get_user_model().objects.create_user(username="another@example.test"))
        self.assertEqual(self.client.get("/api/library/").json()["papers"], [])

    @patch("backend.discovery.search_with_meta", return_value={"papers": [], "total": 0, "partial": False})
    def test_throttle_prevents_excess_searches(self, search):
        for _ in range(15):
            self.assertEqual(self.post(self.data).status_code, 200)
        self.assertEqual(self.post(self.data).status_code, 429)
        self.assertEqual(search.call_count, 15)
