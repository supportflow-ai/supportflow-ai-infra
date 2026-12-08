#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# Creates an encrypted PostgreSQL custom-format backup in a dedicated R2 bucket.
# The manifest is uploaded last and acts as the commit marker for this backup set.
# Required: POSTGRES_CONTAINER, POSTGRES_USER, POSTGRES_DB, R2_ENDPOINT,
# R2_BACKUP_BUCKET, AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AGE_RECIPIENT.
# The R2 token must be scoped to the backup bucket only.

: "${POSTGRES_CONTAINER:?POSTGRES_CONTAINER is required}"
: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${R2_ENDPOINT:?R2_ENDPOINT is required}"
: "${R2_BACKUP_BUCKET:?R2_BACKUP_BUCKET is required}"
: "${AWS_ACCESS_KEY_ID:?AWS_ACCESS_KEY_ID is required}"
: "${AWS_SECRET_ACCESS_KEY:?AWS_SECRET_ACCESS_KEY is required}"
: "${AGE_RECIPIENT:?AGE_RECIPIENT is required}"

[[ "$R2_ENDPOINT" == https://* ]] || {
  echo "R2_ENDPOINT must use HTTPS" >&2
  exit 2
}
[[ "$AGE_RECIPIENT" == age1* ]] || {
  echo "AGE_RECIPIENT must be an age public recipient (age1...)" >&2
  exit 2
}
[[ "$POSTGRES_DB" =~ ^[A-Za-z0-9_.-]+$ ]] || {
  echo "POSTGRES_DB contains unsupported characters" >&2
  exit 2
}

for command in docker aws age python3 sha256sum awk wc cmp; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Required command not found: $command" >&2
    exit 127
  }
done

export AWS_DEFAULT_REGION=auto
export AWS_EC2_METADATA_DISABLED=true
export AWS_PAGER=""

BACKUP_TMP_DIR="${BACKUP_TMP_DIR:-/var/tmp}"
mkdir -p "$BACKUP_TMP_DIR"
WORK_DIR="$(mktemp -d "$BACKUP_TMP_DIR/supportflow-r2-backup.XXXXXX")"
chmod 700 "$WORK_DIR"
cleanup() {
  rm -rf -- "$WORK_DIR"
}
trap cleanup EXIT

BACKUP_ID="${BACKUP_ID:-$(date -u +%Y%m%dT%H%M%SZ)-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')}"
[[ "$BACKUP_ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] || {
  echo "BACKUP_ID contains unsupported characters" >&2
  exit 2
}
BACKUP_PREFIX="${R2_BACKUP_PREFIX:-postgres}"
[[ "$BACKUP_PREFIX" =~ ^[A-Za-z0-9_./=-]+$ && "$BACKUP_PREFIX" != *..* ]] || {
  echo "R2_BACKUP_PREFIX contains unsupported characters" >&2
  exit 2
}

DUMP_FILE="$WORK_DIR/database.dump"
ENCRYPTED_FILE="$WORK_DIR/database.dump.age"
REMOTE_FILE="$WORK_DIR/remote.dump.age"
MANIFEST_FILE="$WORK_DIR/manifest.json"
REMOTE_MANIFEST="$WORK_DIR/remote-manifest.json"
ARCHIVE_KEY="$BACKUP_PREFIX/$POSTGRES_DB/$BACKUP_ID.dump.age"
MANIFEST_KEY="$ARCHIVE_KEY.manifest.json"

echo "Creating PostgreSQL custom-format archive for database '$POSTGRES_DB'"
docker exec -T "$POSTGRES_CONTAINER" pg_dump \
  -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner > "$DUMP_FILE"
test -s "$DUMP_FILE"
docker exec -i "$POSTGRES_CONTAINER" pg_restore --list < "$DUMP_FILE" >/dev/null

PLAIN_SHA256="$(sha256sum "$DUMP_FILE" | awk '{print $1}')"
PLAIN_SIZE="$(wc -c < "$DUMP_FILE" | tr -d ' ')"
age --recipient "$AGE_RECIPIENT" --output "$ENCRYPTED_FILE" "$DUMP_FILE"
test -s "$ENCRYPTED_FILE"
ENCRYPTED_SHA256="$(sha256sum "$ENCRYPTED_FILE" | awk '{print $1}')"
ENCRYPTED_SIZE="$(wc -c < "$ENCRYPTED_FILE" | tr -d ' ')"

python3 - "$MANIFEST_FILE" "$BACKUP_ID" "$POSTGRES_DB" "$ARCHIVE_KEY" \
  "$PLAIN_SHA256" "$PLAIN_SIZE" "$ENCRYPTED_SHA256" "$ENCRYPTED_SIZE" <<'PY'
import json
import sys
from datetime import datetime, timezone

(path, backup_id, database, archive_key, plain_sha, plain_size,
 encrypted_sha, encrypted_size) = sys.argv[1:]
manifest = {
    "schemaVersion": 1,
    "backupId": backup_id,
    "createdAtUtc": datetime.now(timezone.utc).isoformat(),
    "database": database,
    "format": "postgresql-custom",
    "encryption": "age",
    "archiveKey": archive_key,
    "plaintext": {"sha256": plain_sha, "sizeBytes": int(plain_size)},
    "encrypted": {"sha256": encrypted_sha, "sizeBytes": int(encrypted_size)},
}
with open(path, "w", encoding="utf-8") as output:
    json.dump(manifest, output, sort_keys=True, separators=(",", ":"))
    output.write("\n")
PY

echo "Uploading encrypted archive to dedicated R2 backup bucket"
aws s3api put-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$ARCHIVE_KEY" \
  --body "$ENCRYPTED_FILE" --content-type application/octet-stream >/dev/null

echo "Downloading archive back and verifying its SHA-256"
aws s3api get-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$ARCHIVE_KEY" "$REMOTE_FILE" >/dev/null
REMOTE_SHA256="$(sha256sum "$REMOTE_FILE" | awk '{print $1}')"
[[ "$REMOTE_SHA256" == "$ENCRYPTED_SHA256" ]] || {
  echo "Remote archive checksum mismatch; manifest was not published" >&2
  exit 1
}

# Publish the manifest last. Consumers must ignore archives without this marker.
aws s3api put-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$MANIFEST_KEY" \
  --body "$MANIFEST_FILE" --content-type application/json >/dev/null
aws s3api get-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$MANIFEST_KEY" "$REMOTE_MANIFEST" >/dev/null
cmp --silent "$MANIFEST_FILE" "$REMOTE_MANIFEST"

echo "Backup committed: s3://$R2_BACKUP_BUCKET/$ARCHIVE_KEY"
echo "Manifest: s3://$R2_BACKUP_BUCKET/$MANIFEST_KEY"
echo "Plaintext SHA-256: $PLAIN_SHA256"
echo "Encrypted SHA-256: $ENCRYPTED_SHA256"
