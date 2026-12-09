from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.exceptions import Conflict

from .models import Question, QuestionOption, QuestionSubmission


def ensure_ready(question: Question) -> None:
    """A question can only be ACTIVE (visible to students) when it is complete."""
    options = list(QuestionOption.objects.filter(question=question))
    if not (question.text or question.image):
        raise ValidationError({"text": "A question needs text or an image before it can be active."})
    missing = sorted(o.label for o in options if not (o.text or o.image))
    if missing:
        raise ValidationError(
            {"options": f"Option(s) {', '.join(missing)} need text or an image. Save as inactive until images are uploaded."}
        )
    if len(options) < 2 or sum(1 for o in options if o.is_correct) != 1:
        raise ValidationError({"options": "A question needs at least two options and exactly one correct answer."})


@transaction.atomic
def create_question(*, data, options, user) -> Question:
    question = Question.objects.create(created_by=user, **data)
    QuestionOption.objects.bulk_create(
        [
            QuestionOption(question=question, label=o["label"], text=o["text"], is_correct=o["is_correct"], position=i)
            for i, o in enumerate(sorted(options, key=lambda o: o["label"]))
        ]
    )
    if question.is_active:
        ensure_ready(question)
    return question


def _sync_options(question: Question, options) -> None:
    existing = {o.label: o for o in QuestionOption.objects.filter(question=question)}
    incoming = {o["label"]: o for o in options}
    # clear flags first so the one-correct-option constraint is never violated mid-update
    QuestionOption.objects.filter(question=question).update(is_correct=False)
    try:
        QuestionOption.objects.filter(question=question).exclude(label__in=incoming).delete()
    except ProtectedError:
        raise Conflict("This question is used in exam attempts, so options cannot be removed. Deactivate it instead.")
    for i, label in enumerate(sorted(incoming)):
        o = incoming[label]
        if label in existing:
            opt = existing[label]
            opt.text, opt.is_correct, opt.position = o["text"], o["is_correct"], i
            opt.save(update_fields=["text", "is_correct", "position", "updated_at"])
        else:
            QuestionOption.objects.create(
                question=question, label=label, text=o["text"], is_correct=o["is_correct"], position=i
            )


@transaction.atomic
def update_question(question: Question, *, data, options) -> Question:
    for attr, value in data.items():
        setattr(question, attr, value)
    question.save()
    if options is not None:
        _sync_options(question, options)
    if question.is_active:
        ensure_ready(question)
    cache = getattr(question, "_prefetched_objects_cache", None)
    if cache:
        cache.pop("options", None)
    return question


def replace_image(instance, field_name: str, new_file) -> None:
    """Swap an ImageField's file and delete the old file once the DB change commits."""
    field = getattr(instance, field_name)
    old_name = field.name
    storage = field.storage
    setattr(instance, field_name, new_file)
    instance.save()
    if old_name:
        transaction.on_commit(lambda: storage.delete(old_name))


@transaction.atomic
def approve_submission(submission_id, admin, *, correct_label=None, explanation="", difficulty="medium",
                       is_recently_reported=False, verified=False) -> Question:
    sub = QuestionSubmission.objects.select_for_update().select_related("category", "topic").get(pk=submission_id)
    if sub.status != QuestionSubmission.Status.PENDING:
        raise Conflict("This submission has already been reviewed.")
    correct = correct_label or sub.suggested_correct_label
    labels = [o["label"] for o in sub.options]
    if correct not in labels:
        raise ValidationError({"correct_label": "Must be one of the option labels."})

    now = timezone.now()
    note = "Submitted by a student"
    if sub.encounter_date:
        note += f"; encountered approx. {sub.encounter_date.isoformat()}"
    question = Question.objects.create(
        category=sub.category,
        topic=sub.topic,
        text=sub.text,
        image=sub.image.name if sub.image else None,
        explanation=explanation,
        difficulty=difficulty,
        source_type=Question.SourceType.STUDENT,
        source_note=note,  # no submitter identity is ever copied into the public question
        is_recently_reported=is_recently_reported,
        reported_period=sub.encounter_date.strftime("%Y-%m") if (is_recently_reported and sub.encounter_date) else "",
        verification_status=Question.VerificationStatus.VERIFIED if verified else Question.VerificationStatus.UNVERIFIED,
        last_verified_at=now if verified else None,
        is_active=True,
        created_by=admin,
    )
    QuestionOption.objects.bulk_create(
        [
            QuestionOption(question=question, label=o["label"], text=o["text"], is_correct=(o["label"] == correct), position=i)
            for i, o in enumerate(sorted(sub.options, key=lambda o: o["label"]))
        ]
    )
    sub.status = QuestionSubmission.Status.APPROVED
    sub.reviewed_by, sub.reviewed_at, sub.resulting_question = admin, now, question
    sub.save()
    return question


@transaction.atomic
def reject_submission(submission_id, admin, *, review_note) -> QuestionSubmission:
    sub = QuestionSubmission.objects.select_for_update().get(pk=submission_id)
    if sub.status != QuestionSubmission.Status.PENDING:
        raise Conflict("This submission has already been reviewed.")
    sub.status = QuestionSubmission.Status.REJECTED
    sub.reviewed_by, sub.reviewed_at, sub.review_note = admin, timezone.now(), review_note
    sub.save()
    return sub
