"""Hybrid local retrieval for DocIntel search and Ask AI.

The embedding provider in this project is a deterministic hashed word/bigram
vectoriser (see ``embeddings.py``), not a semantic model. Retrieval therefore
combines that vector signal with a real BM25 keyword index, exact-match boosts
for identifiers/amounts/dates and small boosts for labelled invoice lines. It
is honest about being lexical, and it never relies on a single truncated chunk:
top passages are expanded with their neighbouring chunks on the same page.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Document, DocumentChunk
from app.services.embeddings import STOPWORDS, cosine_similarity, get_embedding_provider


TOKEN_RE = re.compile(r"[a-z0-9]+")
ID_TOKEN_RE = re.compile(r"\b[A-Z0-9]{2,}(?:[/-][A-Z0-9]+)+\b", re.IGNORECASE)
AMOUNT_TOKEN_RE = re.compile(r"\b\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?\b|\b\d+\.\d{2}\b")
DATE_TOKEN_RE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b")

BM25_K1 = 1.5
BM25_B = 0.75
VECTOR_WEIGHT = 0.35
LEXICAL_WEIGHT = 0.45
MAX_EXACT_BOOST = 0.45
MIN_RELEVANCE_SCORE = 0.14

# When a question mentions an invoice concept, prefer the chunk that actually
# contains the labelled line (e.g. "Grand Total") over a chunk that merely has
# many incidental occurrences of the word "total".
LINE_BOOSTS: tuple[tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (
        re.compile(r"\b(?:grand total|total amount|invoice total|invoice amount|invoice value|total due|total payable|amount payable|amount due|owe|pay)\b|\btotal\b", re.IGNORECASE),
        re.compile(r"\bgrand total\b|\btotal amount\b|\bamount payable\b|\btotal due\b|\binvoice total\b|\btotal\s*[:\-]", re.IGNORECASE),
    ),
    (
        re.compile(r"\btaxable\b|\bsub[\s-]?total\b|\bnet amount\b|\bbefore tax\b", re.IGNORECASE),
        re.compile(r"\btaxable value\b|\btaxable amount\b|\bsub[\s-]?total\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bgst\b|\btax\b", re.IGNORECASE),
        re.compile(r"\bcgst\b|\bsgst\b|\bigst\b|\btax amount\b|\btotal tax\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\binvoice\s*(?:number|no\.?|num(?:ber)?|#|id|ref)", re.IGNORECASE),
        re.compile(r"\binvoice\s*(?:no\.?|number|#|id|ref)\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\binvoice date\b|\bdate of (?:the )?invoice\b|\bbilling date\b", re.IGNORECASE),
        re.compile(r"\binvoice date\b|\bdate of issue\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bdue date\b|\bpayment terms\b|\bpay(?:ment)? by\b", re.IGNORECASE),
        re.compile(r"\bdue date\b|\bpayment terms\b|\bpay(?:ment)? by\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bgstin\b|\bgst registration\b", re.IGNORECASE),
        re.compile(r"\bgstin\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\b(?:supplier|seller|vendor|issued by|bill from|merchant)\b", re.IGNORECASE),
        re.compile(r"\b(?:supplier|seller|vendor|issued by|bill from|merchant)\b", re.IGNORECASE),
    ),
    (
        re.compile(r"\bline items?\b|\bwhat (?:items|goods|services)\b", re.IGNORECASE),
        re.compile(r"\bitem / description\b|\bhsn/sac\b|\bline items?\b", re.IGNORECASE),
    ),
)


@dataclass
class Passage:
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    chunk_index: int
    content: str
    expanded_content: str
    score: float
    vector_score: float
    lexical_score: float
    exact_boost: float
    matched_terms: int


def _normalize_token(token: str) -> str:
    """Light singular normalisation so 'invoices' matches 'invoice'."""
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokenize(text: str) -> list[str]:
    return [
        _normalize_token(t)
        for t in TOKEN_RE.findall((text or "").lower())
        if len(t) >= 2 and t not in STOPWORDS
    ]


def query_terms(text: str) -> list[str]:
    """Ordered unique content terms for a query."""
    return list(dict.fromkeys(tokenize(text)))


def _bm25_scores(query_tokens: list[str], documents: list[list[str]]) -> list[float]:
    if not query_tokens or not documents:
        return [0.0] * len(documents)
    n_docs = len(documents)
    avgdl = sum(len(doc) for doc in documents) / n_docs or 1.0
    df: Counter[str] = Counter()
    for doc in documents:
        df.update(set(doc))
    unique_query = list(dict.fromkeys(query_tokens))
    scores: list[float] = []
    for doc in documents:
        tf = Counter(doc)
        dl = len(doc)
        score = 0.0
        for term in unique_query:
            freq = tf.get(term, 0)
            if not freq:
                continue
            idf = math.log(1.0 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            denom = freq + BM25_K1 * (1.0 - BM25_B + BM25_B * dl / avgdl)
            score += idf * (freq * (BM25_K1 + 1.0)) / denom
        scores.append(score)
    return scores


def _exact_boost(query: str, chunk_text: str) -> float:
    boost = 0.0
    chunk_lower = chunk_text.lower()
    for pattern in (ID_TOKEN_RE, AMOUNT_TOKEN_RE, DATE_TOKEN_RE):
        for match in pattern.finditer(query):
            term = match.group(0).strip().lower()
            if len(term) >= 3 and term in chunk_lower:
                boost += 0.18
    q_tokens = tokenize(query)
    if len(q_tokens) >= 2:
        chunk_terms = " ".join(tokenize(chunk_text))
        if " ".join(dict.fromkeys(q_tokens)) in chunk_terms:
            boost += 0.12
    for query_pattern, chunk_pattern in LINE_BOOSTS:
        if query_pattern.search(query) and chunk_pattern.search(chunk_text):
            boost += 0.10
    return min(boost, MAX_EXACT_BOOST)


def _merge_overlapping_texts(texts: list[str]) -> str:
    """Join consecutive chunks, removing duplicated overlap at the seam."""
    merged = ""
    for text in texts:
        text = (text or "").strip()
        if not text:
            continue
        if not merged:
            merged = text
            continue
        max_overlap = min(len(merged), len(text), 400)
        overlap = 0
        for size in range(max_overlap, 8, -1):
            if merged[-size:] == text[:size]:
                overlap = size
                break
        if overlap:
            merged = merged + text[overlap:]
        else:
            merged = f"{merged}\n{text}"
    return merged


def _load_owned_rows(db: Session, user_id: str, document_id: str | None) -> list[tuple[DocumentChunk, str]]:
    stmt = (
        select(DocumentChunk, Document.filename)
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(Document.owner_id == user_id)
    )
    if document_id:
        stmt = stmt.where(DocumentChunk.document_id == document_id)
    stmt = stmt.order_by(DocumentChunk.document_id, DocumentChunk.page_number, DocumentChunk.chunk_index)
    return list(db.execute(stmt).all())


def retrieve_passages(
    db: Session,
    user_id: str,
    query: str,
    document_id: str | None = None,
    limit: int = 8,
) -> tuple[list[Passage], str]:
    """Return hybrid-ranked passages (with neighbouring context) for one user."""
    provider = get_embedding_provider()
    mode = provider.mode
    rows = _load_owned_rows(db, user_id, document_id)
    if not rows:
        return [], mode

    query_tokens = tokenize(query)
    query_vec = provider.embed([query])[0]
    doc_tokens = [tokenize(chunk.content) for chunk, _ in rows]
    bm25_raw = _bm25_scores(query_tokens, doc_tokens)
    max_bm25 = max(bm25_raw) if bm25_raw else 0.0

    entries: list[dict] = []
    for order, ((chunk, filename), tokens, bm25) in enumerate(zip(rows, doc_tokens, bm25_raw)):
        vector = 0.0
        if chunk.embedding is not None:
            vector = max(0.0, cosine_similarity(query_vec, list(chunk.embedding)))
        token_set = set(tokens)
        matched_terms = sum(1 for term in query_tokens if term in token_set)
        lexical = (bm25 / max_bm25) if max_bm25 > 0 else 0.0
        exact = _exact_boost(query, chunk.content)
        score = min(1.0, VECTOR_WEIGHT * vector + LEXICAL_WEIGHT * lexical + exact)
        entries.append(
            {
                "order": order,
                "chunk": chunk,
                "filename": filename,
                "vector": vector,
                "lexical": lexical,
                "exact": exact,
                "score": round(score, 4),
                "matched": matched_terms,
            }
        )

    ranked = sorted(entries, key=lambda item: (-item["score"], item["order"]))
    by_position = {
        (item["chunk"].document_id, item["chunk"].page_number, item["chunk"].chunk_index): item
        for item in entries
    }

    passages: list[Passage] = []
    for item in ranked[: max(1, limit)]:
        chunk = item["chunk"]
        window = []
        for offset in (-1, 0, 1):
            neighbour = by_position.get((chunk.document_id, chunk.page_number, chunk.chunk_index + offset))
            if neighbour is not None:
                window.append(neighbour["chunk"].content)
        expanded = _merge_overlapping_texts(window) or chunk.content
        passages.append(
            Passage(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_name=item["filename"],
                page_number=chunk.page_number,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                expanded_content=expanded,
                score=item["score"],
                vector_score=round(item["vector"], 4),
                lexical_score=round(item["lexical"], 4),
                exact_boost=round(item["exact"], 4),
                matched_terms=item["matched"],
            )
        )
    return passages, mode


def is_relevant_passage(passage: Passage, mode: str) -> bool:
    """Reject vector-collision matches when retrieval is lexical-only."""
    if passage.matched_terms <= 0 and passage.exact_boost <= 0:
        return False
    if mode == "local_lexical":
        return passage.score >= MIN_RELEVANCE_SCORE
    return passage.score >= 0.2
