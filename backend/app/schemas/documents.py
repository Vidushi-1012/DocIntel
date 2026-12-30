from pydantic import BaseModel, Field


class PageOut(BaseModel):
    page_number: int
    text: str
    extraction_method: str
    ocr_confidence: float | None = None


class FieldOut(BaseModel):
    id: str
    field_name: str
    label: str
    ai_value: str | None
    verified_value: str | None
    current_value: str | None
    confidence: float | None
    evidence_text: str | None
    evidence_page: int | None
    state: str
    validation_note: str | None
    ai_provider: str | None


class JobOut(BaseModel):
    id: str
    status: str
    current_stage: str
    completed_stages: list[str]
    attempts: int
    max_attempts: int
    error_message: str | None
    next_run_at: str | None
    updated_at: str


class HistoryOut(BaseModel):
    id: str
    field_name: str
    original_ai_value: str | None
    corrected_value: str | None
    confidence: float | None
    verification_status: str
    changed_by: str | None
    created_at: str


class DocumentOut(BaseModel):
    id: str
    filename: str
    content_type: str
    size_bytes: int
    document_type: str | None
    status: str
    error_message: str | None
    failure_stage: str | None
    ai_provider: str | None
    created_at: str
    updated_at: str
    verified_at: str | None
    page_count: int = 0
    field_count: int = 0
    uncertain_count: int = 0
    missing_count: int = 0


class DocumentDetailOut(DocumentOut):
    pages: list[PageOut] = Field(default_factory=list)
    fields: list[FieldOut] = Field(default_factory=list)
    history: list[HistoryOut] = Field(default_factory=list)
    jobs: list[JobOut] = Field(default_factory=list)


class UploadResponse(BaseModel):
    document: DocumentOut
    job_id: str | None = None
    duplicate: bool = False
    message: str


class FieldCorrection(BaseModel):
    field_name: str
    value: str | None = None
    approve: bool = True


class ReviewSubmission(BaseModel):
    corrections: list[FieldCorrection] = Field(default_factory=list)
    approve_document: bool = False


class RetryResponse(BaseModel):
    document: DocumentOut
    job_id: str


class ProcessingEventOut(BaseModel):
    document_id: str
    filename: str
    status: str
    current_stage: str
    ai_provider: str | None = None
    finished_at: str
    duration_seconds: float | None = None


class ProcessingActivityOut(BaseModel):
    processed_today: int = 0
    awaiting_review: int = 0
    average_processing_seconds: float | None = None
    success_rate: float | None = None
    succeeded_jobs: int = 0
    failed_jobs: int = 0
    recent_events: list[ProcessingEventOut] = Field(default_factory=list)


class DashboardStatsOut(BaseModel):
    total_documents: int
    by_status: dict[str, int]
    recent_uploads: list[DocumentOut]
    failed_documents: list[DocumentOut]
    pending_verification: list[DocumentOut]
    processing_documents: list[DocumentOut]
    total_pages: int
    total_fields: int
    verified_fields: int
    ai_mode: str
    auth_mode: str
    database_mode: str
    storage_backend: str
    processing_activity: ProcessingActivityOut = Field(default_factory=ProcessingActivityOut)
