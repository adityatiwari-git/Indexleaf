"""Optional HTTPS preview. The local launcher always defaults to backend.settings."""
import re
from email.utils import parseaddr
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email
import dj_database_url
from .settings import *  # noqa: F403


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Set {name} to start the hosted preview.")
    return value


HOSTED = True
SECRET_KEY = required("INDEXLEAF_SECRET_KEY")
if len(SECRET_KEY) < 50 or len(set(SECRET_KEY)) < 8:
    raise ImproperlyConfigured("Use a long, random INDEXLEAF_SECRET_KEY.")
SIGNUP_CODE = os.environ.get("INDEXLEAF_SIGNUP_CODE", "").strip()
# An omitted invitation secret should neither break startup nor open a private preview.
REGISTRATION_OPEN = bool(SIGNUP_CODE) or os.environ.get("INDEXLEAF_PUBLIC_SIGNUP") == "1"
if SIGNUP_CODE and len(SIGNUP_CODE) < 12:
    raise ImproperlyConfigured("Use at least 12 characters for the preview signup code.")
host = os.environ.get("INDEXLEAF_HOST") or required("RENDER_EXTERNAL_HOSTNAME")
if any(part in host for part in ("*", "/", ":", " ")) or host.startswith("."):
    raise ImproperlyConfigured("Provide the exact site hostname without a scheme or port.")
ALLOWED_HOSTS = [host]

database_url = required("DATABASE_URL")
if not database_url.startswith(("postgres://", "postgresql://")):
    raise ImproperlyConfigured("The hosted preview requires PostgreSQL.")
DATABASES = {"default": dj_database_url.parse(database_url, conn_max_age=60, conn_health_checks=True)}
s3_bucket = os.environ.get("S3_BUCKET", "").strip()
if s3_bucket:
    S3_BUCKET = s3_bucket
    S3_ACCESS_KEY_ID = required("S3_ACCESS_KEY_ID")
    S3_SECRET_ACCESS_KEY = required("S3_SECRET_ACCESS_KEY")
    S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL", "").strip() or None
    S3_REGION = os.environ.get("S3_REGION", "auto").strip() or "auto"
    S3_PREFIX = os.environ.get("S3_PREFIX", "documents").strip().strip("/")
    DEFAULT_STORAGE_BACKEND = "backend.storage.S3DocumentStorage"
else:
    DEFAULT_STORAGE_BACKEND = "backend.storage.DatabaseStorage"

STORAGES = {
    "default": {"BACKEND": DEFAULT_STORAGE_BACKEND},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# The local launcher prints reset links. A hosted server must never write them to logs.
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
email_host = os.environ.get("EMAIL_HOST", "").strip()
if email_host:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = email_host
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "").strip()
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "true").strip().lower() not in ("0", "false", "no")
    EMAIL_USE_SSL = os.getenv("EMAIL_USE_SSL") == "1"
    if EMAIL_USE_TLS and EMAIL_USE_SSL:
        raise ImproperlyConfigured("Use either STARTTLS or implicit TLS for SMTP.")
    EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", DEFAULT_FROM_EMAIL).strip() or DEFAULT_FROM_EMAIL
REQUIRE_EMAIL_VERIFICATION = os.environ.get("INDEXLEAF_REQUIRE_EMAIL_VERIFICATION", "").strip().lower() in ("1", "true", "yes")
if not email_host and REQUIRE_EMAIL_VERIFICATION:
    raise ImproperlyConfigured("Configure EMAIL_HOST before requiring email verification.")
BILLING_PROVIDER = os.environ.get("INDEXLEAF_BILLING_PROVIDER", "preview").strip().lower() or "preview"
BILLING_WEBHOOK_SECRET = os.environ.get("INDEXLEAF_BILLING_WEBHOOK_SECRET", "").strip()
if BILLING_PROVIDER not in ("preview", "paddle", "razorpay", "lemonsqueezy", "custom"):
    raise ImproperlyConfigured("Unknown INDEXLEAF_BILLING_PROVIDER.")
_paddle_tol = os.environ.get("INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE", "5").strip()
try:
    PADDLE_WEBHOOK_TOLERANCE = int(_paddle_tol)
except ValueError as exc:
    raise ImproperlyConfigured("INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE must be a non-negative integer.") from exc
if PADDLE_WEBHOOK_TOLERANCE < 0:
    raise ImproperlyConfigured("INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE must be a non-negative integer.")
CHECKOUT_URL = os.environ.get("INDEXLEAF_CHECKOUT_URL", "").strip()
CHECKOUT_URLS = {
    "starter": os.environ.get("INDEXLEAF_CHECKOUT_URL_STARTER", "").strip(),
    "pro": os.environ.get("INDEXLEAF_CHECKOUT_URL_PRO", "").strip(),
    "researcher": os.environ.get("INDEXLEAF_CHECKOUT_URL_RESEARCHER", "").strip(),
}
LEMONSQUEEZY_TEST_MODE = os.getenv("INDEXLEAF_LEMONSQUEEZY_TEST_MODE", "") == "1"
LEMONSQUEEZY_VARIANTS = {
    tier: os.getenv(f"INDEXLEAF_LEMONSQUEEZY_VARIANT_{tier.upper()}", "").strip()
    for tier in CHECKOUT_URLS
}
_variants = [v for v in LEMONSQUEEZY_VARIANTS.values() if v]
if len(set(_variants)) != len(_variants) or any(not v.isascii() or not v.isdigit() for v in _variants):
    raise ImproperlyConfigured("Each Lemon Squeezy tier needs a distinct numeric variant ID.")
BILLING_PORTAL_URL = os.environ.get("INDEXLEAF_BILLING_PORTAL_URL", "").strip()
if CHECKOUT_URL and not CHECKOUT_URL.startswith("https://"):
    raise ImproperlyConfigured("INDEXLEAF_CHECKOUT_URL must use https://.")
for _tier, _tier_url in CHECKOUT_URLS.items():
    if _tier_url and not _tier_url.startswith("https://"):
        raise ImproperlyConfigured(f"INDEXLEAF_CHECKOUT_URL_{_tier.upper()} must use https://.")
if BILLING_PORTAL_URL and not BILLING_PORTAL_URL.startswith("https://"):
    raise ImproperlyConfigured("INDEXLEAF_BILLING_PORTAL_URL must use https://.")
CONTACT_EMAIL = os.environ.get("INDEXLEAF_CONTACT_EMAIL", "").strip()

OPERATOR_NAME = os.getenv("INDEXLEAF_OPERATOR_NAME", "").strip()
OPERATOR_ADDRESS = os.getenv("INDEXLEAF_OPERATOR_ADDRESS", "").strip()
POLICY_APPROVED = os.getenv("INDEXLEAF_POLICY_APPROVED") == "1"
TRUST_LOCAL_PROXY = os.getenv("INDEXLEAF_TRUST_LOCAL_PROXY") == "1"
if POLICY_APPROVED:
    required("INDEXLEAF_OPERATOR_NAME")
    try:
        validate_email(required("INDEXLEAF_CONTACT_EMAIL"))
    except ValidationError as exc:
        raise ImproperlyConfigured("Set a valid public contact address.") from exc
if REGISTRATION_OPEN and not SIGNUP_CODE:
    if not POLICY_APPROVED or not REQUIRE_EMAIL_VERIFICATION:
        raise ImproperlyConfigured("Public signup requires approved policy pages and email verification.")
    try:
        validate_email(parseaddr(required("DEFAULT_FROM_EMAIL"))[1])
    except ValidationError as exc:
        raise ImproperlyConfigured("Set a valid sender address.") from exc
    if not (EMAIL_USE_TLS or EMAIL_USE_SSL):
        raise ImproperlyConfigured("Use encrypted SMTP for public signup.")

if BILLING_PROVIDER == "razorpay":
    RAZORPAY_MODE = os.getenv("INDEXLEAF_RAZORPAY_MODE", "test").strip()
    RAZORPAY_KEY_ID = required("INDEXLEAF_RAZORPAY_KEY_ID")
    RAZORPAY_KEY_SECRET = required("INDEXLEAF_RAZORPAY_KEY_SECRET")
    RAZORPAY_CHECKOUT = os.getenv("INDEXLEAF_RAZORPAY_CHECKOUT") == "1"
    if RAZORPAY_MODE not in ("test", "live") or not RAZORPAY_KEY_ID.startswith(f"rzp_{RAZORPAY_MODE}_"):
        raise ImproperlyConfigured("Razorpay key and environment must match.")
    if required("INDEXLEAF_BILLING_WEBHOOK_SECRET") in (RAZORPAY_KEY_SECRET, SECRET_KEY):
        raise ImproperlyConfigured("Choose a separate webhook signing secret.")
    RAZORPAY_PLANS = {tier: os.getenv(f"INDEXLEAF_RAZORPAY_PLAN_{tier.upper()}", "").strip()
                       for tier in CHECKOUT_URLS}
    ids = [key for key in RAZORPAY_PLANS.values() if key]
    if not ids or len(ids) != len(set(ids)) or any(not re.fullmatch(r"plan_[A-Za-z0-9]+", key) for key in ids):
        raise ImproperlyConfigured("Configure at least one distinct Razorpay plan ID.")
    if RAZORPAY_CHECKOUT and RAZORPAY_MODE == "live" and not (POLICY_APPROVED and REQUIRE_EMAIL_VERIFICATION):
        raise ImproperlyConfigured("Live checkout requires approved policy pages and email verification.")
    if RAZORPAY_CHECKOUT and RAZORPAY_MODE == "test" and REGISTRATION_OPEN and not SIGNUP_CODE:
        raise ImproperlyConfigured("Only enable test checkout on an isolated, private instance.")

# Only use behind a trusted reverse proxy that sets X-Forwarded-Proto itself.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 3600
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_SECURE = True
INSTALLED_APPS = [*INSTALLED_APPS, "django.contrib.staticfiles"]
MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [APP_DIR]
WHITENOISE_ROOT = STATIC_ROOT
WHITENOISE_MAX_AGE = 0
WHITENOISE_MIMETYPES = {".mjs": "text/javascript", ".js": "text/javascript", ".csv": "text/csv"}
