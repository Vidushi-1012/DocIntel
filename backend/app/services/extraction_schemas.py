import json
from typing import Literal

from pydantic import BaseModel, Field


DocumentType = Literal["invoice", "receipt", "general"]

FIELD_SPECS: dict[str, list[tuple[str, str, bool]]] = {
    "invoice": [
        ("invoice_number", "Invoice number", True),
        ("invoice_date", "Invoice date", True),
        ("vendor_name", "Supplier name", True),
        ("customer_name", "Customer name", False),
        ("supplier_gstin", "Supplier GSTIN", False),
        ("customer_gstin", "Customer GSTIN", False),
        ("taxable_value", "Taxable value", False),
        ("cgst", "CGST", False),
        ("sgst", "SGST", False),
        ("igst", "IGST", False),
        ("tax_amount", "Tax amount", False),
        ("total_amount", "Grand total", True),
        ("currency", "Currency", False),
        ("due_date", "Due date", False),
        ("line_items", "Line items", False),
    ],
    "receipt": [
        ("merchant", "Merchant", True),
        ("transaction_date", "Transaction date", True),
        ("amount", "Amount", True),
        ("tax", "Tax", False),
        ("payment_method", "Payment method", False),
        ("currency", "Currency", False),
    ],
    "general": [
        ("document_title", "Document title", True),
        ("organization", "Organization", False),
        ("important_dates", "Important dates", False),
        ("relevant_entities", "Relevant entities", False),
        ("key_information", "Key information", False),
    ],
}


class AIField(BaseModel):
    # Gemini may emit numeric JSON values for monetary fields; accept and normalize them.
    value: str | int | float | list | dict | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_text: str | None = None
    evidence_page: int | None = None


class AIExtraction(BaseModel):
    document_type: DocumentType
    fields: dict[str, AIField] = Field(default_factory=dict)


class ExtractedFieldValue(BaseModel):
    value: str | None = None
    confidence: float | None = None
    evidence_text: str | None = None
    evidence_page: int | None = None


class ExtractionResult(BaseModel):
    document_type: DocumentType
    provider: str
    fields: dict[str, ExtractedFieldValue]


def normalize_value(value: str | int | float | list | dict | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return f"{value:.2f}"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return json.dumps(value, ensure_ascii=False)


def display_value(value: str | None) -> str:
    if value is None:
        return "—"
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return "\n".join(str(item) for item in parsed)
        if isinstance(parsed, dict):
            return json.dumps(parsed, indent=2)
    except (ValueError, TypeError):
        pass
    return value
