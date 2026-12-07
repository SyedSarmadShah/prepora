from django.contrib import admin

from .models import ExamAttempt, ExamConfiguration, ExamSectionAttempt, ExamSectionConfig, Result


class SectionConfigInline(admin.TabularInline):
    model = ExamSectionConfig
    extra = 0


@admin.register(ExamConfiguration)
class ExamConfigurationAdmin(admin.ModelAdmin):
    list_display = ("name", "mode", "is_premium", "is_active", "answer_reveal_policy")
    list_filter = ("mode", "is_premium", "is_active")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [SectionConfigInline]


class SectionAttemptInline(admin.TabularInline):
    model = ExamSectionAttempt
    extra = 0
    can_delete = False
    readonly_fields = ("order", "status", "started_at", "expires_at", "submitted_at", "section_config")


@admin.register(ExamAttempt)
class ExamAttemptAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "configuration", "status", "started_at", "submitted_at")
    list_filter = ("status", "configuration")
    search_fields = ("user__email",)
    readonly_fields = ("user", "configuration", "config_snapshot", "started_at", "submitted_at")
    inlines = [SectionAttemptInline]


@admin.register(Result)
class ResultAdmin(admin.ModelAdmin):
    list_display = ("attempt", "correct", "incorrect", "unanswered", "score_percent")
