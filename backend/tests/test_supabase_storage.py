import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.core.config import Settings, settings
from app.db.models import DocumentChunk
from app.core.errors import AppError
from app.storage.supabase_storage import SupabaseStorage


def test_postgres_with_supabase_storage_config_selects_private_storage():
    configured = Settings(
        database_url="postgresql+psycopg://user:pass@db.example.test/postgres",
        storage_backend="local",
        supabase_url="https://project.example.test",
        supabase_secret_key="server-secret",
    )
    assert configured.active_storage_backend == "supabase"


def test_supabase_storage_upload_download_delete_use_private_backend(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "https://project.example.test")
    monkeypatch.setattr(settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(settings, "supabase_storage_bucket", "invoice-documents")
    requests = []

    def respond(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=b"document")
        return httpx.Response(200, json={})

    client = httpx.Client(
        transport=httpx.MockTransport(respond),
        headers={"apikey": "server-secret", "Authorization": "Bearer server-secret"},
    )
    storage = SupabaseStorage(client=client)

    assert storage.put("invoice.pdf", b"document") == "invoice.pdf"
    assert storage.get("invoice.pdf") == b"document"
    storage.delete("invoice.pdf")

    assert requests[0].method == "POST"
    assert requests[0].headers["content-type"] == "application/pdf"
    assert requests[0].headers["x-upsert"] == "false"
    assert "/object/authenticated/invoice-documents/invoice.pdf" in str(requests[1].url)
    assert requests[0].headers["apikey"] == "server-secret"
    assert requests[2].method == "DELETE"


def test_supabase_storage_rejects_traversal_keys():
    configured = SupabaseStorage.__new__(SupabaseStorage)
    configured.bucket = "invoice-documents"
    configured.base_url = "https://project.example.test"
    with pytest.raises(AppError) as error:
        configured._object_url("../private.pdf")
    assert error.value.code == "INVALID_STORAGE_KEY"


def test_supabase_storage_maps_missing_object_to_404(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "https://project.example.test")
    monkeypatch.setattr(settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(settings, "supabase_storage_bucket", "invoice-documents")
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(404)),
    )
    storage = SupabaseStorage(client=client)
    with pytest.raises(AppError) as error:
        storage.get("missing.pdf")
    assert error.value.status_code == 404


def test_supabase_storage_exists_handles_api_missing_object_response(monkeypatch):
    monkeypatch.setattr(settings, "supabase_url", "https://project.example.test")
    monkeypatch.setattr(settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(settings, "supabase_storage_bucket", "invoice-documents")
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(400, json={"message": "Object not found"})
        ),
    )
    storage = SupabaseStorage(client=client)
    assert storage.exists("missing.pdf") is False


def test_postgresql_embedding_column_supports_cosine_distance():
    expression = DocumentChunk.embedding.cosine_distance([0.0] * 1536)
    statement = select(expression).compile(dialect=postgresql.dialect())
    assert "<=>" in str(statement)
