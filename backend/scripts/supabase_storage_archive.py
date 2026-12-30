import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import httpx


BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.core.config import settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.storage.base import validate_storage_key  # noqa: E402
from app.storage.supabase_storage import SupabaseStorage  # noqa: E402


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def list_objects(storage: SupabaseStorage) -> list[str]:
    url = f"{storage.base_url}/storage/v1/object/list/{storage.bucket}"
    keys: list[str] = []

    def walk(prefix: str) -> None:
        offset = 0
        while True:
            try:
                response = storage.client.post(
                    url,
                    json={
                        "prefix": prefix,
                        "limit": 1000,
                        "offset": offset,
                        "sortBy": {"column": "name", "order": "asc"},
                    },
                )
            except httpx.HTTPError as exc:
                raise RuntimeError("Could not list Supabase Storage objects.") from exc
            if response.is_error:
                raise RuntimeError(f"Supabase Storage list failed (HTTP {response.status_code}).")
            page = response.json()
            for item in page:
                name = item.get("name")
                if not isinstance(name, str):
                    continue
                if item.get("id") is None:
                    walk(f"{prefix}{name}/")
                    continue
                key = f"{prefix}{name}"
                validate_storage_key(key)
                keys.append(key)
            offset += len(page)
            if len(page) < 1000:
                return

    walk("")
    return keys


def backup(storage: SupabaseStorage, output: Path) -> int:
    output.mkdir(parents=True, exist_ok=False)
    entries = []
    for key in list_objects(storage):
        data = storage.get(key)
        target = output / key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entries.append({"key": key, "bytes": len(data), "sha256": digest(data)})
    manifest = {
        "created_at": datetime.now().astimezone().isoformat(),
        "bucket": storage.bucket,
        "objects": entries,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"BACKUP_STATUS=VERIFIED OBJECTS={len(entries)} DIRECTORY={output}")
    return 0


def restore(storage: SupabaseStorage, source: Path) -> int:
    manifest_path = source / "manifest.json"
    if not manifest_path.is_file():
        raise RuntimeError("Storage backup manifest is missing.")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    restored = 0
    for entry in manifest["objects"]:
        key = entry["key"]
        validate_storage_key(key)
        data_path = source / key
        if not data_path.is_file():
            raise RuntimeError(f"Storage backup is missing object {key}.")
        data = data_path.read_bytes()
        if len(data) != entry["bytes"] or digest(data) != entry["sha256"]:
            raise RuntimeError(f"Storage backup checksum failed for object {key}.")
        if storage.exists(key):
            if digest(storage.get(key)) != entry["sha256"]:
                raise RuntimeError(f"Target already has different data at object key {key}; refusing overwrite.")
            continue
        storage.put(key, data)
        if digest(storage.get(key)) != entry["sha256"]:
            raise RuntimeError(f"Restored object verification failed for {key}.")
        restored += 1
    print(f"RESTORE_STATUS=VERIFIED RESTORED={restored}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up or safely restore private Supabase Storage objects.")
    actions = parser.add_subparsers(dest="action", required=True)
    backup_parser = actions.add_parser("backup")
    backup_parser.add_argument("--directory", type=Path, required=True)
    restore_parser = actions.add_parser("restore")
    restore_parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()

    if not settings.has_supabase_storage_config:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY must be configured.")
    storage = SupabaseStorage()
    directory = args.directory.resolve()
    if args.action == "backup":
        return backup(storage, directory)
    return restore(storage, directory)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print("ARCHIVE_STATUS=FAILED")
        print("ERROR_TYPE=" + type(exc).__name__)
        print("ERROR_MESSAGE=" + (str(exc) if isinstance(exc, (RuntimeError, AppError)) else "Sensitive connection details suppressed."))
        raise SystemExit(1)
