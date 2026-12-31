"""A portable research library. Accounts, passwords, and billing never enter the archive."""
import json
import re
import shutil
from tempfile import SpooledTemporaryFile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
from django.core.files.base import ContentFile
from django.db import transaction
from .api import MB, Changes, save_preferences
from .cleanup import schedule_removal
from .models import Library, Paper, Review
from .plans import PLANS, plan_for
from .reviews import BACKUP_FORMAT, MAX_REVIEWS, MAX_REVIEW_BYTES, REVIEW_KEY, validate_review_data

FORMAT = "Indexleaf-Account-2"
MAX_LIBRARY = 128 * MB
DEFAULTS = {"view": "grid", "sample": False, "myFolders": [], "sampleFolders": [], "ignored": []}


class BackupError(ValueError):
    pass


def build_archive(user):
    # Spill larger backups to a temporary file instead of buffering a whole library in RAM.
    output = SpooledTemporaryFile(max_size=4 * MB)
    try:
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            shelf = Library.objects.filter(owner=user).first()
            papers = list(shelf.papers.order_by("id")) if shelf else []
            manifest = {
                "format": "Indexleaf-1", "accountFormat": FORMAT,
                "settings": {**DEFAULTS, **(shelf.preferences if shelf else {})},
                "papers": [p.details for p in papers],
                "pdfIds": [p.key for p in papers if p.document], "reviewIds": [],
            }
            for item in shelf.reviews.order_by("key").iterator() if shelf else ():
                manifest["reviewIds"].append(item.key)
                data = {"format": BACKUP_FORMAT, "review": item.data}
                archive.writestr(f"reviews/{item.key}.json", json.dumps(data, ensure_ascii=False))
            metadata = json.dumps(manifest, ensure_ascii=False).encode()
            if len(metadata) > MAX_LIBRARY:
                raise BackupError("Library metadata exceeds the 128 MB backup limit.")
            archive.writestr("library.json", metadata)
            for p in papers:
                if p.document:
                    with p.document.open("rb") as src, archive.open(f"pdfs/{p.key}.pdf", "w") as dest:
                        header = src.read(5)
                        if header != b"%PDF-":
                            raise BackupError("An attachment is unreadable. Check your PDFs and retry.")
                        dest.write(header)
                        shutil.copyfileobj(src, dest, length=256 * 1024)
            archive.writestr("README.txt", "Use Account > Restore backup in an empty Indexleaf account. "
                             "Keep this ZIP private. Importing library.json alone only copies paper records.")
        output.seek(0)
        return output
    except Exception:
        output.close()
        raise


def read_member(archive, path, maximum):
    entry = archive.getinfo(path)
    if entry.file_size > maximum or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or entry.flag_bits & 1:
        raise BackupError("An archive member is too large, encrypted or unsupported.")
    # Read only expected names. Archive paths are never extracted onto the filesystem.
    return archive.read(entry)


def read_manifest(archive, plan):
    members = archive.namelist()
    max_papers = max(item["papers"] for item in PLANS.values())
    if len(members) > max_papers + MAX_REVIEWS + 2:
        raise BackupError("Too many files in this backup.")
    data = json.loads(read_member(archive, "library.json", MAX_LIBRARY))
    if data.get("accountFormat") != FORMAT or data.get("format") != "Indexleaf-1":
        raise BackupError("Choose a full Indexleaf account ZIP. Older exports support separate JSON imports.")
    pdfs, reviews = data["pdfIds"], data["reviewIds"]
    for keys in (pdfs, reviews):
        if not isinstance(keys, list) or not all(isinstance(x, str) for x in keys) or len(set(keys)) != len(keys):
            raise BackupError("Invalid file list.")
    if len(reviews) > MAX_REVIEWS or any(len(k) > 60 or not re.fullmatch(REVIEW_KEY, k) for k in reviews):
        raise BackupError("Invalid review list.")
    changes = Changes(data={"revision": 0, "settings": data["settings"], "papers": data["papers"]})
    changes.is_valid(raise_exception=True)
    records = changes.validated_data
    personal = {p["id"] for p in records["papers"] if not p["sample"]}
    if len(personal) > plan["papers"]:
        raise BackupError("This library exceeds the current plan. Restore it on a plan with enough paper slots.")
    if not set(pdfs) <= personal:
        raise BackupError("A PDF has no matching personal paper.")
    expected = {"library.json", "README.txt"}
    expected.update(f"pdfs/{k}.pdf" for k in pdfs)
    expected.update(f"reviews/{k}.json" for k in reviews)
    if len(members) != len(expected) or set(members) != expected:
        raise BackupError("The backup has missing, extra or duplicate files.")
    return records, set(pdfs), reviews


def restore_review(archive, key, shelf):
    payload = json.loads(read_member(archive, f"reviews/{key}.json", MAX_REVIEW_BYTES + 1024))
    data = payload["review"]
    title = validate_review_data(data)
    if payload["format"] != BACKUP_FORMAT or data["id"] != key:
        raise BackupError("Review identity does not match the manifest.")
    for field in ("records", "searches", "studies", "occurrences", "decisionHistory"):
        items = data.get(field, [])
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise BackupError("Invalid review records.")
    if not isinstance(data.get("evidence", {}), dict):
        raise BackupError("Invalid evidence table.")
    Review.objects.create(library=shelf, key=key, title=title, data=data,
                          is_example=key.startswith("example-review-"), revision=1)


def restore_archive(user, upload):
    plan = PLANS[plan_for(user)]
    created = []
    try:
        with ZipFile(upload) as archive, transaction.atomic():
            data, pdfs, reviews = read_manifest(archive, plan)
            shelf, _ = Library.objects.select_for_update().get_or_create(owner=user)
            if (shelf.papers.exclude(key__startswith="example-").exists() or shelf.reviews.exists()
                    or shelf.preferences.get("projects") or shelf.preferences.get("myFolders")):
                raise BackupError("Restore into an empty account to keep existing work safe.")
            # Keys are scoped to this empty library. Keeping them preserves project and study links.
            shelf.papers.all().delete()
            shelf.preferences = {}
            for key in reviews:
                restore_review(archive, key, shelf)
            for details in data["papers"]:
                key = details["id"]
                paper = Paper(library=shelf, key=key, details=details)
                if key in pdfs:
                    pdf = read_member(archive, f"pdfs/{key}.pdf", 30 * MB)
                    if not pdf.startswith(b"%PDF-"):
                        raise BackupError("Invalid PDF attachment.")
                    paper.document.save("paper.pdf", ContentFile(pdf), save=False)
                    created.append(paper.document.name)
                paper.save()
            save_preferences(shelf, data["settings"], plan)
            shelf.revision += 1
            shelf.save(update_fields=["revision"])
    except Exception:
        # Database changes roll back together. External writes need compensating cleanup.
        for name in created:
            schedule_removal(name)
        raise
