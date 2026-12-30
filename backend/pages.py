"""Public SaaS pages (welcome, pricing, legal) and signed-in account settings, export, and deletion."""
import io
import json
import zipfile
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from .accounts import is_email_verified
from .billing import billing_summary
from .models import Library, Paper, Review
from .plans import PLANS


def _public_context(request):
    live = bool(settings.BILLING_WEBHOOK_SECRET and settings.BILLING_PROVIDER != "preview")
    raw_checkout = str(settings.CHECKOUT_URL or "").strip()
    return {
        "plans": PLANS,
        "hosted": settings.HOSTED,
        "contact_email": settings.CONTACT_EMAIL,
        "live_billing": live,
        "checkout_url": raw_checkout if (live and raw_checkout.startswith("https://")) else "",
        "signed_in": request.user.is_authenticated,
    }


@require_safe
def welcome(request):
    return render(request, "welcome.html", _public_context(request))


@require_safe
def pricing(request):
    return render(request, "pricing.html", _public_context(request))


@require_safe
def terms(request):
    return render(request, "legal.html", {**_public_context(request), "doc": "terms"})


@require_safe
def privacy(request):
    return render(request, "legal.html", {**_public_context(request), "doc": "privacy"})


@never_cache
@login_required
@require_safe
def account_settings(request):
    shelf = Library.objects.filter(owner=request.user).first()
    paper_count = Paper.objects.filter(library=shelf).exclude(key__startswith="example-").count() if shelf else 0
    review_count = Review.objects.filter(library=shelf).count() if shelf else 0
    return render(request, "account_settings.html", {
        **_public_context(request),
        "user": request.user,
        "email_verified": is_email_verified(request.user),
        "billing": billing_summary(request.user),
        "paper_count": paper_count,
        "review_count": review_count,
        "delete_error": "",
    })


@never_cache
@login_required
@require_POST
def account_export(request):
    """Export all papers, notes, extracted text, projects, and reviews for the signed-in user."""
    shelf = Library.objects.filter(owner=request.user).first()
    papers = list(shelf.papers.order_by("id").values_list("details", flat=True)) if shelf else []
    reviews = list(shelf.reviews.order_by("key")) if shelf else []

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        library_payload = {
            "format": "Indexleaf-Account-Export-1",
            "email": request.user.email,
            "revision": shelf.revision if shelf else 0,
            "settings": shelf.preferences if shelf else {},
            "papers": papers,
        }
        archive.writestr("library.json", json.dumps(library_payload, indent=2, ensure_ascii=False))
        for item in reviews:
            review_payload = {
                "format": "Indexleaf-Review-1",
                "exportedFrom": request.user.email,
                "review": item.data,
            }
            safe_key = "".join(ch for ch in item.key if ch.isalnum() or ch in ("-", "_"))[:60] or "review"
            archive.writestr(f"reviews/{safe_key}.json", json.dumps(review_payload, indent=2, ensure_ascii=False))
        archive.writestr(
            "README.txt",
            "Indexleaf Account Export\n"
            "========================\n\n"
            "- library.json: All paper metadata, notes, extracted text, collections, and saved comparisons.\n"
            "- reviews/*.json: Individual systematic review backups (compatible with Reviews -> Restore backup).\n"
            "- Original PDF binaries are kept separately and can be downloaded individually from each paper.\n",
        )

    response = HttpResponse(buf.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="indexleaf-account-export.zip"'
    return response


@never_cache
@login_required
@require_POST
def account_delete(request):
    """Permanently delete the signed-in user, their library, reviews, and stored PDFs after password check."""
    password = request.POST.get("password", "")
    user = request.user
    if not user.check_password(password):
        shelf = Library.objects.filter(owner=user).first()
        paper_count = Paper.objects.filter(library=shelf).exclude(key__startswith="example-").count() if shelf else 0
        review_count = Review.objects.filter(library=shelf).count() if shelf else 0
        return render(request, "account_settings.html", {
            **_public_context(request),
            "user": user,
            "email_verified": is_email_verified(user),
            "billing": billing_summary(user),
            "paper_count": paper_count,
            "review_count": review_count,
            "delete_error": "Incorrect password. Your account was not deleted.",
        }, status=400)

    shelf = Library.objects.filter(owner=user).first()
    doc_names = list(
        Paper.objects.filter(library=shelf).exclude(document="").values_list("document", flat=True)
    ) if shelf else []

    with transaction.atomic():
        for name in doc_names:
            if getattr(default_storage, "transactional", False):
                default_storage.delete(name)
            else:
                transaction.on_commit(lambda key=name: default_storage.delete(key), robust=True)
        user.delete()

    logout(request)
    return render(request, "account_message.html", {
        "title": "Account deleted",
        "heading": "Your account has been deleted",
        "message": "Your Indexleaf account, saved papers, reviews, and attached PDFs have been permanently removed.",
        "action_url": "/welcome/",
        "action_label": "Back to Indexleaf",
    })
