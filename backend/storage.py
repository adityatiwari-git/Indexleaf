"""Storage for small hosted previews without a persistent web server disk."""
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.db.models.functions import Length
from .models import StoredDocument


class DatabaseStorage(Storage):
    def _save(self, name, content):
        StoredDocument.objects.create(name=name, content=content.read())
        return name

    def _open(self, name, mode="rb"):
        try:
            item = StoredDocument.objects.get(pk=name)
        except StoredDocument.DoesNotExist as error:
            raise FileNotFoundError(name) from error
        return ContentFile(bytes(item.content), name=name)

    def exists(self, name):
        return StoredDocument.objects.filter(pk=name).exists()

    def delete(self, name):
        StoredDocument.objects.filter(pk=name).delete()

    def size(self, name):
        return StoredDocument.objects.annotate(n=Length("content")).values_list("n", flat=True).get(pk=name)
