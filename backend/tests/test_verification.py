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


def test_document_approval_keeps_missing_fields_explicitly_missing(client, auth_headers):
    from app.db.base import SessionLocal
    from app.db.models import ExtractedField

    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    process_all()

    with SessionLocal() as db:
        field = db.query(ExtractedField).filter_by(document_id=doc_id, field_name="customer_gstin").one_or_none()
        if field is None:
            field = ExtractedField(
                document_id=doc_id,
                field_name="customer_gstin",
                label="Customer GSTIN",
            )
            db.add(field)
        field.ai_value = ""
        field.verified_value = None
        field.confidence = 0.0
        field.state = "missing"
        field.validation_note = "Required value not found in the document."
        db.commit()

    before = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    resp = client.post(
        f"/api/documents/{doc_id}/review",
        headers=auth_headers,
        json={
            "corrections": [{"field_name": "customer_gstin", "value": "  ", "approve": True}],
            "approve_document": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "verified"
    assert body["missing_count"] == before["missing_count"]
    assert body["missing_count"] >= 1
    missing = next(f for f in body["fields"] if f["field_name"] == "customer_gstin")
    assert missing["state"] == "missing"
    assert missing["ai_value"] in (None, "")
    assert missing["verified_value"] is None
    assert missing["current_value"] in (None, "")
    assert missing["validation_note"] == "Required value not found in the document."
    assert any(h["verification_status"] == "document_approved" for h in body["history"])

    # A human-provided value can still fill and verify the field.
    filled = client.post(
        f"/api/documents/{doc_id}/review",
        headers=auth_headers,
        json={
            "corrections": [{"field_name": "customer_gstin", "value": "09AAEFB1298L1Z2", "approve": True}],
            "approve_document": False,
        },
    )
    assert filled.status_code == 200
    updated = next(f for f in filled.json()["fields"] if f["field_name"] == "customer_gstin")
    assert updated["state"] == "verified"
    assert updated["current_value"] == "09AAEFB1298L1Z2"
    assert filled.json()["missing_count"] == body["missing_count"] - 1
