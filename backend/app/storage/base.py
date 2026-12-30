from abc import ABC, abstractmethod
import re

from app.core.errors import AppError


SAFE_STORAGE_KEY = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_storage_key(key: str) -> None:
    if not SAFE_STORAGE_KEY.fullmatch(key) or key in (".", ".."):
        raise AppError(400, "INVALID_STORAGE_KEY", "Invalid storage key.")


class StorageBackend(ABC):
    @abstractmethod
    def put(self, key: str, data: bytes) -> str: ...

    @abstractmethod
    def get(self, key: str) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...
