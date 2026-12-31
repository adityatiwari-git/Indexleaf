"""An account can only read or change its own library and PDF attachments."""
import json
import re
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, MultiPartParser, JSONParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from . import discovery
from .cleanup import schedule_removal
from .models import Library, Paper
from .plans import PLANS, has_reports, plan_for

MB = 1024 * 1024
KEY = r"^(?:example-(?:[0-9]|1[01])|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\Z"


class Project(serializers.Serializer):
    id = serializers.UUIDField(format="hex_verbose")
    name = serializers.CharField(max_length=90)
    paperIds = serializers.ListField(
        child=serializers.RegexField(KEY),
        min_length=2,
        max_length=max(item["compare"] for item in PLANS.values()),
    )
    phrase = serializers.CharField(max_length=160, allow_blank=True)

    def validate(self, data):
        ids = data["paperIds"]
        if len(set(ids)) != len(ids) or len({key.startswith("example-") for key in ids}) != 1:
            raise serializers.ValidationError("Choose different papers from one library.")
        data["id"] = str(data["id"])
        return data


class Preferences(serializers.Serializer):
    projects = Project(many=True, required=False)
    sample = serializers.BooleanField()
    view = serializers.ChoiceField(["grid", "list"])
    sampleFolders = serializers.ListField(child=serializers.CharField(max_length=64))
    myFolders = serializers.ListField(child=serializers.CharField(max_length=64))
    ignored = serializers.ListField(child=serializers.CharField(max_length=125))


class PaperData(serializers.Serializer):
    id = serializers.RegexField(KEY)
    title = serializers.CharField(max_length=5000)
    openalex = serializers.RegexField(r"^W[0-9]{1,20}\Z", required=False, allow_blank=True)
    status = serializers.ChoiceField(["Unread", "Reading", "Read"])
    added = serializers.IntegerField(min_value=0)
    sample = serializers.BooleanField(default=False)
    star = serializers.BooleanField(default=False)
    trashed = serializers.BooleanField(default=False)
    cover = serializers.IntegerField(min_value=0, max_value=11, allow_null=True, required=False)
    pages = serializers.ListField(child=serializers.CharField(allow_blank=True, trim_whitespace=False),
                                  max_length=400, required=False)

    def get_fields(self):
        fields = super().get_fields()
        for name in ("authors", "year", "journal", "pmid", "doi", "folder", "abstract", "source",
                     "attachment", "question", "method", "findings", "limits", "notes"):
            fields[name] = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
        return fields

    def validate(self, data):
        if data["sample"] != data["id"].startswith("example-"):
            raise serializers.ValidationError("Invalid sample reference.")
        return data


class Changes(serializers.Serializer):
    revision = serializers.IntegerField(min_value=0)
    papers = PaperData(many=True, required=False, default=list)
    settings = Preferences(required=False)
    remove = serializers.ListField(child=serializers.RegexField(KEY), default=list)

    def validate(self, data):
        keys = [p["id"] for p in data["papers"]] + data["remove"]
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError("A paper can only be changed once per save.")
        return data


def validate_uploads(files, papers):
    keys = {p["id"] for p in papers}
    if len(files) > 30 or sum(f.size for f in files.values()) > 100 * MB:
        raise serializers.ValidationError("The batch exceeds the file limit.")
    for key, pdf in files.items():
        if key not in keys or len(files.getlist(key)) != 1 or pdf.size > 30 * MB:
            raise serializers.ValidationError("Invalid attachment or file over 30 MB.")
        if pdf.read(5) != b"%PDF-":
            raise serializers.ValidationError("Choose a PDF file.")
        pdf.seek(0)


def save_preferences(shelf, preferences, plan, *, restoring=False):
    # Keep saved projects when an older client changes a view preference.
    previous = {p["id"]: p for p in shelf.preferences.get("projects", [])}
    if "projects" not in preferences and previous:
        preferences["projects"] = list(previous.values())
    projects = preferences.get("projects", [])
    if len({p["id"] for p in projects}) != len(projects):
        raise serializers.ValidationError("Each project needs its own ID.")
    changed = [p for p in projects if previous.get(p["id"]) != p]
    # A saved comparison may reference a paper now in Trash or since erased.
    # The archive keeps the original IDs. Opening still enforces plan and active membership.
    if restoring:
        changed = []
    keys = set()
    for project in changed:
        if len(project["paperIds"]) > plan["compare"]:
            raise serializers.ValidationError("This comparison is too large for your plan.")
        keys.update(project["paperIds"])
    if keys and shelf.papers.filter(key__in=keys, details__trashed=False).count() != len(keys):
        raise serializers.ValidationError("Choose papers from your active library.")
    shelf.preferences = preferences
    shelf.save(update_fields=["preferences"])


def apply_changes(shelf, data, files, plan):
    # The revision prevents an older tab from replacing newer edits.
    created = []
    try:
        with transaction.atomic():
            current = Library.objects.filter(pk=shelf.pk, revision=data["revision"])
            if not current.update(revision=F("revision") + 1):
                return Response({"detail": "Your library changed. Reload before saving."}, status=409)
            removing = shelf.papers.filter(key__in=data["remove"])
            obsolete = list(removing.exclude(document="").values_list("document", flat=True))
            removing.delete()
            keys = [p["id"] for p in data["papers"]]
            existing = {p.key: p for p in shelf.papers.filter(key__in=keys).defer("details")}
            # Only new personal records consume slots. Older libraries stay editable.
            additions = sum(key not in existing and not key.startswith("example-") for key in keys)
            if additions:
                used = shelf.papers.exclude(key__startswith="example-").count()
                if used + additions > plan["papers"]:
                    raise serializers.ValidationError({
                        "detail": f'{plan["name"]} allows {plan["papers"]} personal papers, including Trash.',
                        "code": "paper_limit",
                    })

            inserts, updates = [], []
            for details in data["papers"]:
                key = details["id"]
                paper = existing.get(key) or Paper(library=shelf, key=key)
                if details["sample"] and key in files:
                    raise serializers.ValidationError("Attach documents to personal papers only.")
                paper.details = details
                if key in files:
                    if paper.document:
                        obsolete.append(paper.document.name)
                    paper.document.save("paper.pdf", files[key], save=False)
                    if not getattr(default_storage, "transactional", False):
                        created.append(paper.document.name)
                (updates if key in existing else inserts).append(paper)

            # Files were saved explicitly above. Batch rows inside the same revision transaction.
            if inserts:
                Paper.objects.bulk_create(inserts, batch_size=200)
            if len(updates) == 1:
                updates[0].save(update_fields=["details", "document"])
            elif updates:
                Paper.objects.bulk_update(updates, ["details", "document"], batch_size=100)

            if "settings" in data:
                save_preferences(shelf, data["settings"], plan)

            for old in obsolete:
                schedule_removal(old)
    except Exception:
        # File storage isn't rolled back by the database.
        for name in created:
            schedule_removal(name)
        raise
    return Response({"revision": data["revision"] + 1})


def check_tab(request):
    # The session decides ownership. A stale tab should reload after an account switch.
    expected = request.headers.get("X-Indexleaf-User")
    if expected is not None and expected != str(request.user.pk):
        raise PermissionDenied("Your account changed. Reload the library.")


class SearchRate(UserRateThrottle):
    scope = "paper_search"
    rate = "15/min"


@never_cache
@api_view(["POST"])
@parser_classes([FormParser, JSONParser])
@throttle_classes([SearchRate])
def search_papers(request):
    check_tab(request)
    fields = request.data
    if not hasattr(fields, "get"):
        return Response({"detail": "Enter a search and choose a database."}, status=400)
    source = fields.get("source")
    text = fields.get("query")
    if not isinstance(source, str) or source not in discovery.SOURCES:
        return Response({"detail": "Choose PubMed, Crossref or OpenAlex."}, status=400)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 240 or not text.strip().isprintable():
        return Response({"detail": "Enter a search of up to 240 characters."}, status=400)
    try:
        result = discovery.search_with_meta(source, text.strip())
    except discovery.SearchError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(result)


@never_cache
@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser])
def library(request):
    check_tab(request)
    shelf, _ = Library.objects.get_or_create(owner=request.user)
    if request.method == "GET":
        rows = shelf.papers.order_by("id").values_list("details", "document").iterator(chunk_size=100)
        papers = [dict(details, pdf=bool(document)) for details, document in rows]
        return Response({"settings": shelf.preferences, "papers": papers, "revision": shelf.revision})
    try:
        payload = json.loads(request.data.get("changes", ""))
    except (ValueError, TypeError):
        raise serializers.ValidationError("The library data is unreadable.")
    changes = Changes(data=payload)
    changes.is_valid(raise_exception=True)
    validate_uploads(request.FILES, changes.validated_data["papers"])
    return apply_changes(shelf, changes.validated_data, request.FILES, PLANS[plan_for(request.user)])


@never_cache
@api_view(["GET"])
def document(request, key):
    check_tab(request)
    paper = get_object_or_404(Paper.objects.only("document"), library__owner=request.user, key=key)
    if not paper.document:
        raise Http404
    try:
        stream = paper.document.open("rb")
    except FileNotFoundError:
        raise Http404
    return FileResponse(stream, as_attachment=True, filename="paper.pdf", content_type="application/pdf")


def first_excerpt(paper, phrase):
    if not phrase:
        return None
    pages = paper.get("pages")
    sources = ([(f"Page {i}", page) for i, page in enumerate(pages, 1)] if pages else
               [("Title", paper["title"]), ("Abstract", paper.get("abstract", ""))])
    for label, text in sources:
        match = re.search(re.escape(phrase), text, re.IGNORECASE)
        if match:
            # Keep the local context. Mark any truncation explicitly.
            before, after = text[:match.start()], text[match.end():]
            if len(before) > 80:
                # PDF extraction can join a heading to the following sentence.
                tail = before[-80:].split(" ", 1)[-1]
                starts = re.split(r"(?<=[.!?])\s+|\n", tail)
                if len(starts) == 1:
                    starts = re.split(r"(?<=[a-z])\s+(?=[A-Z][a-z])", tail)
                before = "…" + starts[-1]
            stop = re.search(r"[.!?](?=\s|$)", after[:125])
            if stop:
                after = after[:stop.end()]
            elif len(after) > 120:
                after = after[:120].rsplit(" ", 1)[0] + "…"
            return {"label": label, "before": before, "match": match.group(), "after": after}
    return None


@never_cache
@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def comparison_report(request):
    check_tab(request)
    active_plan = plan_for(request.user)
    if not has_reports(active_plan):
        raise PermissionDenied("Comparison reports require Pro or Researcher.")
    limit = PLANS[active_plan]["compare"]
    keys = request.data.getlist("paper")
    if not 2 <= len(keys) <= limit or len(keys) != len(set(keys)):
        raise serializers.ValidationError(f"Select 2 to {limit} different papers.")
    papers = Paper.objects.filter(library__owner=request.user, key__in=keys, details__trashed=False)
    records = {p.key: p.details for p in papers}
    if len(keys) != len(records):
        raise Http404
    phrase = request.data.get("phrase", "").strip()[:160]
    rows = [dict(records[key], excerpt=first_excerpt(records[key], phrase)) for key in keys]
    response = render(request, "comparison.html", {"papers": rows, "phrase": phrase})
    response["Content-Disposition"] = 'attachment; filename="Indexleaf-comparison.html"'
    return response
