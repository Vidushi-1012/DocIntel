# Supabase backup and restore

Keep PostgreSQL and Storage backups together with their timestamps. They contain account records and original documents, so store them in access-controlled, encrypted storage. Never commit backups or `.env`.

## PostgreSQL

Install the PostgreSQL client tools (`pg_dump` and `pg_restore`) matching the server's major version. Make `DATABASE_URL` available in the PowerShell process using the existing secret-management method; do not echo it or paste it into logs.

```powershell
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $PWD "backups\supabase-$stamp.dump"
New-Item -ItemType Directory -Force (Split-Path $backup) | Out-Null
pg_dump --format=custom --no-owner --no-acl --file=$backup "$env:DATABASE_URL"
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL backup failed.' }
Get-FileHash -Algorithm SHA256 $backup
```

Restore into a **fresh/empty** PostgreSQL database to avoid collisions. Do not use `--clean` or `--if-exists`; the default restore is additive and fails rather than replacing existing rows.

```powershell
pg_restore --no-owner --no-acl --dbname="$env:DATABASE_URL" <path-to-backup.dump>
if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL restore failed; inspect the errors before retrying.' }
```

The application also keeps the pre-migration SQLite snapshot at
`backend\data\supabase-migration-backups\<timestamp>\dev.db`, with matching local
file copies and `manifest.json`. Preserve that snapshot until the cloud DB and
Storage have passed the application's acceptance checks.

## Private Supabase Storage

The archive script lists and downloads every object in the configured private
bucket and records each object's byte length and SHA-256 in `manifest.json`.
Choose a new, access-controlled directory outside the source tree:

```powershell
.\.venv\Scripts\python.exe backend\scripts\supabase_storage_archive.py backup `
  --directory "D:\secure-backups\invoice-documents-$(Get-Date -Format yyyyMMdd-HHmmss)"
```

Restore validates the manifest and every local checksum, refuses to overwrite an
existing object with different content, uploads only missing keys, and downloads
restored objects again to verify them:

```powershell
.\.venv\Scripts\python.exe backend\scripts\supabase_storage_archive.py restore `
  --directory "D:\secure-backups\<storage-backup-directory>"
```

Run the restore against the intended private bucket with the backend-only
`SUPABASE_SECRET_KEY`. The script never creates public URLs and never deletes
objects. A same-key object with different bytes stops the restore; investigate
the mismatch rather than enabling overwrite.

## Recovery order

1. Restore PostgreSQL into an empty destination and run the additive application migration.
2. Restore Storage objects and verify SHA-256 values.
3. Confirm database row counts, document storage keys, private bucket status and owner-scoped API access.
4. Start the backend with the verified destination configuration.
5. Keep the source SQLite database and local files until the application is accepted. Do not remove them as part of this procedure.
