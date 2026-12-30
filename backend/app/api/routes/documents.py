import hashlib
import logging
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.errors import AppError
from app.db.models import Document, ExtractedField, ProcessingJob, User, VerificationHistory, new_id, utcnow
from app.schemas.documents import DocumentDetailOut, DocumentOut, ReviewSubmission, RetryResponse, UploadResponse
from app.services.document_service import get_owned_document, serialize_document
from app.services.file_validation import validate_upload
from app.services.pdf_service import render_page_png
from app.services.worker import create_job
from app.storage.base import build_storage_key
from app.storage.factory import get_storage


router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = logging.getLogger(__name__)


def _effective_value(field: ExtractedField) -> str | None:
    """Return the first non-blank stored value, or None if the field is missing."""
    for value in (field.verified_value, field.ai_value):
        if value is None:
            continue
        cleaned = value.strip() if isinstance(value, str) else value
        if cleaned != "" and cleaned is not None:
            return cleaned
    return None


@router.post("/upload", response_model=UploadResponse, status_code=202)
async def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> UploadResponse:
    raw = await file.read()
    validated = validate_upload(file.filename or "document", file.content_type, raw)
    digest = hashlib.sha256(validated.data).hexdigest()

    existing = db.execute(
        select(Document).where(Document.owner_id == user.id, Document.sha256 == digest)
    ).scalars().first()
    if existing:
        return UploadResponse(
            document=serialize_document(db, existing),  # type: ignore[arg-type]
            job_id=None,
            duplicate=True,
            message="This exact file was already uploaded; returning the existing document.",
        )

    doc_id = new_id()
    key = build_storage_key(user.id, doc_id, validated.filename, validated.extension)
    storage = get_storage()
    storage.put(key, validated.data)
    try:
        doc = Document(
            id=doc_id,
            owner_id=user.id,
            filename=validated.filename,
            storage_key=key,
            content_type=validated.content_type,
            size_bytes=len(validated.data),
            sha256=digest,
            status="uploaded",
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        job = create_job(db, doc)
    except Exception:
        db.rollback()
        try:
            storage.delete(key)
        except Exception as cleanup_exc:
            logger.warning("upload_storage_cleanup_failed", extra={"storage_key": key, "error": str(cleanup_exc)})
        raise
    return UploadResponse(
        document=serialize_document(db, doc),  # type: ignore[arg-type]
        job_id=job.id,
        duplicate=False,
        message="Document accepted and queued for processing.",
    )


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db), user=Depends(get_current_user)) -> list[DocumentOut]:
    docs = db.execute(
        select(Document).where(Document.owner_id == user.id).order_by(Document.created_at.desc())
    ).scalars().all()
    return [serialize_document(db, d) for d in docs]  # type: ignore[return-value]


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)) -> DocumentDetailOut:
    doc = get_owned_document(db, user.id, document_id)
    return serialize_document(db, doc, detail=True)  # type: ignore[return-value]


@router.get("/{document_id}/download")
def download_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)) -> Response:
    doc = get_owned_document(db, user.id, document_id)
    data = get_storage().get(doc.storage_key)
    safe_name = doc.filename.replace('"', "_").replace("\r", "").replace("\n", "") or "document"
    ascii_name = safe_name.encode("ascii", "ignore").decode("ascii").strip() or "document"
    disposition = f'attachment; filename="{ascii_name}"'
    if safe_name != ascii_name:
        disposition += f"; filename*=UTF-8''{quote(safe_name, safe='')}"
    return Response(
        content=data,
        media_type=doc.content_type,
        headers={"Content-Disposition": disposition},
    )


@router.get("/{document_id}/preview")
def preview_document(
    document_id: str,
    page: int = Query(default=1, ge=1, le=100),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> Response:
    doc = get_owned_document(db, user.id, document_id)
    data = get_storage().get(doc.storage_key)
    if doc.content_type != "application/pdf":
        return Response(content=data, media_type=doc.content_type)
    png = render_page_png(data, page)
    if png is None:
        raise AppError(404, "PAGE_NOT_FOUND", f"Page {page} could not be rendered.")
    return Response(content=png, media_type="image/png")


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)) -> Response:
    doc = get_owned_document(db, user.id, document_id)
    key = doc.storage_key
    storage = get_storage()
    try:
        data = storage.get(key)
        storage.delete(key)
    except Exception as exc:
        raise AppError(502, "STORAGE_DELETE_FAILED", "Could not remove the stored file. Please try again.") from exc
    try:
        db.delete(doc)
        db.commit()
    except Exception:
        db.rollback()
        try:
            storage.put(key, data)
        except Exception as restore_exc:
            logger.error("delete_storage_restore_failed", extra={"storage_key": key, "error": str(restore_exc)})
        raise
    return Response(status_code=204)


@router.post("/{document_id}/retry", response_model=RetryResponse)
def retry_document(document_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)) -> RetryResponse:
    doc = get_owned_document(db, user.id, document_id)
    job = db.execute(
        select(ProcessingJob).where(ProcessingJob.document_id == doc.id).order_by(ProcessingJob.created_at.desc())
    ).scalars().first()
    if job is None:
        job = create_job(db, doc)
    else:
        job.status = "queued"
        job.current_stage = "queued"
        job.completed_stages = "[]"
        job.attempts = 0
        job.error_message = None
        job.next_run_at = utcnow()
        job.locked_by = None
        job.locked_until = None
        job.finished_at = None
    doc.status = "uploaded"
    doc.error_message = None
    doc.failure_stage = None
    db.commit()
    db.refresh(doc)
    db.refresh(job)
    return RetryResponse(document=serialize_document(db, doc), job_id=job.id)  # type: ignore[arg-type]


@router.post("/{document_id}/review", response_model=DocumentDetailOut)
def submit_review(
    document_id: str,
    payload: ReviewSubmission,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> DocumentDetailOut:
    doc = get_owned_document(db, user.id, document_id)
    fields = {f.field_name: f for f in db.query(ExtractedField).filter(ExtractedField.document_id == doc.id).all()}

    for item in payload.corrections:
        field = fields.get(item.field_name)
        if field is None:
            raise AppError(404, "FIELD_NOT_FOUND", f"Field '{item.field_name}' does not exist on this document.")
        new_value = item.value.strip() if isinstance(item.value, str) else item.value
        if new_value == "":
            new_value = None
        changed = new_value is not None and new_value != field.ai_value and new_value != field.verified_value
        if changed:
            field.verified_value = new_value
        effective = _effective_value(field)
        if item.approve:
            if effective is not None:
                if field.verified_value is None:
                    field.verified_value = effective
                field.state = "verified"
                field.validation_note = None
            else:
                # Never mark a blank or missing field as verified.
                field.verified_value = None
                field.state = "missing"
        status_label = "corrected" if changed else ("approved" if item.approve and effective is not None else "reviewed")
        db.add(VerificationHistory(
            document_id=doc.id,
            extracted_field_id=field.id,
            field_name=field.field_name,
            original_ai_value=field.ai_value,
            corrected_value=field.verified_value,
            confidence=field.confidence,
            verification_status=status_label,
            changed_by=user.id,
        ))

    if payload.approve_document:
        for field in fields.values():
            effective = _effective_value(field)
            if effective is not None:
                if field.verified_value is None:
                    field.verified_value = effective
                field.state = "verified"
                field.validation_note = None
            else:
                field.verified_value = None
                field.state = "missing"
        doc.status = "verified"
        doc.verified_at = utcnow()
        db.add(VerificationHistory(
            document_id=doc.id,
            extracted_field_id=None,
            field_name="__document__",
            original_ai_value=None,
            corrected_value=None,
            confidence=None,
            verification_status="document_approved",
            changed_by=user.id,
        ))
    db.commit()
    db.refresh(doc)
    return serialize_document(db, doc, detail=True)  # type: ignore[return-value]
