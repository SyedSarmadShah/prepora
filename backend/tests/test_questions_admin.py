import pytest

from apps.exams.models import ExamAttempt, ExamConfiguration, ExamSectionAttempt, ExamSectionConfig, StudentAnswer
from apps.questions.models import Question, QuestionOption

from .conftest import image_file, make_question, question_payload

pytestmark = pytest.mark.django_db
URL = "/api/v1/admin/questions/"


# ---------- permissions ----------
def test_anonymous_and_students_cannot_use_admin_question_api(api_client, student_client, verbal):
    cat, topic = verbal
    assert api_client.get(URL).status_code == 401
    assert student_client.get(URL).status_code == 403
    assert student_client.post(URL, question_payload(cat, topic), format="json").status_code == 403


# ---------- create / validation ----------
def test_admin_creates_question_with_four_options(admin_client, verbal):
    cat, topic = verbal
    resp = admin_client.post(URL, question_payload(cat, topic), format="json")
    assert resp.status_code == 201, resp.data
    assert [o["label"] for o in resp.data["options"]] == ["A", "B", "C", "D"]
    assert [o["label"] for o in resp.data["options"] if o["is_correct"]] == ["A"]
    assert resp.data["verification_status"] == "unverified"
    assert Question.objects.get(pk=resp.data["id"]).created_by.email == "admin@example.com"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["options"].__setitem__(0, {"label": "A", "text": "Large", "is_correct": False}),  # no correct
        lambda p: p["options"].__setitem__(1, {"label": "B", "text": "Tiny", "is_correct": True}),  # two correct
        lambda p: p.update(options=p["options"][:1]),  # too few
        lambda p: p["options"].__setitem__(1, {"label": "A", "text": "dup"}),  # duplicate label
        lambda p: p["options"].__setitem__(1, {"label": "C", "text": "skip"}),  # labels A,C,C,D
        lambda p: p.update(text="<script>alert(1)</script>"),
        lambda p: p.pop("options"),
    ],
)
def test_invalid_question_payloads_rejected(admin_client, verbal, mutate):
    cat, topic = verbal
    payload = question_payload(cat, topic)
    mutate(payload)
    assert admin_client.post(URL, payload, format="json").status_code == 400
    assert Question.objects.count() == 0


def test_topic_must_belong_to_category(admin_client, verbal, academic):
    cat, _ = verbal
    _, other_topic = academic
    assert admin_client.post(URL, question_payload(cat, other_topic), format="json").status_code == 400


def test_math_symbols_are_kept_intact(admin_client, verbal):
    cat, topic = verbal
    resp = admin_client.post(URL, question_payload(cat, topic, text="If x < 5 & y > 2, then x + y < 10?"), format="json")
    assert resp.status_code == 201
    assert resp.data["text"] == "If x < 5 & y > 2, then x + y < 10?"


def test_cannot_create_student_submitted_source_directly(admin_client, verbal):
    cat, topic = verbal
    resp = admin_client.post(URL, question_payload(cat, topic, source_type="student_submitted"), format="json")
    assert resp.status_code == 400


# ---------- update ----------
def test_patch_text_keeps_options(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    resp = admin_client.patch(f"{URL}{q.id}/", {"text": "New text"}, format="json")
    assert resp.status_code == 200
    assert q.options.count() == 4


def test_changing_correct_option_works(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic, correct="A")
    options = [
        {"label": "A", "text": "opt A"},
        {"label": "B", "text": "opt B", "is_correct": True},
        {"label": "C", "text": "opt C"},
        {"label": "D", "text": "opt D"},
    ]
    resp = admin_client.patch(f"{URL}{q.id}/", {"options": options}, format="json")
    assert resp.status_code == 200, resp.data
    assert list(q.options.filter(is_correct=True).values_list("label", flat=True)) == ["B"]


def test_recently_reported_label_is_unofficial(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    resp = admin_client.patch(f"{URL}{q.id}/", {"is_recently_reported": True, "reported_period": "Batch 2025-B"}, format="json")
    assert "unofficial" in resp.data["source_label"].lower()


def test_verify_action(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    resp = admin_client.post(f"{URL}{q.id}/verify/")
    assert resp.status_code == 200
    assert resp.data["verification_status"] == "verified" and resp.data["last_verified_at"]


# ---------- search / filter ----------
def test_search_and_filters(admin_client, verbal, academic):
    vcat, vtopic = verbal
    acat, atopic = academic
    make_question(vcat, vtopic, text="Synonym of rapid")
    make_question(acat, atopic, text="Capital of France", reported=True)
    make_question(acat, atopic, text="Inactive one", active=False)
    assert admin_client.get(URL, {"search": "rapid"}).data["count"] == 1
    assert admin_client.get(URL, {"category": acat.id}).data["count"] == 2
    assert admin_client.get(URL, {"topic": vtopic.id}).data["count"] == 1
    assert admin_client.get(URL, {"is_recently_reported": "true"}).data["count"] == 1
    assert admin_client.get(URL, {"is_active": "false"}).data["count"] == 1
    assert admin_client.get(URL, {"difficulty": "hard"}).data["count"] == 0


# ---------- delete ----------
def test_delete_unused_question(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    assert admin_client.delete(f"{URL}{q.id}/").status_code == 204
    assert not Question.objects.filter(pk=q.pk).exists()


def test_cannot_delete_question_used_in_an_exam(admin_client, student, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    cfg = ExamConfiguration.objects.create(name="V", slug="v", mode="section")
    sec_cfg = ExamSectionConfig.objects.create(configuration=cfg, category=cat, order=1, question_count=1, duration_seconds=1800)
    attempt = ExamAttempt.objects.create(user=student, configuration=cfg)
    sa = ExamSectionAttempt.objects.create(attempt=attempt, section_config=sec_cfg, order=1)
    StudentAnswer.objects.create(section_attempt=sa, question=q, position=1)
    resp = admin_client.delete(f"{URL}{q.id}/")
    assert resp.status_code == 409
    assert Question.objects.filter(pk=q.pk).exists()


# ---------- images ----------
def test_question_image_upload_is_reencoded_and_renamed(admin_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    resp = admin_client.post(f"{URL}{q.id}/image/", {"image": image_file("PNG", name="../../evil name.png")}, format="multipart")
    assert resp.status_code == 200, resp.data
    q.refresh_from_db()
    assert q.image.name.endswith(".png") and "evil" not in q.image.name and ".." not in q.image.name
    assert resp.data["image"]


def test_image_rejections(admin_client, verbal):
    import os
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from PIL import Image

    cat, topic = verbal
    q = make_question(cat, topic)
    url = f"{URL}{q.id}/image/"
    fake = SimpleUploadedFile("x.png", b"<?php echo 1; ?>", content_type="image/png")
    assert admin_client.post(url, {"image": fake}, format="multipart").status_code == 400
    assert admin_client.post(url, {"image": image_file("GIF")}, format="multipart").status_code == 400  # type not allowed
    assert admin_client.post(url, {"image": image_file("PNG", size=(4001, 10))}, format="multipart").status_code == 400
    buf = BytesIO()
    Image.frombytes("RGB", (1000, 1000), os.urandom(3_000_000)).save(buf, "PNG")  # ~3 MB, over the limit
    big = SimpleUploadedFile("big.png", buf.getvalue(), content_type="image/png")
    assert admin_client.post(url, {"image": big}, format="multipart").status_code == 400
    q.refresh_from_db()
    assert not q.image


def test_image_endpoints_require_admin(student_client, verbal):
    cat, topic = verbal
    q = make_question(cat, topic)
    assert student_client.post(f"{URL}{q.id}/image/", {"image": image_file()}, format="multipart").status_code == 403


def test_image_only_options_for_non_verbal_questions(admin_client, verbal):
    cat, topic = verbal
    blank = [{"label": l, "text": "", "is_correct": l == "A"} for l in "ABCD"]
    # active question with empty options is rejected
    assert admin_client.post(URL, question_payload(cat, topic, options=blank), format="json").status_code == 400
    # as an inactive draft it is accepted
    resp = admin_client.post(URL, question_payload(cat, topic, options=blank, is_active=False), format="json")
    assert resp.status_code == 201, resp.data
    qid = resp.data["id"]
    # cannot be activated until every option has an image
    assert admin_client.patch(f"{URL}{qid}/", {"is_active": True}, format="json").status_code == 400
    for label in "ABCD":
        r = admin_client.post(f"{URL}{qid}/options/{label}/image/", {"image": image_file()}, format="multipart")
        assert r.status_code == 200, r.data
    assert admin_client.patch(f"{URL}{qid}/", {"is_active": True}, format="json").status_code == 200
    assert QuestionOption.objects.filter(question_id=qid).exclude(image="").count() == 4


# ---------- categories / topics ----------
def test_taxonomy_permissions_and_visibility(admin_client, student_client, verbal):
    cat, topic = verbal
    resp = admin_client.post("/api/v1/categories/", {"name": "Hidden Cat", "is_active": False}, format="json")
    assert resp.status_code == 201 and resp.data["slug"] == "hidden-cat"
    assert student_client.post("/api/v1/categories/", {"name": "Nope"}, format="json").status_code == 403
    names = [c["name"] for c in student_client.get("/api/v1/categories/").data]
    assert "Hidden Cat" not in names and cat.name in names
    assert len(admin_client.get("/api/v1/categories/").data) == 2
    t = admin_client.post("/api/v1/topics/", {"category": cat.id, "name": "Antonyms"}, format="json")
    assert t.status_code == 201 and t.data["slug"] == "antonyms"
    assert admin_client.post("/api/v1/topics/", {"category": cat.id, "name": "Antonyms"}, format="json").status_code == 400
    assert len(student_client.get("/api/v1/topics/", {"category": cat.id}).data) == 2


def test_cannot_delete_category_with_questions(admin_client, verbal):
    cat, topic = verbal
    make_question(cat, topic)
    assert admin_client.delete(f"/api/v1/categories/{cat.id}/").status_code == 409
