from dataclasses import dataclass
from functools import lru_cache
import logging

import fitz
import numpy as np

from app.core.errors import AppError
from app.services.file_validation import MAX_PAGES


logger = logging.getLogger(__name__)
MIN_EMBEDDED_TEXT_CHARS = 40


class ProcessingStageError(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage
        self.message = message


@dataclass
class PageContent:
    page_number: int
    text: str
    extraction_method: str
    ocr_confidence: float | None = None


@lru_cache(maxsize=1)
def _get_ocr_engine():
    try:
        from rapidocr import RapidOCR
    except ImportError as exc:
        raise ProcessingStageError("ocr", "RapidOCR is not installed. Install backend/requirements.txt.") from exc
    try:
        return RapidOCR()
    except Exception as exc:
        raise ProcessingStageError("ocr", f"OCR engine failed to initialize: {exc}") from exc


def _parse_ocr_result(result) -> tuple[str, float | None]:
    txts, scores = None, None
    if hasattr(result, "txts"):
        txts, scores = result.txts, getattr(result, "scores", None)
    elif isinstance(result, dict):
        txts, scores = result.get("txts") or result.get("texts"), result.get("scores")
    elif isinstance(result, (tuple, list)) and result:
        first = result[0]
        if isinstance(first, (list, tuple)) and first and isinstance(first[0], (list, tuple)):
            items = first
        else:
            items = result
        txts = [item[1] for item in items if len(item) >= 2]
        scores = [item[2] for item in items if len(item) >= 3]

    if txts is None:
        raise ProcessingStageError("ocr", "Unexpected OCR engine output format.")
    text = "\n".join(str(t).strip() for t in txts if t and str(t).strip())
    confidence = None
    if scores:
        numeric = [float(s) for s in scores if s is not None]
        if numeric:
            confidence = round(sum(numeric) / len(numeric), 4)
    return text, confidence


def run_ocr(image: np.ndarray) -> tuple[str, float | None]:
    try:
        raw = _get_ocr_engine()(image)
    except ProcessingStageError:
        raise
    except Exception as exc:
        raise ProcessingStageError("ocr", f"OCR inference failed: {exc}") from exc
    return _parse_ocr_result(raw)


def _pixmap_to_array(pix: fitz.Pixmap) -> np.ndarray:
    if pix.n - pix.alpha >= 4:
        pix = fitz.Pixmap(fitz.csRGB, pix)
    arr = np.frombuffer(pix.samples, dtype=np.uint8)
    return arr.reshape(pix.height, pix.width, pix.n - pix.alpha)


def _array_to_png_bytes(arr: np.ndarray) -> bytes:
    from PIL import Image
    import io

    buf = io.BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def extract_pages(data: bytes, content_type: str) -> list[PageContent]:
    if content_type == "application/pdf":
        return _extract_pdf(data)
    if content_type in ("image/jpeg", "image/png"):
        import io
        from PIL import Image

        try:
            image = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
        except Exception as exc:
            raise ProcessingStageError("ocr", f"Could not decode image: {exc}") from exc
        text, confidence = run_ocr(image)
        return [PageContent(page_number=1, text=text, extraction_method="ocr", ocr_confidence=confidence)]
    raise ProcessingStageError("extract_text", f"Unsupported content type for text extraction: {content_type}")


def _extract_pdf(data: bytes) -> list[PageContent]:
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ProcessingStageError("extract_text", f"Could not open PDF: {exc}") from exc

    if doc.page_count > MAX_PAGES:
        doc.close()
        raise ProcessingStageError("extract_text", f"PDF exceeds the {MAX_PAGES}-page limit.")

    pages: list[PageContent] = []
    try:
        for index in range(doc.page_count):
            page = doc.load_page(index)
            text = (page.get_text("text") or "").strip()
            if len(text) >= MIN_EMBEDDED_TEXT_CHARS:
                pages.append(PageContent(index + 1, text, "embedded_text", None))
                continue
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            arr = _pixmap_to_array(pix)
            ocr_text, confidence = run_ocr(arr)
            combined = (text + "\n" + ocr_text).strip() if text else ocr_text
            pages.append(PageContent(index + 1, combined, "ocr", confidence))
    finally:
        doc.close()
    return pages


def render_page_png(data: bytes, page_number: int) -> bytes | None:
    """Render a PDF page for preview (images return None; frontend uses the download endpoint)."""
    if not data.startswith(b"%PDF-"):
        return None
    try:
        doc = fitz.open(stream=data, filetype="pdf")
        try:
            if page_number < 1 or page_number > doc.page_count:
                return None
            pix = doc.load_page(page_number - 1).get_pixmap(matrix=fitz.Matrix(1.2, 1.2), alpha=False)
            arr = _pixmap_to_array(pix)
            return _array_to_png_bytes(arr)
        finally:
            doc.close()
    except Exception as exc:
        logger.warning("page_preview_failed", exc_info=exc)
        return None
