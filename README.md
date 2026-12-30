# DocIntel — Document Intelligence Platform

DocIntel is a private, multi-user document workspace that turns invoices, receipts and scanned business documents into structured, human-verified data. Users upload a PDF, JPEG or PNG, the backend extracts text (embedded text or OCR), runs structured extraction with **Google Gemini as the only external AI provider** (or an explicitly labelled local PyMuPDF + RapidOCR fallback), and presents fields with confidence scores, verbatim evidence and page references for review.

The application is a production-ready MVP designed for **Vercel (frontend) + Render (FastAPI API and dedicated background worker) + Supabase (existing PostgreSQL database and private Storage bucket)**.

## Problem statement

Finance and operations teams receive invoices and business documents as email attachments, scans and PDFs. Manually re-keying supplier names, GSTINs, invoice numbers, dates and totals is slow, error-prone and hard to audit. Generic AI chat tools cannot prove where a value came from, cannot keep each user's files private, and cannot give a reliable human approval trail.

DocIntel addresses this by combining:

- Structured extraction with a **verbatim source snippet and page number** for every field.
- A mandatory **human verification** step where AI values are never overwritten and every correction is recorded.
- **Per-user isolation** on documents, previews, downloads, search and processing jobs.
- A durable database-backed queue so processing survives restarts and scales to a dedicated worker.

## Main features

- **Authentication** — email/password registration and login with PBKDF2 password hashing, signed JWT access tokens (7-day expiry), per-IP registration/login rate limiting and a per-IP+email failed-login limiter. Optional Supabase Auth verification mode (`AUTH_MODE=supabase`).
- **Document lifecycle** — upload validation (magic bytes + MIME + extension + 20 MB limit), SHA-256 duplicate detection per owner, private backend-mediated storage, asynchronous processing, preview, download with original filename, retry and safe delete.
- **Original filename preservation** — new uploads are stored under collision-safe, readable keys `user_id/document_id/Sanitized_Original_Name.ext`; the sanitized original filename is kept in the database and used in lists, detail views, search citations and download headers. Legacy hashed storage objects stay at their recorded key and keep working untouched.
- **Structured extraction** — Pydantic-validated Google Gemini JSON output for invoices, receipts and general documents, with field confidence, evidence text/page, missing/uncertain/inconsistent states and GST-aware checks (tax vs total, line-item sums).
- **Reliable fallback** — if Gemini is unavailable, quota-exhausted, returns an error or invalid output, extraction automatically falls back to the deterministic local PyMuPDF + RapidOCR heuristic pipeline, clearly labelled **Local extraction fallback** in the UI and `local_fallback` in the API.
- **Human verification** — edit and approve fields or the whole document. Original AI values (`ai_value`) stay immutable, corrections live in `verified_value`, every action is appended to the verification history, and blank/missing fields are never marked verified just because the document was approved.
- **AI Search** — semantic search over page-aware document chunks (pgvector HNSW on PostgreSQL, lexical-hash similarity in SQLite dev mode), always scoped to the owner, with owner-verified citations.
- **Ask AI** — RAG question answering with document/page/passage citations, source-grounded answers and explicit abstention when evidence is insufficient.
- **Dashboard** — real backend metrics: totals, workflow status counts, document upload activity, recent documents, review queue, failed jobs with retry, and a **Processing activity** card (processed today, awaiting review, average processing time, success rate and recent processing runs).
- **Settings** — account, system health, AI provider mode, database and storage connectivity. Secret values and tokens are never displayed.
- **Polished responsive UI** — enterprise SaaS layout tested at 1440 px, 1280 px, 768 px and 390 px with mobile navigation, drag-and-drop upload, progress, duplicate/unsupported feedback and clear loading/empty/error states.
- **Dedicated worker support** — `backend/app/worker_main.py` runs the same DB-backed queue (`SELECT ... FOR UPDATE SKIP LOCKED`) as a separate Render worker service, without Redis.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 19 (JavaScript), Vite 6, React Router 7, Axios, Lucide icons, CSS |
| Backend | Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2, Uvicorn |
| Auth | Local email/password + JWT (PyJWT), optional Supabase Auth JWT verification |
| Database | Supabase PostgreSQL + pgvector (production), SQLite (local development only) |
| Storage | Private Supabase Storage bucket via backend-only service key (production), local private files (development) |
| AI / extraction | Google Gemini REST API (only external AI provider), PyMuPDF, RapidOCR, deterministic local fallback |
| Worker | Database-backed job queue, in-process thread locally or dedicated Render worker service |
| Testing | pytest, httpx TestClient, Playwright real-browser E2E against live uvicorn + Vite |
| Deployment | Vercel frontend (`vercel.json`), Docker backend + worker on Render (`Dockerfile`, `render.yaml`), Supabase |

## Architecture

```
Browser (React + Vite on Vercel)
        │  HTTPS + Bearer JWT  (VITE_API_BASE_URL, no backend secrets)
        ▼
FastAPI API on Render  ──────────────►  Supabase PostgreSQL + pgvector
  ├─ Auth / rate limiting                 users, documents, pages, fields,
  ├─ Documents / preview / download       jobs, history, chunks
  ├─ Dashboard / Search / Ask AI
  └─ StorageBackend (private)  ───────►  Supabase Storage (private bucket)
                                          user_id/document_id/Original_Name.ext
                                            ▲
Dedicated Render worker  ───────────────────┘
  └─ app/worker_main.py → processing_jobs queue (FOR UPDATE SKIP LOCKED)
        PyMuPDF text → RapidOCR when needed → Gemini (JSON)
        → local PyMuPDF + RapidOCR fallback → chunks + embeddings
```

- **No Redis / broker required.** `processing_jobs` rows are claimed with `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL, with stage tracking, exponential-backoff retries, idempotency keys, one active job per document and interrupted-job recovery on startup. Locally the same queue runs in a background thread inside the API process (`WORKER_ENABLED=true`); in production the web service sets `WORKER_ENABLED=false` and the Render worker service runs `python backend/app/worker_main.py`.
- **Database mode.** `DATABASE_URL` points to Supabase PostgreSQL in production; SQLite is a development-only fallback. The schema uses `VARCHAR(36)` string IDs matching the existing deployment (`backend/migrations/001_initial.sql`). In production, startup refuses SQLite, local/S3 storage and wildcard CORS.
- **Storage mode.** Production uses the existing private `invoice-documents` Supabase Storage bucket through backend-only `SUPABASE_SECRET_KEY`; the frontend never receives storage credentials and all file access goes through authenticated API routes with `owner_id` checks. Cloud storage errors are surfaced explicitly instead of silently writing to local disk.
- **Owner isolation.** Every document, preview, download, review, retry, delete, search and Ask AI query filters by the authenticated user's `owner_id`. Cross-user access returns `404`. Live Supabase tables have RLS enabled with zero policies and the backend connects with a `bypassrls` role; isolation is therefore enforced in the backend query layer. `001_initial.sql` contains optional RLS policies for a restricted database role and was intentionally not applied to the live data.

## Screenshots

> Placeholders — add real screenshots from your deployment to `docs/screenshots/` before sharing the repository.

| Screen | Preview |
|---|---|
| Login / registration | `docs/screenshots/01-login.png` *(placeholder)* |
| Dashboard overview with Processing activity | `docs/screenshots/02-dashboard.png` *(placeholder)* |
| Documents list with filters and upload | `docs/screenshots/03-documents.png` *(placeholder)* |
| Document detail: preview, fields, evidence | `docs/screenshots/04-document-detail.png` *(placeholder)* |
| Review & verify queue | `docs/screenshots/05-review.png` *(placeholder)* |
| AI Search / Ask AI with citations | `docs/screenshots/06-search-ask.png` *(placeholder)* |
| Settings and system health | `docs/screenshots/07-settings.png` *(placeholder)* |
| Mobile layout (390 px) | `docs/screenshots/08-mobile.png` *(placeholder)* |

The Playwright E2E run also saves working screenshots (dashboard at 1440/1280/768/390) to the system temp folder `%TEMP%\opencode\browser-e2e-screenshots\`.

## Local setup (Windows PowerShell)

Requirements: Python 3.13, Node.js 20+ with npm, and optionally a Supabase project. Local development can run fully offline with SQLite and local private storage.

```powershell
# 1. Python virtual environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Frontend dependencies
npm install --prefix frontend

# 3. Environment configuration (never commit .env)
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
# Paste the generated value into LOCAL_JWT_SECRET in .env
```

Minimum local `.env` values: `APP_ENV=development`, `DATABASE_URL=sqlite:///./backend/data/dev.db`, `AUTH_MODE=local`, a 32+ character `LOCAL_JWT_SECRET`, `STORAGE_BACKEND=local`, `AI_PROVIDER=auto`, `WORKER_ENABLED=true`. See `.env.example` for every variable and comment.

### Backend run instructions

Terminal 1 — FastAPI API plus in-process background worker:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

- Swagger API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`
- Optional dedicated worker process (alternative to the in-process thread):

```powershell
.\.venv\Scripts\python.exe backend\app\worker_main.py
```

### Frontend run instructions

Terminal 2 — Vite dev server (proxies `/api` to `http://127.0.0.1:8000`):

```powershell
npm run dev --prefix frontend
```

Open `http://localhost:5173`, create an account and upload a PDF or image. To point the frontend at a different API during development, set `VITE_API_BASE_URL` (for example `http://127.0.0.1:8000/api`) before starting Vite.

Production build check:

```powershell
npm run build --prefix frontend
```

## Environment variables

All names and placeholder examples are documented in `.env.example`. Never commit real `.env` values.

**Backend-only (Render web + worker, or local `.env`):**

| Variable | Purpose |
|---|---|
| `APP_NAME`, `APP_ENV` | Application name and environment (`development` / `production`) |
| `APP_CORS_ORIGINS` | Comma-separated allowed frontend origins; wildcard is rejected in production |
| `DATABASE_URL` | `postgresql+psycopg://...` in production, `sqlite:///./backend/data/dev.db` locally |
| `AUTH_MODE` | `local` or `supabase` |
| `ALLOW_LOCAL_AUTH_IN_PRODUCTION` | Explicit opt-in (`true`) to keep existing local-hashed accounts in production; default `false` |
| `LOCAL_JWT_SECRET` | Long random signing secret for local auth (32+ chars) |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET` | Supabase project values; JWT secret required only for `AUTH_MODE=supabase` |
| `STORAGE_BACKEND`, `LOCAL_STORAGE_PATH` | `supabase` in production; `local` development path |
| `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_BUCKET` | Backend-only service key and private bucket name (default `invoice-documents`). **Never expose to the frontend.** |
| `AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini extraction configuration (`AI_PROVIDER=auto` uses Gemini when a real key exists, otherwise the labelled local fallback) |
| `EMBEDDING_DIM` | Local lexical-hash embedding dimension (default 1536) |
| `WORKER_ENABLED`, `WORKER_POLL_SECONDS`, `WORKER_MAX_ATTEMPTS` | Worker switches, poll interval and retry attempts |
| `MAX_UPLOAD_BYTES` | Upload size limit (default 20 MB) |

**Frontend-only (Vercel environment):**

| Variable | Purpose |
|---|---|
| `VITE_API_BASE_URL` | Public base URL of the Render API including `/api`, e.g. `https://docintel-api.onrender.com/api`. Contains no secret. |

## Supabase setup

The existing Supabase project is used as-is; no destructive migration is needed.

1. **Database** — PostgreSQL with the `vector` extension enabled. The existing tables use `VARCHAR(36)` IDs. `backend/migrations/001_initial.sql` is an additive reference schema for new environments (tables, constraints, indexes, HNSW vector index and optional RLS policies).
2. **Connection string** — use the Supabase pooler PostgreSQL URL with `postgresql+psycopg://` (for example port `6543` for pooled connections), plus `?sslmode=require` if your environment needs it.
3. **Storage** — keep the private `invoice-documents` bucket. The backend accesses it with `SUPABASE_SECRET_KEY`; the bucket must stay private. Existing legacy hashed objects remain untouched and readable through `documents.storage_key`.
4. **RLS** — live tables have RLS enabled with no policies and the backend connects with a `bypassrls` role, so owner isolation is enforced by `owner_id` filters on every backend query. For defence in depth with a restricted role, apply reviewed policies from `001_initial.sql` in a staging copy first.
5. **Backups** — see [backend/docs/supabase-backup-restore.md](backend/docs/supabase-backup-restore.md). Do not run the historical SQLite-to-Supabase migration against the live database.

## Gemini configuration

- Set `GEMINI_API_KEY` in the Render service environment (and locally in `.env` for live extraction) and keep `AI_PROVIDER=auto` (or `gemini`). Default model: `gemini-3.5-flash-lite` (`GEMINI_MODEL`).
- Requests go directly to the Gemini REST API with `x-goog-api-key` and `responseMimeType="application/json"`, validated by Pydantic schemas. There is no Groq or OpenAI provider, and no automatic OpenAI fallback.
- Transient Gemini 5xx/network errors are retried up to 3 times; quota/rate-limit errors fall back immediately. Any Gemini failure or invalid response falls back to the local deterministic pipeline and is labelled `LOCAL FALLBACK` / **Local extraction fallback**.
- Without a real key the app still runs end-to-end using the local fallback so the workflow can be demonstrated offline.

## Testing

All tests use an isolated in-memory SQLite database and temporary private storage; they never touch live Supabase data. Rate limiters are reset between tests.

```powershell
# Backend suite (unit + API + worker + storage + deployment guards)
.\.venv\Scripts\python.exe -m pytest backend/tests -q

# Include the live Gemini extraction test (uses the real key from .env)
$env:RUN_LIVE_GEMINI_TEST='1'; .\.venv\Scripts\python.exe -m pytest backend/tests -q

# Frontend production build
npm run build --prefix frontend
```

Real-browser end-to-end test (Playwright driving installed Microsoft Edge/Chrome against live uvicorn + Vite, using real Supabase DB/storage from `.env`):

```powershell
.\.venv\Scripts\python.exe backend\tests\browser_e2e.py
# or through pytest (requires RUN_BROWSER_E2E=1):
$env:RUN_BROWSER_E2E='1'; .\.venv\Scripts\python.exe -m pytest backend/tests -q
```

The browser E2E starts its own backend and Vite servers on dedicated ports (8010/5180), registers temporary `audit-browser-*` users, and checks protected-route redirects, registration/login/logout, duplicate registration, dashboard and Processing activity, responsive layouts at 1440/1280/768/390 px, unsupported/loading/success/duplicate upload states, processing, preview, direct nested-route refresh, download, review/approval, Search, Ask AI, failed extraction + retry, and cross-user API/browser isolation. It then starts a second backend + Vite pair on ports 8011/5181 against an isolated temporary SQLite database and local storage with an intentionally invalid Gemini key to prove the labelled local fallback without any other worker connected to the live database being able to claim the job. It removes only its own audit users, documents and storage objects (plus the temporary fallback database) afterwards. Requires `playwright` (in `backend/requirements.txt`) and Edge/Chrome or `playwright install chromium`.

What is mocked vs live:

- **Live in tests when credentials exist:** Gemini extraction (`RUN_LIVE_GEMINI_TEST=1`), Supabase PostgreSQL + Storage + Gemini in the browser E2E.
- **Mocked/isolated:** Gemini quota/network/invalid-output fallback is tested with monkeypatched failures in pytest; the browser fallback scenario uses an intentionally invalid Gemini key so the real fallback path executes (no external Gemini call succeeds).
- **Not covered automatically:** real Supabase Auth sign-in flow, AWS S3 storage (scaffolded only), production Vercel/Render deployment itself.

## Docker (local test)

The backend API and dedicated worker share one production image built from the repository root `Dockerfile` (Python 3.13.1, non-root user, PyMuPDF + RapidOCR OS libraries). The image contains only the backend: no `.env`, databases, uploads, backups, `frontend`, `node_modules` or secrets. The frontend stays on Vercel and is not containerised.

```powershell
# Build the shared backend image
docker build -t docintel-backend:local .

# Optional: verify the non-root user and clean image contents
docker run --rm docintel-backend:local id
docker run --rm docintel-backend:local sh -c "test ! -e /app/.env && test ! -e /app/backend/tests && test ! -e /app/frontend && echo image-contents-ok"

# Local API + worker using an external env file (no volumes, no bundled database)
Copy-Item .env.example .env.docker   # then fill in real values; .env.docker is git-ignored
docker compose up -d --build
docker compose logs -f api worker
Invoke-RestMethod http://127.0.0.1:10000/api/health
docker compose down
```

The Compose stack declares no volumes or host bind mounts, so it cannot read, overwrite or delete the existing `backend/data` directory. It uses externally supplied `DATABASE_URL`/storage configuration and does not create a database service. The API binds `0.0.0.0` on `$PORT` (default `10000`); the worker overrides the image command with `python backend/app/worker_main.py`.

## Deployment

Full step-by-step instructions (Docker build/test, Render Docker Blueprint, Vercel, post-deploy checks) are in **[DEPLOYMENT.md](DEPLOYMENT.md)**. Summary:

- **Vercel (frontend):** repository root, `vercel.json` sets `installCommand`, `buildCommand`, `outputDirectory: frontend/dist` and the SPA rewrite; `VITE_API_BASE_URL` is the only frontend deployment variable. No backend secrets in Vercel.
- **Render (backend, Docker):** Blueprint `render.yaml` builds both `docintel-api` (web) and `docintel-worker` (worker) from the same root `Dockerfile`. The API runs `sh backend/start_api.sh` (binds `0.0.0.0`, uses Render `$PORT`, default `10000`, health check `/api/health`); the worker overrides the command with `python backend/app/worker_main.py`. Both share one environment-variable group and the same Supabase database, private bucket and Gemini key. `sync: false` secrets are entered once on the web service during Blueprint setup and copied to the worker with `fromService`. No new database or bucket is provisioned.
- **Supabase:** existing project, PostgreSQL and private `invoice-documents` bucket; nothing to recreate or migrate.
- **Production guards:** with `APP_ENV=production`, the API and worker refuse to start if the database is SQLite, storage is not `supabase` with credentials, CORS contains `*`, or local auth is enabled without `ALLOW_LOCAL_AUTH_IN_PRODUCTION=true`. Existing local-hashed accounts require that explicit opt-in until Supabase Auth is adopted.

## Repository layout

```
backend/
  app/
    api/routes/       auth, documents, dashboard, search, ask, health
    core/             config (production guards), security, rate_limit, errors
    db/               engine/session, SQLAlchemy models
    services/         ai_provider (Gemini + local fallback), gemini_client, pdf_service,
                      extraction, chunking, embeddings, pipeline, worker, document_service
    storage/          base, local_storage, supabase_storage, factory
    worker_main.py    dedicated worker entrypoint
  start_api.sh        Docker API entrypoint (0.0.0.0:$PORT, default 10000)
  migrations/         001_initial.sql (reference schema)
  tests/              pytest suite + browser_e2e.py
  requirements.txt
frontend/
  src/
    api/              axios client, optional Supabase client
    components/       Layout, DocumentPreview, ReviewEditor, MetricCard, StatusBadge, EmptyState
    context/          AuthContext, ToastContext
    pages/            Login, Dashboard, Documents, DocumentDetail, Review, Search, Ask, Analytics, Settings
    styles/           tokens.css, global.css
  package.json, vite.config.js
Dockerfile, .dockerignore, docker-compose.yml
vercel.json, render.yaml, .python-version, .env.example, .gitignore
README.md, DEPLOYMENT.md
```

## Known limitations

- **Authentication:** existing production accounts use local PBKDF2 hashes with local JWTs. This is acceptable for an MVP public demo with rate limiting, but Supabase Auth (`AUTH_MODE=supabase`) is recommended before handling sensitive production data.
- **Rate limiting is in-process and per Render instance.** It slows brute-force attempts on a single instance; a shared store (for example the database or a managed Redis) would be needed for strict multi-instance enforcement.
- **RLS is not the active isolation layer on live Supabase.** Tables have RLS enabled with no policies and the backend connects with a `bypassrls` role; isolation relies on backend `owner_id` filters. Untested policies were intentionally not applied to live data.
- **Local fallback is heuristic.** When Gemini is unavailable or unconfigured, extraction is deterministic regex/line-based PyMuPDF + RapidOCR (`LOCAL FALLBACK`, confidence capped below auto-verify) and search uses local lexical hashes rather than semantic embeddings.
- **Embeddings and RAG answers are local.** No external embedding or LLM chat API is used for Ask AI; answers are extractive and cite stored passages.
- **AWS S3 storage** is scaffolded (`app/storage/s3_storage.py`) but not activated or tested.
- **Single-region deployment:** Vercel + Render + Supabase managed services; no custom domain, monitoring or alerting is configured in this repository.
- **No document versioning** — uploaded files are immutable, and deleting a document removes its database records and stored object (after verifying storage deletion first).
