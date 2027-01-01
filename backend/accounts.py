"""Email sign-in, verification, and password reset using Django's validators, tokens, and CSRF forms."""
import logging
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views import View
from django.views.generic import FormView
from .models import UserVerification


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """Invalidates verification links automatically after verification or email change."""

    def _make_hash_value(self, user, timestamp):
        verified = getattr(getattr(user, "verification", None), "email_verified", False)
        return f"{user.pk}{user.email}{verified}{timestamp}"


email_verification_tokens = EmailVerificationTokenGenerator()


def email_field(label="Email"):
    return forms.EmailField(label=label, max_length=150, widget=forms.EmailInput(attrs={
        "autocomplete": "username", "autocapitalize": "none", "autofocus": True,
    }))


def is_email_verified(user):
    record = UserVerification.objects.filter(user=user).first()
    return bool(record and record.email_verified)


def client_address(request):
    """Caddy overwrites X-Forwarded-For with exactly one address on the VPS."""
    from ipaddress import ip_address
    peer = request.META.get("REMOTE_ADDR")
    if settings.TRUST_LOCAL_PROXY and peer in {"127.0.0.1", "::1"}:
        try:
            return str(ip_address(request.META.get("HTTP_X_FORWARDED_FOR", "")))
        except ValueError:
            pass
    return peer


def rate_limited(request, scope, limit=12, window=300):
    key = f"accounts:{scope}:{client_address(request)}"
    return cache.get(key, 0) >= limit


def record_attempt(request, scope, window=300):
    key = f"accounts:{scope}:{client_address(request)}"
    if not cache.add(key, 1, timeout=window):
        cache.incr(key)


def deliver(**message):
    # An unavailable SMTP backend must not invalidate an already committed registration.
    if settings.EMAIL_BACKEND == "django.core.mail.backends.dummy.EmailBackend":
        return False
    try:
        if send_mail(**message):
            return True
    except Exception as error:
        logging.getLogger(__name__).warning("Email delivery failed (%s)", type(error).__name__)
        return False
    logging.getLogger(__name__).warning("Email backend accepted no messages")
    return False


def send_verification_email(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_tokens.make_token(user)
    path = reverse("verify-email-confirm", args=[uid, token])
    url = request.build_absolute_uri(path)
    return deliver(
        subject="Verify your Indexleaf email",
        message=(
            "Welcome to Indexleaf.\n\n"
            f"Confirm your email address by opening this link (valid for 1 hour):\n{url}\n\n"
            "If you did not create an Indexleaf account, you can ignore this message."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


def send_password_reset_email(request, user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    path = reverse("password-reset-confirm", args=[uid, token])
    url = request.build_absolute_uri(path)
    return deliver(
        subject="Reset your Indexleaf password",
        message=(
            "We received a request to reset the password for your Indexleaf account.\n\n"
            f"Choose a new password using this link (valid for 1 hour):\n{url}\n\n"
            "If you did not request this, you can safely ignore this email."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )


def decode_user(uidb64):
    User = get_user_model()
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        return User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        return None


class SignInForm(AuthenticationForm):
    username = email_field()
    error_messages = {
        "invalid_login": "The email or password is incorrect.",
        "inactive": "This account is inactive.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].lower()


class RegisterForm(UserCreationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if settings.SIGNUP_CODE:
            self.fields["invitation"] = forms.CharField(
                label="Preview invitation code", max_length=256,
                widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
            )

    def clean_invitation(self):
        if not constant_time_compare(self.cleaned_data["invitation"], settings.SIGNUP_CODE):
            raise forms.ValidationError("Check the preview invitation code.")
        return ""

    # The built-in User model already enforces uniqueness on username.
    username = email_field()
    password2 = forms.CharField(label="Confirm password", strip=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_username(self):
        email = self.cleaned_data["username"].lower()
        if self._meta.model.objects.filter(username=email).exists():
            raise forms.ValidationError("This email is registered. Try logging in.")
        return email

    def save(self, commit=True):
        self.instance.email = self.cleaned_data["username"]
        return super().save(commit)


class EmailOnlyForm(forms.Form):
    email = email_field()

    def clean_email(self):
        return self.cleaned_data["email"].lower()


class AccountPage:
    template_name = "account.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(hosted=settings.HOSTED, **kwargs)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("/")
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        # A simple per-process limit for the local app.
        if rate_limited(request, "auth"):
            response = self.render_to_response({"form": self.form_class(), "limited": True,
                                                **(self.extra_context or {})}, status=429)
            response["Retry-After"] = "300"
            return response
        result = super().post(request, *args, **kwargs)
        if result.status_code == 200:
            record_attempt(request, "auth")
        return result


class SignIn(AccountPage, LoginView):
    form_class = SignInForm
    authentication_form = SignInForm

    def form_valid(self, form):
        user = form.get_user()
        if settings.REQUIRE_EMAIL_VERIFICATION and not is_email_verified(user):
            form.add_error(None, "Please verify your email address before logging in.")
            return self.render_to_response(self.get_context_data(form=form, needs_verification=True), status=200)
        return super().form_valid(form)


class Register(AccountPage, FormView):
    form_class = RegisterForm
    extra_context = {"register": True}

    def dispatch(self, request, *args, **kwargs):
        if not settings.REGISTRATION_OPEN and not request.user.is_authenticated:
            return render(request, "account_message.html", {
                "title": "Registration closed",
                "heading": "Registration is currently closed",
                "message": "Existing accounts can still sign in.",
                "action_url": "/login/",
                "action_label": "Log in",
            }, status=403)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = form.save()
                UserVerification.objects.create(user=user, email_verified=False)
        except IntegrityError:
            form.add_error("username", "This email is registered. Try logging in.")
            return self.form_invalid(form)
        if not send_verification_email(self.request, user):
            if not settings.REQUIRE_EMAIL_VERIFICATION:
                login(self.request, user)
            return render(self.request, "account_message.html", {
                "title": "Account created",
                "heading": "Your account was created",
                "message": "We could not send the confirmation email. Try again with the same email address. You don’t need to register again.",
                "action_url": reverse("verify-email-resend"),
                "action_label": "Resend verification email",
            })
        if settings.REQUIRE_EMAIL_VERIFICATION:
            return render(self.request, "account_message.html", {
                "title": "Check your email",
                "heading": "Verify your email address",
                "message": f"We sent a confirmation link to {user.email}. Open that link within 1 hour, then log in.",
                "action_url": reverse("verify-email-resend"),
                "action_label": "Resend verification email",
            })
        login(self.request, user)
        return redirect("/")


class VerifyEmailConfirm(View):
    def get(self, request, uidb64, token):
        user = decode_user(uidb64)
        if user and email_verification_tokens.check_token(user, token):
            verification, _ = UserVerification.objects.get_or_create(user=user)
            if not verification.email_verified:
                verification.email_verified = True
                verification.verified_at = timezone.now()
                verification.save(update_fields=["email_verified", "verified_at"])
            return render(request, "account_message.html", {
                "title": "Email verified",
                "heading": "Your email is verified",
                "message": "Your Indexleaf email address has been confirmed. You can now use your account normally.",
                "action_url": "/" if request.user.is_authenticated else "/login/",
                "action_label": "Open Indexleaf" if request.user.is_authenticated else "Log in",
            })
        return render(request, "account_message.html", {
            "title": "Link expired",
            "heading": "Verification link is invalid or expired",
            "message": "Request a fresh verification link below.",
            "action_url": reverse("verify-email-resend"),
            "action_label": "Resend verification email",
            "error": True,
        }, status=400)


class VerifyEmailResend(FormView):
    template_name = "account.html"
    form_class = EmailOnlyForm

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            hosted=settings.HOSTED,
            mode="resend",
            page_title="Verify email",
            heading="Resend verification link",
            subtitle="Enter your account email and we will send a fresh confirmation link if it still needs verification.",
            submit_label="Send verification link",
            **kwargs,
        )

    def post(self, request, *args, **kwargs):
        if rate_limited(request, "verify-resend", limit=6):
            response = self.render_to_response(self.get_context_data(form=self.form_class(), limited=True), status=429)
            response["Retry-After"] = "300"
            return response
        record_attempt(request, "verify-resend")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        email = form.cleaned_data["email"]
        user = get_user_model().objects.filter(username=email).first()
        if user and user.email and not is_email_verified(user):
            send_verification_email(self.request, user)
        # Always return a neutral message so account existence cannot be probed.
        return render(self.request, "account_message.html", {
            "title": "Check your inbox",
            "heading": "Verification email sent if needed",
            "message": "If your account still needs verification, check your inbox. Try again later if no message arrives.",
            "action_url": "/" if self.request.user.is_authenticated else "/login/",
            "action_label": "Back to Indexleaf" if self.request.user.is_authenticated else "Back to log in",
        })


class PasswordResetRequest(FormView):
    template_name = "account.html"
    form_class = EmailOnlyForm

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            hosted=settings.HOSTED,
            mode="reset-request",
            page_title="Reset password",
            heading="Forgot your password?",
            subtitle="Enter your account email and we will send a password reset link.",
            submit_label="Send reset link",
            **kwargs,
        )

    def post(self, request, *args, **kwargs):
        if rate_limited(request, "pw-reset", limit=6):
            response = self.render_to_response(self.get_context_data(form=self.form_class(), limited=True), status=429)
            response["Retry-After"] = "300"
            return response
        record_attempt(request, "pw-reset")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        email = form.cleaned_data["email"]
        user = get_user_model().objects.filter(username=email, is_active=True).first()
        if user and user.email and user.has_usable_password():
            send_password_reset_email(self.request, user)
        return redirect("password-reset-done")


class PasswordResetDonePage(View):
    def get(self, request):
        return render(request, "account_message.html", {
            "title": "Check your email",
            "heading": "Reset link sent if account exists",
            "message": "Check your inbox for a reset link. Links expire in one hour. If nothing arrives, try again later.",
            "action_url": "/login/",
            "action_label": "Back to log in",
        })


class PasswordResetConfirmPage(FormView):
    template_name = "account.html"
    form_class = SetPasswordForm

    def dispatch(self, request, *args, **kwargs):
        self.target_user = decode_user(kwargs["uidb64"])
        token = kwargs["token"]
        if not (self.target_user and self.target_user.is_active and default_token_generator.check_token(self.target_user, token)):
            return render(request, "account_message.html", {
                "title": "Link expired",
                "heading": "Reset link is invalid or expired",
                "message": "Password reset links expire after 1 hour or once used. Request a new link to continue.",
                "action_url": reverse("password-reset"),
                "action_label": "Request new reset link",
                "error": True,
            }, status=400)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.target_user
        return kwargs

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            hosted=settings.HOSTED,
            mode="reset-confirm",
            page_title="Choose new password",
            heading="Choose a new password",
            subtitle=f"Resetting password for {self.target_user.email}.",
            submit_label="Save new password",
            **kwargs,
        )

    def form_valid(self, form):
        form.save()
        return redirect("password-reset-complete")


class PasswordResetCompletePage(View):
    def get(self, request):
        return render(request, "account_message.html", {
            "title": "Password updated",
            "heading": "Your password has been updated",
            "message": "You can now log in with your new password.",
            "action_url": "/login/",
            "action_label": "Log in",
        })
