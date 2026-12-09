import pytest

from apps.exams.models import ExamAttempt, ExamConfiguration

from .conftest import make_question

pytestmark = pytest.mark.django_db
URL = "/api/v1/questions/recently-reported/"


@pytest.fixture
def seeded(verbal):
    cat, topic = verbal
    make_question(cat, topic, text="Reported & active", reported=True)
    make_question(cat, topic, text="Normal question", reported=False)
    make_question(cat, topic, text="Reported but inactive", reported=True, active=False)


def test_requires_subscription(student_client, seeded):
    assert student_client.get(URL).status_code == 403


def test_anonymous_rejected(api_client, seeded):
    assert api_client.get(URL).status_code == 401


def test_subscriber_sees_only_active_reported_questions_with_honest_label(student_client, active_subscription, seeded):
    resp = student_client.get(URL)
    assert resp.status_code == 200 and resp.data["count"] == 1
    item = resp.data["results"][0]
    assert item["text"] == "Reported & active"
    assert "unofficial" in item["source_label"].lower()
    assert item["correct_label"] == "A" and item["explanation"] == "Because."
    assert all("is_correct" not in o for o in item["options"])


def test_answers_hidden_while_an_exam_is_in_progress(student_client, student, active_subscription, seeded):
    cfg = ExamConfiguration.objects.create(name="V", slug="v", mode="section")
    attempt = ExamAttempt.objects.create(user=student, configuration=cfg)
    item = student_client.get(URL).data["results"][0]
    assert item["answers_hidden"] is True
    assert "correct_label" not in item and "explanation" not in item
    attempt.status = "submitted"
    attempt.save()
    assert student_client.get(URL).data["results"][0]["correct_label"] == "A"


def test_admin_can_preview(admin_client, seeded):
    assert admin_client.get(URL).status_code == 200


def test_dashboard_is_admin_only(admin_client, student_client, api_client, seeded):
    assert api_client.get("/api/v1/admin/dashboard/").status_code == 401
    assert student_client.get("/api/v1/admin/dashboard/").status_code == 403
    data = admin_client.get("/api/v1/admin/dashboard/").data
    assert data["questions"]["total"] == 3 and data["questions"]["active"] == 2
    assert data["questions"]["recently_reported"] == 1
    assert data["students"]["total"] >= 0
