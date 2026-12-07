from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.forms import BaseUserCreationForm

from .models import StudentProfile, User


class UserCreateForm(BaseUserCreationForm):
    """Admin 'add user' form for the email-based custom user (no `username` field)."""

    class Meta:
        model = User
        fields = ("email", "full_name", "phone", "role")


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    add_form = UserCreateForm
    ordering = ("-date_joined",)
    list_display = ("email", "full_name", "phone", "role", "status", "date_joined")
    list_filter = ("role", "status")
    search_fields = ("email", "full_name", "phone")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("full_name", "phone")}),
        ("Access", {"fields": ("role", "status", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "full_name", "phone", "role", "password1", "password2")}),
    )


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "city", "target_course")
    search_fields = ("user__email", "user__full_name")
