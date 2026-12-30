import json
import logging

from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk, DocumentPage, ExtractedField, ProcessingJob
from app.services import ai_provider as ai
from app.services.chunking import chunk_pages
from app.services.embeddings import get_embedding_provider
from app.services.extraction_schemas import FIELD_SPECS
from app.services.pdf_service import PageContent, ProcessingStageError, extract_pages
from app.storage.factory import get_storage


logger = logging.getLogger(__name__)
STAGES = ["extract_text", "extract_fields", "embed_chunks"]


def _page_contents(document: Document) -> list[PageContent]:
    return [
        PageContent(
            page_number=p.page_number,
            text=p.text,
            extraction_method=p.extraction_method,
            ocr_confidence=p.ocr_confidence,
        )
        for p in document.pages
    ]


def _stage_extract_text(db: Session, document: Document) -> None:
    data = get_storage().get(document.storage_key)
    pages = extract_pages(data, document.content_type)
    if not pages:
        raise ProcessingStageError("extract_text", "No pages could be extracted from the document.")
    db.query(DocumentPage).filter(DocumentPage.document_id == document.id).delete(synchronize_session=False)
    for p in pages:
        db.add(DocumentPage(
            document_id=document.id,
            page_number=p.page_number,
            text=p.text,
            extraction_method=p.extraction_method,
            ocr_confidence=p.ocr_confidence,
        ))
    db.commit()
    logger.info("extract_text_complete", extra={"document_id": document.id, "stage": "extract_text"})


def _stage_extract_fields(db: Session, document: Document) -> None:
    pages = _page_contents(document)
    result = ai.extract_structured(pages)
    raw_values: dict[str, str | None] = {}
    for name, _label, _req in FIELD_SPECS[result.document_type]:
        item = result.fields.get(name)
        raw_values[name] = item.value if item else None
    document.document_type = result.document_type
    document.ai_provider = result.provider

    existing = {f.field_name: f for f in db.query(ExtractedField).filter(ExtractedField.document_id == document.id).all()}
    for name, label, required in FIELD_SPECS[result.document_type]:
        item = result.fields.get(name)
        value = item.value if item else None
        confidence = item.confidence if item else None
        evidence = item.evidence_text if item else None
        evidence_page = item.evidence_page if item else None
        decision = ai.evaluate_field(name, value, confidence, evidence, raw_values, result.document_type)
        if required and decision.state == "missing":
            decision.validation_note = "Required value not found in the document."

        field = existing.get(name)
        if field is None:
            field = ExtractedField(document_id=document.id, field_name=name, label=label)
            db.add(field)
        # Never overwrite a human-verified value or erase the original AI extraction.
        if field.verified_value is not None:
            field.state = "verified"
            continue
        field.ai_value = value
        field.confidence = confidence
        field.evidence_text = evidence
        field.evidence_page = evidence_page
        field.state = decision.state
        field.validation_note = decision.validation_note
        field.ai_provider = result.provider
    db.commit()
    logger.info("extract_fields_complete", extra={"document_id": document.id, "stage": "extract_fields"})


def _stage_embed_chunks(db: Session, document: Document) -> None:
    pages = _page_contents(document)
    chunks = chunk_pages(pages)
    if not chunks:
        raise ProcessingStageError("embed_chunks", "No text chunks available to embed.")
    provider = get_embedding_provider()
    vectors = provider.embed([c.content for c in chunks])
    db.query(DocumentChunk).filter(DocumentChunk.document_id == document.id).delete(synchronize_session=False)
    for chunk, vector in zip(chunks, vectors):
        db.add(DocumentChunk(
            document_id=document.id,
            page_number=chunk.page_number,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            embedding=vector,
            embedding_model=provider.name,
        ))
    db.commit()
    logger.info("embed_chunks_complete", extra={"document_id": document.id, "stage": "embed_chunks"})


def process_document(db: Session, document: Document, job: ProcessingJob) -> None:
    completed = json.loads(job.completed_stages or "[]")
    try:
        document.status = "processing"
        document.error_message = None
        document.failure_stage = None
        db.commit()

        for stage in STAGES:
            if stage in completed:
                continue
            job.current_stage = stage
            db.commit()
            if stage == "extract_text":
                _stage_extract_text(db, document)
            elif stage == "extract_fields":
                _stage_extract_fields(db, document)
            elif stage == "embed_chunks":
                _stage_embed_chunks(db, document)
            completed.append(stage)
            job.completed_stages = json.dumps(completed)
            db.commit()

        document.status = "review_required"
        document.error_message = None
        document.failure_stage = None
        job.current_stage = "completed"
        db.commit()
        logger.info("pipeline_complete", extra={"document_id": document.id, "job_id": job.id})
    except Exception as exc:
        message = getattr(exc, "message", str(exc)) or str(exc)
        stage = getattr(exc, "stage", job.current_stage)
        logger.error(
            "pipeline_stage_failed",
            extra={"document_id": document.id, "job_id": job.id, "stage": stage},
            exc_info=exc,
        )
        db.rollback()
        db.refresh(document)
        db.refresh(job)
        document.status = "failed"
        document.failure_stage = stage
        document.error_message = message[:800]
        job.current_stage = stage
        job.error_message = message[:800]
        db.commit()
        raise ProcessingStageError(stage, message) from exc
