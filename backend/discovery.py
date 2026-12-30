"""Read-only requests to the three publication databases. No library data is needed."""
import json
import os
import re
import time
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree.ElementTree import ParseError

from .citations import crossref_record, doi, openalex_record, pubmed_records

LIMIT = 10
MAX_BYTES = 5 * 1024 * 1024
SOURCES = {"pubmed": "PubMed", "crossref": "Crossref", "openalex": "OpenAlex"}
# The local launcher and the preview both run a single process.
INTERVAL = {"pubmed": 0.35, "crossref": 1.05, "openalex": 0.2}
locks = {key: Lock() for key in SOURCES}
next_call = dict.fromkeys(SOURCES, 0.0)


class SearchError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # A provider may never redirect a query or key to a different site.
        return None


def fetch(source, endpoint, params):
    """Only the provider functions below choose a host and path."""
    params = dict(params)
    headers = {"User-Agent": "Indexleaf/0.3"}
    contact = os.getenv("INDEXLEAF_CONTACT_EMAIL", "").strip()
    if contact and source in ("pubmed", "crossref"):
        params["email" if source == "pubmed" else "mailto"] = contact
    if source == "pubmed" and os.getenv("NCBI_API_KEY"):
        params["api_key"] = os.environ["NCBI_API_KEY"].strip()
    if source == "openalex" and os.getenv("OPENALEX_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["OPENALEX_API_KEY"].strip()
    request = Request(endpoint + ("?" + urlencode(params) if params else ""), headers=headers)

    # Keep one connection per source, including both steps of a PubMed search.
    if not locks[source].acquire(timeout=2):
        raise SearchError("Another search is running. Try again in a moment.", 429)
    try:
        delay = next_call[source] - time.monotonic()
        if delay > 2:
            raise SearchError("This database is busy. Try another source or wait a little.", 429)
        if delay > 0:
            time.sleep(delay)
        next_call[source] = time.monotonic() + INTERVAL[source]
        with build_opener(NoRedirect).open(request, timeout=15) as response:
            data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise SearchError("This response was too large. Try a more specific search.")
        return data
    except HTTPError as exc:
        exc.close()
        if exc.code == 429:
            wait = exc.headers.get("Retry-After", "") if exc.headers else ""
            seconds = min(86400, int(wait)) if re.fullmatch(r"[0-9]{1,7}", wait) else 30
            next_call[source] = time.monotonic() + max(1, seconds)
            raise SearchError("Search limit reached. Try another database or come back later.", 429) from None
        if exc.code == 404 and source != "pubmed" and "/works/" in endpoint:
            return None
        if exc.code in (401, 403):
            raise SearchError("The database declined the request. Check access or try another source.") from None
        if exc.code == 400:
            raise SearchError("The database could not read that search. Try simpler terms.", 400) from None
        raise SearchError("The database is unavailable. Try again later.") from None
    finally:
        locks[source].release()


def _to_int(value):
    try:
        num = int(value)
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


def _pubmed_with_meta(query):
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    common = {"db": "pubmed", "tool": "indexleaf"}
    match = re.fullmatch(r"(?:PMID\s*:?\s*|https?://pubmed\.ncbi\.nlm\.nih\.gov/)?([0-9]{1,10})/?", query, re.I)
    if match:
        ids = [match[1]]
        total = 1
    else:
        identifier = doi(query)
        term = f'"{identifier}"[doi]' if identifier else query
        params = dict(common, term=term, retmode="json", retmax=LIMIT, sort="relevance")
        search = json.loads(fetch("pubmed", base + "esearch.fcgi", params))["esearchresult"]
        ids = search["idlist"][:LIMIT]
        total = _to_int(search.get("count"))
        if not ids:
            return [], total if total is not None else 0
    params = dict(common, id=",".join(ids), retmode="xml")
    records = pubmed_records(fetch("pubmed", base + "efetch.fcgi", params))
    by_id = {item["pmid"]: item for item in records}
    return [by_id[pmid] for pmid in ids if pmid in by_id], total


def pubmed(query):
    return _pubmed_with_meta(query)[0]


def _crossref_with_meta(query):
    base = "https://api.crossref.org/works"
    identifier = doi(query)
    if identifier:
        data = fetch("crossref", base + "/" + quote(identifier, safe="/"), {})
        if data is None:
            return [], 0
        return [crossref_record(json.loads(data)["message"])], 1
    params = {"query.title": query, "rows": LIMIT,
              "filter": "type:journal-article,type:proceedings-article,type:posted-content,type:book-chapter",
              "select": "DOI,title,author,container-title,published,published-print,published-online,abstract"}
    message = json.loads(fetch("crossref", base, params))["message"]
    works = message["items"]
    total = _to_int(message.get("total-results"))
    papers = [crossref_record(work) for work in works[:LIMIT]]
    # A paper's title often appears in comments or corrections about that paper.
    phrase = query.casefold()

    def rank(paper):
        title = paper["title"].casefold()
        if title == phrase:
            return 0
        if title.startswith(phrase):
            return 1
        return 2 if phrase in title else 3

    return sorted(papers, key=rank), total


def crossref(query):
    return _crossref_with_meta(query)[0]


def _openalex_with_meta(query):
    base = "https://api.openalex.org/works"
    params = {"select": "id,ids,doi,title,publication_year,authorships,primary_location,abstract_inverted_index"}
    identifier = doi(query)
    code = re.fullmatch(r"(?:https?://openalex\.org/)?(W[0-9]{1,20})/?", query, re.I)
    if identifier or code:
        key = "https://doi.org/" + quote(identifier, safe="/") if identifier else code[1].upper()
        data = fetch("openalex", base + "/" + key, params)
        if data is None:
            return [], 0
        return [openalex_record(json.loads(data))], 1
    params.update(search=query, per_page=LIMIT)
    payload = json.loads(fetch("openalex", base, params))
    works = payload["results"]
    total = _to_int((payload.get("meta") or {}).get("count"))
    return [openalex_record(work) for work in works[:LIMIT]], total


def openalex(query):
    return _openalex_with_meta(query)[0]


def search_with_meta(source, query):
    provider = {"pubmed": _pubmed_with_meta, "crossref": _crossref_with_meta, "openalex": _openalex_with_meta}[source]
    try:
        papers, total = provider(query)
        filtered = [paper for paper in papers if 0 < len(paper["title"]) <= 5000]
        partial = total is None or total > len(filtered)
        return {"papers": filtered, "total": total, "partial": partial}
    except (OSError, HTTPException):
        raise SearchError(f"Could not reach {SOURCES[source]}. Check your connection and retry.", 503) from None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ParseError, RecursionError):
        raise SearchError(f"Could not read the response from {SOURCES[source]}. Try another search.") from None


def search(source, query):
    return search_with_meta(source, query)["papers"]
