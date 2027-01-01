"""Public SaaS pages (welcome, pricing, legal) and signed-in account settings, export, and deletion."""
import logging
import zipfile
from django.conf import settings
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe
from rest_framework.exceptions import ValidationError
from . import public_search, razorpay
from .accounts import is_email_verified, rate_limited, record_attempt
from .billing import (
    billing_summary, build_checkout_url, cancel_pending_checkout, checkout_url, checkout_urls,
    expire_stale_checkouts, has_external_subscription, start_or_resume_checkout,
)
from .models import CheckoutSession, Library, PendingDocumentDeletion, Subscription
from .backups import BackupError, build_archive, restore_archive
from .cleanup import schedule_removal
from .plans import PAID_PLANS, PLANS


def _public_context(request):
    urls = checkout_urls()
    return {
        **public_search.metadata(request),
        "plans": PLANS,
        "paid_plans": PAID_PLANS,
        "hosted": settings.HOSTED,
        "contact_email": settings.CONTACT_EMAIL,
        "live_billing": bool(urls),
        "sandbox_billing": bool(urls) and (
            (settings.BILLING_PROVIDER == "lemonsqueezy" and settings.LEMONSQUEEZY_TEST_MODE)
            or (razorpay.configured() and settings.RAZORPAY_MODE == "test")),
        "inr_checkout": razorpay.configured(),
        "cycles": razorpay.CYCLES,
        "operator_name": settings.OPERATOR_NAME,
        "operator_address": settings.OPERATOR_ADDRESS,
        "policy_approved": settings.POLICY_APPROVED,
        "checkout_url": checkout_url("pro"),
        "checkout_urls": urls,
        "signed_in": request.user.is_authenticated,
        "signup_available": settings.REGISTRATION_OPEN,
    }


@require_safe
def welcome(request):
    return render(request, "welcome.html", _public_context(request))


@require_safe
def public_guide(request, page):
    return render(request, f"{page}_guide.html", _public_context(request))


@require_safe
def practice_pdf(request, letter):
    path = settings.BASE_DIR / "examples" / f"Field-{letter}.pdf"
    return FileResponse(path.open("rb"), content_type="application/pdf")


@never_cache
@require_safe
def pricing(request):
    context = _public_context(request)
    if request.user.is_authenticated:
        context["billing"] = billing_summary(request.user)
    return render(request, "pricing.html", context)


@require_safe
def policy_page(request, doc):
    return render(request, "legal.html", {**_public_context(request), "doc": doc})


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
def billing_checkout(request):
    """Atomically start one checkout session or redirect to existing status."""
    if razorpay.configured():
        if not is_email_verified(request.user):
            return redirect("/verify-email/resend/")
        if rate_limited(request, f"checkout-{request.user.pk}", limit=6):
            return account_message(request, "Checkout paused", "Wait five minutes and check billing status.", 429)
        record_attempt(request, f"checkout-{request.user.pk}")
    plan = str(request.POST.get("plan") or "pro").strip().lower()
    state, session, target = start_or_resume_checkout(request.user, plan=plan)
    if state == "created" and target:
        return redirect(target)
    if state in ("pending", "review", "failed") and session:
        return redirect(f"/account/billing/status/?attempt={session.reference}")
    return redirect("/account/billing/status/")


@never_cache
@login_required
@require_POST
def billing_cancel(request):
    """Cancel an unresolved pending checkout attempt; never affects an active subscription."""
    attempt = str(request.POST.get("attempt") or "").strip()
    session = CheckoutSession.objects.filter(user=request.user, reference=attempt,
                                             provider="razorpay", status="pending").first()
    if session:
        try:
            razorpay.cancel_attempt(session)
        except razorpay.GatewayError:
            return _gateway_failure(request)
        return redirect("/account/billing/status/")
    canceled = cancel_pending_checkout(request.user, attempt)
    if canceled:
        return redirect(f"/account/billing/status/?attempt={canceled.reference}")
    return redirect("/account/billing/status/")


def _gateway_failure(request):
    return account_message(request, "Check billing status",
                           "Razorpay could not confirm the change. Check your current status before trying again. "
                           "If you paid, contact support before starting another checkout.", 503)


@never_cache
@login_required
@require_POST
def billing_resume(request):
    session = CheckoutSession.objects.filter(user=request.user, reference=request.POST.get("attempt"),
                                             provider="razorpay", status="pending").first()
    if not session or not is_email_verified(request.user):
        return redirect("/account/billing/status/")
    try:
        return redirect(razorpay.resume(session) or "/account/billing/status/")
    except razorpay.GatewayError:
        return _gateway_failure(request)


@never_cache
@login_required
@require_POST
def billing_stop(request):
    if request.POST.get("confirm") != "yes":
        return account_message(request, "Confirmation required", "Confirm the cancellation in Account settings.", 400)
    try:
        razorpay.stop_renewal(request.user, request.POST.get("subscription", ""))
    except razorpay.GatewayError:
        return _gateway_failure(request)
    return redirect("/account/billing/status/")


@never_cache
@login_required
@require_safe
def billing_status(request):
    """Show durable server-verified checkout and subscription status (URL params never set state)."""
    summary = billing_summary(request.user)
    attempt = str(request.GET.get("attempt") or "").strip()
    attempt_scoped = False
    selected = None
    if attempt:
        selected = CheckoutSession.objects.filter(user=request.user, reference=attempt).first()
        attempt_scoped = selected is not None
    if selected is None:
        selected = summary["reviewCheckout"] or summary["latestCheckout"]

    # A successful attempt is historical. Access and renewal status come from the
    # current subscription, including when revisiting an old checkout URL.
    resume_url = ""
    current = bool(selected and selected.provider == summary["provider"]
                   and selected.subscription_id and selected.subscription_id == summary["subscriptionId"])
    if attempt_scoped and selected.status in ("canceled", "expired", "failed", "review"):
        view_state = selected.status
    elif summary["checkoutState"] == "renewal_pending":
        view_state = "renewal_pending"
    elif summary["status"] == "active" and summary["planKey"] in PAID_PLANS:
        view_state = "mismatched" if current and selected.status == "mismatched" else "confirmed"
    elif summary["reviewCheckout"]:
        selected = summary["reviewCheckout"]
        view_state = "review"
    elif summary["pendingCheckout"]:
        selected = summary["pendingCheckout"]
        view_state = "pending"
        base = checkout_url(selected.plan)
        if base and selected.provider == str(settings.BILLING_PROVIDER or "").strip().lower():
            resume_url = build_checkout_url(base, selected.reference, selected.provider)
    elif summary["status"] in ("paused", "past_due", "pending"):
        view_state = summary["status"]
    elif selected and selected.status in ("canceled", "expired", "failed"):
        view_state = selected.status
    elif summary["status"] in ("canceled", "expired"):
        view_state = "subscription_canceled"
    elif not summary["liveBillingEnabled"] and summary["status"] in ("free", "preview"):
        view_state = "disabled"
    else:
        view_state = "free"

    return render(request, "billing_status.html", {
        **_public_context(request),
        "billing": summary,
        "view_state": view_state,
        "latest_checkout": selected,
        "attempt_scoped": attempt_scoped,
        "resume_url": resume_url,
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
            # Lock User row first to match start_or_resume_checkout and apply_event lock order.
            locked_user = get_user_model().objects.select_for_update().filter(pk=user.pk).first()
            if not locked_user:
                return account_message(request, "Account already closed", "No further changes were made.", 404)
            expire_stale_checkouts(locked_user)
            unresolved = CheckoutSession.objects.select_for_update().filter(
                user=locked_user, status__in=("pending", "review")
            ).first()
            if unresolved:
                if unresolved.status == "review":
                    return account_message(
                        request,
                        "Payment under review",
                        "A payment activation for your account is still under review. Wait for reconciliation "
                        "before deleting your account so no payment reference is lost.",
                        409,
                    )
                return account_message(
                    request,
                    "Payment confirmation pending",
                    "You have an unresolved checkout attempt. Cancel the pending checkout or wait for confirmation "
                    "in Account settings before deleting your account.",
                    409,
                )
            locked_sub = Subscription.objects.select_for_update().filter(user=locked_user).first()
            if has_external_subscription(locked_sub) and locked_sub.provider == "razorpay":
                return account_message(request, "Cancel your subscription first",
                                       "Wait for your Razorpay subscription to end before deleting the account. "
                                       "You can still export your work.", 409)
            if has_external_subscription(locked_sub) and request.POST.get("confirm_subscription_cancel") != "yes":
                return account_message(
                    request,
                    "Subscription confirmation required",
                    "Deleting Indexleaf does not automatically cancel your external subscription. "
                    "Confirm that you understand before closing your account.",
                    400,
                )
            shelf = Library.objects.select_for_update().filter(owner=locked_user).first()
            names = list(shelf.papers.exclude(document="").values_list("document", flat=True)) if shelf else []
            for name in names:
                schedule_removal(name)
            locked_user.delete()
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
