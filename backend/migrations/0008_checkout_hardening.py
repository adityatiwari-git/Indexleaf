# Additive migration for PR #10 checkout hardening: expiry, ordering, one pending checkout per user, and reconciliation.
from django.db import migrations, models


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
        migrations.AddConstraint(
            model_name='checkoutsession',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'pending')), fields=('user',), name='one_pending_checkout_per_user'),
        ),
    ]
