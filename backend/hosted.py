"""Optional HTTPS preview. The local launcher always defaults to backend.settings."""
from django.core.exceptions import ImproperlyConfigured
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
SIGNUP_CODE = required("INDEXLEAF_SIGNUP_CODE")
if len(SIGNUP_CODE) < 12:
    raise ImproperlyConfigured("Use at least 12 characters for the preview signup code.")
host = os.environ.get("INDEXLEAF_HOST") or required("RENDER_EXTERNAL_HOSTNAME")
if any(part in host for part in ("*", "/", ":", " ")) or host.startswith("."):
    raise ImproperlyConfigured("Provide the exact site hostname without a scheme or port.")
ALLOWED_HOSTS = [host]

database_url = required("DATABASE_URL")
if not database_url.startswith(("postgres://", "postgresql://")):
    raise ImproperlyConfigured("The hosted preview requires PostgreSQL.")
DATABASES = {"default": dj_database_url.parse(database_url, conn_max_age=60, conn_health_checks=True)}
STORAGES = {
    "default": {"BACKEND": "backend.storage.DatabaseStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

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
WHITENOISE_MIMETYPES = {".mjs": "text/javascript", ".js": "text/javascript"}
