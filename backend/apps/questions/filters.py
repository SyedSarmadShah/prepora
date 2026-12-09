import django_filters

from .models import Question, QuestionSubmission


class QuestionFilter(django_filters.FilterSet):
    class Meta:
        model = Question
        fields = ["category", "topic", "difficulty", "source_type", "is_recently_reported", "is_active", "verification_status"]


class SubmissionFilter(django_filters.FilterSet):
    class Meta:
        model = QuestionSubmission
        fields = ["status", "category", "topic"]
