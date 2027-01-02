"""Review workspace API: ownership-scoped persistence, PRISMA counts, backup restore, and Pro report."""
import json
import re
from uuid import uuid4
from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.html import escape
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from rest_framework.response import Response
from .api import check_tab
from .models import Library, Review
from .plans import has_reports, plan_for

REVIEW_KEY = r"^(?:example-review-[a-z0-9-]+|rev-[0-9a-f-]{8,52})\Z"
MAX_REVIEW_BYTES = 10 * 1024 * 1024
MAX_RECORDS = 5000
MAX_SEARCHES = 200
MAX_REVIEWS = 50
PRISMA_ATTRIBUTION = (
    "Adapted from the PRISMA 2020 flow diagram (Page MJ et al., BMJ 2021;372:n71). "
    "Generating a diagram does not certify review quality."
)
BACKUP_FORMAT = "Indexleaf-Review-1"


def partial_search(run):
    total = run.get("totalFound")
    return (run.get("partial") is True or type(total) is not int or total < 0
            or run.get("displayedCount") != total or run.get("importedCount") != total)


def compute_flow(review):
    """Mirror app/js/review-model.js computeFlow() so server reports never trust client totals."""
    records = review.get("records") or []
    searches = review.get("searches") or []
    identified = len(records)
    duplicates_removed = [r for r in records if r.get("duplicateOf")]
    other_removed = [r for r in records if not r.get("duplicateOf") and r.get("otherRemoved")]
    screened = [r for r in records if not r.get("duplicateOf") and not r.get("otherRemoved")]

    ta_included = [r for r in screened if r.get("taDecision") == "include"]
    ta_excluded = [r for r in screened if r.get("taDecision") == "exclude"]
    ta_unsure = [r for r in screened if r.get("taDecision") == "unsure"]
    ta_pending = [r for r in screened if not r.get("taDecision")]

    reports_unavailable = [r for r in ta_included if r.get("retrievalStatus") == "unavailable"]
    reports_retrieved = [r for r in ta_included if r.get("retrievalStatus") != "unavailable"
                         and (r.get("retrievalStatus") == "retrieved" or r.get("ftDecision"))]
    reports_retrieval_pending = [
        r for r in ta_included
        if r.get("retrievalStatus") in (None, "", "sought") and not r.get("ftDecision")
    ]

    ft_excluded = [r for r in reports_retrieved if r.get("ftDecision") == "exclude"]
    ft_unsure = [r for r in reports_retrieved if r.get("ftDecision") == "unsure"]
    ft_pending = [r for r in reports_retrieved if not r.get("ftDecision")]
    included_reports = [r for r in reports_retrieved if r.get("ftDecision") == "include"]

    study_keys = {r.get("studyId") or f"single:{r.get('id')}" for r in included_reports}
    reasons = {}
    for r in ft_excluded:
        label = (r.get("ftReason") or "Unspecified").strip()
        reasons[label] = reasons.get(label, 0) + 1
    ft_excluded_reasons = sorted(reasons.items(), key=lambda pair: (-pair[1], pair[0].lower()))

    flagged = sum(1 for r in screened if r.get("reviewFlag"))
    warnings = []
    if identified != len(duplicates_removed) + len(other_removed) + len(screened):
        warnings.append("Identification totals do not balance.")
    if len(ta_included) != len(reports_unavailable) + len(reports_retrieved) + len(reports_retrieval_pending):
        warnings.append("Report retrieval totals do not balance.")
    if len(reports_retrieved) != len(included_reports) + len(ft_excluded) + len(ft_unsure) + len(ft_pending):
        warnings.append("Full-text eligibility totals do not balance.")
    if any(partial_search(s) for s in searches):
        warnings.append("Some searches have missing results, selective imports or unknown totals.")
    if flagged:
        warnings.append(f"{flagged} decision{'s' if flagged != 1 else ''} need reconsideration after recent changes.")
    if not identified:
        warnings.append("Add records before completing this review.")

    is_draft = bool(warnings or ta_pending or ta_unsure or reports_retrieval_pending or ft_pending or ft_unsure)
    return {
        "isDraft": is_draft,
        "warnings": warnings,
        "identified": identified,
        "duplicatesRemoved": len(duplicates_removed),
        "otherRemoved": len(other_removed),
        "screenedTotal": len(screened),
        "taScreenedDecided": len(ta_included) + len(ta_excluded),
        "taExcluded": len(ta_excluded),
        "taUnsure": len(ta_unsure),
        "taPending": len(ta_pending),
        "reportsSought": len(ta_included),
        "reportsUnavailable": len(reports_unavailable),
        "reportsRetrievalPending": len(reports_retrieval_pending),
        "ftAssessed": len(reports_retrieved),
        "ftScreenedDecided": len(included_reports) + len(ft_excluded),
        "ftExcluded": len(ft_excluded),
        "ftExcludedReasons": ft_excluded_reasons,
        "ftUnsure": len(ft_unsure),
        "ftPending": len(ft_pending),
        "includedReports": len(included_reports),
        "includedStudies": len(study_keys),
        "flaggedCount": flagged,
    }


def prisma_svg(review, flow):
    """Build a self-contained PRISMA 2020 SVG string for printable reports."""
    title = escape(str(review.get("title") or "Review"))

    def wrap_reason(label, count):
        full = f"{label}: n = {count}"
        if len(full) <= 46:
            return [full]
        cut = full.rfind(" ", 0, 45)
        split = cut if cut > 12 else 44
        return [full[:split], full[split:].strip()]

    reason_lines = []
    for r, n in flow["ftExcludedReasons"][:4]:
        reason_lines.extend(wrap_reason(r, n))
    if len(flow["ftExcludedReasons"]) > 4:
        reason_lines.append(f"+{len(flow['ftExcludedReasons']) - 4} more reasons")

    def box(x, y, w, h, lines, fill="#ffffff", stroke="#9bb8ab", body_size=11):
        text = "".join(
            f'<text x="{x + 12}" y="{y + 22 + i * 16}" font-size="{12 if i == 0 else body_size}" '
            f'font-weight="{600 if i == 0 else 400}" fill="#192c28">{escape(line)}</text>'
            for i, line in enumerate(lines)
        )
        return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.3"/>{text}'

    def arrow(x1, y1, x2, y2):
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#4b6b5f" stroke-width="1.4" marker-end="url(#pf-arr)"/>'

    draft_tag = " · DRAFT" if flow["isDraft"] else ""
    excl_h = max(74, 42 + (len(reason_lines) + 1) * 16)
    bottom_y = max(418, 322 + excl_h + 22)
    svg_h = max(520, bottom_y + 102)
    band_h = bottom_y - 22 - 144
    searches_n = len(review.get("searches") or [])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {svg_h}" width="760" height="{svg_h}" role="img" aria-label="PRISMA 2020 flow diagram for {title}" font-family="DM Sans, Arial, sans-serif">',
        '<defs><marker id="pf-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 1L10 5L0 9z" fill="#4b6b5f"/></marker></defs>',
        f'<rect width="760" height="{svg_h}" fill="#fbfcfb"/>',
        f'<text x="20" y="24" font-size="13" font-weight="700" fill="#12614f">PRISMA 2020 Flow Diagram{draft_tag}</text>',
        '<rect x="16" y="42" width="26" height="74" rx="5" fill="#e2f0e9"/>',
        '<text x="33" y="79" font-size="9.5" font-weight="700" fill="#12614f" text-anchor="middle" transform="rotate(-90 33 79)">IDENTIFICATION</text>',
        f'<rect x="16" y="144" width="26" height="{band_h}" rx="5" fill="#e2f0e9"/>',
        f'<text x="33" y="{144 + band_h / 2}" font-size="10" font-weight="700" fill="#12614f" text-anchor="middle" transform="rotate(-90 33 {144 + band_h / 2})">SCREENING</text>',
        f'<rect x="16" y="{bottom_y}" width="26" height="62" rx="5" fill="#12614f"/>',
        f'<text x="33" y="{bottom_y + 31}" font-size="9.5" font-weight="700" fill="#fff" text-anchor="middle" transform="rotate(-90 33 {bottom_y + 31})">INCLUDED</text>',
        box(58, 42, 300, 74, ["Records identified from:", f"Databases & registers (n = {flow['identified']})", f"Search runs logged (n = {searches_n})"]),
        box(412, 42, 326, 74, ["Records removed before screening:", f"Duplicate records (n = {flow['duplicatesRemoved']})", f"Removed for other reasons (n = {flow['otherRemoved']})"], "#f5f8f6"),
        arrow(358, 79, 410, 79), arrow(208, 116, 208, 142),
        box(58, 144, 300, 68, ["Records screened", f"(n = {flow['screenedTotal']}) · {flow['taScreenedDecided']} decided", f"Awaiting / unsure (n = {flow['taPending'] + flow['taUnsure']})"]),
        box(412, 144, 326, 68, ["Records excluded", f"(n = {flow['taExcluded']})"], "#f5f8f6"),
        arrow(358, 178, 410, 178), arrow(208, 212, 208, 231),
        box(58, 233, 300, 68, ["Reports sought for retrieval", f"(n = {flow['reportsSought']})", f"Awaiting retrieval (n = {flow['reportsRetrievalPending']})"]),
        box(412, 233, 326, 68, ["Reports not retrieved", f"(n = {flow['reportsUnavailable']})"], "#f5f8f6"),
        arrow(358, 267, 410, 267), arrow(208, 301, 208, 320),
        box(58, 322, 300, 74, ["Reports assessed for eligibility", f"(n = {flow['ftAssessed']}) · {flow['ftScreenedDecided']} decided", f"Awaiting / unsure (n = {flow['ftPending'] + flow['ftUnsure']})"]),
        box(412, 322, 326, excl_h, ["Reports excluded:", f"Total (n = {flow['ftExcluded']})", *reason_lines], "#f5f8f6", "#9bb8ab", 10.5),
        arrow(358, 359, 410, 359), arrow(208, 396, 208, bottom_y - 2),
        box(58, bottom_y, 300, 62, [f"Studies included in review (n = {flow['includedStudies']})", f"Reports of included studies (n = {flow['includedReports']})"], "#edf7f2", "#12614f"),
        f'<text x="20" y="{svg_h - 18}" font-size="9.5" fill="#64726e">{escape(PRISMA_ATTRIBUTION)}</text>',
        "</svg>",
    ]
    return "".join(parts)


def validate_review_data(data):
    if not isinstance(data, dict):
        raise serializers.ValidationError("Review data must be an object.")
    title = data.get("title")
    title = title.strip() if isinstance(title, str) else ""
    if not title or len(title) > 300:
        raise serializers.ValidationError("Enter a review title up to 300 characters.")
    try:
        encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, RecursionError):
        raise serializers.ValidationError("Invalid review content.")
    # PostgreSQL jsonb rejects NUL in keys and values. Ignore escaped literal backslashes.
    if b"\\u0000" in encoded and b"\\u0000" in encoded.replace(b"\\\\", b""):
        raise serializers.ValidationError("Review contains a null character.")
    if len(encoded) > MAX_REVIEW_BYTES:
        raise serializers.ValidationError("Review exceeds the 10 MB storage limit.")
    # Validate the same structure for API writes, individual JSON and account ZIP restores.
    # Keep optional fields optional for older exports. Never silently discard bad rows.
    def require(valid, message):
        if not valid:
            raise serializers.ValidationError(message)

    def strings(items):
        return isinstance(items, list) and all(isinstance(x, str) for x in items)

    for field in ("records", "searches", "studies", "occurrences", "decisionHistory",
                  "customFields", "criteriaHistory"):
        items = data.get(field, [])
        require(isinstance(items, list) and all(isinstance(x, dict) for x in items),
                f"Invalid review field: {field}.")
        if field == "criteriaHistory":
            require(all(strings(x.get("fields", [])) for x in items), "Invalid criteria history.")
            continue
        prop = "key" if field == "customFields" else "id"
        ids = [item.get(prop) for item in items]
        require(all(isinstance(k, str) and k.strip() and "|" not in k for k in ids)
                and len(ids) == len(set(ids)), f"Missing or repeated identifier in {field}.")
    records = data.get("records", [])
    searches = data.get("searches", [])
    if len(records) > MAX_RECORDS:
        raise serializers.ValidationError(f"A review supports up to {MAX_RECORDS} records.")
    if len(searches) > MAX_SEARCHES:
        raise serializers.ValidationError(f"A review supports up to {MAX_SEARCHES} saved searches.")
    record_ids = {r["id"] for r in records}
    for rec in records:
        require(strings(rec.get("searchIds", [])), "Invalid search links.")
        before = rec.get("beforeMerge")
        if before is not None:
            require(isinstance(before, dict) and strings(before.get("searchIds")) and strings(before.get("missing"))
                    and (before.get("paperId") is None or isinstance(before["paperId"], str)),
                    "Invalid duplicate provenance.")
        for field in ("title", "authors", "journal", "doi", "pmid", "openalex", "source", "ftReason",
                      "studyId", "duplicateOf", "paperId"):
            require(rec.get(field) is None or isinstance(rec[field], str), f"Invalid record field: {field}.")
        duplicate = rec.get("duplicateOf")
        require(not duplicate or (duplicate in record_ids and duplicate != rec["id"]), "Invalid duplicate link.")
        for field in ("taDecision", "ftDecision"):
            require(rec.get(field) in (None, "", "include", "exclude", "unsure"), "Invalid screening decision.")
        retrieval = rec.get("retrievalStatus")
        require(retrieval in (None, "", "retrieved", "unavailable", "sought"), "Invalid retrieval status.")
        require(not rec.get("ftDecision") or (rec.get("taDecision") == "include" and retrieval != "unavailable"),
                "A full-text decision requires an included, available report.")
        require(rec.get("ftDecision") != "exclude" or (rec.get("ftReason") or "").strip(),
                "Choose an exclusion reason for each excluded full text.")
    for field in ("occurrences", "decisionHistory"):
        for entry in data.get(field, []):
            require(all(entry.get(k) is None or isinstance(entry[k], str)
                        for k in ("recordId", "searchId", "undoneEntryId")), "Invalid history link.")
            snapshot = entry.get("prevState") or {}
            require(isinstance(snapshot, dict) and all(snapshot.get(k) is None or isinstance(snapshot[k], str)
                    for k in ("studyId", "duplicateOf")), "Invalid decision snapshot.")
    require(all(isinstance(st.get("label", ""), str) for st in data.get("studies", [])), "Invalid study label.")
    require(strings(data.get("hiddenColumns", [])), "Invalid evidence columns.")
    pairs = data.get("dismissedPairs", [])
    require(strings(pairs) and all(len(pair.split("|")) == 2 and set(pair.split("|")) <= record_ids
                                   for pair in pairs), "Invalid duplicate decisions.")
    evidence = data.get("evidence", {})
    require(isinstance(evidence, dict), "Invalid evidence table.")
    for key, row in evidence.items():
        require(key in record_ids and isinstance(row, dict) and isinstance(row.get("fields", {}), dict),
                "Evidence must refer to a record in this review.")
        require(all(isinstance(v, (str, int, float)) or v is None for v in row.get("fields", {}).values()),
                "Invalid evidence value.")
        page = row.get("sourcePage")
        require(page is None or (type(page) is int and page > 0), "Invalid source page.")
    return title


def remap_review_backup(payload):
    """Validate an Indexleaf-Review-1 payload and remap every internal ID before saving."""
    if not isinstance(payload, dict) or payload.get("format") != BACKUP_FORMAT:
        raise serializers.ValidationError("Choose a valid Indexleaf review backup.")
    src = payload.get("review")
    if not isinstance(src, dict):
        raise serializers.ValidationError("Backup is missing review contents.")
    title = validate_review_data(src)

    search_map, rec_map, study_map = {}, {}, {}
    new_searches = []
    for s in (src.get("searches") or []):
        if isinstance(s, dict):
            new_id = f"srch-{uuid4()}"
            search_map[s.get("id")] = new_id
            new_searches.append({**s, "id": new_id})

    new_studies = []
    for st in (src.get("studies") or []):
        if isinstance(st, dict):
            new_id = f"std-{uuid4()}"
            study_map[st.get("id")] = new_id
            new_studies.append({**st, "id": new_id})

    raw_records = [r for r in (src.get("records") or []) if isinstance(r, dict)]
    for r in raw_records:
        rec_map[r.get("id")] = f"rec-{uuid4()}"

    new_records = []
    for r in raw_records:
        remapped_record = {
            **r,
            "id": rec_map[r.get("id")],
            "paperId": None,  # Never link foreign library IDs across accounts.
            "searchIds": [search_map[sid] for sid in (r.get("searchIds") or []) if sid in search_map],
            "duplicateOf": rec_map.get(r.get("duplicateOf")) if r.get("duplicateOf") else None,
            "studyId": study_map.get(r.get("studyId")) if r.get("studyId") else None,
        }
        before = r.get("beforeMerge")
        if before is not None:
            remapped_record["beforeMerge"] = {
                **before, "paperId": None,
                "searchIds": [search_map[sid] for sid in before["searchIds"] if sid in search_map],
            }
        new_records.append(remapped_record)

    new_occurrences = []
    for o in (src.get("occurrences") or []):
        if isinstance(o, dict):
            new_occurrences.append({
                **o,
                "id": f"occ-{uuid4()}",
                "paperId": None,
                "searchId": search_map.get(o.get("searchId")),
                "recordId": rec_map.get(o.get("recordId")),
            })

    new_evidence = {}
    for old_id, ev in (src.get("evidence") or {}).items():
        if old_id in rec_map and isinstance(ev, dict):
            new_evidence[rec_map[old_id]] = {**ev, "paperId": None}

    def remap_dup_ref(val):
        if isinstance(val, str) and val.startswith("duplicate:"):
            target = val[len("duplicate:"):]
            return f"duplicate:{rec_map.get(target, '')}"
        return val

    raw_history = [h for h in (src.get("decisionHistory") or []) if isinstance(h, dict)]
    hist_map = {h.get("id"): f"hist-{uuid4()}" for h in raw_history if h.get("id") is not None}
    new_history = []
    for h in raw_history:
        entry = {
            **h,
            "id": hist_map.get(h.get("id"), f"hist-{uuid4()}"),
            "recordId": rec_map.get(h.get("recordId"), h.get("recordId")),
            "from": remap_dup_ref(h.get("from")),
            "to": remap_dup_ref(h.get("to")),
        }
        if h.get("undoneEntryId"):
            entry["undoneEntryId"] = hist_map.get(h.get("undoneEntryId"), h.get("undoneEntryId"))
        prev_state = h.get("prevState")
        if isinstance(prev_state, dict):
            entry["prevState"] = {
                **prev_state,
                "studyId": study_map.get(prev_state.get("studyId")) if prev_state.get("studyId") else None,
                "duplicateOf": rec_map.get(prev_state.get("duplicateOf")) if prev_state.get("duplicateOf") else None,
            }
        new_history.append(entry)

    new_key = f"rev-{uuid4()}"
    remapped = {
        **src,
        "id": new_key,
        "title": title,
        "isExample": False,
        "searches": new_searches,
        "studies": new_studies,
        "records": new_records,
        "dismissedPairs": ["|".join(sorted(rec_map[k] for k in pair.split("|")))
                           for pair in src.get("dismissedPairs", [])],
        "occurrences": new_occurrences,
        "evidence": new_evidence,
        "decisionHistory": new_history,
    }
    validate_review_data(remapped)
    return new_key, remapped


def summary_dict(item):
    flow = compute_flow(item.data)
    return {
        "id": item.key,
        "title": item.title,
        "question": item.data.get("question", ""),
        "isExample": item.is_example,
        "revision": item.revision,
        "updatedAt": item.updated_at.isoformat(),
        "lastStep": item.data.get("lastStep", "overview"),
        "flow": {
            "identified": flow["identified"],
            "screenedTotal": flow["screenedTotal"],
            "taPending": flow["taPending"] + flow["taUnsure"],
            "ftPending": flow["reportsRetrievalPending"] + flow["ftPending"] + flow["ftUnsure"],
            "includedReports": flow["includedReports"],
            "includedStudies": flow["includedStudies"],
            "isDraft": flow["isDraft"],
        },
    }


@never_cache
@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def reviews_list(request):
    check_tab(request)
    shelf, _ = Library.objects.get_or_create(owner=request.user)
    if request.method == "GET":
        items = shelf.reviews.all().order_by("is_example", "-updated_at")
        return Response({"reviews": [summary_dict(item) for item in items.iterator(chunk_size=2)]})

    if not isinstance(request.data, dict):
        raise serializers.ValidationError("Send a review object.")
    data = request.data.get("review")
    title = validate_review_data(data)
    key = str(data.get("id") or f"rev-{uuid4()}")
    if len(key) > 60 or not re.match(REVIEW_KEY, key):
        raise serializers.ValidationError("Invalid review ID.")
    return create_review(shelf, key, title, data)


@transaction.atomic
def create_review(shelf, key, title, data):
    # Serialize creation, restore and the per-account limit check on PostgreSQL.
    shelf = get_object_or_404(Library.objects.select_for_update(), pk=shelf.pk)
    if shelf.reviews.filter(key=key).exists():
        # Creating the demo review twice stays idempotent; normal reviews get a conflict.
        if data.get("isExample"):
            existing = shelf.reviews.get(key=key)
            return Response({"review": existing.data, "revision": existing.revision})
        return Response({"detail": "A review with that ID already exists."}, status=409)
    if shelf.reviews.count() >= MAX_REVIEWS:
        raise serializers.ValidationError(f"You can store up to {MAX_REVIEWS} reviews per account.")
    is_example = bool(data.get("isExample"))
    data = {**data, "id": key, "title": title, "isExample": is_example}
    item = Review.objects.create(library=shelf, key=key, title=title, is_example=is_example, data=data, revision=1)
    return Response({"review": item.data, "revision": item.revision}, status=201)


@never_cache
@api_view(["GET", "PUT", "DELETE"])
@parser_classes([JSONParser])
def review_detail(request, key):
    check_tab(request)
    item = get_object_or_404(Review, library__owner=request.user, key=key)
    if request.method == "GET":
        return Response({"review": item.data, "revision": item.revision})
    expected = request.data.get("revision") if isinstance(request.data, dict) else None
    if type(expected) is not int or not 0 <= expected <= 2147483647:
        raise serializers.ValidationError("Include the current review revision.")
    if request.method == "DELETE":
        deleted, _ = Review.objects.filter(pk=item.pk, revision=expected).delete()
        if not deleted:
            return Response({"detail": "This review changed. Reopen it before deleting."}, status=409)
        return Response({"deleted": key})

    data = request.data.get("review")
    title = validate_review_data(data)
    data = {**data, "id": item.key, "title": title, "isExample": item.is_example}
    with transaction.atomic():
        saved_at = timezone.now()
        updated = Review.objects.filter(pk=item.pk, revision=expected).update(
            title=title,
            data=data,
            revision=F("revision") + 1,
            updated_at=saved_at,
        )
        if not updated:
            return Response({"detail": "This review changed in another tab. Reload or copy your edits before saving."}, status=409)
    # Never acknowledge a later writer's revision if it commits before this response.
    return Response({"review": data, "revision": expected + 1, "updatedAt": saved_at.isoformat()})


@never_cache
@api_view(["POST"])
@parser_classes([JSONParser])
def review_restore(request):
    check_tab(request)
    shelf, _ = Library.objects.get_or_create(owner=request.user)
    new_key, remapped = remap_review_backup(request.data)
    return create_review(shelf, new_key, remapped["title"], remapped)


@never_cache
@api_view(["POST"])
@parser_classes([JSONParser, FormParser, MultiPartParser])
def review_report(request, key):
    check_tab(request)
    if not has_reports(plan_for(request.user)):
        raise PermissionDenied("Consolidated review reports require Pro or Researcher.")
    item = get_object_or_404(Review, library__owner=request.user, key=key)
    expected = request.data.get("revision") if hasattr(request.data, "get") else None
    if expected is not None and str(expected) != str(item.revision):
        return Response({"detail": "This review changed. Reload it before downloading a report."}, status=409)
    review = item.data
    flow = compute_flow(review)
    svg = prisma_svg(review, flow)
    records = review.get("records") or []
    included = [r for r in records if not r.get("duplicateOf") and not r.get("otherRemoved")
                and r.get("taDecision") == "include" and r.get("retrievalStatus") != "unavailable"
                and r.get("ftDecision") == "include"]
    studies = {s["id"]: s.get("label") for s in review.get("studies", [])}
    extra_fields = {"question": "Research question", "notes": "Reviewer notes", "dataset": "Dataset",
                    "metric": "Evaluation metric", "baseline": "Comparison method", "validation": "Validation"}
    extra_fields.update({c["key"]: c.get("label", c["key"]) for c in review.get("customFields", [])})
    ev_map = review.get("evidence") or {}
    evidence_rows = []
    for r in included:
        ev = ev_map.get(r["id"]) or {}
        fields = ev.get("fields") or {}
        source_type = ev.get("sourceType") or "abstract"
        if source_type == "pdf":
            loc = f"PDF Page {ev['sourcePage']}" if ev.get("sourcePage") else "PDF (page unspecified)"
        elif source_type == "manual":
            loc = ev.get("sourceLabel") or "Manual reference"
        else:
            loc = "Abstract"
        evidence_rows.append({
            "title": r.get("title", ""),
            "authors": r.get("authors", ""),
            "year": r.get("year", ""),
            "journal": r.get("journal", ""),
            "doi": r.get("doi", ""),
            "studyId": studies.get(r.get("studyId")) or r.get("studyId") or "",
            "additional": [(label, fields[k]) for k, label in extra_fields.items()
                           if fields.get(k) not in (None, "")],
            "location": loc,
            "excerpt": ev.get("excerpt", ""),
            "interpretation": ev.get("interpretation", ""),
            "design": fields.get("design", ""),
            "sample": fields.get("sample", ""),
            "method": fields.get("method", ""),
            "outcome": fields.get("outcome", ""),
            "finding": fields.get("finding", ""),
            "limitations": fields.get("limitations", ""),
        })
    rec_titles = {r.get("id"): r.get("title", "") for r in records}
    history = [
        {**h, "title": rec_titles.get(h.get("recordId"), h.get("recordId") or "Unknown record")}
        for h in (review.get("decisionHistory") or [])[:200]
    ]
    response = render(request, "review_report.html", {
        "review": review,
        "flow": flow,
        "svg": svg,
        "searches": [dict(s, partial=partial_search(s)) for s in review.get("searches") or []],
        "evidence_rows": evidence_rows,
        "history": history,
        "attribution": PRISMA_ATTRIBUTION,
    })
    response["Content-Disposition"] = 'attachment; filename="Indexleaf-review-report.html"'
    return response
