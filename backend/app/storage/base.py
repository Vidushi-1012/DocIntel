from abc import ABC, abstractmethod
import re

from app.core.errors import AppError


MAX_STORAGE_KEY_LENGTH = 255
MAX_STORAGE_KEY_DEPTH = 3
SAFE_STORAGE_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_ID_SEGMENT = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def validate_storage_key(key: str) -> None:
    """Accept flat legacy keys and scoped `user_id/document_id/readable_name.ext` keys."""
    if not isinstance(key, str) or not key or len(key) > MAX_STORAGE_KEY_LENGTH:
        raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage key.")
    parts = key.split("/")
    if len(parts) > MAX_STORAGE_KEY_DEPTH:
        raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage key.")
    for part in parts:
        if not SAFE_STORAGE_SEGMENT.fullmatch(part) or part in (".", ".."):
            raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage key.")


def sanitize_storage_name(filename: str, extension: str = "") -> str:
    """Keep a readable, safe object name while retaining the original extension."""
    clean = re.sub(r"[^\w.\- ]+", "_", filename.replace("\\", "/").split("/")[-1], flags=re.UNICODE)
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    stem, ext = clean.rsplit(".", 1) if "." in clean else (clean, "")
    ext = "." + ext.lower() if ext else extension.lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    ext = re.sub(r"[^A-Za-z0-9._-]", "", ext)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
    safe_stem = re.sub(r"_+", "_", safe_stem).strip("._")
    if not safe_stem:
        safe_stem = "document"
    return f"{safe_stem}{ext}"


def build_storage_key(user_id: str, document_id: str, filename: str, extension: str = "") -> str:
    """Build a collision-safe storage key: `user_id/document_id/Sanitized_Original_Name.ext`.

    The unique document id guarantees isolation even when two users upload files with the
    same name. Existing documents keep their previously stored `storage_key` unchanged.
    """
    if not SAFE_ID_SEGMENT.fullmatch(user_id) or not SAFE_ID_SEGMENT.fullmatch(document_id):
        raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage identifier.")
    prefix = f"{user_id}/{document_id}/"
    max_name_length = MAX_STORAGE_KEY_LENGTH - len(prefix)
    object_name = sanitize_storage_name(filename, extension)
    if len(object_name) > max_name_length:
        stem, ext = object_name.rsplit(".", 1) if "." in object_name.rsplit("/", 1)[-1] else (object_name, "")
        ext_part = f".{ext}" if ext else ""
        stem_part = stem[: max_name_length - len(ext_part)].rstrip("._") or "document"
        object_name = f"{stem_part}{ext_part}"
    key = f"{prefix}{object_name}"
    validate_storage_key(key)
    return key


class StorageBackend(ABC):
    @abstractmethod
    def put(self, key: str, data: bytes) -> str: ...

    @abstractmethod
    def get(self, key: str) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...
