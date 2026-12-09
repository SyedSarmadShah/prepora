import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from apps.questions import importer
from apps.questions.models import Question

from .conftest import make_question

pytestmark = pytest.mark.django_db
URL = "/api/v1/admin/questions/import/"
HEADER = "category,topic,text,option_a,option_b,option_c,option_d,correct,difficulty,is_recently_reported\n"


def csv_file(body, header=HEADER, name="q.csv"):
    return SimpleUploadedFile(name, (header + body).encode("utf-8"), content_type="text/csv")


def post(client, f, dry_run=True):
    return client.post(URL, {"file": f, "dry_run": "true" if dry_run else "false"}, format="multipart")


GOOD = "verbal,synonyms,Synonym of big?,Large,Tiny,Thin,Slow,A,easy,no\nverbal,Synonyms,Synonym of fast?,Quick,Slow,Late,Old,A,medium,yes\n"


def test_dry_run_reports_but_saves_nothing(admin_client, verbal):
    resp = post(admin_client, csv_file(GOOD))
    assert resp.status_code == 200
    assert resp.data["valid_rows"] == 2 and resp.data["error_rows"] == [] and resp.data["created"] == 0
    assert Question.objects.count() == 0


def test_commit_creates_questions_and_options(admin_client, verbal):
    resp = post(admin_client, csv_file(GOOD), dry_run=False)
    assert resp.status_code == 201 and resp.data["created"] == 2
    assert Question.objects.count() == 2
    q = Question.objects.get(text="Synonym of fast?")
    assert q.is_recently_reported and q.options.count() == 4 and q.options.get(is_correct=True).label == "A"
    assert q.created_by.email == "admin@example.com"


def test_any_error_blocks_the_whole_commit(admin_client, verbal):
    body = GOOD + "nope,synonyms,Bad category?,a,b,c,d,A,easy,no\nverbal,synonyms,Bad correct?,a,b,c,d,Z,easy,no\nverbal,synonyms,Missing opt?,a,b,,d,A,easy,no\n"
    resp = post(admin_client, csv_file(body), dry_run=False)
    assert resp.status_code == 422
    assert [e["row"] for e in resp.data["error_rows"]] == [4, 5, 6]
    assert Question.objects.count() == 0  # valid rows were NOT saved


def test_duplicates_are_skipped_not_errors(admin_client, verbal):
    cat, topic = verbal
    make_question(cat, topic, text="Synonym of big?")
    body = GOOD + "verbal,synonyms,Synonym of fast?,Quick,Slow,Late,Old,A,easy,no\n"
    resp = post(admin_client, csv_file(body), dry_run=False)
    assert resp.status_code == 201
    assert resp.data["duplicate_rows"] == [2, 4] and resp.data["created"] == 1


def test_xlsx_import(admin_client, verbal):
    wb = Workbook()
    ws = wb.active
    ws.append(["category", "topic", "text", "option_a", "option_b", "option_c", "option_d", "correct"])
    ws.append(["verbal", "synonyms", "Excel question?", "1", "2", "3", "4", "B"])
    buf = io.BytesIO()
    wb.save(buf)
    f = SimpleUploadedFile("q.xlsx", buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp = post(admin_client, f, dry_run=False)
    assert resp.status_code == 201 and resp.data["created"] == 1
    assert Question.objects.get(text="Excel question?").options.get(is_correct=True).label == "B"


@pytest.mark.parametrize(
    "f",
    [
        SimpleUploadedFile("q.txt", b"x", content_type="text/plain"),
        SimpleUploadedFile("q.csv", b"", content_type="text/csv"),
        SimpleUploadedFile("q.csv", b"category,topic\nverbal,synonyms\n", content_type="text/csv"),  # missing columns
        SimpleUploadedFile("q.csv", (HEADER.strip() + ",surprise\n").encode(), content_type="text/csv"),  # unknown column
        SimpleUploadedFile("q.xlsx", b"not really excel", content_type="application/octet-stream"),
    ],
)
def test_unusable_files_rejected(admin_client, verbal, f):
    assert post(admin_client, f).status_code == 400


def test_row_limit(admin_client, verbal, monkeypatch):
    monkeypatch.setattr(importer, "MAX_ROWS", 1)
    assert post(admin_client, csv_file(GOOD)).status_code == 400


def test_html_in_cells_rejected(admin_client, verbal):
    body = "verbal,synonyms,<script>x</script>,a,b,c,d,A,easy,no\n"
    resp = post(admin_client, csv_file(body))
    assert resp.status_code == 200 and resp.data["error_rows"][0]["row"] == 2


def test_import_requires_admin_and_template_downloads(api_client, student_client, admin_client, verbal):
    assert api_client.post(URL, {"file": csv_file(GOOD)}, format="multipart").status_code == 401
    assert student_client.post(URL, {"file": csv_file(GOOD)}, format="multipart").status_code == 403
    resp = admin_client.get("/api/v1/admin/questions/import-template/")
    assert resp.status_code == 200 and resp["Content-Type"].startswith("text/csv")
    assert resp.content.decode().startswith("category,topic,text")


def test_downloaded_template_is_itself_a_valid_import(admin_client, verbal, academic):
    from apps.questions.models import Topic

    Topic.objects.create(category=academic[0], name="Mathematics", slug="mathematics")
    f = SimpleUploadedFile("t.csv", importer.TEMPLATE_CSV.encode(), content_type="text/csv")
    resp = post(admin_client, f, dry_run=False)
    assert resp.status_code == 201, resp.data
    assert resp.data["created"] == 2 and resp.data["error_rows"] == []
