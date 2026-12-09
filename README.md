# PrepOra — PMA Long Course Preparation Platform

Status: **Phase 3 written (question bank, admin APIs, bulk import, submissions).** Phase 2 verified (44 tests passing).
Design and roadmap: `docs/ARCHITECTURE.md`.

## Layout
```
prepora/
  backend/    Django + DRF API (apps: core, accounts, billing, questions, exams, analytics)
  frontend/   React + Vite + TypeScript + Tailwind (Phase 4)
  docs/       Architecture, DB design, API spec, roadmap
  docker-compose.yml   Local PostgreSQL + Redis
```

## Run the backend (first time)
```bash
cp .env.example .env              # set DJANGO_SECRET_KEY and POSTGRES_PASSWORD
docker compose up -d db redis     # or point POSTGRES_* at your own PostgreSQL

cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements/dev.txt

python manage.py makemigrations accounts billing questions exams analytics core
python manage.py migrate
python manage.py seed_initial_data       # categories, topics, sample plans, exam configs
python manage.py createsuperuser         # becomes an admin-role user
python manage.py runserver
```
- API base: `http://localhost:8000/api/v1/` · Swagger (DEBUG only): `/api/v1/docs/` · Health: `/api/v1/health/`
- Django admin: `/admin/`

> **Migrations:** they are generated on your machine with `makemigrations` (command above) and should be committed.

## Run the tests
```bash
cd backend
pytest                                    # uses the PostgreSQL from your .env
DATABASE_URL=sqlite:///test.sqlite3 pytest   # quick run without PostgreSQL
```

## Auth endpoints (Phase 2)
`POST auth/register/` · `auth/login/` · `auth/refresh/` · `auth/logout/` · `auth/password-reset/` · `auth/password-reset/confirm/` · `GET/PATCH me/` · `POST me/change-password/` · `GET admin/students/` + `POST admin/students/{id}/activate|deactivate|suspend/` (admin only)

## Question bank endpoints (Phase 3)
**Everyone signed in:** `GET categories/` · `GET topics/?category=` (students see active items only)
**Students:** `POST question-submissions/` (JSON, or multipart with an image and `options` as a JSON string) · `GET question-submissions/` (own only) · `GET questions/recently-reported/` (active subscription required; correct answers are withheld while the student has an exam in progress)
**Admin only:**
- `categories/` and `topics/` create/update/delete
- `admin/questions/` CRUD with `?search=`, `?category=`, `?topic=`, `?difficulty=`, `?source_type=`, `?is_recently_reported=`, `?is_active=`, `?verification_status=`
- `POST admin/questions/{id}/verify/` · `POST|DELETE admin/questions/{id}/image/` · `POST|DELETE admin/questions/{id}/options/{A-E}/image/`
- `POST admin/questions/import/` (multipart: `file`, `dry_run=true|false`) · `GET admin/questions/import-template/`
- `GET admin/question-submissions/?status=pending` · `POST .../{id}/approve/` · `POST .../{id}/reject/` (`review_note` required)
- `GET admin/dashboard/`

**Import format:** CSV (UTF-8) or XLSX, max 2000 rows / 5 MB. Required columns: `category, topic, text, option_a-d, correct`. Optional: `option_e, explanation, difficulty, source_type, source_note, is_recently_reported, reported_period, is_active`. Always run with `dry_run=true` first; a commit is all-or-nothing.

**Image-based (non-verbal) questions:** create the question with blank option text and `is_active: false`, upload each option image, then set `is_active: true`. A question cannot be activated until every option has text or an image.
