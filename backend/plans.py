"""One set of limits for the API and the library interface."""
PRO_GROUP = "Indexleaf Pro"
PLANS = {
    "guest": {"name": "Guest", "papers": 3, "compare": 2},
    "free": {"name": "Free", "papers": 30, "compare": 4},
    "pro": {"name": "Pro", "papers": 500, "compare": 20},
}


def plan_for(user):
    if not user.is_authenticated:
        return "guest"
    from .models import Subscription
    sub = Subscription.objects.filter(user=user, status="active", plan="pro").exists()
    if sub:
        return "pro"
    return "pro" if user.groups.filter(name=PRO_GROUP).exists() else "free"
