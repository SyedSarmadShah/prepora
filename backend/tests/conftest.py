from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import StudentProfile, User
from apps.billing.models import Subscription, SubscriptionPlan

PASSWORD = "Str0ng-Pass!word-123"


@pytest.fixture
def api_client():
    return APIClient()


def make_student(email="student@example.com", phone="+923001234567", **extra):
    user = User.objects.create_user(email=email, password=PASSWORD, full_name="Test Student", phone=phone, **extra)
    StudentProfile.objects.create(user=user)
    return user


@pytest.fixture
def student(db):
    return make_student()


@pytest.fixture
def other_student(db):
    return make_student(email="other@example.com", phone="+923009876543")


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(email="admin@example.com", password=PASSWORD)


@pytest.fixture
def plan(db):
    return SubscriptionPlan.objects.create(name="Monthly", slug="monthly", price=Decimal("1500"), duration_days=30)


@pytest.fixture
def active_subscription(student, plan):
    now = timezone.now()
    return Subscription.objects.create(
        user=student, plan=plan, status=Subscription.Status.ACTIVE, starts_at=now - timedelta(days=1), ends_at=now + timedelta(days=29)
    )


def login(client, email, password=PASSWORD):
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": password}, format="json")
    if resp.status_code == 200:
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return resp
