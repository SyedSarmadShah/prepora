# PrepOra — Architecture, Database Design, API & Roadmap

## 1. System architecture

```
Browser (React SPA)  ──HTTPS──▶  Django + DRF (Gunicorn)  ──▶  PostgreSQL (source of truth)
                                        │                  ──▶  Redis (cache, throttling)
                                        └────────────────  ──▶  S3-compatible storage (question images)
```

- **Stateless API**, JWT (SimpleJWT): short-lived access token, rotating refresh token with blacklist on logout.
- **Server is authoritative** for time, scoring, subscription state and permissions. The frontend only renders.
- **Service layer**: business rules live in `apps/<app>/services/`, not in views or serializers. Views stay thin.
- **Gateway abstraction** for payments (`billing/gateways/base.py`) so JazzCash/Easypaisa slot in later.

### Backend apps
| App | Responsibility |
|---|---|
| `core` | Health check, base abstract models (timestamps), pagination, shared permissions, throttles |
| `accounts` | Custom `User` (email login, role, status), `StudentProfile`, auth, password reset |
| `billing` | `SubscriptionPlan`, `Subscription`, `Payment`, gateway abstraction, manual verification |
| `questions` | `Category`, `Topic`, `Question`, `QuestionOption`, `QuestionSubmission`, CSV/Excel import |
| `exams` | `ExamConfiguration`, `ExamAttempt`, `ExamSectionAttempt`, `StudentAnswer`, `Result`, engine services |
| `analytics` | Read-only aggregation endpoints for students and admins |

### Frontend structure
`src/api` (axios client + interceptors for refresh) · `src/features/*` (auth, student, exam, admin logic) · `src/pages/*` · `src/layouts` · `src/components/{ui,exam,charts}` · `src/routes` (guards are UX only; backend enforces access).

## 2. Database design

All tables carry `created_at`/`updated_at`. UUID primary keys on attempts and payments (non-guessable); integer PKs elsewhere.

### accounts
- **User**: email (unique, login), full_name, phone (unique, validated), role (`student|admin`), status (`active|inactive|suspended`), is_staff, password. Suspended/inactive users are rejected at login and on token refresh.
- **StudentProfile** (1:1 User): target_course, city, date_of_birth (opt.), avatar (opt.).

### billing
- **SubscriptionPlan**: name, slug, price (Decimal), currency, duration_days, features (JSON), is_active, sort_order.
- **Subscription**: user FK, plan FK, status (`pending|active|expired|rejected|cancelled`), starts_at, ends_at, activated_by (admin FK, null). Payments link to the subscription via `Payment.subscription`.
  Constraint: at most one `active` subscription per user (partial unique index). `ends_at` is checked on every access, so expiry never depends on a cron job having run.
- **Payment**: UUID, user FK, plan FK, subscription FK (null), amount, currency, method (`manual|jazzcash|easypaisa|...`), reference_number, proof_image (opt.), status (`pending|verified|rejected`), verified_by, verified_at, gateway_payload (JSON), rejection_reason.
  Subscriptions activate **only** inside a backend transaction triggered by admin verification (or a verified gateway webhook), never by a client-reported success.

### questions
- **Category** (verbal / non_verbal / academic, configurable): name, slug, is_active.
- **Topic**: category FK, name, slug; unique (category, slug).
- **Question**: category FK, topic FK, text, image (opt.), explanation, difficulty (`easy|medium|hard`), source_type (`admin|student_submitted|recently_reported`), source_note, is_recently_reported, reported_period (opt.), date_added, last_verified_at, verification_status (`unverified|verified`), is_active. Indexes on (category, topic, difficulty, is_active).
- **QuestionOption**: question FK, label (A–D), text, image (opt.), is_correct, position. Constraints: unique (question, label); exactly one correct option per question, enforced in service validation and covered by tests.
- **QuestionSubmission**: submitter FK (never serialized to other students), question text/image/options/suggested answer, category, topic, encounter_date (approx.), notes, status (`pending|approved|rejected`), reviewed_by, reviewed_at, review_note, resulting_question FK (on approval, creates a `Question` with source `student_submitted` / `recently_reported`).

Recently reported questions are always labelled "reported / recently encountered" in the API (`source_label`) and UI. They are never described as official or leaked.

### exams
- **ExamConfiguration**: name, mode (`section|full_mock|practice`), is_premium, is_active, shuffle_questions, shuffle_options, allow_review_before_submit, answer_reveal_policy (`immediate|after_submission|after_date`), reveal_after (nullable datetime). Child rows **ExamSectionConfig**: configuration FK, category FK, order, question_count, duration_seconds (0 = untimed). Defaults seeded: Verbal 84/1800s, Non-Verbal 64/1800s, Academic 50/1800s; Full Mock = those three, in order.
- **ExamAttempt**: UUID, user FK, configuration FK, status (`in_progress|submitted|expired|abandoned`), started_at, submitted_at, config_snapshot (JSON, so later admin edits never alter a running attempt).
- **ExamSectionAttempt**: UUID, attempt FK, section_config FK, order, status (`not_started|in_progress|submitted|expired`), **started_at, expires_at** (server-set), submitted_at. Constraint: unique (attempt, order).
- **StudentAnswer**: section_attempt FK, question FK, position, option_order (JSON, fixed at start so shuffles survive refresh), selected_option FK (null), answered_at, is_flagged. Constraint: unique (section_attempt, question). Rows are pre-created at section start, so the question set is frozen and restorable.
- **Result**: attempt FK (1:1), total, correct, incorrect, unanswered, score_percent, time_taken_seconds, section_breakdown (JSON), topic_breakdown (JSON), computed_at. Computed once, server-side, inside the submit transaction.

## 3. Exam engine design (the critical path)

1. **Start**: `POST /exams/attempts/` verifies auth + subscription (if premium), selects questions per section config, creates the attempt and section 1 with `expires_at = now() + duration`, and pre-creates `StudentAnswer` rows. A user with an unfinished attempt for the same configuration gets that attempt back (no duplicates).
2. **Restore**: `GET /exams/attempts/{id}/` returns questions (no `is_correct`, no explanation), saved selections, and `remaining_seconds` computed from server time. Page refresh and reconnect use this; the client countdown is display-only and resyncs on every response.
3. **Save answer**: `PUT .../answers/{question_id}/` is idempotent. Rejected with `409/403` if `now() > expires_at`; a small configurable grace (default 2 s) absorbs network latency.
4. **Submit**: `POST .../sections/{n}/submit/` runs in `transaction.atomic()` with `select_for_update()` on the section row. If already submitted/expired, it returns the existing state (idempotent, so double clicks and concurrent requests are safe). Scoring happens here.
5. **Expiry**: enforced *lazily* on every read/write touching a section (if `now() > expires_at`, finalize as `expired` and score), plus a `finalize_expired_attempts` management command run by a scheduler to close abandoned attempts. Correctness never depends on the client or on the scheduler's timing.
6. **Full mock**: section N+1 is created (with its own fresh 30-minute `expires_at`) only after section N is submitted or expired. Total ≈ 90 min, but each timer is independent.
7. **Answer secrecy**: separate serializers for "active" vs "review". Correct answers and explanations are returned only once the configured reveal policy allows (immediate / after submission / after date), enforced server-side.
8. **Practice mode**: untimed, `expires_at = null`; answers may be checked per question if the config permits.

## 4. API structure (`/api/v1/`, OpenAPI via drf-spectacular)

**Auth** — `POST auth/register/` · `auth/login/` · `auth/refresh/` · `auth/logout/` · `auth/password-reset/` · `auth/password-reset/confirm/` · `GET/PATCH me/` · `me/change-password/`

**Catalog** — `GET categories/` · `topics/?category=` · `exam-configs/` (lists availability + whether the user is entitled)

**Questions (student)** — `GET questions/recently-reported/` (premium; labelled) · `POST question-submissions/` · `GET question-submissions/mine/`

**Exams** — `POST exams/attempts/` · `GET exams/attempts/` (history) · `GET exams/attempts/{id}/` · `PUT exams/attempts/{id}/sections/{n}/answers/{qid}/` · `POST exams/attempts/{id}/sections/{n}/submit/` · `GET exams/attempts/{id}/result/` · `GET exams/attempts/{id}/review/`

**Analytics (student)** — `GET analytics/me/summary/` · `analytics/me/topics/` · `analytics/me/trend/`

**Billing (student)** — `GET plans/` · `POST subscriptions/checkout/` (creates pending payment) · `GET subscriptions/me/` · `GET payments/mine/`

**Admin** (`admin/…`, `IsAdminRole`) — `students/` (+ `activate|deactivate|suspend`) · `questions/` CRUD + search/filter · `questions/import/` (CSV/XLSX, dry-run then commit) · `question-submissions/` (+ `approve|reject`) · `plans/` · `subscriptions/` (+ `activate|extend|cancel`) · `payments/` (+ `verify|reject`) · `exam-configs/` CRUD · `analytics/overview/` · `analytics/questions/`

**Ops** — `GET health/` (DB + cache check, no secrets)

**Cross-cutting**: default permission `IsAuthenticated`; explicit `IsAdminRole`, `HasActiveSubscription`, `IsOwner`; throttles on login, register, password-reset, answer-save and import; pagination everywhere; text fields sanitized (bleach) and image uploads validated by type, size and Pillow re-encode.

## 5. Key decisions
- **No negative marking**: score = correct / total. Incorrect and unanswered answers both score zero.
- **Custom User from day one** (changing it later is painful). Email is the login identifier.
- **Snapshot config into attempts** so admin edits never corrupt in-flight or historical results.
- **Pre-created answer rows** give restore-on-refresh, frozen question sets and clean unanswered counts.
- **Lazy expiry + sweeper** instead of relying on Celery; Redis is used for cache and throttling only, which keeps deployment on Render/Railway/VPS simple. Celery can be added later if needed.
- **JSON breakdowns on Result** for fast history/charts; the raw `StudentAnswer` rows remain the audit source.

## 5b. Phase 3 decisions
- **Images** are verified with Pillow, limited to JPEG/PNG/WEBP, 2 MB and 4000 px per side, **re-encoded** (strips metadata and polyglot payloads) and stored under a random filename.
- **Text** is stored as plain text and always escaped on output; control characters and script/iframe/style markup are rejected. Characters like `<` in maths questions are preserved.
- **Completeness rule:** a question can only be active when it has text or an image, every option has text or an image, and exactly one option is correct. Image-only options are created as inactive drafts, then activated.
- **Import** is dry-run first and all-or-nothing on commit; duplicates (same category and text) are skipped and reported.
- **Privacy:** approved questions never copy the submitter's identity; students cannot see other students' submissions.
- **Deleting** a question or category that exam attempts or questions reference returns 409 and tells the admin to deactivate instead.
- **Test configuration API** (exam rules, reveal policy) is built with the exam engine in Phase 6, where it can be tested end to end.

## 6. Roadmap

| Phase | Deliverable | Verification |
|---|---|---|
| 1 | Architecture, folder structure, env/compose scaffold ✅ | Files reviewed |
| 2 | Django project, settings split, all models, auth, permissions, seed data ✅ (written; run `makemigrations` + tests locally) | pytest: auth, permissions, subscription access, constraints |
| 3 | MCQ CRUD, filters, image upload, CSV/XLSX import, submission review, Django admin, admin dashboard API ✅ (written; run tests locally) | pytest: MCQ APIs, import, submissions, study list |
| 4 | Vite + React + TS + Tailwind, design system, layouts, routing, public pages | Build + component checks |
| 5 | Auth integration, student dashboard, profile | Frontend flow tests |
| 6 | Exam engine, timer, restore, auto-submit | pytest: timing, concurrency, auto-submit |
| 7 | Results, analytics, charts, weak-area practice | pytest: scoring |
| 8 | Subscriptions, payments, manual verification, gateway interface | pytest: payment verification, access |
| 9 | Security hardening, full test pass, bug fixing | Full suite + OWASP checklist |
| 10 | Dockerfiles, prod settings, deployment docs, backups, logging | Container build + health check |
