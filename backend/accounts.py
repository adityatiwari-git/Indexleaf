"""Email sign-in with Django's password validators, sessions and CSRF forms."""
from django import forms
from django.contrib.auth import login
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.views.generic import FormView


def email_field():
    return forms.EmailField(label="Email", max_length=150, widget=forms.EmailInput(attrs={
        "autocomplete": "username", "autocapitalize": "none", "autofocus": True,
    }))


class SignInForm(AuthenticationForm):
    username = email_field()
    error_messages = {
        "invalid_login": "The email or password is incorrect.",
        "inactive": "This account is inactive.",
    }

    def clean_username(self):
        return self.cleaned_data["username"].lower()


class RegisterForm(UserCreationForm):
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


class AccountPage:
    template_name = "account.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("/")
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        # A simple per-process limit for the local app.
        key = f"accounts:{request.META.get('REMOTE_ADDR')}"
        if cache.get(key, 0) >= 12:
            response = self.render_to_response({"form": self.form_class(), "limited": True,
                                                **(self.extra_context or {})}, status=429)
            response["Retry-After"] = "300"
            return response
        result = super().post(request, *args, **kwargs)
        if result.status_code == 200:
            if not cache.add(key, 1, timeout=300):
                cache.incr(key)
        return result


class SignIn(AccountPage, LoginView):
    form_class = SignInForm
    authentication_form = SignInForm


class Register(AccountPage, FormView):
    form_class = RegisterForm
    extra_context = {"register": True}

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = form.save()
        except IntegrityError:
            form.add_error("username", "This email is registered. Try logging in.")
            return self.form_invalid(form)
        login(self.request, user)
        return redirect("/")
