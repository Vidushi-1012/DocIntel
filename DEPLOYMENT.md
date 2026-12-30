# DocIntel Deployment Guide — Docker on Render + Vercel + Supabase

This guide deploys the DocIntel **FastAPI API and dedicated worker as Docker services on Render** from one shared backend image, keeps the **React frontend on Vercel**, and keeps using the existing **Supabase PostgreSQL** database and private **Supabase Storage** bucket. No new database or storage bucket is provisioned.

Deployment files in this repository:

| File | Purpose |
|---|---|
| `Dockerfile` | Shared production backend image (Python 3.13.1, non-root `app` user, PyMuPDF + RapidOCR OS libraries, API default `CMD`) |
| `.dockerignore` | Excludes `.env`, virtualenvs, frontend, `backend/data`, databases, uploads, backups, tests and tooling from the build context |
| `backend/start_api.sh` | Reliable API entrypoint: binds `0.0.0.0` on `${PORT:-10000}` |
| `backend/app/worker_main.py` | Dedicated worker entrypoint (`python backend/app/worker_main.py`) |
| `docker-compose.yml` | Optional local Docker test stack using the same image and externally supplied env file (no volumes, no bundled database) |
| `render.yaml` | Render Blueprint with Docker web service `docintel-api` and Docker worker `docintel-worker` |
| `vercel.json` | Installs and builds only the frontend, publishes `frontend/dist` and rewrites all routes to `index.html` for React Router |
| `.vercelignore` | Keeps backend, secrets, databases and test artifacts out of the Vercel upload |
| `.env.example` | Names and placeholder examples for every variable (never real values) |
| `.python-version` | Local tooling Python version (3.13.1); the Docker image also uses Python 3.13.1 |
| `.github/` | Existing repository automation files — must be preserved |

No secrets are stored in `Dockerfile`, `render.yaml`, `docker-compose.yml`, `vercel.json` or any source file; enter them only in the Render and Vercel dashboards or in a local git-ignored env file.

**Frontend Dockerisation is intentionally not provided.** The frontend stays on Vercel and its only deployment variable is `VITE_API_BASE_URL`.

---

## 0. Prerequisites

- The repository pushed to a GitHub repository (do this yourself only when ready to share it).
- Docker Desktop / Docker Engine for local image testing (optional; Render builds the same `Dockerfile` in the cloud).
- A Vercel account and a Render account connected to that GitHub repository.
- The existing Supabase project with:
  - PostgreSQL database already containing the application tables.
  - Private Storage bucket `invoice-documents`.
  - The existing `DATABASE_URL` connection string (pooler URL, `postgresql+psycopg://...`).
  - `SUPABASE_URL` (`https://<project-ref>.supabase.co`).
  - `SUPABASE_SECRET_KEY` (backend-only secret/service-role key).
- A Google Gemini API key.
- The exact public Vercel domain you will use (for example `https://docintel.vercel.app`).

Existing data protection: do **not** run the historical SQLite-to-Supabase migration, do not drop or truncate tables, do not delete Storage objects, and do not switch buckets. The application only creates missing schema objects on startup and never deletes existing rows or files. No `.env`, database file, uploaded invoice, backup or `backend/data` content is copied into the Docker image.

---

## 1. Environment variables

### Backend-only secrets and configuration (Render)

Set these on the Render **web service** when prompted. Render copies the secrets used by the worker with `fromService`.

| Variable | Where | Example / notes |
|---|---|---|
| `DATABASE_URL` | Render web (secret, `sync: false`) | `postgresql+psycopg://postgres.<project-ref>:<db-password>@aws-0-<region>.pooler.supabase.com:6543/postgres` |
| `SUPABASE_URL` | Render web (secret, `sync: false`) | `https://<project-ref>.supabase.co` |
| `SUPABASE_SECRET_KEY` | Render web (secret, `sync: false`) | Backend-only secret/service-role key. Never expose to Vercel or the browser. |
| `GEMINI_API_KEY` | Render web (secret, `sync: false`) | Google Gemini API key (only external AI provider) |
| `APP_CORS_ORIGINS` | Render web (secret, `sync: false`) | Exactly the frontend origin(s), comma-separated and without a trailing slash, e.g. `https://docintel.vercel.app`. Wildcard `*` is rejected in production. |

These non-secret values are defined in the `docintel-production-config` env-var group in `render.yaml` and shared by the web service and worker (the worker receives copied secrets from `fromService`):

| Variable | Value in `render.yaml` | Purpose |
|---|---|---|
| `APP_ENV` | `production` | Activates production safety checks |
| `AUTH_MODE` | `local` | Existing accounts are local PBKDF2-hashed users |
| `ALLOW_LOCAL_AUTH_IN_PRODUCTION` | `true` | Explicit opt-in required to keep existing local-hashed accounts working in production |
| `STORAGE_BACKEND` | `supabase` | Forces private Supabase Storage |
| `SUPABASE_STORAGE_BUCKET` | `invoice-documents` | Existing private bucket |
| `AI_PROVIDER` | `gemini` | Gemini only |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Default extraction model |
| `WORKER_POLL_SECONDS` | `2` | Worker queue poll interval |
| `WORKER_MAX_ATTEMPTS` | `3` | Retry attempts per job |
| `LOCAL_JWT_SECRET` | `generateValue: true` | Random 32+ character JWT signing secret generated once by Render and shared by web + worker |
| `WORKER_ENABLED` | `false` on API, `true` on worker | Only the dedicated worker processes jobs in production |

> `sync: false` is not valid inside a Render `envVarGroups` entry, which is why the five secrets above are declared at service level on `docintel-api` only. The worker references them with `fromService`, so you enter them once.

Docker specifics:

- The image defaults `PORT=10000`; Render injects its own `PORT`.
- The API starts via `backend/start_api.sh` (`uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "${PORT:-10000}"`).
- The worker overrides the container command with `python backend/app/worker_main.py`.
- Production guard (`settings.validate_production()`) still runs in both processes and rejects SQLite, local/S3 storage, wildcard CORS and local auth without `ALLOW_LOCAL_AUTH_IN_PRODUCTION=true`.

### Frontend-safe configuration (Vercel)

| Variable | Scope | Example |
|---|---|---|
| `VITE_API_BASE_URL` | Production (and Preview if desired) | `https://docintel-api.onrender.com/api` |

This is the **only** frontend deployment variable. `VITE_*` values are compiled into the client bundle and are public. **Never** put `DATABASE_URL`, `SUPABASE_SECRET_KEY`, `GEMINI_API_KEY`, `LOCAL_JWT_SECRET`, `SUPABASE_JWT_SECRET`, or any service-role key in Vercel. The production value must be the Render web service URL **including the `/api` suffix**; locally, leave it unset so Vite's dev proxy handles `/api`.

---

## 2. Supabase setup (existing project)

Nothing needs to be recreated. Verify the following in the Supabase dashboard:

1. **Database**
   - The application tables exist (`users`, `documents`, `document_pages`, `extracted_fields`, `processing_jobs`, `verification_history`, `document_chunks`).
   - The `vector` extension is enabled (Database → Extensions).
   - Existing users, documents and jobs are intact. Do not truncate, drop or re-run migrations against live data.
   - `backend/migrations/001_initial.sql` is an additive reference schema for new projects only and includes optional RLS policies. Untested RLS policies must not be applied to live data; live tables have RLS enabled with zero policies and the backend connects with a `bypassrls` role.
2. **Connection string**
   - Copy the pooler connection string from Supabase (Connect → Connection pooling / Session pooler).
   - Convert the scheme to `postgresql+psycopg://` for SQLAlchemy/psycopg 3. Use the same database credentials as the existing backend. Special characters in the password must be URL-encoded.
   - Apply it to Render as `DATABASE_URL`. Startup fails fast if the URL is SQLite while `APP_ENV=production`.
3. **Storage**
   - Bucket `invoice-documents` must remain **private**.
   - Existing legacy objects (for example the hashed `7ae099e311c64b2bb143c26345da6ff5.pdf`) are referenced by `documents.storage_key` and must not be renamed or deleted.
   - New uploads use `user_id/document_id/Sanitized_Original_Name.ext`. No data migration is required.
4. **Backups**
   - Follow [backend/docs/supabase-backup-restore.md](backend/docs/supabase-backup-restore.md) if you need a fresh backup before deploying.

---

## 3. Docker image (shared by API and worker)

`Dockerfile` at the repository root builds one production image used by both Render services and by local Compose:

- Base image `python:3.13.1-slim-bookworm`.
- OS packages for PyMuPDF, RapidOCR / onnxruntime and opencv-python-headless (`ca-certificates`, `libgomp1`, `libglib2.0-0`, `libgl1`, `libsm6`, `libxext6`, `libxrender1`).
- Installs `backend/requirements.txt`; RapidOCR model files ship inside the Python wheel, so no model download is needed at runtime.
- Runs as non-root user `app` (UID 10001, `HOME=/home/app`); `/app` is owned by `app`.
- Copies only `backend/` (see `.dockerignore`): no `.env`, `.venv`, `node_modules`, `frontend`, `backend/data`, databases, uploads, backups, tests, `.git` or secrets.
- `EXPOSE 10000`, `ENV PORT=10000`, default `CMD ["sh", "backend/start_api.sh"]`.
- Worker is started by overriding the command: `python backend/app/worker_main.py`.

### 3.1 Build the image locally

Run from the repository root (PowerShell):

```powershell
docker build -t docintel-backend:local .
```

Optional sanity checks:

```powershell
# Confirm non-root user and that no .env / data directory was baked into the image
docker run --rm docintel-backend:local id
docker run --rm docintel-backend:local sh -c "ls -la /app; test ! -e /app/.env && test ! -e /app/backend/tests && test ! -e /app/frontend && echo image-contents-ok"

# Show what Docker would send to the build context (optional, BuildKit)
docker build --no-cache -t docintel-backend:local . --progress=plain
```

### 3.2 Verify the production guard rejects unsafe config (expected failure)

Production guard config is rejected at startup before any database connection is made. This command is expected to exit non-zero with a `RuntimeError` mentioning PostgreSQL:

```powershell
docker run --rm `
  -e APP_ENV=production `
  -e DATABASE_URL=sqlite:///./backend/data/dev.db `
  -e STORAGE_BACKEND=local `
  -e LOCAL_JWT_SECRET=replace-with-a-long-random-local-secret `
  docintel-backend:local
```

---

## 4. Local Docker testing (Docker Compose)

`docker-compose.yml` defines `api` and `worker` from the same `Dockerfile` / `docintel-backend:local` image. It is for local verification only:

- **No credentials in the file.** Both services read an externally supplied env file: `DOCINTEL_ENV_FILE` (defaults to `.env.docker`, which is git-ignored). Start from `.env.example`:
  ```powershell
  Copy-Item .env.example .env.docker
  # Edit .env.docker with your test values. Never commit it.
  ```
- **No database or storage service is created.** Provide the existing external `DATABASE_URL` / storage configuration through the env file. For production-like testing keep `APP_ENV=production`; the production guard then rejects SQLite/local storage, and only PostgreSQL + Supabase Storage are accepted.
- **No volumes or host bind mounts.** Containers cannot read, overwrite or delete the existing `backend/data` directory or backups. `docker compose down` removes only containers and ephemeral container files; no project data is mounted or deleted.
- API listens on `127.0.0.1:10000` on the host (override with `DOCINTEL_API_PORT`) with `WORKER_ENABLED=false`; the worker runs `python backend/app/worker_main.py` with `WORKER_ENABLED=true`.

Commands (PowerShell, repository root):

```powershell
# One-time: create the git-ignored local env file (then fill in values)
Copy-Item .env.example .env.docker

# Build both services from the shared image
docker compose build

# Start API + worker in the background
docker compose up -d

# Status, logs and health check
docker compose ps
docker compose logs -f api worker
Invoke-RestMethod http://127.0.0.1:10000/api/health

# Stop and remove the containers (no volumes, no host data touched)
docker compose down
```

Run the worker in the foreground instead (optional):

```powershell
docker compose run --rm worker
```

Check that the host `backend/data` directory was not mounted into either container:

```powershell
docker compose ps -q | ForEach-Object { docker inspect --format '{{.Name}} mounts={{json .Mounts}}' $_ }
```

Expected: `mounts=[]` for both services.

If `docker compose` cannot find the env file, point it explicitly (PowerShell):

```powershell
$env:DOCINTEL_ENV_FILE = ".env.docker"
docker compose up -d --build
```

---

## 5. Render Docker Blueprint deployment (API + worker)

1. Sign in to Render → **New** → **Blueprint**.
2. Select the DocIntel GitHub repository. Render reads `render.yaml` and shows:
   - `docintel-api` — Docker **web** service (`runtime: docker`, `dockerfilePath: ./Dockerfile`, `dockerContext: .`, `dockerCommand: sh backend/start_api.sh`, health check `GET /api/health`).
   - `docintel-worker` — Docker **worker** service (`runtime: docker`, same Dockerfile/context, `dockerCommand: python backend/app/worker_main.py`, `WORKER_ENABLED=true`).
   - Shared env-var group `docintel-production-config`.
   No database, bucket or other resource is provisioned by the Blueprint.
3. When prompted for the `docintel-api` secrets, enter:
   - `DATABASE_URL` — existing Supabase PostgreSQL pooler URL (`postgresql+psycopg://...`).
   - `SUPABASE_URL` — `https://<project-ref>.supabase.co`.
   - `SUPABASE_SECRET_KEY` — backend-only Supabase secret key.
   - `GEMINI_API_KEY` — Gemini API key (without a real key the app still runs with the labelled local fallback).
   - `APP_CORS_ORIGINS` — your exact Vercel production URL, e.g. `https://docintel.vercel.app` (add a custom domain too if you attach one; editable later).
4. Confirm the Blueprint. Render will:
   - Build `docintel-api` from the repository `Dockerfile` (Python 3.13.1, non-root `app` user).
   - Start the API with `sh backend/start_api.sh`, which binds `0.0.0.0` on Render's `$PORT` (default `10000`).
   - Health-check `GET /api/health`.
   - Generate and share `LOCAL_JWT_SECRET` in the env group.
   - Build `docintel-worker` from the same `Dockerfile` and start it with `python backend/app/worker_main.py` (overriding the image's default API `CMD`).
   - Copy `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SECRET_KEY` and `GEMINI_API_KEY` to the worker with `fromService`.
5. Wait for both services to show **Live**.
6. Verify the API:
   - Open `https://<your-service>.onrender.com/api/health` — expect `status: ok`, `database_mode: postgresql`, `storage_backend: supabase`, `ai_mode: gemini` (or the local mode without a real key), and `worker_enabled: false` on the API.
   - Check the worker logs for `dedicated_worker_started` and `worker_enabled` not disabled.
   - If logs show a `RuntimeError` from `validate_production()`, fix the named variable (SQLite database, missing Supabase storage credentials, wildcard CORS, or local auth without `ALLOW_LOCAL_AUTH_IN_PRODUCTION=true`) and redeploy.
   - If the service starts but the browser reports CORS errors, make sure `APP_CORS_ORIGINS` exactly matches the scheme + host of the Vercel domain, with no trailing slash and no path, then redeploy.
7. Copy the web service base URL (`https://<your-service>.onrender.com`) for the Vercel frontend configuration. The API base URL is that URL plus `/api`.
8. Note the web service has `WORKER_ENABLED=false`; processing is performed only by `docintel-worker`. Both containers connect to the same Supabase database and bucket, so uploads, extracted fields and deletions are visible to both immediately.

### Docker service notes on Render

- Render builds the image from the pushed repository on each deploy; no runtime Python version (`PYTHON_VERSION`) or `buildCommand` is needed.
- The image listens on Render's `PORT`; the default `10000` is used when `PORT` is unset (for example during local `docker run`).
- Render overrides the Docker `CMD` using `dockerCommand`; the worker therefore runs only `worker_main.py` and the API has no in-process worker.
- Free-plan note: Render free web services sleep after inactivity; the first request after sleep can take several seconds. The worker service is separate. For a stable public demo, use a paid instance or keep the service warm according to your Render plan.
- Changing only environment variables does not require a rebuild, but Render redeploys the service automatically when you save them.

---

## 6. Step-by-step Vercel frontend deployment

The frontend is **not** containerised and stays on Vercel.

1. Sign in to Vercel → **Add New → Project** → import the DocIntel GitHub repository.
2. Keep the Root Directory at the repository root (do **not** set it to `frontend`; root `vercel.json` sets the commands and output directory):
   - Install command: `npm ci --prefix frontend`
   - Build command: `npm run build --prefix frontend`
   - Output directory: `frontend/dist`
   - Framework preset: Other / no override needed (already encoded in `vercel.json`).
3. Under **Environment Variables**, add for Production (and Preview if you want preview deployments to work against the live API):
   - Key: `VITE_API_BASE_URL`
   - Value: `https://<your-render-web-service>.onrender.com/api`
   This is the only required frontend deployment variable. Do not add any backend secret.
4. Click **Deploy**. After the build finishes, open the Vercel production URL.
5. Copy the final production URL (for example `https://docintel.vercel.app`), return to Render → `docintel-api` → Environment, and set `APP_CORS_ORIGINS` to that exact URL (comma-separate multiple origins if needed). Save; Render redeploys the web service automatically. The worker does not need CORS.
6. If you later add a custom domain on Vercel, add that origin to `APP_CORS_ORIGINS` too and redeploy the Render web service.
7. The SPA fallback rewrite in `vercel.json` sends every route (for example `/documents/<id>`) to `index.html`, so direct-route refresh works on Vercel. `vercel.json`, `Dockerfile` and `docker-compose.yml` are not used to build the frontend.

> Changing `VITE_API_BASE_URL` requires a new Vercel deployment (Vite inlines it at build time).

---

## 7. Post-deployment verification checklist

Run these checks in order after both Docker services and Vercel are live:

1. `GET https://<render-web-service>.onrender.com/api/health` returns `status: ok`, `database_mode: postgresql`, `storage_backend: supabase`, `worker_enabled: false`, and `ai_mode` is `gemini` when a real key is configured (otherwise the local fallback mode).
2. Render worker logs show `dedicated_worker_started` with no production-guard errors; the worker service is **Live**.
3. Open the Vercel URL, sign in with an existing account or register a new one. Dashboard shows the workspace and **Processing activity** card without console errors.
4. Upload a small test invoice. The document moves from Uploaded → Processing → Review required. This confirms the Docker worker is consuming jobs and reading the Supabase bucket.
5. Open the document: PDF preview renders, fields show confidence/evidence, and the processing method reads **Gemini extraction** (or **Local extraction fallback** if Gemini is unavailable/unconfigured).
6. Download the original: the downloaded filename matches the readable original filename.
7. Correct a field, save, approve the document. Refresh: the verified value and verification history persist in Supabase PostgreSQL.
8. Search and Ask AI return owner-scoped results with working citations.
9. Sign out and directly open `/documents` in a private window: you should be redirected to `/login`.
10. Register a second account and confirm it cannot see or open the first account's documents (404).
11. Optionally check that existing legacy documents still preview/download using their stored `storage_key`.
12. Confirm existing Supabase users, documents and Storage objects are unchanged (the application never deletes existing data on deploy).

---

## 8. Ongoing operations

- **Logs:** Render dashboard → each service → Logs (structured JSON logs; no secret values are logged).
- **Restart / redeploy:** pushing to the connected branch rebuilds the Docker image and redeploys both services; the worker recovers interrupted `running` jobs on startup.
- **Rotating secrets:** update `GEMINI_API_KEY`, `SUPABASE_SECRET_KEY`, `DATABASE_URL` or `LOCAL_JWT_SECRET` in Render. Rotating `LOCAL_JWT_SECRET` signs out all local sessions.
- **Scaling:** the queue uses `FOR UPDATE SKIP LOCKED`, so multiple worker containers can run safely; the API intentionally runs with `WORKER_ENABLED=false`.
- **Rate limiting:** in-process per Render instance. For strict multi-instance limits, add a shared store in a future change.
- **Rollback:** Vercel supports instant rollback to a previous deployment. On Render, roll back to a previous deploy or commit. Do not roll back database tables destructively.
- **Local Docker cleanup:** `docker compose down` stops and removes the containers; because the Compose file defines no volumes or bind mounts, `backend/data`, uploaded files and backups on the host are never mounted or deleted. Remove the local image with `docker image rm docintel-backend:local` when no longer needed.
- **Do not** commit `.env`, `.env.docker`, database files, uploaded invoices, backups or real credentials. `.gitignore`, `.dockerignore` and `.vercelignore` already exclude them.
