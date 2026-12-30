from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent
ENV_FILE = ROOT_DIR / ".env"


PLACEHOLDERS = {
    "",
    "replace-with-gemini-api-key",
    "replace-with-a-long-random-local-secret",
    "replace-with-supabase-anon-key",
    "replace-with-supabase-jwt-secret",
    "replace-with-supabase-service-role-key",
    "replace-with-private-bucket-name",
    "https://<project-ref>.supabase.co",
}


def is_real_secret(value: str | None) -> bool:
    return bool(value) and value.strip() not in PLACEHOLDERS


def _legacy_env_file_gemini_key() -> str | None:
    """Recover a Gemini key from a non-standard line in an existing .env.

    This keeps legacy .env files working without editing them. It only looks for
    a line whose variable name contains GEMINI and ignores all other keys.
    """
    if not ENV_FILE.exists():
        return None
    try:
        lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        name, sep, value = line.partition("=")
        if not sep or name.lstrip().startswith("#"):
            continue
        if "GEMINI" in name.upper():
            candidate = value.strip().strip('"').strip("'")
            if is_real_secret(candidate):
                return candidate
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Document Intelligence Platform"
    app_env: Literal["development", "testing", "production"] = "development"
    app_cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    database_url: str = "sqlite:///./backend/data/dev.db"

    auth_mode: Literal["local", "supabase"] = "local"
    # Existing deployments created accounts in the local users table with PBKDF2
    # hashes. Opt in explicitly to keep local auth enabled in production.
    allow_local_auth_in_production: bool = False
    local_jwt_secret: str = "dev-only-change-me-in-env"
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_jwt_secret: str | None = None

    storage_backend: Literal["local", "s3", "supabase"] = "local"
    local_storage_path: str = "./backend/data/files"
    aws_s3_bucket: str | None = None
    aws_region: str = "us-east-1"
    supabase_secret_key: str | None = None
    supabase_storage_bucket: str = "invoice-documents"

    ai_provider: Literal["auto", "gemini", "local_heuristic"] = "auto"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    # Deprecated: retained only so existing .env files load cleanly. Never used for AI calls.
    openai_api_key: str | None = None
    embedding_dim: int = Field(default=1536, ge=64, le=4096)

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy_ai_provider(cls, data: object) -> object:
        # Older deployments used AI_PROVIDER=openai; map it to the sole external provider.
        if isinstance(data, dict) and isinstance(data.get("ai_provider"), str):
            if data["ai_provider"].strip().lower() == "openai":
                data = {**data, "ai_provider": "gemini"}
        return data

    worker_poll_seconds: float = Field(default=2.0, ge=0.2, le=60.0)
    worker_max_attempts: int = Field(default=3, ge=1, le=10)
    worker_enabled: bool = True

    max_upload_bytes: int = Field(default=20 * 1024 * 1024, ge=1024)

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.app_cors_origins.split(",") if o.strip()]

    def validate_production(self) -> None:
        """Fail fast if a production deployment could persist to SQLite/local disk."""
        if self.app_env != "production":
            return
        if not self.is_postgres:
            raise RuntimeError("APP_ENV=production requires a PostgreSQL DATABASE_URL (Supabase); SQLite is development-only.")
        if self.active_storage_backend != "supabase" or not self.has_supabase_storage_config:
            raise RuntimeError("APP_ENV=production requires STORAGE_BACKEND=supabase with SUPABASE_URL and SUPABASE_SECRET_KEY; local disk or S3 storage is not allowed.")
        if self.auth_mode == "local" and not self.allow_local_auth_in_production:
            raise RuntimeError(
                "APP_ENV=production requires AUTH_MODE=supabase. "
                "Set ALLOW_LOCAL_AUTH_IN_PRODUCTION=true only to keep existing local-hashed accounts working."
            )
        if self.auth_mode == "supabase" and not self.has_supabase_jwt_secret:
            raise RuntimeError("APP_ENV=production with AUTH_MODE=supabase requires SUPABASE_JWT_SECRET.")
        if "*" in self.cors_origins:
            raise RuntimeError("APP_ENV=production requires explicit APP_CORS_ORIGINS (wildcard '*' is not allowed).")

    @property
    def has_gemini_key(self) -> bool:
        return is_real_secret(self.gemini_api_key)

    @property
    def has_supabase_config(self) -> bool:
        return is_real_secret(self.supabase_url) and is_real_secret(self.supabase_anon_key)

    @property
    def has_supabase_jwt_secret(self) -> bool:
        return is_real_secret(self.supabase_jwt_secret)

    @property
    def has_supabase_storage_config(self) -> bool:
        return (
            is_real_secret(self.supabase_url)
            and is_real_secret(self.supabase_secret_key)
            and is_real_secret(self.supabase_storage_bucket)
        )

    @property
    def active_storage_backend(self) -> Literal["local", "s3", "supabase"]:
        if self.storage_backend == "s3":
            return "s3"
        if self.storage_backend == "supabase":
            return "supabase"
        # A PostgreSQL migration supersedes the former local-storage default
        # when the private Supabase Storage credentials are present.
        if self.is_postgres and self.has_supabase_storage_config:
            return "supabase"
        return "local"

    @property
    def active_ai_provider(self) -> Literal["gemini", "local_heuristic"]:
        """Gemini is the only external AI provider; otherwise use the local pipeline."""
        if self.ai_provider == "local_heuristic":
            return "local_heuristic"
        if self.has_gemini_key:
            return "gemini"
        return "local_heuristic"

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql") or self.database_url.startswith("postgres://")

    def resolved_storage_path(self) -> Path:
        path = Path(self.local_storage_path)
        return path.resolve() if path.is_absolute() else (ROOT_DIR / path).resolve()

    def resolved_database_path(self) -> Path | None:
        if not self.database_url.startswith("sqlite:///"):
            return None
        raw = self.database_url.replace("sqlite:///", "", 1)
        if raw == ":memory:":
            return None
        path = Path(raw)
        return path.resolve() if path.is_absolute() else (ROOT_DIR / path).resolve()

    def resolved_database_url(self) -> str:
        path = self.resolved_database_path()
        if path is None:
            return self.database_url
        return f"sqlite:///{path.as_posix()}"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.has_gemini_key:
        legacy_key = _legacy_env_file_gemini_key()
        if legacy_key:
            s.gemini_api_key = legacy_key
    if s.auth_mode == "local" and s.app_env != "testing" and len(s.local_jwt_secret) < 32:
        raise RuntimeError(
            "LOCAL_JWT_SECRET must be at least 32 characters. "
            "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
        )
    s.validate_production()
    return s


settings = get_settings()
