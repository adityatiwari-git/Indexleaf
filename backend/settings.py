"""Single-computer settings. Keep account files outside the public app directory."""
import os
from pathlib import Path
from django.core.management.utils import get_random_secret_key

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"
DATA = Path(os.environ.get("INDEXLEAF_DATA", BASE_DIR / "data")).resolve()
if DATA == APP_DIR or APP_DIR in DATA.parents:
    raise RuntimeError("Choose a private data directory outside app/.")
DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
MEDIA_ROOT = DATA / "documents"


def local_secret():
    path = DATA / "session.key"
    if not path.exists():
        with path.open("x", encoding="utf-8") as key:
            path.chmod(0o600)
            key.write(get_random_secret_key())
    return path.read_text(encoding="utf-8").strip()


SECRET_KEY = os.environ.get("INDEXLEAF_SECRET_KEY") or local_secret()
DEBUG = False
HOSTED = False
REQUIRE_EMAIL_VERIFICATION = False
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = "Indexleaf <noreply@indexleaf.local>"
PASSWORD_RESET_TIMEOUT = 60 * 60
BILLING_PROVIDER = "preview"
BILLING_WEBHOOK_SECRET = ""
LEMONSQUEEZY_VARIANTS = {}
LEMONSQUEEZY_TEST_MODE = False
PADDLE_WEBHOOK_TOLERANCE = 5
CHECKOUT_SESSION_TTL_MINUTES = 30
CHECKOUT_URL = ""
CHECKOUT_URLS = {
    "starter": "",
    "pro": "",
    "researcher": "",
}
BILLING_PORTAL_URL = ""
CONTACT_EMAIL = ""
OPERATOR_NAME = ""
OPERATOR_ADDRESS = ""
POLICY_APPROVED = False
TRUST_LOCAL_PROXY = False
RAZORPAY_KEY_ID = ""
RAZORPAY_KEY_SECRET = ""
RAZORPAY_PLANS = {}
RAZORPAY_MODE = "test"
RAZORPAY_CHECKOUT = False
SIGNUP_CODE = ""
REGISTRATION_OPEN = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
ROOT_URLCONF = "backend.urls"
INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "rest_framework", "backend",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "backend.public_search.search_headers",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [APP_DIR, BASE_DIR / "backend" / "templates"],
    "OPTIONS": {"context_processors": ["django.contrib.auth.context_processors.auth"]},
}]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": DATA / "indexleaf.sqlite3",
    "OPTIONS": {"timeout": 15},
}}
if os.getenv("INDEXLEAF_DB_NAME"):
    # psycopg reads PGHOST, PGPORT, PGUSER and PGPASSWORD from the environment.
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql", "NAME": os.environ["INDEXLEAF_DB_NAME"],
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"
LOGIN_URL = "/login/"
SESSION_COOKIE_NAME = "indexleaf_session"
CSRF_COOKIE_NAME = "indexleaf_csrf"
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 24 * 7
SECURE_REFERRER_POLICY = "same-origin"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
DATA_UPLOAD_MAX_MEMORY_SIZE = 110 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FILES = 30
FILE_UPLOAD_PERMISSIONS = 0o600
