from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentPage, ExtractedField
from app.schemas.search import AskRequest, AskResponse, SearchHit, SearchRequest, SearchResponse
from app.services.answer import (
    LOCAL_DISCLAIMER,
    NOT_ENOUGH_EVIDENCE_ANSWER,
    compose_structured_answer,
    detect_intent,
    extractive_answer,
    gemini_answer,
    gemini_enabled,
)
from app.services.retrieval import is_relevant_passage, retrieve_passages


SEARCH_DISCLAIMER = (
    "Local lexical retrieval: BM25 keyword matching plus hashed word/bigram vectors, not semantic embeddings."
)


def retrieve_chunks(db: Session, user_id: str, request: SearchRequest) -> tuple[list[SearchHit], str]:
    passages, mode = retrieve_passages(
        db,
        user_id,
        request.query,
        document_id=request.document_id,
        limit=request.limit,
    )
    hits = [
        SearchHit(
            chunk_id=passage.chunk_id,
            document_id=passage.document_id,
            document_name=passage.document_name,
            page_number=passage.page_number,
            chunk_index=passage.chunk_index,
            content=passage.content,
            score=passage.score,
        )
        for passage in passages
    ]
    return hits, mode


def semantic_search(db: Session, user_id: str, request: SearchRequest) -> SearchResponse:
    """Hybrid local search (BM25 + hashed word vectors). Not semantic embeddings."""
    hits, mode = retrieve_chunks(db, user_id, request)
    return SearchResponse(
        query=request.query,
        hits=hits,
        mode=mode,
        disclaimer=SEARCH_DISCLAIMER if mode == "local_lexical" else None,
    )


def _insufficient_answer(mode: str) -> AskResponse:
    return AskResponse(
        answer=NOT_ENOUGH_EVIDENCE_ANSWER,
        citations=[],
        grounded=True,
        abstained=True,
        mode=mode,
        disclaimer=LOCAL_DISCLAIMER,
        answer_status="insufficient_evidence",
        facts=[],
    )


def _load_fields(db: Session, document_id: str) -> dict[str, ExtractedField]:
    rows = db.execute(select(ExtractedField).where(ExtractedField.document_id == document_id)).scalars().all()
    return {field.field_name: field for field in rows}


def _load_pages(db: Session, document_id: str) -> list[DocumentPage]:
    stmt = (
        select(DocumentPage)
        .where(DocumentPage.document_id == document_id)
        .order_by(DocumentPage.page_number)
    )
    return list(db.execute(stmt).scalars().all())


def _load_pages_for_documents(db: Session, document_ids: list[str]) -> dict[str, list[DocumentPage]]:
    if not document_ids:
        return {}
    stmt = (
        select(DocumentPage)
        .where(DocumentPage.document_id.in_(document_ids))
        .order_by(DocumentPage.document_id, DocumentPage.page_number)
    )
    grouped: dict[str, list[DocumentPage]] = {}
    for page in db.execute(stmt).scalars().all():
        grouped.setdefault(page.document_id, []).append(page)
    return grouped


def answer_question(db: Session, user_id: str, request: AskRequest) -> AskResponse:
    """Answer a question from the current user's own documents only."""
    docs = list(
        db.execute(
            select(Document).where(Document.owner_id == user_id).order_by(Document.created_at.desc())
        ).scalars().all()
    )
    if request.document_id:
        docs = [doc for doc in docs if doc.id == request.document_id]

    passages, retrieval_mode = retrieve_passages(
        db,
        user_id,
        request.question,
        document_id=request.document_id,
        limit=max(request.limit, 6),
    )
    if not docs:
        return _insufficient_answer(retrieval_mode)

    usable = [passage for passage in passages if is_relevant_passage(passage, retrieval_mode)]

    # Structured fields take precedence over free-text passages. Verified values
    # always win inside compose_structured_answer; missing fields are answered as
    # "Not provided in the source invoice" instead of surfacing an unrelated chunk.
    docs_by_id = {doc.id: doc for doc in docs}
    if request.document_id:
        primary = docs_by_id[request.document_id]
    elif passages:
        primary = docs_by_id.get(passages[0].document_id, docs[0])
    else:
        primary = docs[0]

    fields = _load_fields(db, primary.id)
    primary_pages = _load_pages(db, primary.id)
    intent = detect_intent(request.question)
    if intent:
        composed = compose_structured_answer(primary, fields, primary_pages, intent)
        if composed is not None:
            return AskResponse(
                answer=composed.answer,
                citations=composed.citations,
                grounded=True,
                abstained=composed.abstained,
                mode=composed.mode,
                disclaimer=composed.disclaimer,
                answer_status=composed.answer_status,
                facts=composed.facts,
            )

    if not usable:
        return _insufficient_answer(retrieval_mode)

    evidence = usable[: max(1, min(request.limit, 4))]
    pages_by_doc = _load_pages_for_documents(db, list({passage.document_id for passage in evidence}))

    if gemini_enabled():
        composed = gemini_answer(request.question, evidence)
        if composed is not None:
            return AskResponse(
                answer=composed.answer,
                citations=composed.citations,
                grounded=True,
                abstained=composed.abstained,
                mode=composed.mode,
                disclaimer=composed.disclaimer,
                answer_status=composed.answer_status,
                facts=composed.facts,
            )

    composed = extractive_answer(request.question, evidence, pages_by_doc)
    if composed is not None:
        return AskResponse(
            answer=composed.answer,
            citations=composed.citations,
            grounded=True,
            abstained=composed.abstained,
            mode=composed.mode,
            disclaimer=composed.disclaimer,
            answer_status=composed.answer_status,
            facts=composed.facts,
        )
    return _insufficient_answer(retrieval_mode)
