import re
from dataclasses import dataclass

from app.core.config import settings
from app.core.errors import AppError


ALLOWED_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

MAX_PAGES = 100


@dataclass
class ValidatedUpload:
    filename: str
    extension: str
    content_type: str
    data: bytes


def sanitize_filename(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r"[^\w.\- ]+", "_", base, flags=re.UNICODE)
    base = re.sub(r"\s+", " ", base).strip(" .")
    if not base:
        raise AppError(400, "INVALID_FILENAME", "Filename is empty or invalid.")
    if len(base) <= 180:
        return base
    stem, ext = base.rsplit(".", 1) if "." in base else (base, "")
    suffix = f".{ext}" if ext else ""
    return stem[: 180 - len(suffix)].rstrip(" .") + suffix


def validate_upload(filename: str, content_type: str | None, data: bytes) -> ValidatedUpload:
    if not data:
        raise AppError(400, "EMPTY_FILE", "The uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        limit_mb = settings.max_upload_bytes / (1024 * 1024)
        raise AppError(413, "FILE_TOO_LARGE", f"File exceeds the {limit_mb:.1f} MB upload limit.")

    clean_name = sanitize_filename(filename)
    ext = "." + clean_name.rsplit(".", 1)[-1].lower() if "." in clean_name else ""
    if ext not in ALLOWED_TYPES:
        raise AppError(415, "UNSUPPORTED_FILE_TYPE", "Only PDF, JPG/JPEG and PNG files are supported.")

    if data.startswith(b"%PDF-"):
        detected = ".pdf"
    elif data.startswith(b"\xff\xd8\xff"):
        detected = ".jpg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        detected = ".png"
    else:
        detected = None

    if detected is None:
        raise AppError(415, "INVALID_FILE_CONTENT", "File content does not match a supported PDF, JPG or PNG format.")
    if detected != ext:
        raise AppError(415, "CONTENT_TYPE_MISMATCH", "File extension does not match the actual file content.")

    return ValidatedUpload(
        filename=clean_name,
        extension=ext,
        content_type=ALLOWED_TYPES[ext],
        data=data,
    )
