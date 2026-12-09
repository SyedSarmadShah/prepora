"""Bulk question import from CSV or XLSX.

Two-step flow: dry-run validates and reports per-row errors without saving; commit is
all-or-nothing (a single bad row means nothing is saved). Duplicates (same category + text,
in the file or already in the bank) are skipped and reported, not treated as errors.
"""
import csv
import io

from django.db import transaction
from openpyxl import load_workbook

from apps.core.sanitize import clean_text

from .models import Category, Question, QuestionOption, Topic

REQUIRED_COLUMNS = ["category", "topic", "text", "option_a", "option_b", "option_c", "option_d", "correct"]
OPTIONAL_COLUMNS = [
    "option_e", "explanation", "difficulty", "source_type", "source_note", "is_recently_reported",
    "reported_period", "is_active",
]
ALL_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
MAX_ROWS = 2000
MAX_BYTES = 5 * 1024 * 1024
_TRUE = {"1", "true", "yes", "y", "t"}
_FALSE = {"0", "false", "no", "n", "f", ""}


class ImportFileError(Exception):
    """The file itself is unusable (wrong type, missing columns, too big...)."""


def _norm(h):
    return str(h or "").strip().lower().replace(" ", "_")


def read_rows(uploaded):
    if uploaded.size > MAX_BYTES:
        raise ImportFileError("File is too large (max 5 MB).")
    name = (uploaded.name or "").lower()
    data = uploaded.read()
    if name.endswith(".csv"):
        try:
            raw = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        except UnicodeDecodeError:
            raise ImportFileError("CSV files must be UTF-8 encoded.")
    elif name.endswith(".xlsx"):
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            raw = [["" if c is None else str(c) for c in row] for row in wb.active.iter_rows(values_only=True)]
            wb.close()
        except Exception:
            raise ImportFileError("Could not read the Excel file.")
    else:
        raise ImportFileError("Upload a .csv or .xlsx file.")
    if not raw:
        raise ImportFileError("The file is empty.")

    headers = [_norm(h) for h in raw[0]]
    missing = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing:
        raise ImportFileError(f"Missing required column(s): {', '.join(missing)}.")
    unknown = [h for h in headers if h and h not in ALL_COLUMNS]
    if unknown:
        raise ImportFileError(f"Unknown column(s): {', '.join(unknown)}.")

    rows = []
    for number, cells in enumerate(raw[1:], start=2):  # spreadsheet row numbers (header = 1)
        if not any(str(c).strip() for c in cells):
            continue
        rows.append((number, {h: (str(cells[j]).strip() if j < len(cells) else "") for j, h in enumerate(headers) if h}))
    if not rows:
        raise ImportFileError("No data rows found.")
    if len(rows) > MAX_ROWS:
        raise ImportFileError(f"Too many rows (max {MAX_ROWS} per import).")
    return rows


def _lookup_maps():
    cats = {}
    for c in Category.objects.all():
        cats[c.slug.lower()] = c
        cats[c.name.lower()] = c
    topics = {}
    for t in Topic.objects.all():
        topics[(t.category_id, t.slug.lower())] = t
        topics[(t.category_id, t.name.lower())] = t
    return cats, topics


def validate_rows(rows):
    cats, topics = _lookup_maps()
    existing = {(cid, text.strip().lower()) for cid, text in Question.objects.values_list("category_id", "text")}
    valid, errors, duplicates, seen = [], [], [], set()

    for number, row in rows:
        errs = []
        cat = cats.get(row.get("category", "").lower())
        if not cat:
            errs.append(f"Unknown category '{row.get('category', '')}'.")
        topic = topics.get((cat.id, row.get("topic", "").lower())) if cat else None
        if cat and not topic:
            errs.append(f"Unknown topic '{row.get('topic', '')}' for category '{cat.name}'.")

        def field(name, max_len):
            try:
                value = clean_text(row.get(name, ""))
            except ValueError as exc:
                errs.append(f"{name}: {exc}")
                return ""
            if len(value) > max_len:
                errs.append(f"{name} is too long (max {max_len} characters).")
            return value

        text = field("text", 5000)
        if not text:
            errs.append("text is required.")
        explanation = field("explanation", 5000)
        source_note = field("source_note", 255)
        reported_period = field("reported_period", 60)

        options = []
        for letter in "abcde":
            value = field(f"option_{letter}", 1000) if f"option_{letter}" in row else ""
            if letter in "abcd" and not value:
                errs.append(f"option_{letter} is required.")
            if value:
                options.append({"label": letter.upper(), "text": value})

        correct = row.get("correct", "").strip().upper()
        if correct not in [o["label"] for o in options]:
            errs.append(f"correct must be one of {', '.join(o['label'] for o in options) or 'A-D'} (got '{correct}').")

        difficulty = (row.get("difficulty") or "medium").lower()
        if difficulty not in Question.Difficulty.values:
            errs.append(f"difficulty must be one of {', '.join(Question.Difficulty.values)}.")
        source_type = (row.get("source_type") or "admin").lower()
        if source_type not in (Question.SourceType.ADMIN, Question.SourceType.REPORTED):
            errs.append("source_type must be 'admin' or 'recently_reported'.")

        def flag(name, default):
            raw = row.get(name, "").strip().lower()
            if raw in _TRUE:
                return True
            if raw in _FALSE:
                return default if raw == "" else False
            errs.append(f"{name} must be yes/no or true/false.")
            return default

        is_reported = flag("is_recently_reported", False) or source_type == Question.SourceType.REPORTED
        is_active = flag("is_active", True)

        if errs:
            errors.append({"row": number, "errors": errs})
            continue
        key = (cat.id, text.lower())
        if key in existing or key in seen:
            duplicates.append(number)
            continue
        seen.add(key)
        valid.append(
            dict(
                category=cat, topic=topic, text=text, explanation=explanation, difficulty=difficulty,
                source_type=source_type, source_note=source_note, is_recently_reported=is_reported,
                reported_period=reported_period, is_active=is_active, options=options, correct=correct,
            )
        )
    return valid, errors, duplicates


@transaction.atomic
def _commit(valid, user):
    questions = Question.objects.bulk_create(
        [
            Question(**{k: v for k, v in item.items() if k not in ("options", "correct")}, created_by=user)
            for item in valid
        ]
    )
    QuestionOption.objects.bulk_create(
        [
            QuestionOption(question=q, label=o["label"], text=o["text"], is_correct=(o["label"] == item["correct"]), position=i)
            for q, item in zip(questions, valid)
            for i, o in enumerate(item["options"])
        ]
    )
    return len(questions)


def run_import(uploaded, *, dry_run, user):
    rows = read_rows(uploaded)
    valid, errors, duplicates = validate_rows(rows)
    report = {
        "dry_run": dry_run,
        "total_rows": len(rows),
        "valid_rows": len(valid),
        "duplicate_rows": duplicates,
        "error_rows": errors,
        "created": 0,
    }
    if not dry_run and not errors and valid:
        report["created"] = _commit(valid, user)
    return report


TEMPLATE_CSV = (
    ",".join(ALL_COLUMNS) + "\n"
    "verbal,synonyms,\"Choose the synonym of 'big'.\",Large,Tiny,Thin,Slow,A,,Large means big.,easy,admin,,no,,yes\n"
    "academic,mathematics,What is 12 x 12?,124,144,164,134,B,,12 x 12 = 144.,medium,admin,,no,,yes\n"
)
