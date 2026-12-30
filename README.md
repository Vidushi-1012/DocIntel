# Document Intelligence Platform

An AI-powered document processing workspace built with React (JavaScript) + Vite, FastAPI, PostgreSQL/Supabase with pgvector, local private storage behind a storage abstraction, PyMuPDF + RapidOCR, Google Gemini as the only external AI provider, and a durable database-backed background worker.

## Features

- Secure account authentication (local development mode or Supabase Auth) with per-user document ownership.
- Upload validation (magic bytes, MIME, extension, 20 MB limit), SHA-256 duplicate detection, private local storage, list/download/preview/delete.
- Durable PostgreSQL/SQLite-backed job queue with stage tracking, retries with backoff, idempotency keys, duplicate job prevention and interrupted-job recovery.
- Per-page text extraction with PyMuPDF, automatic OCR fallback for scanned PDF pages and images via RapidOCR.
- Structured extraction for invoices, receipts and general documents with Pydantic-validated Google Gemini JSON output (or an explicitly labelled `LOCAL FALLBACK` deterministic PyMuPDF + RapidOCR heuristic pipeline when Gemini is unavailable, quota-exhausted or invalid), field-level confidence, verbatim evidence snippets and page references, and missing/uncertain/inconsistent detection.
- Human-in-the-loop review: edit and approve individual fields or the whole document, original AI values are immutable, every change is recorded in an append-only verification history with timestamp and user ID.
- Semantic search over page-aware chunks using pgvector HNSW (PostgreSQL) or a clearly labelled local lexical-hash fallback (SQLite dev mode), always scoped to the owner.
- RAG question answering with server-verified document/page/passage citations and explicit abstention when evidence is insufficient.
- Live dashboard metrics from backend aggregates: total documents, status counts, upload progress, recent uploads, pending verifications and failed jobs with retry.
- JSON structured logging; secrets kept in `.env` (excluded from Git).

## Architecture

```
frontend (React/Vite) ──Bearer JWT──▶ FastAPI (Pydantic validation, routers/services)
                                          │
                    ┌─────────────────────┼───────────────────────┐
                    ▼                     ▼                       ▼
          PostgreSQL (Supabase)   StorageBackend(ABC)      Worker thread
          + pgvector HNSW         Supabase private bucket  DB-backed queue
          (SQLite fallback in     LocalStorage (fallback)  PyMuPDF → OCR
           local dev mode)                                 → LLM / heuristics
                                                           → chunks + embeddings
```

**Why a DB-backed worker?** FastAPI `BackgroundTasks` are not durable. `processing_jobs` with `SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL provides retries, idempotency and recovery without introducing Redis or another broker. The worker starts as a managed background thread in the API process and can be moved to a separate process using the same queue when scaling is needed.

**Database mode:** With `DATABASE_URL` pointing at Supabase PostgreSQL, the app uses native UUID columns, `pgvector`, HNSW indexes and row-level security policies (`backend/migrations/001_initial.sql`). Without Supabase credentials, a local SQLite fallback is used so the entire application (including upload, OCR, review, search, RAG and dashboard) is runnable offline. In SQLite mode, embeddings are JSON-encoded and similarity is computed in Python; search is labelled `local_lexical` and is not semantic AI similarity.

**File storage:** The backend keeps uploaded objects private. When PostgreSQL and `SUPABASE_URL` plus backend-only `SUPABASE_SECRET_KEY` are configured, private Supabase Storage bucket `invoice-documents` is selected (override the bucket with `SUPABASE_STORAGE_BUCKET`). Otherwise local private storage is used. Cloud storage errors are returned explicitly rather than silently writing into local storage, which could split the data set.

**AI mode:** Google Gemini is the ONLY external AI provider. With a real `GEMINI_API_KEY`, structured extraction uses Gemini (`gemini-3.5-flash-lite`, validated through the existing Pydantic schemas). If Gemini is unavailable, quota-exhausted or returns invalid output, extraction automatically falls back to the local PyMuPDF + RapidOCR heuristic pipeline and is explicitly labelled `LOCAL FALLBACK` in the UI and `local_fallback` in API responses. Embeddings and RAG answers are always local (lexical hashes plus extractive citations); no other external AI provider is called.

## Installation (Windows PowerShell)

```powershell
# 1. Python virtual environment
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Frontend
npm install --prefix frontend

# 3. Environment configuration
Copy-Item .env.example .env
# Edit .env and set LOCAL_JWT_SECRET to a long random string:
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Start the application

Terminal 1 (backend, includes the background worker):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Terminal 2 (frontend):

```powershell
npm run dev --prefix frontend
```

Open `http://localhost:5173`. Create an account in the UI. The Vite dev server proxies `/api` to `http://127.0.0.1:8000`.

### API docs

`http://127.0.0.1:8000/docs` (FastAPI Swagger UI).

## Environment variables

See `.env.example` for all keys and comments. Minimum for local development:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | `sqlite:///./backend/data/dev.db` locally, or `postgresql+psycopg://...` for Supabase |
| `AUTH_MODE` | `local` (built-in signup/login) or `supabase` (verify Supabase JWTs) |
| `LOCAL_JWT_SECRET` | Random signing secret for local auth mode |
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Supabase project URL and public anon key (frontend uses these in Supabase auth mode) |
| `SUPABASE_JWT_SECRET` | JWT secret for backend verification in `supabase` mode |
| `GEMINI_API_KEY` | Enables Google Gemini structured extraction (the only external AI provider) |
| `AI_PROVIDER` | `auto` (Gemini when configured, else local fallback), `gemini`, or `local_heuristic` |
| `EMBEDDING_DIM` | Dimension of the local lexical-hash embeddings (default 1536) |
| `STORAGE_BACKEND`, `LOCAL_STORAGE_PATH` | Explicit `supabase`, `local`, or `s3`; PostgreSQL plus configured Supabase Storage credentials selects Supabase when the legacy value is `local` |
| `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_BUCKET` | Backend-only Storage access; bucket defaults to private `invoice-documents` |
| `WORKER_ENABLED`, `WORKER_POLL_SECONDS`, `WORKER_MAX_ATTEMPTS` | Worker behaviour |
| `MAX_UPLOAD_BYTES` | Upload size limit (default 20 MB) |
| `APP_CORS_ORIGINS` | Comma-separated allowed origins |

Never put the Supabase service-role key or AWS secret keys in `.env` for the frontend or in source code.

## Supabase PostgreSQL setup

1. Create a Supabase project and enable the `vector` extension (Database → Extensions).
2. Run `backend/migrations/001_initial.sql` in the Supabase SQL Editor. It is additive and creates tables, constraints, indexes, an HNSW vector index and RLS policies.
3. Set `DATABASE_URL` to the direct or pooler PostgreSQL connection string (`postgresql+psycopg://...`), set `AUTH_MODE=supabase`, and fill in `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_JWT_SECRET`.
4. If connecting with a superuser/bypassrls role, RLS is bypassed; the API still enforces `owner_id` filters on every query. For defence in depth, connect with a restricted role that honours RLS.

## Migrating the existing local data

1. Make a verified backup of `backend/data/dev.db` and `backend/data/files` before the first cloud write. The migration command requires this snapshot directory and reads from that backup, not from mutable live files.
2. Verify PostgreSQL reachability and that the configured Storage bucket is private.
3. Run `.\.venv\Scripts\python.exe backend\scripts\migrate_local_to_supabase.py --backup-dir <verified-backup-directory> --dry-run` first. Once it reports `PREFLIGHT_STATUS=READY`, rerun without `--dry-run`. The command creates only missing schema objects, transfers records in foreign-key order, copies original storage keys without overwriting existing objects, verifies all rows and file SHA-256 digests, and leaves the SQLite DB and original files untouched.
4. The backend continues using local account authentication and the migrated password hashes; Supabase Auth is not enabled by this migration. All document endpoints remain owner-scoped in the backend.

See [backend/docs/supabase-backup-restore.md](backend/docs/supabase-backup-restore.md) for PostgreSQL and private Storage backup/restore instructions.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
```

The test suite uses an isolated in-memory SQLite database and a temporary private storage directory. Tests cover health, auth, upload validation, duplicate detection, authorization isolation, extraction/OCR pipeline, retries, interrupted-job recovery, verification history, search/RAG citations and abstention, configuration guards, and live dashboard metrics.

The test suite covers Gemini success, quota exhaustion, unavailable/invalid-output fallback, local GST invoice extraction, health/auth, upload validation, duplicate detection, authorization isolation, extraction/OCR pipeline, retries, interrupted-job recovery, verification history, search/RAG citations and abstention, configuration guards, and live dashboard metrics. Set `RUN_LIVE_GEMINI_TEST=1` to additionally run the live Gemini API extraction test against the existing invoices.

## Known limitations

- AWS S3 integration (`app/storage/s3_storage.py`) is scaffolded but not activated or tested; `boto3` is intentionally not a dependency yet.
- Without `GEMINI_API_KEY` (or when Gemini fails/quota is exhausted), extraction is deterministic and heuristic (`LOCAL FALLBACK`, not LLM-based) and search uses local lexical hashing (not semantic AI embeddings). Both modes are clearly labelled in the API and UI.
- Local authentication mode is for development; use Supabase Auth for production.
- RLS policies in `001_initial.sql` have not been executed against a live Supabase instance in this environment.
