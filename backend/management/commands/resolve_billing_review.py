"""Explicitly resolve a CheckoutSession flagged as Payment under review."""
from django.core.management.base import BaseCommand, CommandError
from backend.billing import resolve_checkout_review


class Command(BaseCommand):
    help = "Resolve a CheckoutSession in `review` state (release for retry or confirm the selected plan)."

    def add_arguments(self, parser):
        parser.add_argument("reference", help="Server-generated checkout reference (ilc_...).")
        parser.add_argument(
            "--resolution",
            required=True,
            choices=["release", "confirm"],
            help="release: allow user to retry after verifying no charge kept; confirm: activate the selected plan.",
        )
        parser.add_argument("--note", default="", help="Optional operator note stored on the checkout record.")
        parser.add_argument("--period-end", default="", help="Optional ISO 8601 period end when confirming.")

    def handle(self, *args, **options):
        try:
            session = resolve_checkout_review(
                options["reference"],
                options["resolution"],
                note=options["note"],
                period_end=options["period_end"] or None,
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Resolved {session.reference}: status={session.status}")
