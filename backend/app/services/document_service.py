import json
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError
from app.db.models import Document, DocumentPage, ExtractedField, ProcessingJob
from app.schemas.documents import (
    DashboardStatsOut,
    DocumentDetailOut,
    DocumentOut,
    FieldOut,
    HistoryOut,
    JobOut,
    PageOut,
    ProcessingActivityOut,
    ProcessingEventOut,
)


def get_owned_document(db: Session, user_id: str, document_id: str) -> Document:
    doc = db.execute(
        select(Document).where(Document.id == document_id, Document.owner_id == user_id)
    ).scalars().first()
    if doc is None:
        raise AppError(404, "DOCUMENT_NOT_FOUND", "Document not found.")
    return doc


def _counts(db: Session, document_id: str) -> dict:
    page_count = db.scalar(select(func.count(DocumentPage.id)).where(DocumentPage.document_id == document_id)) or 0
    field_count = db.scalar(select(func.count(ExtractedField.id)).where(ExtractedField.document_id == document_id)) or 0
    uncertain = db.scalar(
        select(func.count(ExtractedField.id)).where(
            ExtractedField.document_id == document_id, ExtractedField.state.in_(("uncertain", "inconsistent"))
        )
    ) or 0
    missing = db.scalar(
        select(func.count(ExtractedField.id)).where(
            ExtractedField.document_id == document_id, ExtractedField.state == "missing"
        )
    ) or 0
    return {"page_count": page_count, "field_count": field_count, "uncertain_count": uncertain, "missing_count": missing}


def serialize_document(db: Session, doc: Document, detail: bool = False) -> DocumentOut | DocumentDetailOut:
    data = {
        "id": doc.id,
        "filename": doc.filename,
        "content_type": doc.content_type,
        "size_bytes": doc.size_bytes,
        "document_type": doc.document_type,
        "status": doc.status,
        "error_message": doc.error_message,
        "failure_stage": doc.failure_stage,
        "ai_provider": doc.ai_provider,
        "created_at": doc.created_at.isoformat() + "Z",
        "updated_at": doc.updated_at.isoformat() + "Z",
        "verified_at": doc.verified_at.isoformat() + "Z" if doc.verified_at else None,
        **_counts(db, doc.id),
    }
    if not detail:
        return DocumentOut(**data)

    pages = [
        PageOut(
            page_number=p.page_number,
            text=p.text,
            extraction_method=p.extraction_method,
            ocr_confidence=p.ocr_confidence,
        )
        for p in sorted(doc.pages, key=lambda x: x.page_number)
    ]
    fields = [
        FieldOut(
            id=f.id,
            field_name=f.field_name,
            label=f.label,
            ai_value=f.ai_value,
            verified_value=f.verified_value,
            current_value=f.verified_value if f.verified_value is not None else f.ai_value,
            confidence=f.confidence,
            evidence_text=f.evidence_text,
            evidence_page=f.evidence_page,
            state=f.state,
            validation_note=f.validation_note,
            ai_provider=f.ai_provider,
        )
        for f in sorted(doc.fields, key=lambda x: x.field_name)
    ]
    history = [
        HistoryOut(
            id=h.id,
            field_name=h.field_name,
            original_ai_value=h.original_ai_value,
            corrected_value=h.corrected_value,
            confidence=h.confidence,
            verification_status=h.verification_status,
            changed_by=h.changed_by,
            created_at=h.created_at.isoformat() + "Z",
        )
        for h in sorted(doc.verification_history, key=lambda x: x.created_at)
    ]
    jobs = [
        JobOut(
            id=j.id,
            status=j.status,
            current_stage=j.current_stage,
            completed_stages=json.loads(j.completed_stages or "[]"),
            attempts=j.attempts,
            max_attempts=j.max_attempts,
            error_message=j.error_message,
            next_run_at=j.next_run_at.isoformat() + "Z" if j.next_run_at else None,
            updated_at=j.updated_at.isoformat() + "Z",
        )
        for j in sorted(doc.jobs, key=lambda x: x.created_at, reverse=True)
    ]
    return DocumentDetailOut(**data, pages=pages, fields=fields, history=history, jobs=jobs)


def compute_dashboard(db: Session, user_id: str) -> DashboardStatsOut:
    base = select(Document).where(Document.owner_id == user_id)
    all_docs = list(db.execute(base.order_by(Document.created_at.desc())).scalars().all())
    by_status = {s: 0 for s in ("uploaded", "processing", "review_required", "verified", "failed")}
    for doc in all_docs:
        by_status[doc.status] = by_status.get(doc.status, 0) + 1

    def serialize(docs: list[Document]) -> list[DocumentOut]:
        return [serialize_document(db, d) for d in docs]  # type: ignore[return-value]

    total_pages = db.scalar(
        select(func.count(DocumentPage.id)).join(Document, DocumentPage.document_id == Document.id).where(Document.owner_id == user_id)
    ) or 0
    total_fields = db.scalar(
        select(func.count(ExtractedField.id)).join(Document, ExtractedField.document_id == Document.id).where(Document.owner_id == user_id)
    ) or 0
    verified_fields = db.scalar(
        select(func.count(ExtractedField.id)).join(Document, ExtractedField.document_id == Document.id).where(
            Document.owner_id == user_id, ExtractedField.state == "verified"
        )
    ) or 0
    stats = DashboardStatsOut(
        total_documents=len(all_docs),
        by_status=by_status,
        recent_uploads=serialize(all_docs[:6]),
        failed_documents=serialize([d for d in all_docs if d.status == "failed"][:6]),
        pending_verification=serialize([d for d in all_docs if d.status == "review_required"][:6]),
        processing_documents=serialize([d for d in all_docs if d.status in ("uploaded", "processing")][:6]),
        total_pages=total_pages,
        total_fields=total_fields,
        verified_fields=verified_fields,
        ai_mode=settings.active_ai_provider,
        auth_mode=settings.auth_mode,
        database_mode="postgresql" if settings.is_postgres else "sqlite_dev_fallback",
        storage_backend=settings.active_storage_backend,
        processing_activity=compute_processing_activity(db, user_id, by_status),
    )
    return stats


def _duration_seconds(job: ProcessingJob) -> float | None:
    if not job.started_at or not job.finished_at:
        return None
    seconds = (job.finished_at - job.started_at).total_seconds()
    return round(seconds, 2) if seconds >= 0 else None


def compute_processing_activity(db: Session, user_id: str, by_status: dict[str, int]) -> ProcessingActivityOut:
    """Real processing metrics derived only from this user's processing_jobs rows."""
    rows = db.execute(
        select(ProcessingJob, Document.filename, Document.ai_provider)
        .join(Document, Document.id == ProcessingJob.document_id)
        .where(Document.owner_id == user_id)
        .order_by(ProcessingJob.created_at.desc())
    ).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    succeeded = 0
    failed = 0
    processed_today = 0
    durations: list[float] = []
    recent: list[ProcessingEventOut] = []
    for job, filename, ai_provider in rows:
        if job.status not in ("succeeded", "failed"):
            continue
        if job.status == "succeeded":
            succeeded += 1
        else:
            failed += 1
        duration = _duration_seconds(job)
        if job.status == "succeeded" and duration is not None:
            durations.append(duration)
        if job.finished_at and job.finished_at >= today_start:
            processed_today += 1
        if len(recent) < 5:
            recent.append(
                ProcessingEventOut(
                    document_id=job.document_id,
                    filename=filename,
                    status=job.status,
                    current_stage=job.current_stage,
                    ai_provider=ai_provider,
                    finished_at=(job.finished_at or job.updated_at).isoformat() + "Z",
                    duration_seconds=duration,
                )
            )
    finished_total = succeeded + failed
    return ProcessingActivityOut(
        processed_today=processed_today,
        awaiting_review=by_status.get("review_required", 0),
        average_processing_seconds=round(sum(durations) / len(durations), 2) if durations else None,
        success_rate=round(succeeded / finished_total, 4) if finished_total else None,
        succeeded_jobs=succeeded,
        failed_jobs=failed,
        recent_events=recent,
    )
