import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.errors import AppError
from app.db.base import SessionLocal
from app.db.models import Document, User
from app.storage.base import build_storage_key, validate_storage_key
from app.storage.factory import get_storage
from app.storage.local_storage import LocalStorage
from app.storage.supabase_storage import SupabaseStorage
from conftest import create_pdf_bytes


def test_build_storage_key_preserves_readable_name_and_extension():
    uid = "5efca804-a70c-4ba9-a1fe-d7591388af32"
    did = "1fa10ee8-6138-46bb-8dba-f1bf65366449"
    key = build_storage_key(uid, did, "Northstar GST Invoice.pdf", ".pdf")
    assert key == f"{uid}/{did}/Northstar_GST_Invoice.pdf"
    validate_storage_key(key)

    # Same filename for another document gets its own isolated object path.
    other = build_storage_key(uid, str(uuid.uuid4()), "Northstar GST Invoice.pdf", ".pdf")
    assert other != key

    # Path separators, traversal and punctuation are stripped from the object name.
    sanitized = build_storage_key(uid, did, "../../Invoice: Final #1.PDF", ".pdf")
    assert sanitized == f"{uid}/{did}/Invoice_Final_1.pdf"
    validate_storage_key(sanitized)

    # Long filenames stay inside the 255-character key limit while keeping the extension.
    long_key = build_storage_key(uid, did, "A" * 300 + ".pdf", ".pdf")
    assert len(long_key) <= 255
    assert long_key.endswith(".pdf")
    validate_storage_key(long_key)

    from app.services.file_validation import sanitize_filename

    long_name = sanitize_filename("A" * 300 + ".pdf")
    assert len(long_name) <= 180 and long_name.endswith(".pdf")


@pytest.mark.parametrize(
    "key",
    ["../private.pdf", "a/../b.pdf", "a/b/c/d.pdf", "/absolute.pdf", "a/..", "a/b/;drop.pdf", "x" * 256, ""],
)
def test_validate_storage_key_rejects_unsafe_keys(key):
    with pytest.raises(AppError) as error:
        validate_storage_key(key)
    assert error.value.code == "INVALID_STORAGE_KEY"


def test_upload_download_preview_retry_and_delete_use_original_filename(client, auth_headers, other_headers):
    data = create_pdf_bytes(["INVOICE", "Vendor: Northstar Office Supplies", "Total Amount: 42576.00"])
    filename = "Northstar GST Invoice.pdf"
    resp = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": (filename, data, "application/pdf")},
    )
    assert resp.status_code == 202, resp.text
    doc = resp.json()["document"]
    assert doc["filename"] == filename
    doc_id = doc["id"]
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.email == "alice@example.com"))
        saved = db.get(Document, doc_id)
        key = saved.storage_key
    assert key == f"{user_id}/{doc_id}/Northstar_GST_Invoice.pdf"
    storage = get_storage()
    assert storage.exists(key)
    assert storage.get(key) == data

    # Duplicate upload returns the same document and does not create a second object.
    dup = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": (filename, data, "application/pdf")},
    )
    assert dup.status_code == 202, dup.text
    assert dup.json()["duplicate"] is True
    assert dup.json()["document"]["id"] == doc_id
    assert dup.json()["document"]["filename"] == filename

    # Same original filename uploaded by another user gets an isolated key.
    other = client.post(
        "/api/documents/upload",
        headers=other_headers,
        files={"file": (filename, data, "application/pdf")},
    )
    assert other.status_code == 202, other.text
    other_id = other.json()["document"]["id"]
    with SessionLocal() as db:
        other_key = db.get(Document, other_id).storage_key
    assert other_key != key
    assert other_key.endswith("/Northstar_GST_Invoice.pdf")
    assert storage.get(other_key) == data

    # Download uses the original filename and the exact stored bytes.
    dl = client.get(f"/api/documents/{doc_id}/download", headers=auth_headers)
    assert dl.status_code == 200
    assert dl.content == data
    assert filename in dl.headers["content-disposition"]

    # Preview, retry and pipeline continue to use the stored key.
    preview = client.get(f"/api/documents/{doc_id}/preview", headers=auth_headers)
    assert preview.status_code == 200
    assert preview.content.startswith(b"\x89PNG")
    retried = client.post(f"/api/documents/{doc_id}/retry", headers=auth_headers)
    assert retried.status_code == 200, retried.text
    assert retried.json()["document"]["filename"] == filename
    assert storage.get(key) == data

    # Deleting removes only the targeted object.
    assert client.delete(f"/api/documents/{doc_id}", headers=auth_headers).status_code == 204
    assert not storage.exists(key)
    assert storage.exists(other_key)
    assert client.delete(f"/api/documents/{other_id}", headers=other_headers).status_code == 204
    assert not storage.exists(other_key)


def test_unicode_original_filename_download_header(client, auth_headers):
    filename = "Rechnung für Büro.pdf"
    data = create_pdf_bytes(["RECHNUNG", "Betrag: 100.00"])
    resp = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": (filename, data, "application/pdf")},
    )
    assert resp.status_code == 202, resp.text
    doc = resp.json()["document"]
    assert doc["filename"] == filename
    with SessionLocal() as db:
        key = db.get(Document, doc["id"]).storage_key
    assert key.endswith("/Rechnung_f_r_B_ro.pdf")
    dl = client.get(f"/api/documents/{doc['id']}/download", headers=auth_headers)
    assert dl.status_code == 200
    assert dl.content == data
    assert "filename*=UTF-8''" in dl.headers["content-disposition"]
    assert client.delete(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 204
    assert not get_storage().exists(key)


def test_legacy_hashed_storage_object_remains_accessible(client, auth_headers):
    """Documents stored before readable keys keep their hash-named objects, untouched."""
    data = create_pdf_bytes(["LEGACY INVOICE", "Total Amount: 100.00"])
    legacy_key = f"{uuid.uuid4().hex}.pdf"
    storage = get_storage()
    storage.put(legacy_key, data)
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.email == "alice@example.com"))
        db.add(Document(
            id=str(uuid.uuid4()),
            owner_id=user_id,
            filename="01_Northstar_GST_Invoice_Interstate.pdf",
            storage_key=legacy_key,
            content_type="application/pdf",
            size_bytes=len(data),
            sha256=uuid.uuid4().hex,
            status="verified",
        ))
        db.commit()
        doc_id = db.scalar(select(Document.id).where(Document.storage_key == legacy_key))

    dl = client.get(f"/api/documents/{doc_id}/download", headers=auth_headers)
    assert dl.status_code == 200
    assert dl.content == data
    assert "01_Northstar_GST_Invoice_Interstate.pdf" in dl.headers["content-disposition"]
    preview = client.get(f"/api/documents/{doc_id}/preview", headers=auth_headers)
    assert preview.status_code == 200
    assert preview.content.startswith(b"\x89PNG")
    assert client.delete(f"/api/documents/{doc_id}", headers=auth_headers).status_code == 204
    assert not storage.exists(legacy_key)


def test_local_storage_supports_nested_keys_and_rejects_traversal(tmp_path):
    storage = LocalStorage(root=tmp_path)
    key = "user-1/doc-1/Northstar_GST_Invoice.pdf"
    assert storage.put(key, b"hello") == key
    assert storage.exists(key)
    assert storage.get(key) == b"hello"
    assert (tmp_path / key).is_file()
    with pytest.raises(AppError):
        storage.get("../escape.pdf")
    storage.delete(key)
    assert not storage.exists(key)


def test_supabase_storage_nested_key_urls_and_content_type(monkeypatch):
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
    key = "5efca804-a70c-4ba9-a1fe-d7591388af32/1fa10ee8-6138-46bb-8dba-f1bf65366449/Northstar_GST_Invoice.pdf"
    assert storage.put(key, b"document") == key
    assert storage.get(key) == b"document"
    assert storage.exists(key)
    storage.delete(key)

    assert requests[0].method == "POST"
    assert requests[0].headers["content-type"] == "application/pdf"
    assert requests[0].headers["x-upsert"] == "false"
    assert str(requests[0].url).endswith(f"/object/invoice-documents/{key}")
    assert str(requests[1].url).endswith(f"/object/authenticated/invoice-documents/{key}")
    assert str(requests[2].url).endswith(f"/object/info/invoice-documents/{key}")
    assert requests[3].method == "DELETE"


def test_supabase_storage_archive_lists_legacy_and_nested_objects(monkeypatch):
    from scripts.supabase_storage_archive import list_objects

    monkeypatch.setattr(settings, "supabase_url", "https://project.example.test")
    monkeypatch.setattr(settings, "supabase_secret_key", "server-secret")
    monkeypatch.setattr(settings, "supabase_storage_bucket", "invoice-documents")
    uid = "5efca804-a70c-4ba9-a1fe-d7591388af32"
    did = "1fa10ee8-6138-46bb-8dba-f1bf65366449"
    nested = f"{uid}/{did}/Northstar_GST_Invoice.pdf"
    legacy = "7ae099e311c64b2bb143c26345da6ff5.pdf"
    listings = {
        "": [{"id": None, "name": uid}, {"id": "obj-1", "name": legacy}],
        f"{uid}/": [{"id": None, "name": did}],
        f"{uid}/{did}/": [{"id": "obj-2", "name": "Northstar_GST_Invoice.pdf"}],
    }

    def respond(request):
        prefix = json.loads(request.content)["prefix"]
        return httpx.Response(200, json=listings.get(prefix, []))

    client = httpx.Client(transport=httpx.MockTransport(respond))
    storage = SupabaseStorage(client=client)
    assert sorted(list_objects(storage)) == sorted([legacy, nested])
