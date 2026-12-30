"""Google Gemini API client — the only external AI provider.

All failures (unavailable key, quota exhaustion, network errors, invalid JSON)
raise GeminiError so the caller can transparently fall back to the local
PyMuPDF + RapidOCR pipeline. No other external AI provider is used.
"""

import logging
import re
import time

import httpx

from app.core.config import settings


logger = logging.getLogger(__name__)

GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
REQUEST_TIMEOUT_SECONDS = 45.0
QUOTA_MARKERS = (
    "quota",
    "rate_limit",
    "ratelimit",
    "rate limit",
    "resource_exhausted",
    "insufficient_quota",
    "too many requests",
)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class GeminiError(Exception):
    """Base error indicating Gemini could not produce a usable result."""


class GeminiQuotaExhaustedError(GeminiError):
    """Gemini rejected the request because of a quota or rate limit."""


def _classify_http_error(status_code: int, payload: dict) -> GeminiError:
    error = payload.get("error") or {}
    details = " ".join(str(part) for part in (error.get("details") or []))
    text = f"{error.get('status', '')} {error.get('message', '')} {details}".lower()
    quota_hit = status_code == 429 or any(marker in text for marker in QUOTA_MARKERS)
    message = str(error.get("message") or f"HTTP {status_code}")[:300]
    if quota_hit:
        return GeminiQuotaExhaustedError(f"Gemini quota exhausted: {message}")
    return GeminiError(f"Gemini request failed (HTTP {status_code}): {message}")


def extract_response_text(payload: dict) -> str:
    """Return the first text part from a Gemini generateContent response."""
    feedback = payload.get("promptFeedback") or {}
    if feedback.get("blockReason"):
        raise GeminiError(f"Gemini blocked the prompt: {feedback['blockReason']}")
    candidates = payload.get("candidates") or []
    if not candidates:
        raise GeminiError("Gemini returned no candidates.")
    candidate = candidates[0]
    finish_reason = candidate.get("finishReason")
    if finish_reason and finish_reason not in ("STOP", "MAX_TOKENS"):
        raise GeminiError(f"Gemini did not complete generation: {finish_reason}")
    parts = (candidate.get("content") or {}).get("parts") or []
    text = "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict)).strip()
    if not text:
        raise GeminiError("Gemini returned an empty response.")
    return _FENCE_RE.sub("", text).strip()


def generate_json(system_instruction: str, prompt: str) -> str:
    """Call Google Gemini with JSON output enabled and return the JSON text."""
    if not settings.has_gemini_key:
        raise GeminiError("GEMINI_API_KEY is not configured.")

    url = GEMINI_API_URL.format(model=settings.gemini_model)
    payload = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }
    headers = {"x-goog-api-key": settings.gemini_api_key or "", "Content-Type": "application/json"}
    for attempt in range(3):
        try:
            response = httpx.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT_SECONDS)
        except (httpx.HTTPError, OSError) as exc:
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
                continue
            raise GeminiError(f"Gemini request could not be completed: {type(exc).__name__}") from exc
        # Retry only transient server errors; quota/rate-limit errors fall back immediately.
        if 500 <= response.status_code < 600 and attempt < 2:
            time.sleep(0.4 * (attempt + 1))
            continue
        break

    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = {"error": {"message": response.text[:300]}}
        raise _classify_http_error(response.status_code, body)

    try:
        body = response.json()
    except ValueError as exc:
        raise GeminiError("Gemini returned a non-JSON response.") from exc
    return extract_response_text(body)
