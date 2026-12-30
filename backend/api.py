"""An account can only read or change its own library and PDF attachments."""
import json
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from .models import Library, Paper

MB = 1024 * 1024
KEY = r"^(?:example-(?:[0-9]|1[01])|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\Z"


class Preferences(serializers.Serializer):
    sample = serializers.BooleanField()
    view = serializers.ChoiceField(["grid", "list"])
    sampleFolders = serializers.ListField(child=serializers.CharField(max_length=64))
    myFolders = serializers.ListField(child=serializers.CharField(max_length=64))
    ignored = serializers.ListField(child=serializers.CharField(max_length=125))


class PaperData(serializers.Serializer):
    id = serializers.RegexField(KEY)
    title = serializers.CharField(max_length=5000)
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


def apply_changes(shelf, data, files):
    # The revision prevents an older tab from replacing newer edits.
    created = []
    try:
        with transaction.atomic():
            current = Library.objects.filter(pk=shelf.pk, revision=data["revision"])
            if not current.update(revision=F("revision") + 1):
                return Response({"detail": "Your library changed. Reload before saving."}, status=409)
            if "settings" in data:
                shelf.preferences = data["settings"]
                shelf.save(update_fields=["preferences"])

            removing = shelf.papers.filter(key__in=data["remove"])
            obsolete = [p.document.name for p in removing if p.document]
            removing.delete()
            keys = [p["id"] for p in data["papers"]]
            existing = {p.key: p for p in shelf.papers.filter(key__in=keys)}
            if shelf.papers.exclude(key__startswith="example-").count() + sum(
                    key not in existing and not key.startswith("example-") for key in keys) > 10000:
                raise serializers.ValidationError("Your library can hold 10,000 papers.")

            for details in data["papers"]:
                key = details["id"]
                paper = existing.get(key) or Paper(library=shelf, key=key)
                paper.details = details
                if key in files:
                    if paper.document:
                        obsolete.append(paper.document.name)
                    paper.document.save("paper.pdf", files[key], save=False)
                    created.append(paper.document)
                paper.save()

            for old in obsolete:
                transaction.on_commit(lambda name=old: default_storage.delete(name), robust=True)
    except Exception:
        # File storage isn't rolled back by the database.
        for file in created:
            file.delete(save=False)
        raise
    return Response({"revision": data["revision"] + 1})


def check_tab(request):
    # The session decides ownership. A stale tab should reload after an account switch.
    expected = request.headers.get("X-Indexleaf-User")
    if expected is not None and expected != str(request.user.pk):
        raise PermissionDenied("Your account changed. Reload the library.")


@never_cache
@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, FormParser])
def library(request):
    check_tab(request)
    shelf, _ = Library.objects.get_or_create(owner=request.user)
    if request.method == "GET":
        papers = [dict(p.details, pdf=bool(p.document)) for p in shelf.papers.all()]
        return Response({"settings": shelf.preferences, "papers": papers, "revision": shelf.revision})
    try:
        payload = json.loads(request.data.get("changes", ""))
    except (ValueError, TypeError):
        raise serializers.ValidationError("The library data is unreadable.")
    changes = Changes(data=payload)
    changes.is_valid(raise_exception=True)
    validate_uploads(request.FILES, changes.validated_data["papers"])
    return apply_changes(shelf, changes.validated_data, request.FILES)


@never_cache
@api_view(["GET"])
def document(request, key):
    check_tab(request)
    paper = get_object_or_404(Paper, library__owner=request.user, key=key)
    if not paper.document:
        raise Http404
    try:
        stream = paper.document.open("rb")
    except FileNotFoundError:
        raise Http404
    return FileResponse(stream, as_attachment=True, filename="paper.pdf", content_type="application/pdf")
