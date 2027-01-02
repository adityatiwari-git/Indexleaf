from uuid import uuid4
from django.conf import settings
from django.db import models


class Library(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    preferences = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)


def document_path(paper, filename):
    # Never use an uploaded filename as a storage path.
    return f"{paper.library_id}/{uuid4().hex}.pdf"


class StoredDocument(models.Model):
    """Optional private PDF store. Library metadata queries never select the bytes."""
    name = models.CharField(max_length=100, primary_key=True)
    content = models.BinaryField()


class Paper(models.Model):
    library = models.ForeignKey(Library, related_name="papers", on_delete=models.CASCADE)
    key = models.CharField(max_length=60)
    # Preserve the existing paper format used in the UI and Indexleaf backups.
    details = models.JSONField()
    document = models.FileField(upload_to=document_path, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["library", "key"], name="paper_in_library")
        ]


class Review(models.Model):
    """Independent systematic review workspace sharing ownership with Library."""
    library = models.ForeignKey(Library, related_name="reviews", on_delete=models.CASCADE)
    key = models.CharField(max_length=60)
    title = models.CharField(max_length=300)
    is_example = models.BooleanField(default=False)
    data = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["library", "key"], name="review_in_library")
        ]


class UserVerification(models.Model):
    """Tracks email verification status separately so existing auth_user rows stay untouched."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, related_name="verification", on_delete=models.CASCADE)
    email_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)


class Subscription(models.Model):
    """Stores billing status independently of any single payment provider."""
    STATUS_CHOICES = [
        ("preview", "Preview"),
        ("active", "Active"),
        ("pending", "Pending"),
        ("paused", "Paused"),
        ("past_due", "Past due"),
        ("canceled", "Canceled"),
    ]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, related_name="subscription", on_delete=models.CASCADE)
    provider = models.CharField(max_length=40, default="preview")
    customer_id = models.CharField(max_length=120, blank=True)
    subscription_id = models.CharField(max_length=120, blank=True)
    plan = models.CharField(max_length=20, default="free")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="preview")
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at_period_end = models.BooleanField(default=False)
    last_event_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "subscription_id"], condition=~models.Q(subscription_id=""),
                name="one_owner_per_paid_subscription",
            )
        ]


class BillingEvent(models.Model):
    """Records processed webhook IDs so retried provider deliveries stay idempotent."""
    provider = models.CharField(max_length=40)
    event_id = models.CharField(max_length=120)
    event_type = models.CharField(max_length=80)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="one_billing_event_per_provider")
        ]


class PendingDocumentDeletion(models.Model):
    """Keep only an opaque storage key until the external store confirms removal."""
    name = models.CharField(max_length=100, primary_key=True)
    requested_at = models.DateTimeField(auto_now_add=True)


class CheckoutSession(models.Model):
    """Server-generated identifier binding a hosted checkout attempt to one user."""
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("mismatched", "Email mismatch"),
        ("review", "Payment under review"),
        ("canceled", "Canceled"),
        ("expired", "Expired"),
        ("failed", "Failed"),
    ]
    reference = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="checkout_sessions", on_delete=models.CASCADE)
    provider = models.CharField(max_length=40, default="preview")
    plan = models.CharField(max_length=20, default="pro")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    checkout_email = models.CharField(max_length=254, blank=True)
    subscription_id = models.CharField(max_length=120, blank=True)
    note = models.CharField(max_length=240, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status="pending"),
                name="one_pending_checkout_per_user",
            )
        ]


class UnmatchedBillingEvent(models.Model):
    """Minimal reconciliation record when a payment cannot be safely matched to one account."""
    provider = models.CharField(max_length=40)
    event_id = models.CharField(max_length=120)
    event_type = models.CharField(max_length=80)
    subscription_id = models.CharField(max_length=120, blank=True)
    account_ref = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=60)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "event_id"], name="one_unmatched_event_per_provider")
        ]
