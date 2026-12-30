"""Entrypoint for the optional hosted preview."""
import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.hosted")
application = get_wsgi_application()
