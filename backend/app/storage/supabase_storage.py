import mimetypes
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.core.errors import AppError
from app.storage.base import StorageBackend, validate_storage_key


class SupabaseStorage(StorageBackend):
    """Private Supabase Storage accessed only from the backend."""

    def __init__(self, client: httpx.Client | None = None):
        if not settings.has_supabase_storage_config:
            raise AppError(
                503,
                "STORAGE_NOT_CONFIGURED",
                "Supabase Storage requires SUPABASE_URL and SUPABASE_SECRET_KEY.",
            )
        self.bucket = settings.supabase_storage_bucket
        self.base_url = settings.supabase_url.rstrip("/")
        self.client = client or httpx.Client(
            headers={
                "apikey": settings.supabase_secret_key,
                "Authorization": f"Bearer {settings.supabase_secret_key}",
            },
            timeout=30,
        )

    def _object_url(self, key: str, *, authenticated: bool = False) -> str:
        validate_storage_key(key)
        bucket = quote(self.bucket, safe="")
        object_key = quote(key, safe="._-/")
        route = "authenticated/" if authenticated else ""
        return f"{self.base_url}/storage/v1/object/{route}{bucket}/{object_key}"

    @staticmethod
    def _request_error(operation: str, response: httpx.Response) -> AppError:
        missing_object = False
        if response.status_code == 400:
            try:
                missing_object = (response.json().get("message") or "").lower() == "object not found"
            except (ValueError, AttributeError):
                pass
        if response.status_code == 404 or missing_object:
            return AppError(404, "FILE_MISSING", "Stored file could not be found.")
        if response.status_code == 409:
            return AppError(409, "STORAGE_OBJECT_EXISTS", "A stored file already exists at this key.")
        return AppError(
            503,
            "STORAGE_UNAVAILABLE",
            f"Supabase Storage {operation} failed (HTTP {response.status_code}).",
        )

    def _send(self, method: str, url: str, operation: str, **kwargs) -> httpx.Response:
        try:
            response = self.client.request(method, url, **kwargs)
        except (httpx.HTTPError, OSError) as exc:
            raise AppError(503, "STORAGE_UNAVAILABLE", "Supabase Storage could not be reached.") from exc
        if response.is_error:
            raise self._request_error(operation, response)
        return response

    def put(self, key: str, data: bytes) -> str:
        self._send(
            "POST",
            self._object_url(key),
            "upload",
            headers={
                "Content-Type": mimetypes.guess_type(key)[0] or "application/octet-stream",
                "x-upsert": "false",
            },
            content=data,
        )
        return key

    def get(self, key: str) -> bytes:
        response = self._send("GET", self._object_url(key, authenticated=True), "download")
        return response.content

    def delete(self, key: str) -> None:
        validate_storage_key(key)
        url = f"{self.base_url}/storage/v1/object/{quote(self.bucket, safe='')}"
        try:
            response = self.client.request("DELETE", url, json={"prefixes": [key]})
        except (httpx.HTTPError, OSError) as exc:
            raise AppError(503, "STORAGE_UNAVAILABLE", "Supabase Storage could not be reached.") from exc
        if response.status_code not in (200, 204, 404):
            raise self._request_error("delete", response)

    def exists(self, key: str) -> bool:
        try:
            validate_storage_key(key)
            url = f"{self.base_url}/storage/v1/object/info/{quote(self.bucket, safe='')}/{quote(key, safe='._-/')}"
            response = self.client.get(url)
        except (httpx.HTTPError, OSError) as exc:
            raise AppError(503, "STORAGE_UNAVAILABLE", "Supabase Storage could not be reached.") from exc
        missing_object = False
        if response.status_code == 400:
            try:
                missing_object = (response.json().get("message") or "").lower() == "object not found"
            except (ValueError, AttributeError):
                pass
        if response.status_code == 404 or missing_object:
            return False
        if response.is_error:
            raise self._request_error("check", response)
        return True
