from rest_framework.permissions import BasePermission


class IsAdminRole(BasePermission):
    """Backend-enforced admin check. Never rely on frontend route guards."""

    message = "Administrator access required."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active and user.role == "admin")


class IsOwner(BasePermission):
    """Object-level: the object must belong to request.user (via `user` attribute)."""

    def has_object_permission(self, request, view, obj):
        return getattr(obj, "user_id", None) == request.user.id
