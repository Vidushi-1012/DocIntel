import logging
import threading
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.base import SessionLocal, utcnow
from app.db.models import Document, ProcessingJob
from app.services.pipeline import process_document


logger = logging.getLogger(__name__)
_worker_lock = threading.Lock()
_stop_event = threading.Event()
_worker_thread: threading.Thread | None = None


def create_job(db: Session, document: Document) -> ProcessingJob:
    """Idempotent job creation: at most one queued/running job per document."""
    active = db.execute(
        select(ProcessingJob).where(
            ProcessingJob.document_id == document.id,
            ProcessingJob.status.in_(("queued", "running")),
        )
    ).scalars().first()
    if active:
        return active
    job = ProcessingJob(
        document_id=document.id,
        status="queued",
        current_stage="queued",
        completed_stages="[]",
        next_run_at=utcnow(),
        idempotency_key=f"process:{document.id}",
        max_attempts=settings.worker_max_attempts,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    logger.info("job_created", extra={"document_id": document.id, "job_id": job.id})
    return job


def claim_next_job(db: Session) -> ProcessingJob | None:
    now = utcnow()
    if db.bind.dialect.name == "postgresql":
        row = db.execute(
            text(
                "SELECT id FROM processing_jobs "
                "WHERE status = 'queued' AND next_run_at <= :now "
                "ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"
            ),
            {"now": now},
        ).first()
        if not row:
            return None
        job = db.get(ProcessingJob, row[0])
    else:
        with _worker_lock:
            job = db.execute(
                select(ProcessingJob).where(
                    ProcessingJob.status == "queued",
                    ProcessingJob.next_run_at <= now,
                ).order_by(ProcessingJob.created_at)
            ).scalars().first()
            if job is None:
                return None
            job.status = "running"
            job.attempts += 1
            job.locked_by = "local-worker"
            job.locked_until = now + timedelta(minutes=5)
            job.started_at = now
            db.commit()
            db.refresh(job)
            return job

    if job is None:
        return None
    job.status = "running"
    job.attempts += 1
    job.locked_by = "local-worker"
    job.locked_until = now + timedelta(minutes=5)
    job.started_at = now
    db.commit()
    db.refresh(job)
    return job


def execute_job(db: Session, job: ProcessingJob) -> None:
    logger.info("job_started", extra={"document_id": job.document_id, "job_id": job.id, "attempt": job.attempts})
    try:
        document = db.get(Document, job.document_id)
        if document is None:
            job.status = "failed"
            job.error_message = "Document no longer exists."
            job.finished_at = utcnow()
            db.commit()
            return
        process_document(db, document, job)
        job.status = "succeeded"
        job.finished_at = utcnow()
        job.locked_by = None
        job.locked_until = None
        job.error_message = None
        db.commit()
        logger.info("job_succeeded", extra={"document_id": job.document_id, "job_id": job.id})
    except Exception as exc:
        db.rollback()
        db.refresh(job)
        message = getattr(exc, "message", str(exc)) or str(exc)
        if job.attempts < job.max_attempts:
            delay = min(60, 3 * (2 ** (job.attempts - 1)))
            job.status = "queued"
            job.next_run_at = utcnow() + timedelta(seconds=delay)
            job.error_message = message[:800]
            job.locked_by = None
            job.locked_until = None
            doc = db.get(Document, job.document_id)
            if doc and doc.status == "failed":
                doc.status = "processing"
                doc.error_message = f"Retrying ({job.attempts}/{job.max_attempts}): {message[:300]}"
                doc.failure_stage = None
            db.commit()
            logger.warning(
                "job_requeued",
                extra={"document_id": job.document_id, "job_id": job.id, "attempt": job.attempts, "stage": job.current_stage},
            )
        else:
            job.status = "failed"
            job.error_message = message[:800]
            job.finished_at = utcnow()
            job.locked_by = None
            job.locked_until = None
            doc = db.get(Document, job.document_id)
            if doc:
                doc.status = "failed"
                doc.error_message = message[:800]
            db.commit()
            logger.error("job_failed_final", extra={"document_id": job.document_id, "job_id": job.id})


def run_pending_jobs(max_jobs: int = 5) -> int:
    processed = 0
    with SessionLocal() as db:
        for _ in range(max_jobs):
            job = claim_next_job(db)
            if job is None:
                break
            execute_job(db, job)
            processed += 1
    return processed


def recover_interrupted_jobs() -> int:
    """Re-queue jobs left 'running' by an interrupted worker process."""
    recovered = 0
    with SessionLocal() as db:
        now = utcnow()
        stale = db.execute(select(ProcessingJob).where(ProcessingJob.status == "running")).scalars().all()
        for job in stale:
            if job.locked_until and job.locked_until > now:
                continue
            if job.attempts < job.max_attempts:
                job.status = "queued"
                job.next_run_at = now
                job.locked_by = None
                job.locked_until = None
                job.error_message = "Recovered after worker interruption."
                doc = db.get(Document, job.document_id)
                if doc and doc.status == "processing":
                    doc.status = "uploaded"
                recovered += 1
            else:
                job.status = "failed"
                job.error_message = "Worker interrupted after maximum retry attempts."
                job.finished_at = now
                doc = db.get(Document, job.document_id)
                if doc:
                    doc.status = "failed"
                    doc.error_message = job.error_message
            logger.warning("interrupted_job_recovered", extra={"document_id": job.document_id, "job_id": job.id})
        db.commit()
    return recovered


def _loop() -> None:
    while not _stop_event.is_set():
        try:
            run_pending_jobs(max_jobs=3)
        except Exception:
            logger.exception("worker_loop_error")
        _stop_event.wait(settings.worker_poll_seconds)


def start_worker() -> None:
    global _worker_thread
    if not settings.worker_enabled or _worker_thread and _worker_thread.is_alive():
        return
    recover_interrupted_jobs()
    _stop_event.clear()
    _worker_thread = threading.Thread(target=_loop, name="document-worker", daemon=True)
    _worker_thread.start()
    logger.info("worker_started", extra={"stage": "worker"})


def stop_worker() -> None:
    _stop_event.set()
    if _worker_thread and _worker_thread.is_alive():
        _worker_thread.join(timeout=5)
    logger.info("worker_stopped")
