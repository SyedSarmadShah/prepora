from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("categories", views.CategoryViewSet, basename="category")
router.register("topics", views.TopicViewSet, basename="topic")
router.register("admin/questions", views.AdminQuestionViewSet, basename="admin-question")
router.register("admin/question-submissions", views.AdminSubmissionViewSet, basename="admin-submission")
router.register("question-submissions", views.StudentSubmissionViewSet, basename="submission")

urlpatterns = [
    path("questions/recently-reported/", views.RecentlyReportedListView.as_view(), name="recently-reported"),
    path("", include(router.urls)),
]
