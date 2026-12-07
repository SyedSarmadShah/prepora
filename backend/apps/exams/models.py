from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStampedModel, UUIDModel


class ExamConfiguration(TimeStampedModel):
    class Mode(models.TextChoices):
        PRACTICE = "practice", "Individual practice (untimed)"
        SECTION = "section", "Timed section test"
        FULL_MOCK = "full_mock", "Full mock test"

    class RevealPolicy(models.TextChoices):
        IMMEDIATE = "immediate", "Immediately (during the test)"
        AFTER_SUBMISSION = "after_submission", "After submission"
        AFTER_DATE = "after_date", "After a specified date"

    name = models.CharField(max_length=120)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    mode = models.CharField(max_length=10, choices=Mode.choices)
    is_premium = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    shuffle_questions = models.BooleanField(default=True)
    shuffle_options = models.BooleanField(default=False)
    allow_review_before_submit = models.BooleanField(default=True)
    answer_reveal_policy = models.CharField(
        max_length=20, choices=RevealPolicy.choices, default=RevealPolicy.AFTER_SUBMISSION
    )
    reveal_after = models.DateTimeField(null=True, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def clean(self):
        if self.answer_reveal_policy == self.RevealPolicy.AFTER_DATE and not self.reveal_after:
            raise ValidationError({"reveal_after": "Required when answers are revealed after a date."})

    def __str__(self):
        return self.name


class ExamSectionConfig(TimeStampedModel):
    """One section of an exam. duration_seconds == 0 means untimed (practice)."""

    configuration = models.ForeignKey(ExamConfiguration, on_delete=models.CASCADE, related_name="sections")
    category = models.ForeignKey("questions.Category", on_delete=models.PROTECT, related_name="+")
    order = models.PositiveSmallIntegerField(default=1)
    question_count = models.PositiveIntegerField()
    duration_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["configuration", "order"]
        constraints = [
            models.UniqueConstraint(fields=["configuration", "order"], name="section_unique_order_per_config"),
            models.CheckConstraint(condition=Q(question_count__gt=0), name="section_question_count_positive"),
        ]

    def clean(self):
        if self.configuration_id and self.configuration.mode != ExamConfiguration.Mode.PRACTICE:
            if self.duration_seconds <= 0:
                raise ValidationError({"duration_seconds": "Timed exams need a duration greater than zero."})

    def __str__(self):
        return f"{self.configuration.name} #{self.order}: {self.category.name}"


class ExamAttempt(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        SUBMITTED = "submitted", "Submitted"
        EXPIRED = "expired", "Expired (auto-submitted)"
        ABANDONED = "abandoned", "Abandoned"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exam_attempts")
    configuration = models.ForeignKey(ExamConfiguration, on_delete=models.PROTECT, related_name="attempts")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IN_PROGRESS, db_index=True)
    started_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    # Frozen copy of the rules used, so later admin edits never change a running/past attempt.
    config_snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["user", "-started_at"])]
        constraints = [
            # A user can have only one unfinished attempt per configuration (no duplicates on retry/double-click).
            models.UniqueConstraint(
                fields=["user", "configuration"], condition=Q(status="in_progress"), name="one_open_attempt_per_config"
            ),
        ]

    def __str__(self):
        return f"{self.user} - {self.configuration.name} [{self.status}]"


class ExamSectionAttempt(UUIDModel, TimeStampedModel):
    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        IN_PROGRESS = "in_progress", "In progress"
        SUBMITTED = "submitted", "Submitted"
        EXPIRED = "expired", "Expired (auto-submitted)"

    attempt = models.ForeignKey(ExamAttempt, on_delete=models.CASCADE, related_name="sections")
    section_config = models.ForeignKey(ExamSectionConfig, on_delete=models.PROTECT, related_name="+")
    order = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NOT_STARTED)
    # Authoritative timer: set by the server. expires_at is NULL for untimed practice.
    started_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["attempt", "order"]
        constraints = [models.UniqueConstraint(fields=["attempt", "order"], name="section_attempt_unique_order")]
        indexes = [models.Index(fields=["status", "expires_at"])]  # used by the expiry sweeper

    def __str__(self):
        return f"{self.attempt_id} section {self.order} [{self.status}]"


class StudentAnswer(TimeStampedModel):
    """Pre-created when a section starts: freezes the question set and option order."""

    section_attempt = models.ForeignKey(ExamSectionAttempt, on_delete=models.CASCADE, related_name="answers")
    question = models.ForeignKey("questions.Question", on_delete=models.PROTECT, related_name="+")
    position = models.PositiveIntegerField()
    option_order = models.JSONField(default=list, help_text="Option ids in the order shown to this student")
    selected_option = models.ForeignKey(
        "questions.QuestionOption", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    answered_at = models.DateTimeField(null=True, blank=True)
    is_flagged = models.BooleanField(default=False)

    class Meta:
        ordering = ["section_attempt", "position"]
        constraints = [
            models.UniqueConstraint(fields=["section_attempt", "question"], name="answer_unique_question_per_section"),
            models.UniqueConstraint(fields=["section_attempt", "position"], name="answer_unique_position_per_section"),
        ]


class Result(TimeStampedModel):
    attempt = models.OneToOneField(ExamAttempt, on_delete=models.CASCADE, related_name="result")
    total_questions = models.PositiveIntegerField()
    correct = models.PositiveIntegerField()
    incorrect = models.PositiveIntegerField()
    unanswered = models.PositiveIntegerField()
    score_percent = models.DecimalField(max_digits=5, decimal_places=2)
    time_taken_seconds = models.PositiveIntegerField()
    section_breakdown = models.JSONField(default=list)
    topic_breakdown = models.JSONField(default=list)
    computed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(total_questions=F("correct") + F("incorrect") + F("unanswered")),
                name="result_counts_add_up",
            ),
            models.CheckConstraint(condition=Q(score_percent__gte=0, score_percent__lte=100), name="result_percent_range"),
        ]

    def __str__(self):
        return f"Result {self.attempt_id}: {self.score_percent}%"
