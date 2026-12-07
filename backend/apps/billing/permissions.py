from rest_framework.permissions import BasePermission

from .services import has_active_subscription


class HasActiveSubscription(BasePermission):
    """Gate premium content. Administrators are exempt so they can preview and moderate."""

    message = "An active subscription is required to access this content."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.is_active):
            return False
        if user.role == "admin":
            return True
        return has_active_subscription(user)
