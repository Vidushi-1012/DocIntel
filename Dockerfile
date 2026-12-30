# syntax=docker/dockerfile:1
# Shared production image for the DocIntel FastAPI API and the dedicated worker.
# Only the backend is copied into the image; the frontend is deployed separately
# on Vercel. No secrets, databases, uploads or backups are baked into the image.

FROM python:3.13.1-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/home/app \
    PORT=10000

# OS libraries needed by PyMuPDF (MuPDF shared libs), RapidOCR / onnxruntime
# (OpenMP) and opencv-python-headless (GLib / X11 runtime libraries).
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        libgomp1 \
        libglib2.0-0 \
        libgl1 \
        libsm6 \
        libxext6 \
        libxrender1 \
    && rm -rf /var/lib/apt/lists/*

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app

WORKDIR /app

# Install Python dependencies first for better build layer caching.
COPY backend/requirements.txt backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt

# Copy only the backend application code (see .dockerignore).
COPY backend/ backend/

# Writable application data directory (ephemeral in production; Supabase Storage
# and PostgreSQL are used when APP_ENV=production).
RUN mkdir -p backend/data/files \
    && chown -R app:app /app

USER app

EXPOSE 10000

# Used by Docker / local Compose. Render health-checks the API at /api/health
# and ignores this image health check for the worker service.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; port=os.environ.get('PORT','10000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=4)"

# Default command: FastAPI API on 0.0.0.0:$PORT (default 10000).
# The worker overrides this command (Render: dockerCommand; Compose: command).
CMD ["sh", "backend/start_api.sh"]
