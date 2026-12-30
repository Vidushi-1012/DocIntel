from conftest import process_all, upload_pdf


def test_full_pipeline_extracts_pages_fields_and_chunks(client, auth_headers):
    resp = upload_pdf(client, auth_headers)
    assert resp.status_code == 202
    doc_id = resp.json()["document"]["id"]

    processed = process_all()
    assert processed == 1

    detail = client.get(f"/api/documents/{doc_id}", headers=auth_headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "review_required"
    assert body["document_type"] == "invoice"
    assert body["ai_provider"] == "local_fallback"
    assert len(body["pages"]) == 1
    assert body["pages"][0]["page_number"] == 1
    assert body["pages"][0]["extraction_method"] == "embedded_text"
    assert body["field_count"] >= 8
    assert len(body["jobs"]) == 1
    assert body["jobs"][0]["status"] == "succeeded"
    assert set(body["jobs"][0]["completed_stages"]) == {"extract_text", "extract_fields", "embed_chunks"}

    fields = {f["field_name"]: f for f in body["fields"]}
    assert fields["invoice_number"]["ai_value"] == "INV-2026-0042"
    assert fields["vendor_name"]["ai_value"] == "Acme Supplies Ltd"
    assert fields["total_amount"]["ai_value"] == "330.00"
    assert fields["invoice_number"]["evidence_page"] == 1
    assert fields["invoice_number"]["evidence_text"]
    assert all(0.0 <= (f["confidence"] or 0.0) <= 1.0 for f in body["fields"])
    assert any(f["state"] == "uncertain" for f in body["fields"])


def test_retry_resets_failed_document(client, auth_headers, monkeypatch):
    from app.services import pipeline

    def boom(*_args, **_kwargs):
        raise pipeline.ProcessingStageError("extract_fields", "Simulated stage failure")

    from app.core.config import settings
    monkeypatch.setattr(settings, "worker_max_attempts", 1)
    resp = upload_pdf(client, auth_headers)
    doc_id = resp.json()["document"]["id"]
    monkeypatch.setattr(pipeline, "_stage_extract_fields", boom)
    process_all()

    failed = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    assert failed["status"] == "failed"
    assert failed["failure_stage"] == "extract_fields"
    assert "Simulated stage failure" in failed["error_message"]

    monkeypatch.undo()
    retry = client.post(f"/api/documents/{doc_id}/retry", headers=auth_headers)
    assert retry.status_code == 200
    assert retry.json()["document"]["status"] == "uploaded"
    process_all()
    assert client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()["status"] == "review_required"


def test_ocr_on_png_image(client, auth_headers):
    from PIL import Image, ImageDraw
    import io

    img = Image.new("RGB", (1000, 320), "white")
    draw = ImageDraw.Draw(img)
    try:
        from PIL import ImageFont
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 38)
    except Exception:
        font = None
    draw.text((40, 30), "RECEIPT", fill="black", font=font)
    draw.text((40, 110), "Merchant: Coffee House", fill="black", font=font)
    draw.text((40, 190), "Total: 12.50", fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    resp = client.post(
        "/api/documents/upload",
        headers=auth_headers,
        files={"file": ("receipt.png", buf.getvalue(), "image/png")},
    )
    assert resp.status_code == 202, resp.text
    doc_id = resp.json()["document"]["id"]
    assert process_all() == 1
    body = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    assert body["status"] == "review_required"
    assert body["pages"][0]["extraction_method"] == "ocr"
    assert "coffee" in body["pages"][0]["text"].lower() or "receipt" in body["pages"][0]["text"].lower()
