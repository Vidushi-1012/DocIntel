"""Dedicated background worker process for the database-backed job queue.

The FastAPI web service runs an in-process worker thread for local development
(WORKER_ENABLED=true). In production, Render runs this file as a separate worker
service while the web service sets WORKER_ENABLED=false. Both share the same
PostgreSQL database, private Supabase Storage and Gemini configuration; jobs are
claimed with SELECT ... FOR UPDATE SKIP LOCKED so multiple consumers are safe.
"""

import signal
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import settings
from app.core.logging import configure_logging, get_logger
from app.db.base import init_db
from app.services.worker import recover_interrupted_jobs, run_pending_jobs

logger = get_logger(__name__)
_stop = False


def _handle_signal(_signum, _frame) -> None:
    global _stop
    _stop = True


def main() -> int:
    if not settings.worker_enabled:
        logger.info("dedicated_worker_disabled")
        return 0
    settings.validate_production()
    configure_logging()
    init_db()
    recovered = recover_interrupted_jobs()
    logger.info(
        "dedicated_worker_started",
        extra={"recovered": recovered, "poll_seconds": settings.worker_poll_seconds},
    )
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    while not _stop:
        try:
            run_pending_jobs(max_jobs=3)
        except Exception:
            logger.exception("dedicated_worker_loop_error")
        steps = max(1, int(settings.worker_poll_seconds * 10))
        for _ in range(steps):
            if _stop:
                break
            time.sleep(0.1)
    logger.info("dedicated_worker_stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
