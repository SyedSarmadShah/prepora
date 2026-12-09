from django.db.models import ProtectedError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.billing.permissions import HasActiveSubscription
from apps.core.exceptions import Conflict
from apps.core.images import ImageUploadSerializer
from apps.core.permissions import IsAdminRole

from . import importer, services
from .filters import QuestionFilter, SubmissionFilter
from .models import Category, Question, QuestionOption, QuestionSubmission, Topic
from .serializers import (
    AdminSubmissionSerializer,
    ApproveSubmissionSerializer,
    CategorySerializer,
    ImportSerializer,
    QuestionAdminSerializer,
    RejectSubmissionSerializer,
    StudentSubmissionSerializer,
    StudyQuestionSerializer,
    TopicSerializer,
)


class ProtectedDeleteMixin:
    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            raise Conflict("This item is referenced by other records (e.g. questions or exam attempts). Deactivate it instead.")


class ReadForAuthenticatedWriteForAdmin:
    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsAuthenticated()]
        return [IsAdminRole()]

    def _is_admin(self):
        u = self.request.user
        return u.is_authenticated and u.role == "admin"


class CategoryViewSet(ProtectedDeleteMixin, ReadForAuthenticatedWriteForAdmin, viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    search_fields = ["name"]
    pagination_class = None

    def get_queryset(self):
        qs = Category.objects.all()
        return qs if self._is_admin() else qs.filter(is_active=True)


class TopicViewSet(ProtectedDeleteMixin, ReadForAuthenticatedWriteForAdmin, viewsets.ModelViewSet):
    serializer_class = TopicSerializer
    filterset_fields = ["category"]
    search_fields = ["name"]
    pagination_class = None

    def get_queryset(self):
        qs = Topic.objects.select_related("category")
        return qs if self._is_admin() else qs.filter(is_active=True, category__is_active=True)


class AdminQuestionViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    permission_classes = [IsAdminRole]
    serializer_class = QuestionAdminSerializer
    queryset = Question.objects.select_related("category", "topic").prefetch_related("options")
    filterset_class = QuestionFilter
    search_fields = ["text", "explanation", "source_note"]
    ordering_fields = ["created_at", "date_added", "difficulty"]

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        q = self.get_object()
        q.verification_status = Question.VerificationStatus.VERIFIED
        q.last_verified_at = timezone.now()
        q.save(update_fields=["verification_status", "last_verified_at", "updated_at"])
        return Response(self.get_serializer(q).data)

    @action(detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser])
    def image(self, request, pk=None):
        q = self.get_object()
        if request.method == "DELETE":
            services.replace_image(q, "image", None)
            return Response(status=status.HTTP_204_NO_CONTENT)
        ser = ImageUploadSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        services.replace_image(q, "image", ser.validated_data["image"])
        return Response(self.get_serializer(q).data)

    @action(
        detail=True, methods=["post", "delete"], parser_classes=[MultiPartParser],
        url_path=r"options/(?P<label>[A-E])/image",
    )
    def option_image(self, request, pk=None, label=None):
        q = self.get_object()
        option = generics.get_object_or_404(QuestionOption, question=q, label=label)
        if request.method == "DELETE":
            services.replace_image(option, "image", None)
        else:
            ser = ImageUploadSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            services.replace_image(option, "image", ser.validated_data["image"])
        q = self.get_queryset().get(pk=q.pk)
        return Response(self.get_serializer(q).data)

    @action(
        detail=False, methods=["post"], url_path="import", parser_classes=[MultiPartParser, FormParser],
        throttle_classes=[ScopedRateThrottle], throttle_scope="import",
    )
    def import_questions(self, request):
        ser = ImportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        dry_run = ser.validated_data["dry_run"]
        try:
            report = importer.run_import(ser.validated_data["file"], dry_run=dry_run, user=request.user)
        except importer.ImportFileError as exc:
            raise ValidationError({"file": str(exc)})
        if dry_run:
            return Response(report)
        return Response(report, status=status.HTTP_422_UNPROCESSABLE_ENTITY if report["error_rows"] else status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"], url_path="import-template")
    def import_template(self, request):
        resp = HttpResponse(importer.TEMPLATE_CSV, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="prepora-question-import-template.csv"'
        return resp


class AdminSubmissionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdminRole]
    serializer_class = AdminSubmissionSerializer
    queryset = QuestionSubmission.objects.select_related("submitted_by", "category", "topic")
    filterset_class = SubmissionFilter
    search_fields = ["text", "notes"]
    ordering_fields = ["created_at"]

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        ser = ApproveSubmissionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.get_object()  # 404 if missing
        question = services.approve_submission(pk, request.user, **ser.validated_data)
        return Response(
            {"submission": self.get_serializer(self.get_queryset().get(pk=pk)).data, "question_id": question.pk},
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        ser = RejectSubmissionSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        self.get_object()
        services.reject_submission(pk, request.user, **ser.validated_data)
        return Response(self.get_serializer(self.get_queryset().get(pk=pk)).data)


class StudentSubmissionViewSet(
    mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Students see and create only their own submissions."""

    serializer_class = StudentSubmissionSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filterset_fields = ["status"]

    def get_queryset(self):
        return QuestionSubmission.objects.filter(submitted_by=self.request.user)

    def get_throttles(self):
        if self.action == "create":
            self.throttle_scope = "submission"
            return [ScopedRateThrottle()]
        return super().get_throttles()


class RecentlyReportedListView(generics.ListAPIView):
    """Premium study list. Correct answers are withheld while the student has an exam in progress."""

    permission_classes = [IsAuthenticated, HasActiveSubscription]
    serializer_class = StudyQuestionSerializer
    filterset_fields = ["category", "topic", "difficulty"]
    search_fields = ["text"]

    def get_queryset(self):
        return (
            Question.objects.filter(is_active=True, is_recently_reported=True, category__is_active=True, topic__is_active=True)
            .select_related("category", "topic")
            .prefetch_related("options")
            .order_by("-date_added", "-id")
        )

    def get_serializer_context(self):
        from apps.exams.models import ExamAttempt

        ctx = super().get_serializer_context()
        ctx["reveal"] = not ExamAttempt.objects.filter(
            user=self.request.user, status=ExamAttempt.Status.IN_PROGRESS
        ).exists()
        return ctx
