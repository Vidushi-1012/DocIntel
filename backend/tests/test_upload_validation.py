from conftest import upload_pdf


def test_upload_validation_and_management(client, auth_headers, other_headers):
    # Unsupported extension
    bad_ext = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("malware.exe", b"MZ\x90\x00binary", "application/octet-stream")},
    )
    assert bad_ext.status_code == 415
    assert bad_ext.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"

    # Extension/content mismatch
    mismatch = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("fake.pdf", b"not a pdf at all", "application/pdf")},
    )
    assert mismatch.status_code == 415
    assert mismatch.json()["error"]["code"] == "INVALID_FILE_CONTENT"

    # Empty file
    empty = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "EMPTY_FILE"

    # Valid PDF
    from conftest import create_pdf_bytes
    pdf_bytes = create_pdf_bytes([
        "INVOICE", "Invoice Number: INV-2026-0042", "Vendor: Acme Supplies Ltd", "Total Amount: 330.00",
    ])
    resp = client.post("/api/documents/upload", headers=auth_headers, files={"file": ("invoice.pdf", pdf_bytes, "application/pdf")})
    assert resp.status_code == 202, resp.text
    doc = resp.json()["document"]
    assert doc["status"] == "uploaded"
    assert doc["filename"] == "invoice.pdf"
    assert resp.json()["job_id"]

    # Duplicate detection (identical bytes)
    dup = client.post("/api/documents/upload", headers=auth_headers, files={"file": ("invoice.pdf", pdf_bytes, "application/pdf")})
    assert dup.status_code == 202
    assert dup.json()["duplicate"] is True
    assert dup.json()["document"]["id"] == doc["id"]

    # Listing
    listing = client.get("/api/documents", headers=auth_headers)
    assert listing.status_code == 200
    assert len(listing.json()) == 1
    assert client.get("/api/documents", headers=other_headers).json() == []

    # Download
    dl = client.get(f"/api/documents/{doc['id']}/download", headers=auth_headers)
    assert dl.status_code == 200
    assert dl.content.startswith(b"%PDF-")
    assert "attachment" in dl.headers["content-disposition"]

    # Preview renders PNG
    prev = client.get(f"/api/documents/{doc['id']}/preview?page=1", headers=auth_headers)
    assert prev.status_code == 200
    assert prev.content.startswith(b"\x89PNG")

    # Cross-user access is blocked (404, not 403: don't leak existence)
    assert client.get(f"/api/documents/{doc['id']}", headers=other_headers).status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/download", headers=other_headers).status_code == 404
    assert client.delete(f"/api/documents/{doc['id']}", headers=other_headers).status_code == 404

    # Delete
    assert client.delete(f"/api/documents/{doc['id']}", headers=auth_headers).status_code == 204
    assert client.get("/api/documents", headers=auth_headers).json() == []
