-- Supabase PostgreSQL migration (version 001)
-- Run in Supabase SQL Editor or via `psql "$DATABASE_URL" -f backend/migrations/001_initial.sql`.
-- Safe / additive: creates objects if they do not exist; no destructive operations.
-- The application also enforces owner_id filters on every query regardless of RLS.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id VARCHAR(36) PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
    id VARCHAR(36) PRIMARY KEY,
    owner_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    document_type TEXT,
    status TEXT NOT NULL DEFAULT 'uploaded'
        CHECK (status IN ('uploaded','processing','review_required','verified','failed')),
    error_message TEXT,
    failure_stage TEXT,
    ai_provider TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    verified_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_documents_owner_created ON documents (owner_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_documents_owner_status ON documents (owner_id, status);
CREATE INDEX IF NOT EXISTS ix_documents_sha256 ON documents (sha256);

CREATE TABLE IF NOT EXISTS document_pages (
    id VARCHAR(36) PRIMARY KEY,
    document_id VARCHAR(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    extraction_method TEXT NOT NULL DEFAULT 'embedded_text',
    ocr_confidence DOUBLE PRECISION,
    UNIQUE (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS processing_jobs (
    id VARCHAR(36) PRIMARY KEY,
    document_id VARCHAR(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed')),
    current_stage TEXT NOT NULL DEFAULT 'queued',
    completed_stages TEXT NOT NULL DEFAULT '[]',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_by TEXT,
    locked_until TIMESTAMPTZ,
    idempotency_key TEXT NOT NULL UNIQUE,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ix_jobs_status_next_run ON processing_jobs (status, next_run_at);
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_job_per_document
    ON processing_jobs (document_id) WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS extracted_fields (
    id VARCHAR(36) PRIMARY KEY,
    document_id VARCHAR(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    field_name TEXT NOT NULL,
    label TEXT NOT NULL,
    ai_value TEXT,
    verified_value TEXT,
    confidence DOUBLE PRECISION,
    evidence_text TEXT,
    evidence_page INTEGER,
    state TEXT NOT NULL DEFAULT 'extracted'
        CHECK (state IN ('extracted','missing','uncertain','inconsistent','verified')),
    validation_note TEXT,
    ai_provider TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, field_name)
);

CREATE TABLE IF NOT EXISTS verification_history (
    id VARCHAR(36) PRIMARY KEY,
    document_id VARCHAR(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    extracted_field_id VARCHAR(36) REFERENCES extracted_fields(id) ON DELETE SET NULL,
    field_name TEXT NOT NULL,
    original_ai_value TEXT,
    corrected_value TEXT,
    confidence DOUBLE PRECISION,
    verification_status TEXT NOT NULL,
    changed_by VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_verification_history_document ON verification_history (document_id);

CREATE TABLE IF NOT EXISTS document_chunks (
    id VARCHAR(36) PRIMARY KEY,
    document_id VARCHAR(36) NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding vector(1536),
    embedding_model TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, page_number, chunk_index)
);
CREATE INDEX IF NOT EXISTS ix_chunks_document ON document_chunks (document_id);
CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

-- Row Level Security (applies when the backend connects with a non-bypassrls role).
-- For Supabase Auth, also wire users.id to auth.users(id) in your project or use the
-- backend's Supabase JWT auth mode which upserts profiles on first authenticated request.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE processing_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE extracted_fields ENABLE ROW LEVEL SECURITY;
ALTER TABLE verification_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS documents_owner_all ON documents;
CREATE POLICY documents_owner_all ON documents FOR ALL TO authenticated
    USING (owner_id = auth.uid()::text) WITH CHECK (owner_id = auth.uid()::text);

DROP POLICY IF EXISTS pages_owner_all ON document_pages;
CREATE POLICY pages_owner_all ON document_pages FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text));

DROP POLICY IF EXISTS jobs_owner_all ON processing_jobs;
CREATE POLICY jobs_owner_all ON processing_jobs FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text));

DROP POLICY IF EXISTS fields_owner_all ON extracted_fields;
CREATE POLICY fields_owner_all ON extracted_fields FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text));

DROP POLICY IF EXISTS history_owner_all ON verification_history;
CREATE POLICY history_owner_all ON verification_history FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text));

DROP POLICY IF EXISTS chunks_owner_all ON document_chunks;
CREATE POLICY chunks_owner_all ON document_chunks FOR ALL TO authenticated
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text))
    WITH CHECK (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id AND d.owner_id = auth.uid()::text));
