from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from backend.plans import PLAN_GROUPS


class Command(BaseCommand):
    help = "Set a local account's preview plan for testing. Does not process a payment."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("plan", choices=["free", "starter", "pro", "researcher"])

    def handle(self, email, plan, **options):
        user = get_user_model().objects.filter(username=email.strip().lower()).first()
        if not user:
            raise CommandError("Register this email in Indexleaf first.")
        user.groups.remove(*user.groups.filter(name__in=PLAN_GROUPS.values()))
        if plan in PLAN_GROUPS:
            group, _ = Group.objects.get_or_create(name=PLAN_GROUPS[plan])
            user.groups.add(group)
        self.stdout.write(f"Plan set to {plan}. Reload the library to see the change.")
