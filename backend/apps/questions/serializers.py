from django.utils import timezone
from rest_framework import serializers

from apps.core.images import SecureImageField
from apps.core.sanitize import clean_text

from . import services
from .models import Category, Question, QuestionOption, QuestionSubmission, Topic

LABELS = ["A", "B", "C", "D", "E"]


def clean_field(value):
    try:
        return clean_text(value)
    except ValueError as exc:
        raise serializers.ValidationError(str(exc))


# ---------------- taxonomy ----------------
class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name", "slug", "description", "is_active", "sort_order")
        extra_kwargs = {"slug": {"required": False}}

    def validate_name(self, value):
        return clean_field(value)

    def validate(self, attrs):
        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            from django.utils.text import slugify

            attrs["slug"] = slugify(attrs["name"])
        return attrs


class TopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Topic
        fields = ("id", "category", "name", "slug", "is_active")
        extra_kwargs = {"slug": {"required": False}}
        validators = []

    def validate_name(self, value):
        return clean_field(value)

    def validate(self, attrs):
        from django.utils.text import slugify

        if not attrs.get("slug") and attrs.get("name") and not self.instance:
            attrs["slug"] = slugify(attrs["name"])
        category = attrs.get("category") or (self.instance.category if self.instance else None)
        slug = attrs.get("slug") or (self.instance.slug if self.instance else None)
        qs = Topic.objects.filter(category=category, slug=slug)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"slug": "This topic already exists in the category."})
        return attrs


# ---------------- admin question CRUD ----------------
class OptionWriteSerializer(serializers.Serializer):
    label = serializers.ChoiceField(choices=LABELS)
    text = serializers.CharField(allow_blank=True, required=False, default="", max_length=1000)
    is_correct = serializers.BooleanField(default=False)

    def validate_text(self, value):
        return clean_field(value)


class OptionReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionOption
        fields = ("id", "label", "text", "image", "is_correct", "position")


def validate_option_set(options):
    labels = [o["label"] for o in options]
    if not 2 <= len(options) <= 5:
        raise serializers.ValidationError({"options": "Provide between 2 and 5 options (4 by default)."})
    if len(set(labels)) != len(labels):
        raise serializers.ValidationError({"options": "Option labels must be unique."})
    if sorted(labels) != LABELS[: len(labels)]:
        raise serializers.ValidationError({"options": "Option labels must be consecutive starting at A."})
    if sum(1 for o in options if o["is_correct"]) != 1:
        raise serializers.ValidationError({"options": "Exactly one option must be marked correct."})


class QuestionAdminSerializer(serializers.ModelSerializer):
    options = OptionWriteSerializer(many=True, write_only=True, required=False)
    category_name = serializers.CharField(source="category.name", read_only=True)
    topic_name = serializers.CharField(source="topic.name", read_only=True)
    source_label = serializers.CharField(read_only=True)

    class Meta:
        model = Question
        fields = (
            "id", "category", "category_name", "topic", "topic_name", "text", "image", "explanation", "difficulty",
            "source_type", "source_note", "source_label", "is_recently_reported", "reported_period",
            "verification_status", "date_added", "last_verified_at", "is_active", "options", "created_at", "updated_at",
        )
        read_only_fields = ("image", "verification_status", "last_verified_at", "date_added", "created_at", "updated_at")
        extra_kwargs = {"text": {"required": False, "allow_blank": True}}

    def validate_text(self, v):
        return clean_field(v)

    def validate_explanation(self, v):
        return clean_field(v)

    def validate_source_note(self, v):
        return clean_field(v)

    def validate_reported_period(self, v):
        return clean_field(v)

    def validate_source_type(self, v):
        already = self.instance is not None and self.instance.source_type == Question.SourceType.STUDENT
        if v == Question.SourceType.STUDENT and not already:
            raise serializers.ValidationError("Student-submitted questions are created by approving a submission.")
        return v

    def validate(self, attrs):
        category = attrs.get("category") or (self.instance.category if self.instance else None)
        topic = attrs.get("topic") or (self.instance.topic if self.instance else None)
        if category and topic and topic.category_id != category.id:
            raise serializers.ValidationError({"topic": "Topic does not belong to the selected category."})
        if self.instance is None and not attrs.get("options"):
            raise serializers.ValidationError({"options": "This field is required."})
        if "options" in attrs:
            validate_option_set(attrs["options"])
        return attrs

    def create(self, validated_data):
        options = validated_data.pop("options")
        return services.create_question(data=validated_data, options=options, user=self.context["request"].user)

    def update(self, instance, validated_data):
        options = validated_data.pop("options", None)
        return services.update_question(instance, data=validated_data, options=options)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["options"] = OptionReadSerializer(instance.options.all(), many=True, context=self.context).data
        return data


# ---------------- student study view (recently reported) ----------------
class StudyOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionOption
        fields = ("id", "label", "text", "image")  # never exposes is_correct


class StudyQuestionSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    topic_name = serializers.CharField(source="topic.name", read_only=True)
    source_label = serializers.CharField(read_only=True)
    options = StudyOptionSerializer(many=True, read_only=True)
    correct_label = serializers.SerializerMethodField()

    class Meta:
        model = Question
        fields = (
            "id", "category_name", "topic_name", "text", "image", "difficulty", "source_label", "reported_period",
            "verification_status", "date_added", "last_verified_at", "options", "correct_label", "explanation",
        )

    def get_correct_label(self, obj):
        if not self.context.get("reveal"):
            return None
        return next((o.label for o in obj.options.all() if o.is_correct), None)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        reveal = self.context.get("reveal", False)
        if not reveal:
            data.pop("explanation", None)
            data.pop("correct_label", None)
        data["answers_hidden"] = not reveal
        return data


# ---------------- submissions ----------------
class SubmissionOptionSerializer(serializers.Serializer):
    label = serializers.ChoiceField(choices=LABELS[:4])
    text = serializers.CharField(max_length=500)

    def validate_text(self, value):
        value = clean_field(value)
        if not value:
            raise serializers.ValidationError("Option text cannot be blank.")
        return value


class StudentSubmissionSerializer(serializers.ModelSerializer):
    image = SecureImageField(required=False, allow_null=True)
    options = serializers.JSONField()

    class Meta:
        model = QuestionSubmission
        fields = (
            "id", "category", "topic", "text", "image", "options", "suggested_correct_label", "encounter_date",
            "notes", "status", "review_note", "created_at",
        )
        read_only_fields = ("id", "status", "review_note", "created_at")
        extra_kwargs = {"text": {"required": False, "allow_blank": True}}

    def validate_text(self, v):
        return clean_field(v)

    def validate_notes(self, v):
        v = clean_field(v)
        if len(v) > 1000:
            raise serializers.ValidationError("Notes are limited to 1000 characters.")
        return v

    def validate_encounter_date(self, v):
        if v and v > timezone.localdate():
            raise serializers.ValidationError("The encounter date cannot be in the future.")
        return v

    def validate_options(self, value):
        if not isinstance(value, list):
            raise serializers.ValidationError("Options must be a list.")
        ser = SubmissionOptionSerializer(data=value, many=True)
        ser.is_valid(raise_exception=True)
        labels = [o["label"] for o in ser.validated_data]
        if sorted(labels) != LABELS[:4]:
            raise serializers.ValidationError("Provide exactly four options labelled A, B, C and D.")
        return [{"label": o["label"], "text": o["text"]} for o in ser.validated_data]

    def validate(self, attrs):
        if attrs["topic"].category_id != attrs["category"].id:
            raise serializers.ValidationError({"topic": "Topic does not belong to the selected category."})
        if not (attrs["category"].is_active and attrs["topic"].is_active):
            raise serializers.ValidationError("This category or topic is not accepting submissions.")
        if attrs["suggested_correct_label"] not in [o["label"] for o in attrs["options"]]:
            raise serializers.ValidationError({"suggested_correct_label": "Must be one of the option labels."})
        if not (attrs.get("text") or attrs.get("image")):
            raise serializers.ValidationError({"text": "Provide the question text or an image."})
        return attrs

    def create(self, validated_data):
        validated_data["submitted_by"] = self.context["request"].user
        return super().create(validated_data)


class AdminSubmissionSerializer(StudentSubmissionSerializer):
    submitted_by = serializers.SerializerMethodField()

    class Meta(StudentSubmissionSerializer.Meta):
        fields = StudentSubmissionSerializer.Meta.fields + ("submitted_by", "reviewed_at", "resulting_question")
        read_only_fields = StudentSubmissionSerializer.Meta.read_only_fields + ("reviewed_at", "resulting_question")

    def get_submitted_by(self, obj):  # admin-only serializer: submitter identity is never shown to students
        u = obj.submitted_by
        return {"id": u.id, "full_name": u.full_name, "email": u.email}


class ApproveSubmissionSerializer(serializers.Serializer):
    correct_label = serializers.ChoiceField(choices=LABELS[:4], required=False)
    explanation = serializers.CharField(required=False, allow_blank=True, default="")
    difficulty = serializers.ChoiceField(choices=Question.Difficulty.choices, default=Question.Difficulty.MEDIUM)
    is_recently_reported = serializers.BooleanField(default=False)
    verified = serializers.BooleanField(default=False)

    def validate_explanation(self, v):
        return clean_field(v)


class RejectSubmissionSerializer(serializers.Serializer):
    review_note = serializers.CharField(max_length=255)

    def validate_review_note(self, v):
        v = clean_field(v)
        if not v:
            raise serializers.ValidationError("A reason is required.")
        return v


class ImportSerializer(serializers.Serializer):
    file = serializers.FileField()
    dry_run = serializers.BooleanField(default=True)
