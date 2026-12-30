from conftest import process_all, upload_pdf


def test_verification_preserves_ai_value_and_records_history(client, auth_headers):
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    process_all()
    before = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    original = next(f for f in before["fields"] if f["field_name"] == "vendor_name")
    assert original["ai_value"] == "Acme Supplies Ltd"

    resp = client.post(
        f"/api/documents/{doc_id}/review",
        headers=auth_headers,
        json={
            "corrections": [{"field_name": "vendor_name", "value": "Acme Supplies Incorporated", "approve": True}],
            "approve_document": True,
        },
    )
    assert resp.status_code == 200, resp.text
    after = resp.json()
    assert after["status"] == "verified"
    assert after["verified_at"] is not None

    field = next(f for f in after["fields"] if f["field_name"] == "vendor_name")
    assert field["ai_value"] == "Acme Supplies Ltd"
    assert field["verified_value"] == "Acme Supplies Incorporated"
    assert field["state"] == "verified"

    history = after["history"]
    assert any(h["field_name"] == "vendor_name" and h["original_ai_value"] == "Acme Supplies Ltd"
               and h["corrected_value"] == "Acme Supplies Incorporated" and h["changed_by"] for h in history)
    assert any(h["verification_status"] == "document_approved" for h in history)

    # Re-processing after verification must not overwrite human corrections
    from app.db.base import SessionLocal
    from app.db.models import Document, ProcessingJob
    from app.services.worker import execute_job

    with SessionLocal() as db:
        doc = db.get(Document, doc_id)
        job = ProcessingJob(
            document_id=doc_id, status="running", current_stage="queued", completed_stages="[]",
            attempts=1, max_attempts=3, idempotency_key=f"reprocess:{doc_id}",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        execute_job(db, job)

    reloaded = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    field = next(f for f in reloaded["fields"] if f["field_name"] == "vendor_name")
    assert field["verified_value"] == "Acme Supplies Incorporated"
    assert field["ai_value"] == "Acme Supplies Ltd"
