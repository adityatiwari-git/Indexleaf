from django.conf import settings
from django.contrib.auth.views import LogoutView
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import path, re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from django.views.static import serve
from . import api
from .accounts import Register, SignIn
from .plans import PLANS, plan_for


@never_cache
@require_safe
def home(request):
    access = {"current": plan_for(request.user), "plans": PLANS}
    return render(request, "index.html", {"access": access})


@never_cache
@require_safe
def session(request):
    return JsonResponse({"id": request.user.pk})


def asset(request, path):
    response = serve(request, path, document_root=settings.APP_DIR)
    if path.endswith((".js", ".mjs")):
        response["Content-Type"] = "text/javascript"
    response["Cache-Control"] = "no-cache"
    return response


urlpatterns = [
    path("", home),
    path("index.html", home),
    path("login/", never_cache(SignIn.as_view())),
    path("register/", never_cache(Register.as_view())),
    path("logout/", LogoutView.as_view()),
    path("api/session/", session),
    path("api/library/", api.library),
    path("api/reports/comparison/", api.comparison_report),
    path("api/documents/<str:key>/", api.document),
    re_path(r"^(?P<path>(js|style|icons|fonts|pdfjs)/.+|covers\.webp)$", asset),
]
