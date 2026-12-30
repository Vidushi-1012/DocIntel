from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import settings
from app.core.errors import AppError


router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)) -> dict:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise AppError(503, "DATABASE_UNAVAILABLE", "Database connection failed.") from exc
    return {
        "status": "ok",
        "app": settings.app_name,
        "auth_mode": settings.auth_mode,
        "database_mode": "postgresql" if settings.is_postgres else "sqlite_dev_fallback",
        "storage_backend": settings.active_storage_backend,
        "ai_mode": settings.active_ai_provider,
        "worker_enabled": settings.worker_enabled,
    }
