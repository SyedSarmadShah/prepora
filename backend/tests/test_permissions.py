import pytest

from .conftest import login

pytestmark = pytest.mark.django_db
LIST_URL = "/api/v1/admin/students/"


def test_admin_endpoint_rejects_anonymous(api_client):
    assert api_client.get(LIST_URL).status_code == 401


def test_admin_endpoint_rejects_students(api_client, student):
    login(api_client, student.email)
    assert api_client.get(LIST_URL).status_code == 403


def test_admin_can_list_only_students(api_client, admin_user, student, other_student):
    login(api_client, admin_user.email)
    resp = api_client.get(LIST_URL)
    assert resp.status_code == 200
    emails = {r["email"] for r in resp.data["results"]}
    assert emails == {student.email, other_student.email}
    assert "password" not in resp.data["results"][0]


def test_student_cannot_suspend_anyone(api_client, student, other_student):
    login(api_client, student.email)
    assert api_client.post(f"{LIST_URL}{other_student.pk}/suspend/").status_code == 403
    other_student.refresh_from_db()
    assert other_student.status == "active"


def test_suspend_blocks_login_and_existing_access_token(api_client, admin_user, student):
    from rest_framework.test import APIClient

    student_client = APIClient()
    tokens = login(student_client, student.email).data
    assert student_client.get("/api/v1/me/").status_code == 200

    login(api_client, admin_user.email)
    resp = api_client.post(f"{LIST_URL}{student.pk}/suspend/")
    assert resp.status_code == 200 and resp.data["status"] == "suspended"

    assert student_client.get("/api/v1/me/").status_code == 401  # live access token rejected immediately
    assert student_client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}, format="json").status_code == 401
    assert login(APIClient(), student.email).status_code == 401


def test_reactivate_restores_access(api_client, admin_user, student):
    from rest_framework.test import APIClient

    login(api_client, admin_user.email)
    api_client.post(f"{LIST_URL}{student.pk}/suspend/")
    api_client.post(f"{LIST_URL}{student.pk}/activate/")
    assert login(APIClient(), student.email).status_code == 200


def test_health_endpoint_is_public_and_leaks_nothing(api_client):
    resp = api_client.get("/api/v1/health/")
    assert resp.status_code == 200
    assert set(resp.data) == {"status", "checks"}
