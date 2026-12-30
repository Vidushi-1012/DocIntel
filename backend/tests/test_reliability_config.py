from conftest import process_all, upload_pdf


def test_gemini_provider_without_key_uses_local_fallback():
    from app.core.config import Settings

    s = Settings(ai_provider="gemini", gemini_api_key=None)
    assert s.active_ai_provider == "local_heuristic"


def test_legacy_provider_setting_maps_to_gemini():
    from app.core.config import Settings

    s = Settings(ai_provider="openai", gemini_api_key="test-gemini-key")
    assert s.ai_provider == "gemini"
    assert s.active_ai_provider == "gemini"


def test_supabase_auth_mode_without_jwt_secret_returns_config_error(client):
    from app.core.config import settings

    old_mode = settings.auth_mode
    old_secret = settings.supabase_jwt_secret
    try:
        settings.auth_mode = "supabase"
        settings.supabase_jwt_secret = None
        resp = client.get("/api/documents", headers={"Authorization": "Bearer anything"})
        assert resp.status_code == 503
        assert resp.json()["error"]["code"] == "AUTH_NOT_CONFIGURED"
    finally:
        settings.auth_mode = old_mode
        settings.supabase_jwt_secret = old_secret


def test_oversized_file_rejected(client, auth_headers):
    from app.core.config import settings

    old = settings.max_upload_bytes
    try:
        settings.max_upload_bytes = 1024
        resp = client.post(
            "/api/documents/upload",
            headers=auth_headers,
            files={"file": ("big.pdf", b"%PDF-1.4" + b"x" * 2000, "application/pdf")},
        )
        assert resp.status_code == 413
        assert resp.json()["error"]["code"] == "FILE_TOO_LARGE"
    finally:
        settings.max_upload_bytes = old


def test_recover_interrupted_jobs_and_idempotent_creation(client, auth_headers):
    from app.db.base import SessionLocal
    from app.db.models import Document, ProcessingJob, utcnow
    from datetime import timedelta
    from app.services.worker import create_job, recover_interrupted_jobs

    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    with SessionLocal() as db:
        doc = db.get(Document, doc_id)
        first = create_job(db, doc)
        second = create_job(db, doc)
        assert first.id == second.id
        first.status = "running"
        first.locked_by = "crashed-worker"
        first.locked_until = utcnow() - timedelta(minutes=1)
        doc.status = "processing"
        db.commit()

    assert recover_interrupted_jobs() == 1
    assert process_all() == 1
    assert client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()["status"] == "review_required"
