# Additive migration adding Payment under review status and backfilling any null expiry rows from earlier 0008 installs.
from datetime import timedelta
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def reconcile_null_expiry_pending_checkouts(apps, schema_editor):
    """Idempotently backfill expires_at and expire overdue pending rows on databases already at 0008."""
    CheckoutSession = apps.get_model("backend", "CheckoutSession")
    db_alias = schema_editor.connection.alias
    now = timezone.now()
    ttl = timedelta(minutes=max(1, int(getattr(settings, "CHECKOUT_SESSION_TTL_MINUTES", 30))))
    seen_users = set()

    pending_rows = CheckoutSession.objects.using(db_alias).filter(status="pending").order_by(
        "user_id", "-created_at", "-pk"
    )
    for row in pending_rows.iterator():
        changed = []
        base_time = row.created_at or now
        if row.expires_at is None:
            row.expires_at = base_time + ttl
            changed.append("expires_at")

        if row.expires_at <= now:
            row.status = "expired"
            changed.append("status")
            if not row.note:
                row.note = "Checkout expired during migration upgrade."
                changed.append("note")
        elif row.user_id in seen_users:
            row.status = "expired"
            changed.append("status")
            if not row.note:
                row.note = "Superseded by a newer pending checkout during upgrade."
                changed.append("note")
        else:
            seen_users.add(row.user_id)

        if changed:
            row.updated_at = now
            changed.append("updated_at")
            row.save(using=db_alias, update_fields=changed)


class Migration(migrations.Migration):

    dependencies = [
        ('backend', '0008_checkout_hardening'),
    ]

    operations = [
        migrations.AlterField(
            model_name='checkoutsession',
            name='status',
            field=models.CharField(choices=[('pending', 'Pending'), ('confirmed', 'Confirmed'), ('mismatched', 'Email mismatch'), ('review', 'Payment under review'), ('canceled', 'Canceled'), ('expired', 'Expired'), ('failed', 'Failed')], default='pending', max_length=20),
        ),
        migrations.RunPython(reconcile_null_expiry_pending_checkouts, migrations.RunPython.noop),
    ]
