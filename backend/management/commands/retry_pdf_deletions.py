from django.core.management.base import BaseCommand, CommandError
from backend.cleanup import remove_pending
from backend.models import PendingDocumentDeletion


class Command(BaseCommand):
    help = "Retry incomplete PDF deletions. Safe to schedule repeatedly."

    def handle(self, *args, **options):
        keys = list(PendingDocumentDeletion.objects.values_list("name", flat=True))
        failed = sum(not remove_pending(name) for name in keys)
        if failed:
            raise CommandError(f"{failed} PDF deletions still pending. Check storage and retry.")
        self.stdout.write(f"Completed {len(keys)} pending PDF deletions.")
