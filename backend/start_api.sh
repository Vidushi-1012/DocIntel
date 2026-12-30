#!/bin/sh
# Start the DocIntel FastAPI API for Docker / Render.
# Binds to 0.0.0.0 and uses the Render PORT environment variable (default 10000).
set -eu

cd "$(dirname "$0")/.."
exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port "${PORT:-10000}"
