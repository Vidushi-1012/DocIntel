from functools import lru_cache

from app.core.config import settings
from app.storage.base import StorageBackend
from app.storage.local_storage import LocalStorage
from app.storage.s3_storage import S3Storage
from app.storage.supabase_storage import SupabaseStorage


@lru_cache
def get_storage() -> StorageBackend:
    if settings.active_storage_backend == "s3":
        return S3Storage()
    if settings.active_storage_backend == "supabase":
        return SupabaseStorage()
    return LocalStorage()
