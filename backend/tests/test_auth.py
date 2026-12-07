import re

import pytest
from django.core import mail

from apps.accounts.models import User

from .conftest import PASSWORD, login

REGISTER = "/api/v1/auth/register/"
pytestmark = pytest.mark.django_db


def payload(**over):
    data = {"full_name": "Ali Khan", "email": "ali@example.com", "phone": "+923111111111", "password": PASSWORD}
    data.update(over)
    return data


def test_register_creates_student_with_profile_and_hashed_password(api_client):
    resp = api_client.post(REGISTER, payload(), format="json")
    assert resp.status_code == 201
    assert "password" not in resp.data
    user = User.objects.get(email="ali@example.com")
    assert user.role == "student" and user.status == "active"
    assert user.password != PASSWORD and user.check_password(PASSWORD)
    assert user.profile is not None


def test_register_cannot_escalate_role_or_status(api_client):
    resp = api_client.post(REGISTER, payload(role="admin", is_staff=True, is_superuser=True, status="suspended"), format="json")
    assert resp.status_code == 201
    user = User.objects.get(email="ali@example.com")
    assert user.role == "student" and not user.is_staff and not user.is_superuser and user.status == "active"


def test_register_rejects_weak_password(api_client):
    assert api_client.post(REGISTER, payload(password="12345678"), format="json").status_code == 400


def test_register_rejects_duplicate_email_case_insensitive(api_client, student):
    resp = api_client.post(REGISTER, payload(email="STUDENT@example.com"), format="json")
    assert resp.status_code == 400 and "email" in resp.data


def test_register_rejects_duplicate_phone_and_bad_phone(api_client, student):
    assert api_client.post(REGISTER, payload(phone=student.phone), format="json").status_code == 400
    assert api_client.post(REGISTER, payload(phone="abc"), format="json").status_code == 400


def test_login_success_returns_tokens_and_user(api_client, student):
    resp = login(api_client, "Student@Example.com")  # email is case-insensitive
    assert resp.status_code == 200
    assert {"access", "refresh", "user"} <= set(resp.data)
    assert resp.data["user"]["role"] == "student"


def test_login_wrong_password(api_client, student):
    assert login(api_client, student.email, "wrong-password").status_code == 401


@pytest.mark.parametrize("status", ["suspended", "inactive"])
def test_login_blocked_for_suspended_or_inactive(api_client, student, status):
    student.status = status
    student.save()
    student.refresh_from_db()
    assert student.is_active is False
    assert login(api_client, student.email).status_code == 401


def test_me_requires_authentication(api_client):
    assert api_client.get("/api/v1/me/").status_code == 401


def test_me_get_and_patch_profile(api_client, student):
    login(api_client, student.email)
    assert api_client.get("/api/v1/me/").data["email"] == student.email
    resp = api_client.patch("/api/v1/me/", {"city": "Rawalpindi", "full_name": "New Name"}, format="json")
    assert resp.status_code == 200
    student.refresh_from_db()
    assert student.full_name == "New Name" and student.profile.city == "Rawalpindi"


def test_me_cannot_change_role_status_or_email(api_client, student):
    login(api_client, student.email)
    api_client.patch("/api/v1/me/", {"role": "admin", "status": "active", "email": "evil@example.com"}, format="json")
    student.refresh_from_db()
    assert student.role == "student" and student.email == "student@example.com"


def test_refresh_then_logout_blacklists_refresh_token(api_client, student):
    tokens = login(api_client, student.email).data
    assert api_client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 200
    # the original refresh token was rotated and blacklisted
    assert api_client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401

    fresh = login(api_client, student.email).data
    assert api_client.post("/api/v1/auth/logout/", {"refresh": fresh["refresh"]}, format="json").status_code == 205
    assert api_client.post("/api/v1/auth/refresh/", {"refresh": fresh["refresh"]}, format="json").status_code == 401


def test_change_password(api_client, student):
    login(api_client, student.email)
    bad = api_client.post("/api/v1/me/change-password/", {"old_password": "nope", "new_password": "An0ther-Str0ng-Pass!"}, format="json")
    assert bad.status_code == 400
    ok = api_client.post("/api/v1/me/change-password/", {"old_password": PASSWORD, "new_password": "An0ther-Str0ng-Pass!"}, format="json")
    assert ok.status_code == 200
    api_client.credentials()
    assert login(api_client, student.email, "An0ther-Str0ng-Pass!").status_code == 200


def test_password_reset_flow(api_client, student):
    resp = api_client.post("/api/v1/auth/password-reset/", {"email": student.email}, format="json")
    assert resp.status_code == 200 and len(mail.outbox) == 1
    match = re.search(r"uid=([^&\s]+)&token=([^\s]+)", mail.outbox[0].body)
    uid, token = match.groups()

    bad = api_client.post("/api/v1/auth/password-reset/confirm/", {"uid": uid, "token": "bad", "new_password": "N3w-Str0ng-Pass!x"}, format="json")
    assert bad.status_code == 400
    ok = api_client.post("/api/v1/auth/password-reset/confirm/", {"uid": uid, "token": token, "new_password": "N3w-Str0ng-Pass!x"}, format="json")
    assert ok.status_code == 200
    assert login(api_client, student.email, "N3w-Str0ng-Pass!x").status_code == 200
    # a used token cannot be reused
    again = api_client.post("/api/v1/auth/password-reset/confirm/", {"uid": uid, "token": token, "new_password": "Y3t-Another-Pass!x"}, format="json")
    assert again.status_code == 400


def test_password_reset_does_not_reveal_unknown_emails(api_client):
    resp = api_client.post("/api/v1/auth/password-reset/", {"email": "nobody@example.com"}, format="json")
    assert resp.status_code == 200 and len(mail.outbox) == 0
