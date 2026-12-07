import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.exams.models import ExamAttempt, ExamConfiguration, ExamSectionConfig, Result
from apps.questions.models import Category, Question, QuestionOption, Topic

pytestmark = pytest.mark.django_db


@pytest.fixture
def verbal(db):
    cat = Category.objects.create(name="Verbal Intelligence", slug="verbal")
    topic = Topic.objects.create(category=cat, name="Synonyms", slug="synonyms")
    return cat, topic


@pytest.fixture
def question(verbal):
    cat, topic = verbal
    return Question.objects.create(category=cat, topic=topic, text="Choose the synonym of 'big'.")


def test_only_one_correct_option_per_question(question):
    QuestionOption.objects.create(question=question, label="A", text="Large", is_correct=True)
    QuestionOption.objects.create(question=question, label="B", text="Tiny")
    with pytest.raises(IntegrityError), transaction.atomic():
        QuestionOption.objects.create(question=question, label="C", text="Huge", is_correct=True)


def test_option_labels_unique_per_question(question):
    QuestionOption.objects.create(question=question, label="A", text="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        QuestionOption.objects.create(question=question, label="A", text="y")


def test_topic_must_match_category(verbal):
    cat, topic = verbal
    other = Category.objects.create(name="Academic Test", slug="academic")
    with pytest.raises(ValidationError):
        Question(category=other, topic=topic, text="Mismatch").full_clean()


def test_recently_reported_label_is_unofficial(question):
    assert question.source_label == ""
    question.is_recently_reported = True
    assert "unofficial" in question.source_label.lower()


def test_timed_section_requires_duration(verbal):
    cat, _ = verbal
    cfg = ExamConfiguration.objects.create(name="V", slug="v", mode="section")
    with pytest.raises(ValidationError):
        ExamSectionConfig(configuration=cfg, category=cat, order=1, question_count=84, duration_seconds=0).full_clean()
    ExamSectionConfig(configuration=cfg, category=cat, order=1, question_count=84, duration_seconds=1800).full_clean()


def test_after_date_policy_requires_date():
    cfg = ExamConfiguration(name="X", slug="x", mode="section", answer_reveal_policy="after_date")
    with pytest.raises(ValidationError):
        cfg.full_clean()


def test_only_one_open_attempt_per_user_and_config(student):
    cfg = ExamConfiguration.objects.create(name="V", slug="v", mode="section")
    ExamAttempt.objects.create(user=student, configuration=cfg)
    with pytest.raises(IntegrityError), transaction.atomic():
        ExamAttempt.objects.create(user=student, configuration=cfg)
    # a finished attempt does not block a new one
    ExamAttempt.objects.filter(user=student).update(status="submitted")
    ExamAttempt.objects.create(user=student, configuration=cfg)


def test_result_counts_must_add_up(student):
    cfg = ExamConfiguration.objects.create(name="V", slug="v", mode="section")
    attempt = ExamAttempt.objects.create(user=student, configuration=cfg)
    with pytest.raises(IntegrityError), transaction.atomic():
        Result.objects.create(attempt=attempt, total_questions=10, correct=5, incorrect=3, unanswered=1,
                              score_percent=50, time_taken_seconds=100)
    Result.objects.create(attempt=attempt, total_questions=10, correct=5, incorrect=3, unanswered=2,
                          score_percent=50, time_taken_seconds=100)


def test_seed_command_is_idempotent(db):
    from django.core.management import call_command

    call_command("seed_initial_data")
    call_command("seed_initial_data")
    assert Category.objects.count() == 3
    mock = ExamConfiguration.objects.get(slug="full-mock-test")
    counts = list(mock.sections.order_by("order").values_list("question_count", "duration_seconds"))
    assert counts == [(84, 1800), (64, 1800), (50, 1800)]
    assert sum(c for c, _ in counts) == 198
