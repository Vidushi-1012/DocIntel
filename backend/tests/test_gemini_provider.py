import json
import os
import sqlite3
from pathlib import Path

import httpx
import pytest

from conftest import process_all, upload_pdf


ROOT = Path(__file__).resolve().parents[2]


def _response(json_body: dict, status_code: int = 200) -> httpx.Response:
    return httpx.Response(status_code, json=json_body)


def _gemini_ok(extraction: dict) -> httpx.Response:
    return _response({"candidates": [{"content": {"parts": [{"text": json.dumps(extraction)}]}, "finishReason": "STOP"}]})


def _sample_extraction() -> dict:
    return {
        "document_type": "invoice",
        "fields": {
            "invoice_number": {"value": "INV-2026-0042", "confidence": 0.98, "evidence_text": "Invoice Number: INV-2026-0042", "evidence_page": 1},
            "invoice_date": {"value": "2026-01-15", "confidence": 0.95, "evidence_text": "Invoice Date: 2026-01-15", "evidence_page": 1},
            "vendor_name": {"value": "Acme Supplies Ltd", "confidence": 0.97, "evidence_text": "Vendor: Acme Supplies Ltd", "evidence_page": 1},
            "total_amount": {"value": "330.00", "confidence": 0.96, "evidence_text": "Total Amount: 330.00", "evidence_page": 1},
            "line_items": {"value": ["Office chairs"], "confidence": 0.9, "evidence_text": "Description: Office chairs Qty 2 @ 150.00 300.00", "evidence_page": 1},
        },
    }


def _enable_gemini(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_provider", "auto")
    monkeypatch.setattr(settings, "gemini_api_key", "test-gemini-key")


def test_gemini_success_uses_pydantic_validation(client, auth_headers, monkeypatch):
    from app.services import gemini_client

    _enable_gemini(monkeypatch)
    calls = []

    def fake_post(url, *, headers, json, timeout):
        calls.append((url, headers, json))
        assert "generativelanguage.googleapis.com" in url
        assert headers["x-goog-api-key"] == "test-gemini-key"
        assert "test-gemini-key" not in url
        assert json["generationConfig"]["responseMimeType"] == "application/json"
        return _gemini_ok(_sample_extraction())

    monkeypatch.setattr(gemini_client.httpx, "post", fake_post)
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    assert process_all() == 1

    body = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    assert body["status"] == "review_required"
    assert body["ai_provider"] == "gemini"
    fields = {f["field_name"]: f for f in body["fields"]}
    assert fields["invoice_number"]["ai_value"] == "INV-2026-0042"
    assert fields["vendor_name"]["ai_value"] == "Acme Supplies Ltd"
    assert fields["invoice_number"]["confidence"] == 0.98
    assert fields["invoice_number"]["evidence_text"] == "Invoice Number: INV-2026-0042"
    assert fields["invoice_number"]["evidence_page"] == 1
    assert fields["customer_name"]["state"] == "missing"
    assert len(calls) == 1
    assert client.post("/api/search", headers=auth_headers, json={"query": "Acme Supplies"}).json()["mode"] == "local_lexical"


def test_gemini_quota_exhaustion_falls_back_to_local(client, auth_headers, monkeypatch):
    from app.services import gemini_client

    _enable_gemini(monkeypatch)
    monkeypatch.setattr(
        gemini_client.httpx,
        "post",
        lambda *a, **kw: _response(
            {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded for quota metric"}},
            429,
        ),
    )
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    assert process_all() == 1

    body = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    assert body["status"] == "review_required"
    assert body["ai_provider"] == "local_fallback"
    fields = {f["field_name"]: f for f in body["fields"]}
    assert fields["invoice_number"]["ai_value"] == "INV-2026-0042"
    assert fields["total_amount"]["ai_value"] == "330.00"
    assert fields["invoice_number"]["evidence_page"] == 1
    assert fields["invoice_number"]["confidence"] == 0.68


@pytest.mark.parametrize(
    "failure",
    [
        "connect_error",
        "server_error",
        "invalid_json",
        "invalid_pydantic",
    ],
)
def test_gemini_unavailable_or_invalid_output_falls_back_to_local(monkeypatch, failure):
    from app.services import ai_provider, gemini_client
    from app.services.pdf_service import PageContent

    _enable_gemini(monkeypatch)
    pages = [PageContent(page_number=1, text="INVOICE\nInvoice Number: INV-99\nTotal Amount: 100.00", extraction_method="embedded_text")]

    def fail(*_a, **_kw):
        if failure == "connect_error":
            raise httpx.ConnectError("network down")
        if failure == "server_error":
            return _response({"error": {"message": "internal error"}}, 503)
        if failure == "invalid_json":
            return _response(
                {"candidates": [{"content": {"parts": [{"text": "not json at all"}]}, "finishReason": "STOP"}]}
            )
        bad = _sample_extraction()
        bad["fields"]["total_amount"]["confidence"] = 5.0  # fails Pydantic ge/le validation
        return _gemini_ok(bad)

    monkeypatch.setattr(gemini_client.httpx, "post", fail)
    result = ai_provider.extract_structured(pages)
    assert result.provider == "local_fallback"
    assert result.fields["invoice_number"].value == "INV-99"


def test_missing_gemini_key_never_calls_external_api(client, auth_headers, monkeypatch):
    from app.core.config import settings
    from app.services import gemini_client

    monkeypatch.setattr(settings, "ai_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", None)

    def unexpected(*_a, **_kw):
        raise AssertionError("External API must not be called without GEMINI_API_KEY")

    monkeypatch.setattr(gemini_client.httpx, "post", unexpected)
    doc_id = upload_pdf(client, auth_headers).json()["document"]["id"]
    assert process_all() == 1
    body = client.get(f"/api/documents/{doc_id}", headers=auth_headers).json()
    assert body["status"] == "review_required"
    assert body["ai_provider"] == "local_fallback"
    assert client.get("/api/health").json()["ai_mode"] == "local_heuristic"


def test_local_embeddings_only():
    from app.services.embeddings import LocalLexicalEmbeddings, get_embedding_provider

    assert isinstance(get_embedding_provider(), LocalLexicalEmbeddings)


def _existing_invoice_files() -> dict[str, bytes]:
    db_path = ROOT / "backend" / "data" / "dev.db"
    if not db_path.exists():
        pytest.skip("Existing dev.db not present")
    con = sqlite3.connect(db_path)
    rows = con.execute("SELECT filename, storage_key FROM documents WHERE filename LIKE '0%' ORDER BY filename").fetchall()
    con.close()
    files_dir = ROOT / "backend" / "data" / "files"
    return {name: (files_dir / key).read_bytes() for name, key in rows if (files_dir / key).exists()}


def test_local_fallback_extracts_gst_invoice_fields():
    from app.services import ai_provider
    from app.services.pdf_service import extract_pages

    files = _existing_invoice_files()
    assert len(files) >= 3

    northstar = ai_provider._local_extract(extract_pages(files["01_Northstar_GST_Invoice_Interstate.pdf"], "application/pdf"))
    n = {k: v.value for k, v in northstar.fields.items()}
    assert northstar.provider == "local_fallback"
    assert n["vendor_name"] == "NORTHSTAR OFFICE SUPPLIES"
    assert n["customer_name"] == "BLUEPEAK CONSULTING LLP"
    assert n["invoice_number"] == "NS/2026-27/104"
    assert n["invoice_date"] == "18-Dec-2026"
    assert n["supplier_gstin"] == "07AABCN4821Q1Z5"
    assert n["customer_gstin"] == "09AAEFB1298L1Z2"
    assert n["taxable_value"] == "36,450.00"
    assert n["igst"] == "6,126.00"
    assert n["total_amount"] == "42,576.00"
    items = json.loads(n["line_items"])
    assert len(items) == 3
    assert "Laser Printer" in items[0] and "29,500.00" in items[0]
    assert ai_provider.evaluate_field("total_amount", n["total_amount"], 0.68, northstar.fields["total_amount"].evidence_text, n, "invoice").state != "inconsistent"

    greenleaf = ai_provider._local_extract(extract_pages(files["02_Greenleaf_Service_Invoice_Intrastate.pdf"], "application/pdf"))
    g = {k: v.value for k, v in greenleaf.fields.items()}
    assert g["vendor_name"] == "GREENLEAF DIGITAL SERVICES"
    assert g["customer_name"] == "ORBIT LEARNING CENTRE"
    assert g["invoice_number"] == "GDS/26-27/058"
    assert g["invoice_date"] == "22-Dec-2026"
    assert g["supplier_gstin"] == "09AAFCG7312D1Z8"
    assert g["customer_gstin"] == "09AABFO6214C1Z6"
    assert g["taxable_value"] == "15,100.00"
    assert g["cgst"] == "1,359.00"
    assert g["sgst"] == "1,359.00"
    assert g["igst"] is None
    assert g["total_amount"] == "17,818.00"
    assert len(json.loads(g["line_items"])) == 3

    riverbend = ai_provider._local_extract(extract_pages(files["03_Riverbend_Incomplete_Invoice.pdf"], "application/pdf"))
    r = {k: v.value for k, v in riverbend.fields.items()}
    assert r["vendor_name"] == "RIVERBEND FACILITY MART"
    assert r["customer_name"] == "SUNRISE RESIDENCY ASSOCIATION"
    assert r["invoice_number"] == "RBM/2026/219"
    assert r["invoice_date"] is None
    assert r["supplier_gstin"] is None
    assert r["customer_gstin"] is None
    assert r["taxable_value"] == "5,880.00"
    assert r["cgst"] == "406.80"
    assert r["sgst"] == "406.80"
    assert r["total_amount"] == "6,693.60"
    assert len(json.loads(r["line_items"])) == 2
    decision = ai_provider.evaluate_field("invoice_date", r["invoice_date"], None, None, r, "invoice")
    assert decision.state == "missing"


def test_local_fallback_label_matching_ignores_supplier_gstin_and_taxable_value():
    from app.services import ai_provider
    from app.services.pdf_service import PageContent

    text = "\n".join(
        [
            "TAX INVOICE",
            "NORTHSTAR OFFICE SUPPLIES",
            "Supplier GSTIN: 07AABCN4821Q1Z5",
            "Bill To: BLUEPEAK CONSULTING LLP",
            "Customer GSTIN: 09AAEFB1298L1Z2",
            "Invoice No: NS/2026-27/104",
            "Invoice Date: 18-Dec-2026",
            "Description: Office stationery Qty 30 @ 1,215.00 36,450.00",
            "Taxable Value: 36,450.00",
            "IGST @ 16.8%: 6,126.00",
            "Grand Total: 42,576.00",
        ]
    )
    result = ai_provider._local_extract([PageContent(page_number=1, text=text, extraction_method="embedded_text")])
    values = {k: v.value for k, v in result.fields.items()}
    assert result.provider == "local_fallback"
    assert values["vendor_name"] == "NORTHSTAR OFFICE SUPPLIES"
    assert values["customer_name"] == "BLUEPEAK CONSULTING LLP"
    assert values["invoice_number"] == "NS/2026-27/104"
    assert values["invoice_date"] == "18-Dec-2026"
    assert values["supplier_gstin"] == "07AABCN4821Q1Z5"
    assert values["customer_gstin"] == "09AAEFB1298L1Z2"
    assert values["taxable_value"] == "36,450.00"
    assert values["igst"] == "6,126.00"
    assert values["tax_amount"] == "6,126.00"
    assert values["total_amount"] == "42,576.00"
    assert values["cgst"] is None and values["sgst"] is None
    assert values["due_date"] is None and values["currency"] is None


@pytest.mark.skipif(os.environ.get("RUN_LIVE_GEMINI_TEST") != "1", reason="Set RUN_LIVE_GEMINI_TEST=1 to call the live Gemini API")
def test_live_gemini_extraction(monkeypatch):
    from app.core.config import settings
    from app.services import ai_provider
    from app.services.pdf_service import extract_pages

    monkeypatch.setattr(settings, "ai_provider", "auto")
    files = _existing_invoice_files()
    assert settings.has_gemini_key, "A real GEMINI_API_KEY is required for the live test"
    result = ai_provider.extract_structured(extract_pages(files["01_Northstar_GST_Invoice_Interstate.pdf"], "application/pdf"))
    assert result.provider == "gemini"
    assert result.fields["invoice_number"].value == "NS/2026-27/104"
    assert result.fields["total_amount"].value == "42,576.00"
