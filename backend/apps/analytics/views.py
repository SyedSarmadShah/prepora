from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.billing.models import Payment, Subscription
from apps.core.permissions import IsAdminRole
from apps.exams.models import ExamAttempt
from apps.questions.models import Category, Question, QuestionSubmission


class AdminDashboardView(APIView):
    permission_classes = [IsAdminRole]

    def get(self, request):
        now = timezone.now()
        students = User.objects.filter(role=User.Role.STUDENT)
        questions = Question.objects.all()
        by_category = (
            Category.objects.annotate(active_questions=Count("questions", filter=Q(questions__is_active=True)))
            .order_by("sort_order", "name")
            .values("id", "name", "active_questions")
        )
        return Response(
            {
                "students": {
                    "total": students.count(),
                    "active": students.filter(status=User.Status.ACTIVE).count(),
                    "new_last_30_days": students.filter(date_joined__gte=now - timedelta(days=30)).count(),
                },
                "subscriptions": {
                    "active": Subscription.objects.filter(
                        status=Subscription.Status.ACTIVE, starts_at__lte=now, ends_at__gt=now
                    ).count(),
                    "pending": Subscription.objects.filter(status=Subscription.Status.PENDING).count(),
                },
                "payments": {"pending_verification": Payment.objects.filter(status=Payment.Status.PENDING).count()},
                "questions": {
                    "total": questions.count(),
                    "active": questions.filter(is_active=True).count(),
                    "recently_reported": questions.filter(is_recently_reported=True, is_active=True).count(),
                    "unverified": questions.filter(verification_status=Question.VerificationStatus.UNVERIFIED).count(),
                    "by_category": list(by_category),
                },
                "submissions": {"pending_review": QuestionSubmission.objects.filter(status="pending").count()},
                "attempts": {
                    "total": ExamAttempt.objects.count(),
                    "in_progress": ExamAttempt.objects.filter(status=ExamAttempt.Status.IN_PROGRESS).count(),
                },
            }
        )
