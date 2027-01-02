"""Storage backends for hosted previews: PostgreSQL bytes or private S3/R2 object storage."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, SuspiciousOperation
from django.core.files.base import ContentFile
from django.core.files.storage import Storage
from django.db.models.functions import Length
from .models import StoredDocument


class DatabaseStorage(Storage):
    """Stores PDFs inside PostgreSQL for small previews with no persistent disk."""
    transactional = True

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


def _is_missing_s3_error(error):
    response = getattr(error, "response", None)
    if not isinstance(response, dict):
        return False
    code = str((response.get("Error") or {}).get("Code", ""))
    status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
    return code in ("404", "NoSuchKey", "NotFound") or status == 404


class S3DocumentStorage(Storage):
    """Private S3-compatible PDF store (Cloudflare R2, AWS S3, B2, MinIO).

    PDFs are never served via public URLs; Django always checks account ownership first.
    The hosted requirements include boto3. Local installations load it only when needed.
    """

    def __init__(self, *, client=None, bucket=None, prefix=None):
        self._client = client
        self.bucket = bucket if bucket is not None else getattr(settings, "S3_BUCKET", "")
        raw_prefix = prefix if prefix is not None else getattr(settings, "S3_PREFIX", "documents")
        self.prefix = str(raw_prefix).strip().strip("/")

    def _get_client(self):
        if self._client is not None:
            return self._client
        try:
            import boto3
        except ImportError as error:
            raise ImproperlyConfigured("Install boto3 to enable S3/R2 PDF object storage.") from error
        kwargs = {
            "aws_access_key_id": settings.S3_ACCESS_KEY_ID,
            "aws_secret_access_key": settings.S3_SECRET_ACCESS_KEY,
            "region_name": getattr(settings, "S3_REGION", "auto"),
        }
        endpoint = getattr(settings, "S3_ENDPOINT_URL", None)
        if endpoint:
            kwargs["endpoint_url"] = endpoint
        self._client = boto3.client("s3", **kwargs)
        return self._client

    def _key(self, name):
        clean = str(name or "")
        if not clean or clean.startswith(("/", "\\")) or "\\" in clean or "\x00" in clean:
            raise SuspiciousOperation("Invalid storage object path.")
        parts = clean.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise SuspiciousOperation("Invalid storage object path.")
        rel = "/".join(parts)
        return f"{self.prefix}/{rel}" if self.prefix else rel

    def _save(self, name, content):
        key = self._key(name)
        data = content.read()
        self._get_client().put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType="application/pdf",
        )
        return name

    def _open(self, name, mode="rb"):
        key = self._key(name)
        try:
            response = self._get_client().get_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if _is_missing_s3_error(error):
                raise FileNotFoundError(name) from error
            raise
        return ContentFile(response["Body"].read(), name=name)

    def exists(self, name):
        key = self._key(name)
        try:
            self._get_client().head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception as error:
            if _is_missing_s3_error(error):
                return False
            raise

    def delete(self, name):
        key = self._key(name)
        self._get_client().delete_object(Bucket=self.bucket, Key=key)

    def size(self, name):
        key = self._key(name)
        try:
            response = self._get_client().head_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if _is_missing_s3_error(error):
                raise FileNotFoundError(name) from error
            raise
        return int(response["ContentLength"])

    def url(self, name):
        raise NotImplementedError("PDFs are private and must be downloaded through Django.")
