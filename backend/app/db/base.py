import json
from datetime import datetime, timezone
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Text, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator

from app.core.config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class VectorType(TypeDecorator):
    """pgvector on PostgreSQL, JSON-encoded float list on SQLite dev fallback."""

    impl = Text
    comparator_factory = Vector.Comparator
    cache_ok = True

    def __init__(self, dim: int = 1536):
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return list(value) if not isinstance(value, (list, tuple)) else value
        if isinstance(value, str):
            return value
        return json.dumps([float(v) for v in value])

    def process_result_value(self, value: Any, dialect):
        if value is None:
            return None
        if dialect.name == "postgresql":
            return list(value) if not isinstance(value, list) else value
        if isinstance(value, str):
            return json.loads(value)
        return list(value)


class Base(DeclarativeBase):
    pass


def create_engine_from_url(url: str) -> Engine:
    from sqlalchemy import create_engine

    parsed = make_url(url)
    if parsed.drivername.startswith("sqlite"):
        db_path = settings.resolved_database_path()
        if db_path is not None:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False, "timeout": 30}
        if parsed.database == ":memory:":
            return create_engine(url, connect_args=connect_args, poolclass=StaticPool, future=True)
        return create_engine(settings.resolved_database_url(), connect_args=connect_args, future=True)
    return create_engine(url, pool_pre_ping=True, future=True)


engine = create_engine_from_url(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None) -> None:
    from app.db import models  # noqa: F401 - register models

    target = target_engine or engine
    if target.dialect.name == "postgresql":
        with target.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=target)
    with target.begin() as conn:
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_active_job_per_document "
                "ON processing_jobs (document_id) "
                "WHERE status IN ('queued', 'running')"
            )
        )
        if target.dialect.name == "postgresql":
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw "
                    "ON document_chunks USING hnsw (embedding vector_cosine_ops)"
                )
            )
