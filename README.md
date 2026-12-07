# PrepOra — PMA Long Course Preparation Platform

Status: **Phase 2 written (Django project, models, auth, permissions, seed data, tests).**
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
