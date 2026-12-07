from django.contrib import admin

from .models import Category, Question, QuestionOption, QuestionSubmission, Topic


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "sort_order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "is_active")
    list_filter = ("category", "is_active")
    prepopulated_fields = {"slug": ("name",)}


class OptionInline(admin.TabularInline):
    model = QuestionOption
    extra = 4
    max_num = 5


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("short_text", "category", "topic", "difficulty", "source_type", "is_recently_reported", "is_active")
    list_filter = ("category", "topic", "difficulty", "source_type", "is_recently_reported", "is_active")
    search_fields = ("text",)
    inlines = [OptionInline]

    @admin.display(description="Question")
    def short_text(self, obj):
        return obj.text[:70]


@admin.register(QuestionSubmission)
class QuestionSubmissionAdmin(admin.ModelAdmin):
    list_display = ("id", "category", "topic", "status", "created_at")
    list_filter = ("status", "category")
    readonly_fields = ("submitted_by", "reviewed_by", "reviewed_at", "resulting_question")
