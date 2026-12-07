from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.billing.models import Subscription
from apps.billing.permissions import HasActiveSubscription
from apps.billing.services import has_active_subscription

pytestmark = pytest.mark.django_db


class PremiumView(APIView):
    permission_classes = [IsAuthenticated, HasActiveSubscription]

    def get(self, request):
        return Response({"ok": True})


def call(user):
    request = APIRequestFactory().get("/premium/")
    if user:
        force_authenticate(request, user=user)
    return PremiumView.as_view()(request)


def test_no_subscription_means_no_access(student):
    assert has_active_subscription(student) is False
    assert call(student).status_code == 403


def test_anonymous_gets_401(db):
    assert call(None).status_code == 401


def test_active_subscription_grants_access(student, active_subscription):
    assert has_active_subscription(student) is True
    assert call(student).status_code == 200


def test_expired_by_date_even_if_status_still_active(student, plan):
    now = timezone.now()
    Subscription.objects.create(
        user=student, plan=plan, status="active", starts_at=now - timedelta(days=40), ends_at=now - timedelta(days=10)
    )
    assert has_active_subscription(student) is False
    assert call(student).status_code == 403


@pytest.mark.parametrize("status", ["pending", "rejected", "cancelled", "expired"])
def test_non_active_statuses_never_grant_access(student, plan, status):
    now = timezone.now()
    Subscription.objects.create(user=student, plan=plan, status=status, starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=5))
    assert call(student).status_code == 403


def test_other_students_subscription_does_not_leak_access(other_student, active_subscription):
    assert call(other_student).status_code == 403


def test_admin_is_exempt(admin_user):
    assert call(admin_user).status_code == 200


def test_only_one_active_subscription_per_user(student, plan, active_subscription):
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        Subscription.objects.create(user=student, plan=plan, status="active", starts_at=now, ends_at=now + timedelta(days=30))
    # multiple non-active rows are fine
    Subscription.objects.create(user=student, plan=plan, status="expired", starts_at=now - timedelta(days=60), ends_at=now - timedelta(days=30))


def test_subscription_end_must_be_after_start(student, plan):
    now = timezone.now()
    with pytest.raises(IntegrityError), transaction.atomic():
        Subscription.objects.create(user=student, plan=plan, status="pending", starts_at=now, ends_at=now - timedelta(days=1))
