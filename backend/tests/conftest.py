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


# ---------------- Phase 3 helpers ----------------
from io import BytesIO  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

from apps.questions.models import Category, Topic  # noqa: E402


@pytest.fixture(autouse=True)
def _media_tmp(settings, tmp_path):
    """Never write uploaded test files into the real media folder."""
    settings.MEDIA_ROOT = tmp_path / "media"


def _client_for(user):
    client = APIClient()
    assert login(client, user.email).status_code == 200
    return client


@pytest.fixture
def admin_client(admin_user):
    return _client_for(admin_user)


@pytest.fixture
def student_client(student):
    return _client_for(student)


@pytest.fixture
def other_client(other_student):
    return _client_for(other_student)


@pytest.fixture
def verbal(db):
    cat = Category.objects.create(name="Verbal Intelligence", slug="verbal")
    return cat, Topic.objects.create(category=cat, name="Synonyms", slug="synonyms")


@pytest.fixture
def academic(db):
    cat = Category.objects.create(name="Academic Test", slug="academic")
    return cat, Topic.objects.create(category=cat, name="English", slug="english")


def question_payload(cat, topic, **over):
    data = {
        "category": cat.id,
        "topic": topic.id,
        "text": "Choose the synonym of 'big'.",
        "difficulty": "easy",
        "options": [
            {"label": "A", "text": "Large", "is_correct": True},
            {"label": "B", "text": "Tiny"},
            {"label": "C", "text": "Thin"},
            {"label": "D", "text": "Slow"},
        ],
    }
    data.update(over)
    return data


def image_file(fmt="PNG", size=(20, 20), name=None):
    buf = BytesIO()
    Image.new("RGB", size, "red").save(buf, fmt)
    ext = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}[fmt]
    ctype = {"PNG": "image/png", "JPEG": "image/jpeg", "GIF": "image/gif", "WEBP": "image/webp"}[fmt]
    return SimpleUploadedFile(name or f"upload.{ext}", buf.getvalue(), content_type=ctype)


def make_question(cat, topic, *, text="Q?", reported=False, active=True, correct="A"):
    from apps.questions.models import Question, QuestionOption

    q = Question.objects.create(
        category=cat, topic=topic, text=text, is_recently_reported=reported, is_active=active, explanation="Because."
    )
    for i, label in enumerate("ABCD"):
        QuestionOption.objects.create(question=q, label=label, text=f"opt {label}", is_correct=(label == correct), position=i)
    return q
