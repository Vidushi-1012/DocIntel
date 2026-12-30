import json
import logging
import re
from dataclasses import dataclass

from app.core.config import settings
from app.core.errors import AppError
from app.services.extraction_schemas import (
    AIExtraction,
    DocumentType,
    FIELD_SPECS,
    ExtractionResult,
    ExtractedFieldValue,
    normalize_value,
)
from app.services.gemini_client import GeminiError, generate_json
from app.services.pdf_service import PageContent


logger = logging.getLogger(__name__)

MONEY_RE = re.compile(r"(?:(USD|EUR|GBP|INR|CAD|AUD|\$|€|£|₹)\s*)?(\d{1,3}(?:,\d{3})*(?:\.\d{2})|\d+\.\d{2})")
DATE_RE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"\d{1,2}[/-](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[/-]\d{2,4}|"
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
INVOICE_NO_RE = re.compile(r"(?:invoice|inv)\s*(?:no\.?|number|#|id)\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-/]{1,})", re.IGNORECASE)
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[0-9A-Z]\b")
CURRENCY_MAP = {"$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "USD": "USD", "EUR": "EUR", "GBP": "GBP", "INR": "INR"}
PLACEHOLDER_VALUES = {"not provided", "n/a", "na", "none", "nil", "-", "--", "tbd", "not available", "not entered", "unknown"}
HEADER_NOISE = {
    "tax invoice", "invoice", "original for recipient", "duplicate for transporter",
    "invoice details", "bill to", "bill from", "sold to", "declaration",
}


@dataclass
class FieldDecision:
    state: str
    validation_note: str | None


def parse_amount(value: str | None, *, last: bool = False) -> float | None:
    if value is None:
        return None
    matches = MONEY_RE.findall(value)
    if not matches:
        return None
    chosen = matches[-1] if last else matches[0]
    number = chosen[1] if isinstance(chosen, tuple) else chosen
    try:
        return float(number.replace(",", ""))
    except ValueError:
        return None


def evaluate_field(
    name: str,
    value: str | None,
    confidence: float | None,
    evidence_text: str | None,
    fields: dict[str, str | None],
    doc_type: str,
) -> FieldDecision:
    if value is None:
        required = any(spec[0] == name and spec[2] for spec in FIELD_SPECS.get(doc_type, []))
        return FieldDecision("missing", "Required value not found in the document." if required else "Not found in the document.")

    notes: list[str] = []
    if doc_type == "invoice":
        total = parse_amount(fields.get("total_amount"))
        tax = parse_amount(fields.get("tax_amount"))
        if name == "tax_amount" and total is not None and tax is not None and tax > total:
            return FieldDecision("inconsistent", "Tax amount exceeds the total amount.")
        if name == "total_amount" and total is not None and tax is not None and tax > total:
            return FieldDecision("inconsistent", "Total amount is smaller than the tax amount.")
        if name == "total_amount":
            items = fields.get("line_items")
            if items:
                try:
                    parsed = json.loads(items)
                    if isinstance(parsed, list):
                        # Line items may be pre-tax or tax-inclusive; accept either.
                        amounts = [parse_amount(str(item), last=True) for item in parsed]
                        amounts = [a for a in amounts if a is not None]
                        if amounts and total is not None:
                            subtotal = sum(amounts)
                            targets = [total] + ([total - tax] if tax is not None else [])
                            if not any(
                                abs(subtotal - target) / max(subtotal, abs(target), 1.0) <= 0.02
                                for target in targets
                            ):
                                return FieldDecision("inconsistent", f"Line items sum ({subtotal:.2f}) differs from total ({total:.2f}).")
                except (ValueError, TypeError):
                    pass

    if confidence is not None and confidence < 0.8:
        notes.append("Low extraction confidence.")
    if not evidence_text or not evidence_text.strip():
        notes.append("No source evidence located.")
    if notes:
        return FieldDecision("uncertain", " ".join(notes))
    return FieldDecision("extracted", None)


def _build_prompt(pages: list[PageContent]) -> str:
    # Keep prompt within a practical context window while preserving page numbers.
    sections = []
    budget = 55000
    for page in pages:
        text = (page.text or "").strip()
        if not text:
            continue
        chunk = text[: max(0, budget - sum(len(s) for s in sections))]
        if not chunk:
            break
        sections.append(f"--- PAGE {page.page_number} ---\n{chunk}")
    return "\n\n".join(sections)


GEMINI_SYSTEM = (
    "You are a precise document information extraction engine. "
    "Classify the document as exactly one of: invoice, receipt, general. "
    "Return ONLY a JSON object matching this schema:\n"
    "{\n"
    '  "document_type": "invoice" | "receipt" | "general",\n'
    '  "fields": {\n'
    '    "<field_name>": {\n'
    '      "value": string | array | object | null,\n'
    '      "confidence": number between 0 and 1,\n'
    '      "evidence_text": exact supporting substring from the document or null,\n'
    '      "evidence_page": integer page number or null\n'
    "    }\n"
    "  }\n"
    "}\n"
    "Use these field names:\n"
    "- invoice: invoice_number, invoice_date, vendor_name (supplier/seller), customer_name (bill to), "
    "supplier_gstin, customer_gstin, taxable_value, cgst, sgst, igst, tax_amount, total_amount (grand total), "
    "currency, due_date, line_items (array of strings)\n"
    "- receipt: merchant, transaction_date, amount, tax, payment_method, currency\n"
    "- general: document_title, organization, important_dates (array), relevant_entities (array), key_information\n"
    "CRITICAL RULES: Never invent or guess missing values. Use null when a value is not explicitly present. "
    "Blank labels and placeholders such as 'NOT PROVIDED', 'N/A', '-' must be treated as missing (null). "
    "OCR may render a currency symbol as 'I' before numbers (e.g. 'I36,450.00'); return only the numeric value as a string (e.g. '36,450.00'), not a JSON number. "
    "Keep GSTINs, invoice numbers and dates exactly as printed. "
    "evidence_text must be copied verbatim from the specified page. "
    "confidence must reflect how clearly the value is supported (use <= 0.75 when uncertain)."
)


def _gemini_extract(pages: list[PageContent]) -> ExtractionResult:
    prompt = _build_prompt(pages)
    if not prompt.strip():
        raise AppError(422, "NO_TEXT_EXTRACTED", "No readable text could be extracted from this document.")

    raw = generate_json(GEMINI_SYSTEM, prompt)
    parsed = AIExtraction.model_validate_json(raw)
    fields: dict[str, ExtractedFieldValue] = {}
    valid_pages = {page.page_number for page in pages}
    for name, _label, _required in FIELD_SPECS[parsed.document_type]:
        item = parsed.fields.get(name)
        evidence_page = item.evidence_page if item else None
        if evidence_page is not None and evidence_page not in valid_pages:
            evidence_page = None
        fields[name] = ExtractedFieldValue(
            value=normalize_value(item.value) if item else None,
            confidence=item.confidence if item else None,
            evidence_text=item.evidence_text if item else None,
            evidence_page=evidence_page,
        )
    return ExtractionResult(document_type=parsed.document_type, provider="gemini", fields=fields)


@dataclass
class _Line:
    page: int
    text: str


def _lines(pages: list[PageContent]) -> list[_Line]:
    out: list[_Line] = []
    for page in pages:
        for raw in (page.text or "").splitlines():
            line = raw.strip()
            if line:
                out.append(_Line(page.page_number, line))
    return out


def _is_placeholder(value: str | None) -> bool:
    return not value or value.strip().lower().strip(":. -") in PLACEHOLDER_VALUES


def _find_first(lines: list[_Line], pattern: re.Pattern, group: int = 1) -> tuple[str | None, str | None, int | None]:
    for line in lines:
        match = pattern.search(line.text)
        if match:
            try:
                value = match.group(group).strip()
            except IndexError:
                value = match.group(0).strip()
            if not _is_placeholder(value):
                return value, line.text[:300], line.page
    return None, None, None


def _label_remainder(line_text: str, label: str) -> tuple[bool, str]:
    """Return (matched, value_text) when `line_text` is a label line for `label`.

    A label at the start of the line is only treated as that label when the text
    between it and the separator is empty or a rate/percentage marker such as
    ``@ 16.8%``. This stops "Supplier GSTIN: ..." from being read as a supplier
    name and "Taxable Value: ..." from being read as a tax amount.
    """
    stripped = line_text.strip()
    low = stripped.lower()
    lab = label.lower()
    if low == lab:
        return True, ""
    if low.startswith(lab):
        remainder = stripped[len(lab):]
        if remainder and not remainder[0].isspace() and remainder[0] not in ":@-":
            return False, ""
        sep = re.search(r"[:\-]", remainder)
        if sep:
            between = remainder[: sep.start()]
            if re.fullmatch(r"[\s@%().,0-9]*", between):
                return True, remainder[sep.end():].strip()
            return False, ""
        if not remainder.strip():
            return True, ""
        return False, ""
    match = re.search(rf"\b{re.escape(lab)}\s*[:\-]\s*", line_text, flags=re.IGNORECASE)
    if match:
        return True, line_text[match.end():].strip()
    return False, ""


def _find_after_label(lines: list[_Line], labels: tuple[str, ...], value_pattern: re.Pattern | None = None) -> tuple[str | None, str | None, int | None]:
    for idx, line in enumerate(lines):
        for label in labels:
            matched, rest = _label_remainder(line.text, label)
            if not matched:
                continue
            if not rest and idx + 1 < len(lines) and len(lines[idx + 1].text) < 120:
                nxt = lines[idx + 1]
                candidate = nxt.text[:200]
                if _is_placeholder(candidate):
                    continue
                if value_pattern:
                    match = value_pattern.search(candidate)
                    if match:
                        return match.group(0).strip(), line.text[:300], nxt.page
                    continue
                return candidate, line.text[:300], nxt.page
            if not rest or _is_placeholder(rest):
                continue
            if value_pattern:
                match = value_pattern.search(rest)
                if match:
                    return match.group(0).strip(), line.text[:300], line.page
                continue
            return rest[:200], line.text[:300], line.page
    return None, None, None


def _supplier_name(lines: list[_Line]) -> tuple[str | None, str | None, int | None]:
    found = _find_after_label(lines, ("vendor", "supplier", "from", "issued by"))
    if found[0]:
        return found
    for line in lines[:20]:
        text = line.text.strip()
        if text.lower() in HEADER_NOISE or len(text) < 3:
            continue
        if re.match(r"^(invoice no|invoice date|gstin|place of supply|phone|email|payment terms|currency|date)\b", text, re.IGNORECASE):
            continue
        if re.search(r"[A-Za-z]{3,}", text):
            return text[:120], text[:300], line.page
    return None, None, None


def _gstins(lines: list[_Line]) -> tuple[tuple[str | None, str | None, int | None], tuple[str | None, str | None, int | None]]:
    bill_to_idx = next(
        (i for i, line in enumerate(lines) if re.search(r"\b(bill to|sold to|ship to|customer)\b", line.text, re.IGNORECASE)),
        len(lines),
    )

    def find_in(subset: list[_Line]) -> tuple[str | None, str | None, int | None]:
        for line in subset:
            match = GSTIN_RE.search(line.text)
            if match:
                return match.group(0), line.text[:300], line.page
        return None, None, None

    supplier = find_in(lines[:bill_to_idx])
    customer = find_in(lines[bill_to_idx:])
    if not supplier[0] and not customer[0]:
        found = [(m.group(0), line.text[:300], line.page) for line in lines for m in GSTIN_RE.finditer(line.text)]
        supplier = found[0] if found else (None, None, None)
        customer = found[1] if len(found) > 1 else (None, None, None)
    return supplier, customer


def _table_line_items(lines: list[_Line]) -> tuple[str | None, str | None, int | None]:
    """Parse columnar GST invoice item tables where each item spans 8 lines."""
    header_idx = next(
        (
            i for i, line in enumerate(lines)
            if "item / description" in line.text.lower()
            or ("description" in line.text.lower() and "qty" in line.text.lower())
        ),
        None,
    )
    if header_idx is None:
        return None, None, None
    end_idx = next(
        (i for i in range(header_idx + 1, len(lines)) if re.match(r"^(taxable value|grand total|subtotal)\b", lines[i].text, re.IGNORECASE)),
        len(lines),
    )
    body = lines[header_idx + 1:end_idx]
    items: list[str] = []
    idx = 0
    while idx + 7 < len(body):
        chunk = body[idx:idx + 8]
        desc, hsn, qty, rate, taxable, gst_pct, gst, total = [c.text for c in chunk]
        rate_m, taxable_m, gst_m, total_m = (MONEY_RE.search(v) for v in (rate, taxable, gst, total))
        if (
            re.fullmatch(r"\d{4,8}", hsn)
            and re.fullmatch(r"\d+(?:\.\d+)?", qty)
            and rate_m and taxable_m and gst_m and total_m
            and re.fullmatch(r"\d+(?:\.\d+)?%", gst_pct)
        ):
            items.append(
                f"{desc} | HSN {hsn} | Qty {qty} | Rate {rate_m.group(0)} | "
                f"Taxable {taxable_m.group(0)} | GST {gst_pct} | Total {total_m.group(0)}"
            )
            idx += 8
        else:
            idx += 1
    if not items:
        return None, None, None
    return json.dumps(items, ensure_ascii=False), body[0].text[:300], body[0].page


def _local_extract(pages: list[PageContent]) -> ExtractionResult:
    lines = _lines(pages)
    all_text = "\n".join(line.text for line in lines)
    low = all_text.lower()
    if not lines:
        raise AppError(422, "NO_TEXT_EXTRACTED", "No readable text could be extracted from this document.")

    if "invoice" in low:
        doc_type: DocumentType = "invoice"
    elif "receipt" in low or "payment method" in low or "thank you for your purchase" in low:
        doc_type = "receipt"
    else:
        doc_type = "general"

    fields: dict[str, ExtractedFieldValue] = {}
    conf = 0.68  # deterministic heuristic: deliberately below auto-verify threshold

    def put(name: str, value: str | None, evidence: str | None, page: int | None, c: float = conf):
        if _is_placeholder(value):
            value = None
        fields[name] = ExtractedFieldValue(value=value, confidence=c if value else None, evidence_text=evidence, evidence_page=page)

    if doc_type == "invoice":
        num, ev, pg = _find_first(lines, INVOICE_NO_RE, 1)
        put("invoice_number", num, ev, pg)
        date, ev, pg = _find_after_label(lines, ("invoice date", "date of issue", "issue date", "date"), DATE_RE)
        put("invoice_date", date, ev, pg)
        vendor, ev, pg = _supplier_name(lines)
        put("vendor_name", vendor, ev, pg)
        customer, ev, pg = _find_after_label(lines, ("bill to", "customer", "client", "sold to"))
        put("customer_name", customer, ev, pg)
        sup_gstin, cust_gstin = _gstins(lines)
        put("supplier_gstin", *sup_gstin)
        put("customer_gstin", *cust_gstin)
        taxable, ev, pg = _find_after_label(lines, ("taxable value", "taxable amount", "subtotal"), MONEY_RE)
        put("taxable_value", taxable, ev, pg)
        cgst, ev, pg = _find_after_label(lines, ("cgst", "central gst"), MONEY_RE)
        put("cgst", cgst, ev, pg)
        sgst, ev, pg = _find_after_label(lines, ("sgst", "state gst"), MONEY_RE)
        put("sgst", sgst, ev, pg)
        igst, ev, pg = _find_after_label(lines, ("igst", "integrated gst"), MONEY_RE)
        put("igst", igst, ev, pg)
        total, ev, pg = _find_after_label(lines, ("grand total", "total amount", "amount due", "total"), MONEY_RE)
        put("total_amount", total, ev, pg)
        tax, ev, pg = _find_after_label(lines, ("tax amount", "sales tax", "vat", "gst", "tax"), MONEY_RE)
        put("tax_amount", tax, ev, pg)
        if fields["tax_amount"].value is None:
            components = [parse_amount(fields[n].value) for n in ("cgst", "sgst", "igst")]
            if any(c is not None for c in components):
                evidence_field = next((fields[n] for n in ("cgst", "sgst", "igst") if fields[n].evidence_text), None)
                fields["tax_amount"] = ExtractedFieldValue(
                    value=f"{sum(c for c in components if c is not None):,.2f}",
                    confidence=conf,
                    evidence_text=evidence_field.evidence_text if evidence_field else None,
                    evidence_page=evidence_field.evidence_page if evidence_field else None,
                )
        due, ev, pg = _find_after_label(lines, ("due date", "payment due", "pay by"), DATE_RE)
        put("due_date", due, ev, pg)
        currency_match = re.search(r"\b(USD|EUR|GBP|INR|CAD|AUD)\b|([$€£₹])", all_text)
        currency = None
        if currency_match:
            currency = CURRENCY_MAP.get(currency_match.group(1) or currency_match.group(2))
        put("currency", currency, currency_match.group(0) if currency_match else None, lines[0].page)
        items_json, items_ev, items_pg = _table_line_items(lines)
        if not items_json:
            item_lines = [
                line.text[:200] for line in lines
                if MONEY_RE.search(line.text) and re.search(r"\b\d+\s*(?:x|@|\*)\b|\bqty\b|\bquantity\b", line.text, re.IGNORECASE)
            ]
            if item_lines:
                items_json = json.dumps(item_lines[:25], ensure_ascii=False)
                items_ev, items_pg = item_lines[0], lines[0].page
        put("line_items", items_json, items_ev, items_pg)

    elif doc_type == "receipt":
        merchant, ev, pg = _find_after_label(lines, ("merchant", "store", "vendor"))
        if not merchant:
            merchant, ev, pg = lines[0].text[:120], lines[0].text[:300], lines[0].page
        put("merchant", merchant, ev, pg)
        date, ev, pg = _find_first(lines, DATE_RE, 0)
        put("transaction_date", date, ev, pg)
        amount, ev, pg = _find_after_label(lines, ("total", "amount paid", "amount due", "grand total"), MONEY_RE)
        put("amount", amount, ev, pg)
        tax, ev, pg = _find_after_label(lines, ("tax", "vat", "gst"), MONEY_RE)
        put("tax", tax, ev, pg)
        method, ev, pg = _find_after_label(lines, ("payment method", "paid by", "payment"), re.compile(r"cash|card|visa|mastercard|amex|upi|paypal|debit|credit", re.IGNORECASE))
        put("payment_method", method, ev, pg)
        cm = re.search(r"\b(USD|EUR|GBP|INR|CAD|AUD)\b|([$€£₹])", all_text)
        put("currency", CURRENCY_MAP.get(cm.group(1) or cm.group(2)) if cm else None, cm.group(0) if cm else None, lines[0].page)

    else:
        title = lines[0].text[:180]
        put("document_title", title, lines[0].text[:300], lines[0].page)
        org_match = next((l for l in lines if re.search(r"\b(inc|llc|ltd|limited|corp|corporation|foundation|university|institute|gmbh)\b", l.text, re.IGNORECASE)), None)
        put("organization", org_match.text[:160] if org_match else None, org_match.text[:300] if org_match else None, org_match.page if org_match else None)
        dates = list(dict.fromkeys(m.group(0) for l in lines for m in DATE_RE.finditer(l.text)))[:10]
        first_date_line = next((l for l in lines if DATE_RE.search(l.text)), None)
        put("important_dates", json.dumps(dates, ensure_ascii=False) if dates else None,
            first_date_line.text[:300] if first_date_line else None, first_date_line.page if first_date_line else None)
        entities = list(dict.fromkeys(
            phrase for l in lines for phrase in re.findall(r"\b[A-Z][A-Za-z&.]{2,}(?:\s+[A-Z][A-Za-z&.]{2,}){0,2}\b", l.text)
            if phrase.lower() not in ("the", "and", "for", "page")
        ))[:15]
        put("relevant_entities", json.dumps(entities, ensure_ascii=False) if entities else None,
            lines[0].text[:300], lines[0].page)
        key_info = " ".join(l.text for l in lines[:8])[:600]
        put("key_information", key_info, lines[0].text[:300], lines[0].page)

    return ExtractionResult(document_type=doc_type, provider="local_fallback", fields=fields)


def extract_structured(pages: list[PageContent]) -> ExtractionResult:
    """Use Google Gemini exclusively; fall back to the local pipeline on any failure."""
    if settings.active_ai_provider == "gemini":
        try:
            return _gemini_extract(pages)
        except GeminiError as exc:
            logger.warning("gemini_fallback_to_local", extra={"reason": type(exc).__name__, "detail": str(exc)[:200]})
        except Exception as exc:
            logger.warning("gemini_invalid_output_fallback_to_local", extra={"reason": type(exc).__name__})
    return _local_extract(pages)
