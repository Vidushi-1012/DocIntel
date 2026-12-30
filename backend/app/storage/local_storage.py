from pathlib import Path

from app.core.config import settings
from app.core.errors import AppError
from app.storage.base import StorageBackend, validate_storage_key


class LocalStorage(StorageBackend):
    """Private local storage. Keys are scoped readable names; no public URL is ever exposed."""

    def __init__(self, root: Path | None = None):
        self.root = (root or settings.resolved_storage_path()).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        validate_storage_key(key)
        path = (self.root / key).resolve()
        if path == self.root or self.root not in path.parents:
            raise AppError(400, "INVALID_STORAGE_KEY", "Storage key escapes the storage root.")
        return path

    def put(self, key: str, data: bytes) -> str:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        return key

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise AppError(404, "FILE_MISSING", "Stored file could not be found.")
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._path(key)
        if path.is_file():
            path.unlink()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()
