import json

import pytest

from apps.questions.models import Question, QuestionSubmission

from .conftest import image_file

pytestmark = pytest.mark.django_db
URL = "/api/v1/question-submissions/"
ADMIN = "/api/v1/admin/question-submissions/"


def sub_payload(cat, topic, **over):
    data = {
        "category": cat.id, "topic": topic.id, "text": "Which word means 'happy'?",
        "options": [{"label": l, "text": f"word {l}"} for l in "ABCD"],
        "suggested_correct_label": "B", "encounter_date": "2025-03-01", "notes": "Seen in the written test",
    }
    data.update(over)
    return data


def create(client, cat, topic, **over):
    return client.post(URL, sub_payload(cat, topic, **over), format="json")


def test_anonymous_cannot_submit(api_client, verbal):
    assert api_client.post(URL, sub_payload(*verbal), format="json").status_code == 401


def test_student_submits_and_sees_only_own(student_client, other_client, verbal):
    resp = create(student_client, *verbal)
    assert resp.status_code == 201, resp.data
    assert resp.data["status"] == "pending"
    assert "submitted_by" not in resp.data
    assert student_client.get(URL).data["count"] == 1
    assert other_client.get(URL).data["count"] == 0
    assert other_client.get(f"{URL}{resp.data['id']}/").status_code == 404


@pytest.mark.parametrize(
    "over",
    [
        {"suggested_correct_label": "E"},
        {"options": [{"label": "A", "text": "x"}, {"label": "B", "text": "y"}]},
        {"options": [{"label": l, "text": ""} for l in "ABCD"]},
        {"encounter_date": "2999-01-01"},
        {"text": ""},
        {"text": "<script>alert(1)</script>"},
    ],
)
def test_invalid_submissions_rejected(student_client, verbal, over):
    assert create(student_client, *verbal, **over).status_code == 400
    assert QuestionSubmission.objects.count() == 0


def test_topic_category_mismatch_rejected(student_client, verbal, academic):
    assert create(student_client, verbal[0], academic[1]).status_code == 400


def test_multipart_submission_with_image(student_client, verbal):
    cat, topic = verbal
    data = {
        "category": cat.id, "topic": topic.id, "text": "Identify the figure",
        "options": json.dumps([{"label": l, "text": f"shape {l}"} for l in "ABCD"]),
        "suggested_correct_label": "C", "image": image_file(),
    }
    resp = student_client.post(URL, data, format="multipart")
    assert resp.status_code == 201, resp.data
    assert QuestionSubmission.objects.get().image.name.endswith(".png")


def test_admin_sees_submitter_but_students_cannot_use_admin_api(admin_client, student_client, student, verbal):
    create(student_client, *verbal)
    assert student_client.get(ADMIN).status_code == 403
    row = admin_client.get(ADMIN, {"status": "pending"}).data["results"][0]
    assert row["submitted_by"]["email"] == student.email


def test_approve_creates_question_without_personal_info(admin_client, student_client, student, verbal):
    sid = create(student_client, *verbal).data["id"]
    resp = admin_client.post(f"{ADMIN}{sid}/approve/", {"is_recently_reported": True}, format="json")
    assert resp.status_code == 200, resp.data
    q = Question.objects.get(pk=resp.data["question_id"])
    assert q.source_type == "student_submitted" and q.is_active and q.is_recently_reported
    assert q.verification_status == "unverified"
    assert q.options.get(is_correct=True).label == "B" and q.options.count() == 4
    assert q.reported_period == "2025-03"
    for secret in (student.email, student.full_name, student.phone):
        assert secret not in q.source_note
    sub = QuestionSubmission.objects.get(pk=sid)
    assert sub.status == "approved" and sub.resulting_question_id == q.id and sub.reviewed_by.email == "admin@example.com"


def test_approve_can_override_correct_answer(admin_client, student_client, verbal):
    sid = create(student_client, *verbal).data["id"]
    resp = admin_client.post(f"{ADMIN}{sid}/approve/", {"correct_label": "D", "verified": True}, format="json")
    q = Question.objects.get(pk=resp.data["question_id"])
    assert q.options.get(is_correct=True).label == "D" and q.verification_status == "verified"


def test_double_review_is_a_conflict(admin_client, student_client, verbal):
    sid = create(student_client, *verbal).data["id"]
    assert admin_client.post(f"{ADMIN}{sid}/approve/", {}, format="json").status_code == 200
    assert admin_client.post(f"{ADMIN}{sid}/approve/", {}, format="json").status_code == 409
    assert admin_client.post(f"{ADMIN}{sid}/reject/", {"review_note": "late"}, format="json").status_code == 409
    assert Question.objects.count() == 1


def test_reject_needs_reason_and_creates_no_question(admin_client, student_client, verbal):
    sid = create(student_client, *verbal).data["id"]
    assert admin_client.post(f"{ADMIN}{sid}/reject/", {}, format="json").status_code == 400
    resp = admin_client.post(f"{ADMIN}{sid}/reject/", {"review_note": "Duplicate of an existing question"}, format="json")
    assert resp.status_code == 200 and resp.data["status"] == "rejected"
    assert Question.objects.count() == 0
    assert student_client.get(f"{URL}{sid}/").data["review_note"] == "Duplicate of an existing question"
    assert admin_client.post(f"{ADMIN}{sid}/approve/", {}, format="json").status_code == 409


def test_students_cannot_review(student_client, other_client, verbal):
    sid = create(student_client, *verbal).data["id"]
    assert other_client.post(f"{ADMIN}{sid}/approve/", {}, format="json").status_code == 403
    assert student_client.post(f"{ADMIN}{sid}/reject/", {"review_note": "x"}, format="json").status_code == 403
