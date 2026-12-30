"""Regression tests for Ask AI: hybrid retrieval, structured answers and fallbacks."""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import create_pdf_bytes, process_all, upload_pdf


ROOT = Path(__file__).resolve().parents[2]


def _sample_invoice_bytes(filename_contains: str = "Riverbend") -> tuple[str, bytes]:
    db_path = ROOT / "backend" / "data" / "dev.db"
    files_dir = ROOT / "backend" / "data" / "files"
    if not db_path.exists():
        pytest.skip("Sample dev.db not present")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    row = con.execute(
        "SELECT filename, storage_key FROM documents WHERE filename LIKE ? ORDER BY filename LIMIT 1",
        (f"%{filename_contains}%",),
    ).fetchone()
    con.close()
    if row is None or not (files_dir / row[1]).exists():
        pytest.skip("Sample invoice PDF not present")
    return row[0], (files_dir / row[1]).read_bytes()


def _create_long_pdf(lines: list[str]) -> bytes:
    """Build a PDF that wraps lines across pages so long tables are fully extractable."""
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    y = 50
    for line in "\n".join(lines).splitlines():
        if not line.strip():
            continue
        if y > 780:
            page = doc.new_page()
            y = 50
        page.insert_text((40, y), line[:110], fontsize=8)
        y += 12
    data = doc.tobytes()
    doc.close()
    return data


def _upload(client, headers, name: str, data: bytes) -> str:
    resp = client.post(
        "/api/documents/upload",
        headers=headers,
        files={"file": (name, data, "application/pdf")},
    )
    assert resp.status_code in (200, 202), resp.text
    return resp.json()["document"]["id"]


def _ask(client, headers, question: str, document_id: str | None = None) -> dict:
    payload = {"question": question}
    if document_id:
        payload["document_id"] = document_id
    resp = client.post("/api/ask", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _enable_gemini(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini-key")


@pytest.fixture
def riverbend_doc(client, auth_headers):
    name, data = _sample_invoice_bytes("Riverbend")
    doc_id = _upload(client, auth_headers, name, data)
    assert process_all() == 1
    return {"id": doc_id, "name": name}


# ---------------------------------------------------------------------------
# Real Riverbend invoice (confirmed values from the extracted source text)
# ---------------------------------------------------------------------------


def test_riverbend_direct_answers_from_extracted_fields(client, auth_headers, riverbend_doc):
    doc_id = riverbend_doc["id"]

    total = _ask(client, auth_headers, "What is the total amount on this invoice?", doc_id)
    assert total["abstained"] is False
    assert total["answer"] == "₹6,693.60"
    assert total["answer_status"] == "answered"
    assert total["grounded"] is True
    assert total["mode"] == "local_structured"
    assert total["facts"][0]["label"] == "Grand total"
    assert total["facts"][0]["status"] == "extracted"  # not yet human-verified
    assert "not yet verified" in (total["facts"][0]["note"] or "")
    citation = total["citations"][0]
    assert citation["document_name"] == riverbend_doc["name"]
    assert citation["page_number"] == 1
    assert citation["evidence_type"] == "extracted_field"
    assert "Grand Total" in citation["supporting_passage"]
    assert "6,693.60" in citation["supporting_passage"]
    # The answer is concise, not the old verbatim chunk dump.
    assert len(total["answer"]) < 80
    assert "BILL TO" not in total["answer"]
    assert "Original for Recipient" not in total["answer"]

    taxable = _ask(client, auth_headers, "What is the taxable value?", doc_id)
    assert taxable["answer"] == "₹5,880.00"
    assert "Taxable Value" in taxable["citations"][0]["supporting_passage"]

    gst = _ask(client, auth_headers, "How much GST was charged?", doc_id)
    assert gst["answer"] == "₹813.60 (CGST ₹406.80 + SGST ₹406.80)"
    assert gst["facts"][0]["label"] == "Total GST"
    assert gst["facts"][0]["value"] == "₹813.60"
    assert gst["answer_status"] == "answered"
    assert {c["field_name"] for c in gst["citations"]} >= {"cgst", "sgst"}

    number = _ask(client, auth_headers, "What is the invoice number?", doc_id)
    assert number["answer"] == "RBM/2026/219"
    assert "Invoice No" in number["citations"][0]["supporting_passage"]

    supplier = _ask(client, auth_headers, "Who is the supplier?", doc_id)
    assert supplier["answer"] == "RIVERBEND FACILITY MART"

    customer = _ask(client, auth_headers, "What is the customer name?", doc_id)
    assert customer["answer"] == "SUNRISE RESIDENCY ASSOCIATION"
    assert _ask(client, auth_headers, "What is the customer?", doc_id)["answer"] == "SUNRISE RESIDENCY ASSOCIATION"

    cgst = _ask(client, auth_headers, "What is the CGST?", doc_id)
    assert cgst["answer"] == "₹406.80"


def test_riverbend_missing_fields_are_reported_not_fabricated(client, auth_headers, riverbend_doc):
    doc_id = riverbend_doc["id"]

    date = _ask(client, auth_headers, "What is the invoice date?", doc_id)
    assert date["answer"] == "Not provided in the source invoice."
    assert date["answer_status"] == "unavailable"
    assert date["abstained"] is False
    assert date["facts"][0]["status"] == "unavailable"
    assert date["citations"][0]["evidence_type"] == "unavailable"
    assert "Invoice Date" in date["citations"][0]["supporting_passage"]

    gstin = _ask(client, auth_headers, "What is the seller GSTIN?", doc_id)
    assert gstin["answer"] == "Not provided in the source invoice."
    assert gstin["answer_status"] == "unavailable"
    assert "GSTIN: NOT PROVIDED" in gstin["citations"][0]["supporting_passage"]

    igst = _ask(client, auth_headers, "What is the IGST?", doc_id)
    assert igst["answer"] == "Not provided in the source invoice."


def test_riverbend_line_items_keep_all_rows(client, auth_headers, riverbend_doc):
    doc_id = riverbend_doc["id"]
    items = _ask(client, auth_headers, "What are the line items?", doc_id)
    assert items["answer_status"] == "answered"
    assert "LED Panel Light 24W" in items["answer"]
    assert "Electrical installation service" in items["answer"]
    assert "4,569.60" in items["answer"] and "2,124.00" in items["answer"]
    assert items["citations"][0]["field_name"] == "line_items"
    passage = items["citations"][0]["supporting_passage"]
    assert "LED Panel Light 24W" in passage
    assert "4,080.00" in passage and "4,569.60" in passage


# ---------------------------------------------------------------------------
# Structured precedence: verified > AI-extracted > passages; never overwrite
# ---------------------------------------------------------------------------


def test_verified_value_takes_precedence_over_ai_value(client, auth_headers, riverbend_doc):
    doc_id = riverbend_doc["id"]
    before = _ask(client, auth_headers, "What is the total amount on this invoice?", doc_id)
    assert before["facts"][0]["status"] == "extracted"

    review = client.post(
        f"/api/documents/{doc_id}/review",
        headers=auth_headers,
        json={
            "corrections": [
                {"field_name": "total_amount", "value": "6,700.00", "approve": True},
                {"field_name": "vendor_name", "value": "Riverbend Facility Mart (Verified)", "approve": True},
            ],
            "approve_document": False,
        },
    )
    assert review.status_code == 200, review.text

    after = _ask(client, auth_headers, "What is the total amount on this invoice?", doc_id)
    assert after["answer"] == "₹6,700.00"
    assert after["facts"][0]["status"] == "verified"
    assert after["facts"][0]["value"] == "₹6,700.00"
    assert after["citations"][0]["evidence_type"] == "verified_field"
    assert "not yet verified" not in (after["facts"][0]["note"] or "")

    vendor = _ask(client, auth_headers, "Who is the supplier?", doc_id)
    assert vendor["answer"] == "Riverbend Facility Mart (Verified)"
    assert vendor["facts"][0]["status"] == "verified"

    # The AI-extracted value is preserved for audit but never substituted for the verified one.
    detail = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    total_field = next(f for f in detail["fields"] if f["field_name"] == "total_amount")
    assert total_field["ai_value"] == "6,693.60"
    assert total_field["verified_value"] == "6,700.00"


def test_conflicting_tax_amount_field_uses_component_sum_and_labels_calculation(client, auth_headers, riverbend_doc):
    from app.db.base import SessionLocal
    from app.db.models import ExtractedField

    doc_id = riverbend_doc["id"]
    with SessionLocal() as db:
        field = db.query(ExtractedField).filter_by(document_id=doc_id, field_name="tax_amount").one()
        field.verified_value = "5,880.00"
        field.state = "verified"
        db.commit()

    gst = _ask(client, auth_headers, "What is the total GST?", doc_id)
    assert gst["answer_status"] == "calculated"
    assert "₹813.60" in gst["answer"]
    assert "5,880.00" not in gst["answer"].split("stored")[0]
    fact = gst["facts"][0]
    assert fact["status"] == "calculated"
    assert fact["value"] == "₹813.60"
    assert "conflicts" in (fact["note"] or "")
    assert "₹5,880.00" in fact["note"]
    assert "verified" in fact["note"]


def test_calculated_total_is_labelled_and_requires_all_source_values(client, auth_headers):
    lines = [
        "INVOICE",
        "Invoice No: CALC-2026-01",
        "Invoice Date: 2026-03-01",
        "Vendor: Calc Supplies",
        "Bill To: Example Corp",
        "Description: Consulting service Qty 1 @ 1,000.00 1,000.00",
        "Taxable Value: 1,000.00",
        "CGST: 90.00",
        "SGST: 90.00",
        "Currency: INR",
    ]
    doc_id = _upload(client, auth_headers, "calc-invoice.pdf", create_pdf_bytes(lines))
    assert process_all() == 1

    total = _ask(client, auth_headers, "What is the total amount on this invoice?", doc_id)
    assert total["answer_status"] == "calculated"
    assert "₹1,180.00" in total["answer"]
    assert "calculated" in total["answer"].lower()
    assert total["facts"][0]["status"] == "calculated"
    assert "Grand total is not printed" in (total["facts"][0]["note"] or "")
    # Component facts are retained as evidence for the calculation.
    labels = {fact["label"] for fact in total["facts"]}
    assert {"Taxable value", "CGST", "SGST"} <= labels


def test_calculated_total_abstains_when_tax_source_value_missing(client, auth_headers):
    lines = [
        "INVOICE",
        "Invoice No: CALC-2026-02",
        "Vendor: Calc Supplies",
        "Bill To: Example Corp",
        "Taxable Value: 1,000.00",
        "Currency: INR",
    ]
    doc_id = _upload(client, auth_headers, "calc-incomplete.pdf", create_pdf_bytes(lines))
    assert process_all() == 1

    total = _ask(client, auth_headers, "What is the total amount on this invoice?", doc_id)
    assert total["answer_status"] == "unavailable"
    assert total["answer"] == "Not provided in the source invoice."
    assert "1,180" not in total["answer"] and "1,000.00" != total["answer"]


# ---------------------------------------------------------------------------
# Sufficiency, abstention and cross-user isolation
# ---------------------------------------------------------------------------


def test_insufficient_evidence_abstains_without_citations(client, auth_headers, riverbend_doc):
    body = _ask(client, auth_headers, "What is the capital of France?", riverbend_doc["id"])
    assert body["abstained"] is True
    assert body["grounded"] is True
    assert body["citations"] == []
    assert body["facts"] == []
    assert body["answer_status"] == "insufficient_evidence"
    assert "couldn't find enough evidence" in body["answer"]
    assert "not generated by an external LLM" in body["disclaimer"]

    vague = _ask(client, auth_headers, "quantum chromodynamics quark gluon plasma", riverbend_doc["id"])
    assert vague["abstained"] is True
    assert vague["citations"] == []


def test_cross_user_isolation_for_ask_and_search(client, auth_headers, other_headers, riverbend_doc):
    doc_id = riverbend_doc["id"]

    other_ask = _ask(client, other_headers, "What is the total amount on this invoice?", doc_id)
    assert other_ask["abstained"] is True
    assert other_ask["citations"] == []
    assert "6,693.60" not in other_ask["answer"]

    other_general = _ask(client, other_headers, "What is the total amount?")
    assert other_general["abstained"] is True
    assert other_general["citations"] == []

    other_search = client.post("/api/search", headers=other_headers, json={"query": "RBM/2026/219 Riverbend"})
    assert other_search.status_code == 200
    assert other_search.json()["hits"] == []

    # Owner still retrieves the document.
    owner_search = client.post("/api/search", headers=auth_headers, json={"query": "RBM/2026/219 Riverbend"})
    assert owner_search.status_code == 200
    body = owner_search.json()
    assert body["mode"] == "local_lexical"
    assert body["hits"] and body["hits"][0]["document_id"] == doc_id
    assert "not semantic embeddings" in body["disclaimer"]


def test_document_selector_scopes_multi_document_workspace(client, auth_headers, riverbend_doc):
    name, data = _sample_invoice_bytes("Northstar")
    northstar_id = _upload(client, auth_headers, name, data)
    # Riverbend already used one job; process the newly queued document.
    process_all()

    riverbend_total = _ask(client, auth_headers, "What is the total amount on this invoice?", riverbend_doc["id"])
    northstar_total = _ask(client, auth_headers, "What is the total amount on this invoice?", northstar_id)
    assert riverbend_total["answer"] == "₹6,693.60"
    assert northstar_total["answer"] == "₹42,576.00"
    assert northstar_total["citations"][0]["document_id"] == northstar_id

    named = _ask(client, auth_headers, "What is the total amount on the Northstar invoice?")
    assert named["answer"] == "₹42,576.00"
    assert named["citations"][0]["document_id"] == northstar_id


# ---------------------------------------------------------------------------
# Local retrieval: BM25 + vector hybrid, neighbour expansion, line-safe chunking
# ---------------------------------------------------------------------------


def test_local_search_is_hybrid_lexical_and_handles_identifiers(client, auth_headers, riverbend_doc):
    resp = client.post(
        "/api/search",
        headers=auth_headers,
        json={"query": "Grand Total 6,693.60 RBM/2026/219", "document_id": riverbend_doc["id"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "local_lexical"
    assert "not semantic embeddings" in body["disclaimer"]
    assert body["hits"]
    top = body["hits"][0]
    assert top["document_id"] == riverbend_doc["id"]
    assert "6,693.60" in top["content"]
    assert body["hits"] == sorted(body["hits"], key=lambda h: h["score"], reverse=True)
    assert all(0.0 <= hit["score"] <= 1.0 for hit in body["hits"])


def test_neighbour_chunk_expansion_preserves_totals_across_chunks(client, auth_headers):
    from app.db.base import SessionLocal
    from app.db.models import User
    from app.services.retrieval import retrieve_passages

    filler = [
        f"Item {i:02d} workshop consumable supplies Qty {i} Rate 100.00 Total {i * 100:.2f}"
        for i in range(1, 37)
    ]
    lines = [
        "INVOICE",
        "Invoice No: LONG-2026-77",
        "Vendor: Long Invoice Supplies",
        "Bill To: Example Corp",
        *filler,
        "Taxable Value: 5,400.00",
        "CGST: 486.00",
        "SGST: 486.00",
        "Grand Total: 6,372.00",
    ]
    doc_id = _upload(client, auth_headers, "long-invoice.pdf", _create_long_pdf(lines))
    assert process_all() == 1

    with SessionLocal() as db:
        user = db.query(User).filter_by(email="alice@example.com").one()
        passages, mode = retrieve_passages(db, user.id, "Grand Total 6,372.00", document_id=doc_id, limit=3)
        from sqlalchemy import text as sql_text

        chunks = db.execute(
            sql_text("SELECT chunk_index, content FROM document_chunks WHERE document_id = :d ORDER BY chunk_index"),
            {"d": doc_id},
        ).fetchall()

    assert mode == "local_lexical"
    assert len(chunks) >= 2, "expected the long invoice page to span multiple chunks"
    top = passages[0]
    assert "Grand Total: 6,372.00" in top.content
    # Context is expanded with the overlapping neighbouring chunk, not truncated.
    assert top.expanded_content != top.content
    assert "Grand Total: 6,372.00" in top.expanded_content
    assert top.expanded_content.count("Grand Total: 6,372.00") == 1
    assert len(top.expanded_content) > 1200
    assert top.score >= 0.5
    assert top.exact_boost > 0


def test_chunking_keeps_table_rows_and_totals_on_line_boundaries():
    from app.services.chunking import chunk_pages

    rows = [f"Item {i:03d} — spare part assembly, HSN 998877, Qty {i} @ 1,234.56, total {i * 1234.56:,.2f}" for i in range(1, 41)]
    text = "\n".join(["TAX INVOICE", "Vendor: Boundary Supplies", *rows, "Taxable Value: 50,000.00", "Grand Total: 59,000.00"])
    chunks = chunk_pages([SimpleNamespace(page_number=1, text=text)], target_chars=1100, overlap_chars=160)
    assert len(chunks) >= 2
    original_lines = [" ".join(line.split()) for line in text.splitlines()]
    split_lines = [line for chunk in chunks for line in chunk.content.splitlines()]
    # No chunk ever cuts through a line, number or label.
    assert set(split_lines) <= set(original_lines)
    assert all(len(chunk.content) <= 1100 for chunk in chunks)
    # Totals stay together with their label at the end of the page.
    total_chunk = next(chunk for chunk in chunks if "Grand Total: 59,000.00" in chunk.content)
    assert "Taxable Value: 50,000.00" in total_chunk.content
    assert "Grand Total: 59,000.00" in total_chunk.content
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))


# ---------------------------------------------------------------------------
# Gemini QA (only external provider) and local fallback
# ---------------------------------------------------------------------------


def test_gemini_structured_answer_does_not_call_llm(client, auth_headers, riverbend_doc, monkeypatch):
    from app.services import answer as answer_service

    _enable_gemini(monkeypatch)

    def unexpected(*_a, **_kw):
        raise AssertionError("Structured answers must not call Gemini")

    monkeypatch.setattr(answer_service, "generate_json", unexpected)
    body = _ask(client, auth_headers, "What is the total amount on this invoice?", riverbend_doc["id"])
    assert body["answer"] == "₹6,693.60"
    assert body["mode"] == "local_structured"


def test_gemini_grounded_qa_uses_evidence_ids(client, auth_headers, riverbend_doc, monkeypatch):
    from app.services import answer as answer_service

    _enable_gemini(monkeypatch)
    calls = []

    def fake_generate_json(system_prompt, user_prompt):
        calls.append((system_prompt, user_prompt))
        assert "ONLY the supplied evidence blocks" in system_prompt
        assert "Evidence:" in user_prompt
        assert "[S1]" in user_prompt
        return json.dumps({"answer": "The invoice mentions LED Panel Light 24W on page 1.", "answered": True, "evidence_ids": ["S1"]})

    monkeypatch.setattr(answer_service, "generate_json", fake_generate_json)
    body = _ask(client, auth_headers, "Describe the LED Panel Light item listed in this invoice.", riverbend_doc["id"])
    assert calls, "expected Gemini QA to be called for a free-text question"
    assert body["mode"] == "gemini"
    assert body["answer_status"] == "answered"
    assert body["abstained"] is False
    assert body["citations"]
    assert body["citations"][0]["page_number"] == 1
    assert "Gemini" in body["disclaimer"]
    assert "LED Panel Light" in body["answer"]


def test_gemini_qa_abstention_is_respected(client, auth_headers, riverbend_doc, monkeypatch):
    from app.services import answer as answer_service

    _enable_gemini(monkeypatch)
    monkeypatch.setattr(
        answer_service,
        "generate_json",
        lambda *_a, **_kw: json.dumps({"answer": "Not in evidence", "answered": False, "evidence_ids": []}),
    )
    body = _ask(client, auth_headers, "Describe the LED Panel Light item listed in this invoice.", riverbend_doc["id"])
    assert body["abstained"] is True
    assert body["answer_status"] == "insufficient_evidence"
    assert body["citations"] == []
    assert body["mode"] == "gemini"


def test_gemini_unavailable_falls_back_to_labelled_local_answer(client, auth_headers, riverbend_doc, monkeypatch):
    from app.services import answer as answer_service

    _enable_gemini(monkeypatch)

    def failing(*_a, **_kw):
        raise RuntimeError("Gemini quota exhausted")

    monkeypatch.setattr(answer_service, "generate_json", failing)
    body = _ask(client, auth_headers, "Describe the LED Panel Light item listed in this invoice.", riverbend_doc["id"])
    assert body["mode"] == "local_extractive"
    assert body["abstained"] is False
    assert "not generated by an external LLM" in body["disclaimer"]
    assert "LED Panel Light 24W" in body["answer"]
    assert body["citations"][0]["document_name"] == riverbend_doc["name"]
    assert body["citations"][0]["page_number"] == 1


def test_local_mode_never_calls_external_provider_and_labels_fallback(client, auth_headers, riverbend_doc, monkeypatch):
    from app.services import answer as answer_service

    def unexpected(*_a, **_kw):
        raise AssertionError("Local mode must not call an external provider")

    monkeypatch.setattr(answer_service, "generate_json", unexpected)
    body = _ask(client, auth_headers, "Describe the Electrical installation service.", riverbend_doc["id"])
    assert body["mode"] == "local_extractive"
    assert body["abstained"] is False
    assert "not generated by an external LLM" in body["disclaimer"]
    assert "not semantic embeddings" in body["disclaimer"]
    assert "Electrical installation service" in body["answer"]
    assert len(body["answer"]) < 200


def test_local_extractive_answers_payment_terms_from_passage(client, auth_headers, riverbend_doc):
    body = _ask(client, auth_headers, "What are the payment terms?", riverbend_doc["id"])
    assert body["mode"] == "local_extractive"
    assert body["abstained"] is False
    assert "Payment Terms: 15 days" in body["answer"]
    assert body["citations"][0]["page_number"] == 1
    assert "not generated by an external LLM" in body["disclaimer"]


def test_local_extractive_answers_omit_unrelated_context(client, auth_headers):
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    assert process_all() == 1
    # Synthetic non-structured phrasing that still matches a line in the document.
    body = _ask(client, auth_headers, "Which items were purchased from Acme Supplies in January?", doc_id)
    if not body["abstained"]:
        assert "BILL TO" not in body["answer"]
        assert body["citations"]
        assert body["citations"][0]["document_name"] == "invoice.pdf"
    else:
        assert body["citations"] == []
