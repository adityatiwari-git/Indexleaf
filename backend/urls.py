from django.conf import settings
from django.contrib.auth.views import LogoutView
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.static import serve
from . import api, billing, pages, public_search, reviews
from .accounts import (
    PasswordResetCompletePage, PasswordResetConfirmPage, PasswordResetDonePage,
    PasswordResetRequest, Register, SignIn, VerifyEmailConfirm, VerifyEmailResend,
    is_email_verified,
)
from .plans import PLANS, plan_for
from .models import Library


@never_cache
@require_safe
def home(request):
    if settings.HOSTED and not request.user.is_authenticated and request.GET.get("guest") != "1":
        return redirect("/welcome/")
    access = {
        "current": plan_for(request.user),
        "plans": PLANS,
        "hosted": settings.HOSTED,
        "privatePreview": bool(settings.SIGNUP_CODE),
        "checkoutEnabled": bool(billing.checkout_urls()),
        "emailVerified": is_email_verified(request.user) if request.user.is_authenticated else None,
    }
    return render(request, "index.html", {"access": access})


@never_cache
@require_safe
def session(request):
    user = request.user
    if not user.is_authenticated:
        return JsonResponse({"id": None})
    revision = Library.objects.filter(owner=user).values_list("revision", flat=True).first()
    return JsonResponse({
        "id": user.pk,
        "revision": revision or 0,
        "plan": plan_for(user),
        "emailVerified": is_email_verified(user),
    })


@never_cache
@require_safe
def health(request):
    try:
        Library.objects.exists()
    except DatabaseError:
        return JsonResponse({"ready": False}, status=503)
    return JsonResponse({"ready": True})


def asset(request, path):
    response = serve(request, path, document_root=settings.APP_DIR)
    if path.endswith((".js", ".mjs")):
        response["Content-Type"] = "text/javascript"
    response["Cache-Control"] = "no-cache"
    return response


urlpatterns = [
    path("", home),
    path("index.html", home),
    path("welcome/", pages.welcome, name="welcome"),
    path("compare-research-papers/", pages.public_guide, {"page": "compare"}, name="compare-papers"),
    path("research-paper-analysis/", pages.public_guide, {"page": "analysis"}, name="paper-analysis"),
    path("examples/Field-A.pdf", pages.practice_pdf, {"letter": "A"}),
    path("examples/Field-B.pdf", pages.practice_pdf, {"letter": "B"}),
    path("sitemap.xml", public_search.sitemap, name="sitemap"),
    path("robots.txt", public_search.robots, name="robots"),
    path("pricing/", pages.pricing, name="pricing"),
    path("terms/", pages.terms, name="terms"),
    path("contact/", pages.policy_page, {"doc": "contact"}, name="contact"),
    path("refunds/", pages.policy_page, {"doc": "refunds"}, name="refunds"),
    path("about/", pages.policy_page, {"doc": "about"}, name="about"),
    path("privacy/", pages.privacy, name="privacy"),
    path("account/", pages.account_settings, name="account-settings"),
    path("account/billing/checkout/", pages.billing_checkout, name="billing-checkout"),
    path("account/billing/resume/", pages.billing_resume, name="billing-resume"),
    path("account/billing/stop/", pages.billing_stop, name="billing-stop"),
    path("account/billing/cancel/", pages.billing_cancel, name="billing-cancel"),
    path("account/billing/status/", pages.billing_status, name="billing-status"),
    path("account/export/", pages.account_export, name="account-export"),
    path("account/restore/", pages.account_restore, name="account-restore"),
    path("account/delete/", pages.account_delete, name="account-delete"),
    path("healthz/", health),
    path("login/", never_cache(SignIn.as_view())),
    path("register/", never_cache(Register.as_view())),
    path("logout/", LogoutView.as_view()),
    path("verify-email/resend/", never_cache(VerifyEmailResend.as_view()), name="verify-email-resend"),
    path("verify-email/<str:uidb64>/<str:token>/", never_cache(VerifyEmailConfirm.as_view()), name="verify-email-confirm"),
    path("password-reset/", never_cache(PasswordResetRequest.as_view()), name="password-reset"),
    path("password-reset/done/", never_cache(PasswordResetDonePage.as_view()), name="password-reset-done"),
    path("password-reset/<str:uidb64>/<str:token>/", never_cache(PasswordResetConfirmPage.as_view()), name="password-reset-confirm"),
    path("password-reset/complete/", never_cache(PasswordResetCompletePage.as_view()), name="password-reset-complete"),
    path("api/billing/webhook/", billing.billing_webhook, name="billing-webhook"),
    path("api/session/", session),
    path("api/library/", api.library),
    path("api/search/", api.search_papers),
    path("api/reports/comparison/", api.comparison_report),
    path("api/documents/<str:key>/", api.document),
    path("api/reviews/", reviews.reviews_list),
    path("api/reviews/restore/", reviews.review_restore),
    path("api/reviews/<str:key>/", reviews.review_detail),
    path("api/reviews/<str:key>/report/", reviews.review_report),
    re_path(r"^(?P<path>(js|style|icons|fonts|pdfjs|downloads)/.+|covers\.webp)$", asset),
]
