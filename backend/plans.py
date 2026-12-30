"""One set of limits for the API and the library interface."""
from django.utils import timezone

PRO_GROUP = "Indexleaf Pro"
PLANS = {
    "guest": {"name": "Guest", "papers": 3, "compare": 2},
    "free": {"name": "Free", "papers": 30, "compare": 4},
    "pro": {"name": "Pro", "papers": 500, "compare": 20},
}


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
    sub = Subscription.objects.filter(user=user, plan="pro").first()
    if subscription_active(sub):
        return "pro"
    return "pro" if user.groups.filter(name=PRO_GROUP).exists() else "free"
