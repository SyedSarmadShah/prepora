from django.utils import timezone

from .models import Subscription


def get_active_subscription(user):
    """Return the user's currently valid subscription, or None.

    Validity is decided by status AND dates on every call, so expiry never depends on a
    scheduled job having run.
    """
    if not user or not user.is_authenticated:
        return None
    now = timezone.now()
    return (
        Subscription.objects.filter(user=user, status=Subscription.Status.ACTIVE, starts_at__lte=now, ends_at__gt=now)
        .select_related("plan")
        .first()
    )


def has_active_subscription(user) -> bool:
    return get_active_subscription(user) is not None
