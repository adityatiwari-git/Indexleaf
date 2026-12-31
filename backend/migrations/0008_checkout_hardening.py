# Additive migration for PR #10 checkout hardening: expiry, ordering, legacy backfill, unique pending constraint, and reconciliation.
from datetime import timedelta
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


def reconcile_legacy_pending_checkouts(apps, schema_editor):
    """Backfill expires_at, expire overdue rows, and keep at most one newest valid pending row per user."""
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
        ('backend', '0007_checkout_sessions'),
    ]

    operations = [
        migrations.CreateModel(
            name='UnmatchedBillingEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('provider', models.CharField(max_length=40)),
                ('event_id', models.CharField(max_length=120, unique=True)),
                ('event_type', models.CharField(max_length=80)),
                ('subscription_id', models.CharField(blank=True, max_length=120)),
                ('account_ref', models.CharField(blank=True, max_length=64)),
                ('reason', models.CharField(max_length=60)),
                ('received_at', models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.AddField(
            model_name='checkoutsession',
            name='expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='checkoutsession',
            name='last_event_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='checkoutsession',
            name='status',
            field=models.CharField(choices=[('pending', 'Pending'), ('confirmed', 'Confirmed'), ('mismatched', 'Email mismatch'), ('canceled', 'Canceled'), ('expired', 'Expired'), ('failed', 'Failed')], default='pending', max_length=20),
        ),
        migrations.RunPython(reconcile_legacy_pending_checkouts, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='checkoutsession',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'pending')), fields=('user',), name='one_pending_checkout_per_user'),
        ),
    ]
