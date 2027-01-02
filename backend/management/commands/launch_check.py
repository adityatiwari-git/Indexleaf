"""Read-only release checks. Never send an email, initiate checkout, or print a secret."""
from email.utils import parseaddr

from django.conf import settings
from django.core.mail import get_connection
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from backend import razorpay
from backend.models import CheckoutSession, PendingDocumentDeletion, Subscription
from backend.plans import PAID_PLANS, PLAN_GROUPS
from django.contrib.auth import get_user_model


class Command(BaseCommand):
    help = "Check the hosted pilot, optional public and paid settings, SMTP login and Razorpay plan details."

    def add_arguments(self, parser):
        parser.add_argument("--public", action="store_true", help="Require public registration and approved policies.")
        parser.add_argument("--paid", action="store_true", help="Require live INR configuration for all three tiers.")
        parser.add_argument("--smtp", action="store_true", help="Open and close the configured SMTP connection.")
        parser.add_argument("--provider", action="store_true", help="Read plans via Razorpay. Never create a payment.")

    def handle(self, *args, **options):
        if not settings.HOSTED or connection.vendor != "postgresql":
            raise CommandError("Use backend.hosted with PostgreSQL. Local preview settings cannot launch.")
        problems = []
        executor = MigrationExecutor(connection)
        if executor.migration_plan(executor.loader.graph.leaf_nodes()):
            raise CommandError("Apply the database migrations first.")
        if not all((settings.SECURE_SSL_REDIRECT, settings.SESSION_COOKIE_SECURE, settings.CSRF_COOKIE_SECURE)):
            problems.append("Enable HTTPS and secure cookies.")
        email = settings.EMAIL_BACKEND.endswith(".smtp.EmailBackend") and settings.REQUIRE_EMAIL_VERIFICATION
        if not email or not (settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL):
            problems.append("Enable verified accounts and SMTP over TLS.")
        sender = parseaddr(settings.DEFAULT_FROM_EMAIL)[1]
        if "@" not in sender or sender.endswith((".local", ".test", ".invalid")):
            problems.append("Set a verified domain sender in DEFAULT_FROM_EMAIL.")
        if options["public"]:
            if not settings.REGISTRATION_OPEN or settings.SIGNUP_CODE:
                problems.append("Public registration is closed or invitation-only.")
            if not settings.POLICY_APPROVED or not settings.OPERATOR_NAME or not settings.CONTACT_EMAIL:
                problems.append("Check the public operator, support address and policies.")
            if get_user_model().objects.filter(groups__name__in=PLAN_GROUPS.values()).exists():
                problems.append("Remove test plan assignments before opening the production database.")
        if options["paid"]:
            if not razorpay.configured() or settings.RAZORPAY_MODE != "live":
                problems.append("Choose live Razorpay credentials for the live launch.")
            if not all(razorpay.available(tier) for tier in PAID_PLANS):
                problems.append("Live checkout for all three paid tiers is required for this check.")
            if Subscription.objects.filter(provider="razorpay", status="active", current_period_end=None).exists():
                problems.append("Reconcile active subscriptions missing a period end.")
        if PendingDocumentDeletion.objects.exists():
            problems.append("Check pending PDF removals.")
        if CheckoutSession.objects.filter(status="review").exists():
            problems.append("Resolve checkout attempts awaiting review.")
        if options["smtp"] and email:
            try:
                with get_connection():
                    pass
            except Exception:
                problems.append("SMTP connection or authentication failed.")
        if options["provider"]:
            if not razorpay.configured():
                problems.append("Set the Razorpay provider, webhook secret and API credentials first.")
            else:
                for tier in PAID_PLANS:
                    try:
                        razorpay.verify_plan(tier)
                    except razorpay.GatewayError:
                        problems.append(f"Check the {tier} provider plan, amount, INR currency and 30-day interval.")
        if problems:
            raise CommandError("\n".join(problems))
        self.stdout.write(self.style.SUCCESS("Requested configuration checks passed."))
        self.stdout.write("Confirm inbox delivery, webhook processing and offsite restore separately.")
