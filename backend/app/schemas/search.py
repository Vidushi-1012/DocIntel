from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=8, ge=1, le=30)
    document_id: str | None = None


class SearchHit(BaseModel):
    chunk_id: str
    document_id: str
    document_name: str
    page_number: int
    chunk_index: int
    content: str
    score: float


class SearchResponse(BaseModel):
    query: str
    hits: list[SearchHit]
    mode: str
    disclaimer: str | None = None


class Citation(BaseModel):
    document_id: str
    document_name: str
    page_number: int
    supporting_passage: str
    score: float


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    document_id: str | None = None
    limit: int = Field(default=6, ge=1, le=15)


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    grounded: bool
    abstained: bool
    mode: str
    disclaimer: str | None = None
