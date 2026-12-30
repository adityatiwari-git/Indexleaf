"""Public SaaS pages (welcome, pricing, legal) and signed-in account settings, export, and deletion."""
import logging
import zipfile
from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from rest_framework.exceptions import ValidationError
from .accounts import is_email_verified
from .billing import billing_summary, checkout_url
from .models import Library, PendingDocumentDeletion
from .backups import BackupError, build_archive, restore_archive
from .cleanup import schedule_removal
from .plans import PLANS


def _public_context(request):
    checkout = checkout_url()
    return {
        "plans": PLANS,
        "hosted": settings.HOSTED,
        "contact_email": settings.CONTACT_EMAIL,
        "live_billing": bool(checkout),
        "checkout_url": checkout,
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
    paper_count = shelf.papers.exclude(key__startswith="example-").count() if shelf else 0
    review_count = shelf.reviews.count() if shelf else 0
    return render(request, "account_settings.html", {
        **_public_context(request),
        "user": request.user,
        "email_verified": is_email_verified(request.user),
        "billing": billing_summary(request.user),
        "paper_count": paper_count,
        "review_count": review_count,
    })


@never_cache
@login_required
@require_POST
def account_export(request):
    try:
        archive = build_archive(request.user)
    except BackupError as error:
        return account_message(request, "Backup incomplete", str(error), 400)
    except Exception as error:
        logging.getLogger(__name__).warning("Export failed (%s)", type(error).__name__)
        return account_message(request, "Backup incomplete",
                               "Could not read all your files. Keep your account and retry later.", 503)
    return FileResponse(archive, as_attachment=True, content_type="application/zip",
                        filename="indexleaf-account-export.zip")


def account_message(request, heading, message, status):
    return render(request, "account_message.html", {
        "title": heading, "heading": heading, "message": message, "error": status >= 400,
        "action_url": "/account/" if status >= 400 else "/",
        "action_label": "Account settings" if status >= 400 else "Open library",
    }, status=status)


@never_cache
@login_required
@require_POST
def account_restore(request):
    upload = request.FILES.get("archive")
    if not upload:
        return account_message(request, "Choose a backup", "Upload the complete account ZIP.", 400)
    try:
        restore_archive(request.user, upload)
    except BackupError as error:
        return account_message(request, "Restore cancelled", str(error), 400)
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, AttributeError, ValidationError):
        return account_message(request, "Invalid backup", "Check the archive and your plan limits. No changes were saved.", 400)
    except Exception as error:
        logging.getLogger(__name__).warning("Restore failed (%s)", type(error).__name__)
        return account_message(request, "Restore failed", "No changes were saved. Try again later.", 503)
    return account_message(request, "Library restored", "Your papers, PDFs, comparisons and reviews are ready.", 200)


@never_cache
@login_required
@require_POST
def account_delete(request):
    user = request.user
    if not user.check_password(request.POST.get("password", "")):
        return account_message(request, "Incorrect password", "Your account was not deleted.", 400)

    try:
        with transaction.atomic():
            shelf = Library.objects.select_for_update().filter(owner=user).first()
            names = list(shelf.papers.exclude(document="").values_list("document", flat=True)) if shelf else []
            for name in names:
                schedule_removal(name)
            user.delete()
    except Exception as error:
        logging.getLogger(__name__).warning("Account closure failed (%s)", type(error).__name__)
        return account_message(request, "Deletion failed", "Your account is still open. Try again later.", 503)

    logout(request)
    pending = PendingDocumentDeletion.objects.filter(pk__in=names).exists()
    return render(request, "account_message.html", {
        "title": "Account deleted",
        "heading": "Your account has been deleted",
        "message": ("Some PDFs are still pending removal. Their deletion requests have been saved."
                    if pending else "Your library, reviews and attached PDFs have been removed."),
        "action_url": "/", "action_label": "Back to Indexleaf",
    }, status=202 if pending else 200)
