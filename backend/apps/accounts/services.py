from django.db import transaction
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .models import StudentProfile, User


@transaction.atomic
def register_student(*, email, password, full_name, phone) -> User:
    """Public registration always creates a STUDENT. Role can never come from client input."""
    user = User.objects.create_user(
        email=email, password=password, full_name=full_name, phone=phone, role=User.Role.STUDENT
    )
    StudentProfile.objects.create(user=user)
    return user


def revoke_all_tokens(user: User) -> None:
    """Blacklist every outstanding refresh token (after password change/reset)."""
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)
