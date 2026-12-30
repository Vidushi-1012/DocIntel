import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import UniqueConstraint, create_engine, inspect, select
from sqlalchemy.dialects.postgresql import insert as pg_insert


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from app.core.config import settings  # noqa: E402
from app.db.base import Base, engine as target_engine, init_db  # noqa: E402
from app.db.models import (  # noqa: E402
    Document,
    DocumentChunk,
    DocumentPage,
    ExtractedField,
    ProcessingJob,
    User,
    VerificationHistory,
)
from app.storage.supabase_storage import SupabaseStorage  # noqa: E402


TABLE_ORDER = (
    "users",
    "documents",
    "document_pages",
    "processing_jobs",
    "extracted_fields",
    "verification_history",
    "document_chunks",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> Any:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(timespec="microseconds")
    if isinstance(value, (list, tuple)):
        return [canonical(item) for item in value]
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in sorted(value.items())}
    if hasattr(value, "hex") and value.__class__.__name__ == "UUID":
        return str(value)
    return value


def row_map(row: dict) -> dict:
    return {key: canonical(value) for key, value in row.items()}


def key_for(table, row: dict) -> str:
    primary_key = next(iter(table.primary_key.columns))
    return str(row[primary_key.name]).lower()


def read_snapshot(database: Path, manifest_path: Path) -> dict[str, list[dict]]:
    if not database.is_file() or not manifest_path.is_file():
        raise RuntimeError("The specified backup directory is incomplete.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    connection = sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)
    try:
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("The backup SQLite database failed its integrity check.")
        source_tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if source_tables != set(TABLE_ORDER):
            raise RuntimeError("The backup database table set does not match the application schema.")
    finally:
        connection.close()

    source_engine = create_engine(f"sqlite:///{database.as_posix()}")
    rows_by_table: dict[str, list[dict]] = {}
    with source_engine.connect() as connection:
        for name in TABLE_ORDER:
            table = Base.metadata.tables[name]
            rows = [dict(row) for row in connection.execute(select(table)).mappings()]
            if len(rows) != manifest["table_row_counts"].get(name):
                raise RuntimeError(f"Backup row count mismatch for table {name}.")
            rows_by_table[name] = rows
    source_engine.dispose()
    return rows_by_table


def verify_bucket(storage: SupabaseStorage) -> None:
    url = f"{settings.supabase_url.rstrip('/')}/storage/v1/bucket/{settings.supabase_storage_bucket}"
    try:
        response = storage.client.get(url)
    except Exception as exc:
        raise RuntimeError("Could not verify the configured Supabase Storage bucket.") from exc
    if response.status_code != 200:
        raise RuntimeError(f"Supabase Storage bucket verification failed (HTTP {response.status_code}).")
    if response.json().get("public") is not False:
        raise RuntimeError("The configured Supabase Storage bucket is not confirmed private.")


def verify_source_files(rows_by_table: dict[str, list[dict]], backup_files: Path) -> list[tuple[str, bytes]]:
    objects = []
    for row in rows_by_table["documents"]:
        key = row["storage_key"]
        path = backup_files / key
        if not path.is_file():
            raise RuntimeError(f"Backup is missing the file for document {row['id']}.")
        data = path.read_bytes()
        if sha256(data) != row["sha256"] or len(data) != row["size_bytes"]:
            raise RuntimeError(f"Backup file verification failed for document {row['id']}.")
        objects.append((key, data))
    return objects


def verify_existing_target(rows_by_table: dict[str, list[dict]]) -> dict[str, dict[str, dict]]:
    inspector = inspect(target_engine)
    available = set(inspector.get_table_names(schema="public"))
    baseline = {}
    for name in TABLE_ORDER:
        baseline[name] = {}
        if name not in available:
            continue
        table = Base.metadata.tables[name]
        with target_engine.connect() as connection:
            target_rows = [dict(row) for row in connection.execute(select(table)).mappings()]
        source_by_key = {key_for(table, row): row_map(row) for row in rows_by_table[name]}
        unique_columns = [
            tuple(column.name for column in constraint.columns)
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        ]
        unique_columns.extend(
            tuple(column.name for column in index.columns)
            for index in table.indexes
            if index.unique
        )
        source_unique_values = {}
        for columns in unique_columns:
            source_unique_values[columns] = {
                tuple(row[column] for column in columns): key_for(table, row)
                for row in rows_by_table[name]
                if all(row[column] is not None for column in columns)
            }
        if name == "users":
            source_emails = {row["email"].casefold(): key_for(table, row) for row in rows_by_table[name]}
            for target_row in target_rows:
                target_key = key_for(table, target_row)
                conflicting_key = source_emails.get(target_row["email"].casefold())
                if conflicting_key and conflicting_key != target_key:
                    raise RuntimeError(
                        "A target account already uses an email from the local backup with a different user ID. "
                        "The unique email constraint prevents preserving both accounts and IDs."
                    )
        for target_row in target_rows:
            target_key = key_for(table, target_row)
            source_row = source_by_key.get(target_key)
            target_values = row_map(target_row)
            if source_row is not None and target_values != source_row:
                raise RuntimeError(f"Target table {name} contains a different row with a source ID.")
            for columns, source_index in source_unique_values.items():
                unique_value = tuple(target_row[column] for column in columns)
                conflicting_key = source_index.get(unique_value)
                if conflicting_key and conflicting_key != target_key:
                    raise RuntimeError(f"Target table {name} has a unique-key conflict with the local backup.")
            if name == "documents":
                for source_row_data in rows_by_table[name]:
                    if (
                        source_row_data["owner_id"] == target_row["owner_id"]
                        and source_row_data["sha256"] == target_row["sha256"]
                        and key_for(table, source_row_data) != target_key
                    ):
                        raise RuntimeError("Target already has a duplicate document for a source owner and checksum.")
            baseline[name][target_key] = target_values
    return baseline


def migrate_objects(storage: SupabaseStorage, objects: list[tuple[str, bytes]]) -> None:
    for key, data in objects:
        if storage.exists(key):
            remote = storage.get(key)
            if sha256(remote) != sha256(data):
                raise RuntimeError(f"Supabase Storage already has different content for key {key}.")
        else:
            storage.put(key, data)
            if sha256(storage.get(key)) != sha256(data):
                raise RuntimeError(f"Supabase Storage checksum verification failed for key {key}.")


def preflight_objects(storage: SupabaseStorage, objects: list[tuple[str, bytes]]) -> None:
    for key, data in objects:
        if storage.exists(key) and sha256(storage.get(key)) != sha256(data):
            raise RuntimeError(f"Supabase Storage already has different content for key {key}.")


def run_schema_migrations() -> None:
    init_db(target_engine)
    migration = BACKEND / "migrations" / "001_initial.sql"
    statements = [statement.strip() for statement in migration.read_text(encoding="utf-8").split(";")]
    with target_engine.begin() as connection:
        for statement in statements:
            if statement:
                connection.exec_driver_sql(statement)


def migrate_rows(rows_by_table: dict[str, list[dict]]) -> None:
    for name in TABLE_ORDER:
        table = Base.metadata.tables[name]
        rows = rows_by_table[name]
        for offset in range(0, len(rows), 250):
            batch = rows[offset : offset + 250]
            if not batch:
                continue
            statement = pg_insert(table).values(batch).on_conflict_do_nothing()
            with target_engine.begin() as connection:
                connection.execute(statement)


def verify_database(
    rows_by_table: dict[str, list[dict]],
    baseline: dict[str, dict[str, dict]],
) -> dict[str, int]:
    counts = {}
    for name in TABLE_ORDER:
        table = Base.metadata.tables[name]
        with target_engine.connect() as connection:
            target_rows = [dict(row) for row in connection.execute(select(table)).mappings()]
        source_rows = rows_by_table[name]
        source_by_key = {key_for(table, row): row_map(row) for row in source_rows}
        target_by_key = {key_for(table, row): row_map(row) for row in target_rows}
        expected = {**baseline[name], **source_by_key}
        if expected != target_by_key:
            raise RuntimeError(f"Post-migration row verification failed for table {name}.")
        counts[name] = len(target_rows)
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely copy the local backup into Supabase.")
    parser.add_argument("--backup-dir", required=True, type=Path, help="Verified pre-migration backup directory.")
    parser.add_argument("--dry-run", action="store_true", help="Verify sources and targets without writing to Supabase.")
    args = parser.parse_args()

    if not settings.is_postgres:
        raise RuntimeError("DATABASE_URL must point to PostgreSQL.")
    if not settings.has_supabase_storage_config:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY must be configured.")
    if target_engine.dialect.name != "postgresql":
        raise RuntimeError("The configured SQLAlchemy engine is not PostgreSQL.")

    backup_dir = args.backup_dir.resolve()
    rows_by_table = read_snapshot(backup_dir / "dev.db", backup_dir / "manifest.json")
    objects = verify_source_files(rows_by_table, backup_dir / "files")
    storage = SupabaseStorage()
    verify_bucket(storage)
    baseline = verify_existing_target(rows_by_table)
    preflight_objects(storage, objects)

    if args.dry_run:
        print("PREFLIGHT_STATUS=READY")
        print("SOURCE_TABLE_COUNTS=" + json.dumps({name: len(rows_by_table[name]) for name in TABLE_ORDER}, sort_keys=True))
        print("SOURCE_FILES_VERIFIED=" + str(len(objects)))
        print("SUPABASE_WRITES=NONE")
        return 0

    migrate_objects(storage, objects)
    run_schema_migrations()
    migrate_rows(rows_by_table)
    counts = verify_database(rows_by_table, baseline)

    for key, data in objects:
        if sha256(storage.get(key)) != sha256(data):
            raise RuntimeError(f"Final Supabase Storage checksum verification failed for key {key}.")
    print("MIGRATION_STATUS=VERIFIED")
    print("DATABASE_TABLE_COUNTS=" + json.dumps(counts, sort_keys=True))
    print("STORAGE_OBJECTS_VERIFIED=" + str(len(objects)))
    print("ORIGINAL_SQLITE_AND_FILES=UNCHANGED")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("MIGRATION_STATUS=FAILED")
        print("ERROR_TYPE=" + type(exc).__name__)
        print("ERROR_MESSAGE=" + (str(exc) if isinstance(exc, RuntimeError) else "See the exception type; sensitive connection details are suppressed."))
        raise SystemExit(1)
