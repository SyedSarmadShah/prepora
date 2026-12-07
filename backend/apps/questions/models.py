from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import TimeStampedModel

image_ext_validator = FileExtensionValidator(allowed_extensions=["jpg", "jpeg", "png", "webp"])


class Category(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Topic(TimeStampedModel):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="topics")
    name = models.CharField(max_length=100)
    slug = models.SlugField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category__sort_order", "name"]
        constraints = [models.UniqueConstraint(fields=["category", "slug"], name="topic_unique_slug_per_category")]

    def __str__(self):
        return f"{self.category.name} / {self.name}"


class Question(TimeStampedModel):
    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"

    class SourceType(models.TextChoices):
        ADMIN = "admin", "Admin-created"
        STUDENT = "student_submitted", "Student-submitted"
        REPORTED = "recently_reported", "Recently reported"

    class VerificationStatus(models.TextChoices):
        UNVERIFIED = "unverified", "Unverified"
        VERIFIED = "verified", "Verified by admin"

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="questions")
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT, related_name="questions")
    text = models.TextField()
    image = models.ImageField(upload_to="questions/%Y/%m/", null=True, blank=True, validators=[image_ext_validator])
    explanation = models.TextField(blank=True)
    difficulty = models.CharField(max_length=8, choices=Difficulty.choices, default=Difficulty.MEDIUM)
    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.ADMIN)
    source_note = models.CharField(max_length=255, blank=True, help_text="Attribution / how this question was obtained.")
    is_recently_reported = models.BooleanField(default=False)
    reported_period = models.CharField(max_length=60, blank=True, help_text="e.g. 'Batch 2025-B' or 'March 2025'")
    verification_status = models.CharField(
        max_length=12, choices=VerificationStatus.choices, default=VerificationStatus.UNVERIFIED
    )
    date_added = models.DateField(default=timezone.localdate)
    last_verified_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["category", "topic", "difficulty", "is_active"]),
            models.Index(fields=["is_recently_reported", "is_active"]),
        ]

    @property
    def source_label(self):
        """Honest labelling: reported questions are never presented as official or leaked."""
        if self.is_recently_reported:
            return "Reported / recently encountered by candidates (unofficial, not guaranteed)"
        return ""

    def clean(self):
        if self.topic_id and self.category_id and self.topic.category_id != self.category_id:
            raise ValidationError({"topic": "Topic does not belong to the selected category."})

    def __str__(self):
        return self.text[:60]


class QuestionOption(TimeStampedModel):
    LABELS = [("A", "A"), ("B", "B"), ("C", "C"), ("D", "D"), ("E", "E")]

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    label = models.CharField(max_length=1, choices=LABELS)
    text = models.TextField(blank=True)
    image = models.ImageField(upload_to="options/%Y/%m/", null=True, blank=True, validators=[image_ext_validator])
    is_correct = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "label"]
        constraints = [
            models.UniqueConstraint(fields=["question", "label"], name="option_unique_label_per_question"),
            # at most one correct option per question (at least one is enforced by service validation)
            models.UniqueConstraint(
                fields=["question"], condition=Q(is_correct=True), name="one_correct_option_per_question"
            ),
        ]

    def clean(self):
        if not self.text and not self.image:
            raise ValidationError("An option needs text or an image.")

    def __str__(self):
        return f"{self.label}: {self.text[:40]}"


class QuestionSubmission(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    # Submitter identity is private: never serialize `submitted_by` to other students.
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="+")
    topic = models.ForeignKey(Topic, on_delete=models.PROTECT, related_name="+")
    text = models.TextField()
    image = models.ImageField(upload_to="submissions/%Y/%m/", null=True, blank=True, validators=[image_ext_validator])
    options = models.JSONField(help_text='List of {"label": "A", "text": "..."}')
    suggested_correct_label = models.CharField(max_length=1)
    encounter_date = models.DateField(null=True, blank=True, help_text="Approximate date the question was encountered")
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=255, blank=True)
    resulting_question = models.OneToOneField(
        Question, null=True, blank=True, on_delete=models.SET_NULL, related_name="origin_submission"
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return f"Submission<{self.pk}> [{self.status}]"
