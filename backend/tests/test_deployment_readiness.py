import pytest
from conftest import create_pdf_bytes
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings


def _production_kwargs(**overrides):
    base = dict(
        app_env="production",
        database_url="postgresql+psycopg://postgres:secret@db.example.test/postgres",
        auth_mode="supabase",
        supabase_jwt_secret="a-real-supabase-jwt-secret-value",
        supabase_url="https://project.example.test",
        supabase_secret_key="backend-only-service-role-key",
        supabase_storage_bucket="invoice-documents",
        storage_backend="supabase",
        app_cors_origins="https://docintel.vercel.app",
        local_jwt_secret="a-long-random-local-signing-secret-value-123456",
    )
    base.update(overrides)
    return base


def test_production_guard_rejects_sqlite_and_local_storage():
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        Settings(**_production_kwargs(database_url="sqlite:///./backend/data/dev.db", auth_mode="local", allow_local_auth_in_production=True, storage_backend="local")).validate_production()
    with pytest.raises(RuntimeError, match="supabase"):
        Settings(**_production_kwargs(storage_backend="local", supabase_secret_key=None)).validate_production()
    with pytest.raises(RuntimeError, match="supabase"):
        Settings(**_production_kwargs(storage_backend="s3")).validate_production()
    # Legacy STORAGE_BACKEND=local auto-upgrades to Supabase when credentials exist.
    s = Settings(**_production_kwargs(storage_backend="local"))
    assert s.active_storage_backend == "supabase"
    s.validate_production()


def test_production_guard_rejects_unsafe_auth_and_cors():
    with pytest.raises(RuntimeError, match="AUTH_MODE=supabase"):
        Settings(**_production_kwargs(auth_mode="local")).validate_production()
    with pytest.raises(RuntimeError, match="SUPABASE_JWT_SECRET"):
        Settings(**_production_kwargs(supabase_jwt_secret=None)).validate_production()
    with pytest.raises(RuntimeError, match="APP_CORS_ORIGINS"):
        Settings(**_production_kwargs(app_cors_origins="*")).validate_production()

    # Explicit opt-in keeps existing local-hashed accounts usable in production.
    Settings(**_production_kwargs(auth_mode="local", allow_local_auth_in_production=True)).validate_production()
    assert Settings(**_production_kwargs()).cors_origins == ["https://docintel.vercel.app"]


def test_upload_cleans_up_storage_when_database_write_fails(client, auth_headers, monkeypatch):
    from app.api.routes import documents as route
    from app.core.config import settings

    real_document = route.Document

    class FailingDocument(real_document):
        def __init__(self, *args, **kwargs):
            raise RuntimeError("database write rejected")

    monkeypatch.setattr(route, "Document", FailingDocument)
    storage_root = settings.resolved_storage_path()
    before = set(storage_root.rglob("*.pdf"))

    with pytest.raises(RuntimeError, match="database write rejected"):
        client.post(
            "/api/documents/upload",
            headers=auth_headers,
            files={"file": ("cleanup-test.pdf", create_pdf_bytes(["INVOICE"]), "application/pdf")},
        )
    assert set(storage_root.rglob("*.pdf")) == before


def test_delete_storage_failure_keeps_document_row(client, auth_headers, monkeypatch):
    from app.api.routes import documents as route

    doc_id = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("delete-fail.pdf", b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF\n", "application/pdf")},
    ).json()["document"]["id"]

    class BrokenStorage:
        def get(self, _key):
            raise OSError("storage offline")

    monkeypatch.setattr(route, "get_storage", lambda: BrokenStorage())
    resp = client.delete(f"/api/documents/{doc_id}", headers=auth_headers)
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "STORAGE_DELETE_FAILED"
    assert client.get(f"/api/documents/{doc_id}", headers=auth_headers).status_code == 200


def test_delete_database_failure_restores_storage_object(client, auth_headers, monkeypatch):
    from app.api.routes import documents as route

    doc_id = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("restore-test.pdf", b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF\n", "application/pdf")},
    ).json()["document"]["id"]
    from app.db.base import engine

    with engine.connect() as conn:
        key = conn.execute(
            text("SELECT storage_key FROM documents WHERE id=:id"), {"id": doc_id}
        ).scalar()
    storage = route.get_storage()
    assert storage.exists(key)

    def failing_commit(self):
        raise RuntimeError("database commit rejected")

    monkeypatch.setattr(Session, "commit", failing_commit)
    with pytest.raises(RuntimeError, match="database commit rejected"):
        client.delete(f"/api/documents/{doc_id}", headers=auth_headers)
    assert storage.exists(key)
    assert storage.get(key).startswith(b"%PDF")


def test_dedicated_worker_process_runs_and_stops(monkeypatch):
    from app import worker_main
    from app.core.config import settings

    calls = {"run": 0, "recover": 0}

    def fake_recover():
        calls["recover"] += 1
        return 0

    def fake_run(max_jobs=5):
        calls["run"] += 1
        worker_main._stop = True
        return 0

    monkeypatch.setattr(worker_main, "recover_interrupted_jobs", fake_recover)
    monkeypatch.setattr(worker_main, "run_pending_jobs", fake_run)
    monkeypatch.setattr(worker_main.settings, "worker_enabled", True)
    monkeypatch.setattr(worker_main.settings, "worker_poll_seconds", 0.2)
    try:
        assert worker_main.main() == 0
    finally:
        worker_main._stop = False
    assert calls == {"run": 1, "recover": 1}
    assert settings.app_env == "testing"


def test_dedicated_worker_noops_when_disabled(monkeypatch):
    from app import worker_main

    monkeypatch.setattr(worker_main.settings, "worker_enabled", False)
    assert worker_main.main() == 0
