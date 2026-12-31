"""One set of limits for the API and the library interface."""
from django.utils import timezone

PRO_GROUP = "Indexleaf Pro"
PLAN_GROUPS = {
    "starter": "Indexleaf Starter",
    "pro": PRO_GROUP,
    "researcher": "Indexleaf Researcher",
}
PAID_PLANS = ("starter", "pro", "researcher")
REPORT_PLANS = ("pro", "researcher")
PLANS = {
    "guest": {"name": "Guest", "papers": 3, "compare": 2, "reports": False, "priceInr": 0, "priceUsd": 0},
    "free": {"name": "Free", "papers": 30, "compare": 4, "reports": False, "priceInr": 0, "priceUsd": 0},
    "starter": {"name": "Starter", "papers": 75, "compare": 6, "reports": False, "priceInr": 19, "priceUsd": 1},
    "pro": {"name": "Pro", "papers": 500, "compare": 20, "reports": True, "priceInr": 79, "priceUsd": 3},
    "researcher": {"name": "Researcher", "papers": 2000, "compare": 40, "reports": True, "priceInr": 149, "priceUsd": 6},
}


def has_reports(plan_key):
    return bool(PLANS.get(plan_key, {}).get("reports"))


def subscription_active(sub):
    if not sub or sub.status != "active":
        return False
    if sub.current_period_end is None:
        return not sub.cancel_at_period_end
    return sub.current_period_end > timezone.now()


def plan_for(user):
    if not user.is_authenticated:
        return "guest"
    from .models import Subscription
    sub = Subscription.objects.filter(user=user, plan__in=PAID_PLANS).first()
    if subscription_active(sub):
        return sub.plan
    groups = set(user.groups.filter(name__in=PLAN_GROUPS.values()).values_list("name", flat=True))
    for key in ("researcher", "pro", "starter"):
        if PLAN_GROUPS[key] in groups:
            return key
    return "free"
