"""Recoverable cleanup for PDFs outside the database transaction."""
import logging

from django.core.files.storage import default_storage
from django.db import transaction
from .models import PendingDocumentDeletion


def schedule_removal(name):
    """Called in the transaction that drops the attachment reference."""
    if getattr(default_storage, "transactional", False):
        default_storage.delete(name)
        return
    PendingDocumentDeletion.objects.get_or_create(name=name)
    transaction.on_commit(lambda: remove_pending(name), robust=True)


def remove_pending(name):
    if not PendingDocumentDeletion.objects.filter(pk=name).exists():
        return True
    try:
        default_storage.delete(name)
        if default_storage.exists(name):
            return False
    except FileNotFoundError:
        pass
    except Exception as error:
        logging.getLogger(__name__).warning("PDF removal pending (%s)", type(error).__name__)
        return False
    PendingDocumentDeletion.objects.filter(pk=name).delete()
    return True
