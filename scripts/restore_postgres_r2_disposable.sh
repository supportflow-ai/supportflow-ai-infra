#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# Restores one encrypted R2 PostgreSQL archive into an explicitly disposable DB.
# This script never targets an application stack or creates/drops a database.
# Required: RESTORE_TARGET_CONFIRMATION=DISPOSABLE_TARGET_ONLY,
# RESTORE_DOCKER_CONTEXT, RESTORE_POSTGRES_CONTAINER, RESTORE_POSTGRES_USER,
# RESTORE_POSTGRES_DB (must start restore_ or disposable_), R2_ENDPOINT,
# R2_BACKUP_BUCKET, BACKUP_MANIFEST_KEY, AGE_IDENTITY_FILE and read-only R2 credentials.

[[ "${RESTORE_TARGET_CONFIRMATION:-}" == "DISPOSABLE_TARGET_ONLY" ]] || {
  echo "Refusing restore: set RESTORE_TARGET_CONFIRMATION=DISPOSABLE_TARGET_ONLY" >&2
  exit 2
}
: "${RESTORE_DOCKER_CONTEXT:?RESTORE_DOCKER_CONTEXT is required}"
: "${RESTORE_POSTGRES_CONTAINER:?RESTORE_POSTGRES_CONTAINER is required}"
: "${RESTORE_POSTGRES_USER:?RESTORE_POSTGRES_USER is required}"
: "${RESTORE_POSTGRES_DB:?RESTORE_POSTGRES_DB is required}"
: "${R2_ENDPOINT:?R2_ENDPOINT is required}"
: "${R2_BACKUP_BUCKET:?R2_BACKUP_BUCKET is required}"
: "${BACKUP_MANIFEST_KEY:?BACKUP_MANIFEST_KEY is required}"
: "${AGE_IDENTITY_FILE:?AGE_IDENTITY_FILE is required}"
: "${AWS_ACCESS_KEY_ID:?AWS_ACCESS_KEY_ID is required}"
: "${AWS_SECRET_ACCESS_KEY:?AWS_SECRET_ACCESS_KEY is required}"

[[ "$R2_ENDPOINT" == https://* ]] || {
  echo "R2_ENDPOINT must use HTTPS" >&2
  exit 2
}
[[ "$RESTORE_DOCKER_CONTEXT" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] || {
  echo "Refusing restore: RESTORE_DOCKER_CONTEXT contains unsupported characters" >&2
  exit 2
}
[[ "$RESTORE_POSTGRES_CONTAINER" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$ ]] || {
  echo "Refusing restore: RESTORE_POSTGRES_CONTAINER contains unsupported characters" >&2
  exit 2
}
[[ "$RESTORE_POSTGRES_DB" =~ ^(restore|disposable)_[A-Za-z0-9_.-]+$ ]] || {
  echo "Refusing restore: target database name must start with restore_ or disposable_" >&2
  exit 2
}
[[ "$BACKUP_MANIFEST_KEY" == *.dump.age.manifest.json ]] || {
  echo "BACKUP_MANIFEST_KEY must identify a PostgreSQL backup manifest" >&2
  exit 2
}
test -r "$AGE_IDENTITY_FILE" || {
  echo "AGE_IDENTITY_FILE is not readable" >&2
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

VERIFY_TMP_DIR="${VERIFY_TMP_DIR:-/var/tmp}"
mkdir -p "$VERIFY_TMP_DIR"
WORK_DIR="$(mktemp -d "$VERIFY_TMP_DIR/supportflow-r2-restore.XXXXXX")"
chmod 700 "$WORK_DIR"
cleanup() {
  rm -rf -- "$WORK_DIR"
}
trap cleanup EXIT

MANIFEST_FILE="$WORK_DIR/manifest.json"
ENCRYPTED_FILE="$WORK_DIR/database.dump.age"
DUMP_FILE="$WORK_DIR/database.dump"

echo "Downloading backup manifest from the dedicated R2 backup bucket"
aws s3api get-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$BACKUP_MANIFEST_KEY" "$MANIFEST_FILE" >/dev/null

mapfile -t METADATA < <(python3 - "$MANIFEST_FILE" <<'PY'
import json
import re
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    value = json.load(source)

if not isinstance(value, dict):
    raise SystemExit("Invalid backup manifest root object")
if value.get("schemaVersion") != 1 or value.get("format") != "postgresql-custom":
    raise SystemExit("Unsupported backup manifest schema or format")
if value.get("encryption") != "age":
    raise SystemExit("Unsupported backup encryption")
archive_key = value.get("archiveKey", "")
if not isinstance(archive_key, str) or not archive_key or archive_key.startswith("/") or ".." in archive_key.split("/"):
    raise SystemExit("Invalid archive key")
plain = value.get("plaintext")
encrypted = value.get("encrypted")
for item in (plain, encrypted):
    if not isinstance(item, dict):
        raise SystemExit("Invalid checksum block in manifest")
    sha = item.get("sha256")
    if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
        raise SystemExit("Invalid SHA-256 in manifest")
    size = item.get("sizeBytes")
    if type(size) is not int or size <= 0:
        raise SystemExit("Invalid archive size in manifest")
backup_id = value.get("backupId")
if not isinstance(backup_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", backup_id):
    raise SystemExit("Invalid backupId in manifest")
source_db = value.get("database")
if not isinstance(source_db, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", source_db):
    raise SystemExit("Invalid source database in manifest")
print(archive_key)
print(plain["sha256"])
print(plain["sizeBytes"])
print(encrypted["sha256"])
print(encrypted["sizeBytes"])
print(source_db)
print(backup_id)
PY
)
[[ "${#METADATA[@]}" -eq 7 ]] || {
  echo "Backup manifest could not be parsed safely" >&2
  exit 1
}
ARCHIVE_KEY="${METADATA[0]}"
EXPECTED_PLAIN_SHA="${METADATA[1]}"
EXPECTED_PLAIN_SIZE="${METADATA[2]}"
EXPECTED_ENCRYPTED_SHA="${METADATA[3]}"
EXPECTED_ENCRYPTED_SIZE="${METADATA[4]}"
SOURCE_DATABASE="${METADATA[5]}"
BACKUP_ID="${METADATA[6]}"

# Refuse restoring into the same database recorded in the manifest, even if it uses restore_/disposable_ prefix.
if [[ "${RESTORE_POSTGRES_DB,,}" == "${SOURCE_DATABASE,,}" ]]; then
  echo "Refusing restore: target database matches source database from manifest" >&2
  exit 2
fi

# Note: database name checks do not prove volume isolation if an operator attaches a live volume under another name.
echo "Downloading encrypted archive for backup ID '$BACKUP_ID'"
aws s3api get-object --endpoint-url "$R2_ENDPOINT" --region auto \
  --bucket "$R2_BACKUP_BUCKET" --key "$ARCHIVE_KEY" "$ENCRYPTED_FILE" >/dev/null

ACTUAL_ENCRYPTED_SHA="$(sha256sum "$ENCRYPTED_FILE" | awk '{print $1}')"
ACTUAL_ENCRYPTED_SIZE="$(wc -c < "$ENCRYPTED_FILE" | tr -d ' ')"
[[ "$ACTUAL_ENCRYPTED_SHA" == "$EXPECTED_ENCRYPTED_SHA" && \
   "$ACTUAL_ENCRYPTED_SIZE" == "$EXPECTED_ENCRYPTED_SIZE" ]] || {
  echo "Encrypted archive checksum or size mismatch" >&2
  exit 1
}

age --decrypt --identity "$AGE_IDENTITY_FILE" --output "$DUMP_FILE" "$ENCRYPTED_FILE"
ACTUAL_PLAIN_SHA="$(sha256sum "$DUMP_FILE" | awk '{print $1}')"
ACTUAL_PLAIN_SIZE="$(wc -c < "$DUMP_FILE" | tr -d ' ')"
[[ "$ACTUAL_PLAIN_SHA" == "$EXPECTED_PLAIN_SHA" && \
   "$ACTUAL_PLAIN_SIZE" == "$EXPECTED_PLAIN_SIZE" ]] || {
  echo "Decrypted archive checksum or size mismatch" >&2
  exit 1
}

ACTUAL_DOCKER_CONTEXT="$(docker --context "$RESTORE_DOCKER_CONTEXT" context show)"
[[ "$ACTUAL_DOCKER_CONTEXT" == "$RESTORE_DOCKER_CONTEXT" ]] || {
  echo "Refusing restore: resolved Docker context does not match RESTORE_DOCKER_CONTEXT" >&2
  exit 2
}
docker --context "$RESTORE_DOCKER_CONTEXT" exec -i "$RESTORE_POSTGRES_CONTAINER" \
  pg_restore --list < "$DUMP_FILE" >/dev/null

USER_TABLE_COUNT="$(
  docker --context "$RESTORE_DOCKER_CONTEXT" exec "$RESTORE_POSTGRES_CONTAINER" \
    psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc \
    "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
)"
[[ "$USER_TABLE_COUNT" == "0" ]] || {
  echo "Refusing restore: target database is not empty (user tables: $USER_TABLE_COUNT)" >&2
  exit 2
}

echo "Restoring '$SOURCE_DATABASE' into disposable target '$RESTORE_POSTGRES_DB' on Docker context '$RESTORE_DOCKER_CONTEXT'"
docker --context "$RESTORE_DOCKER_CONTEXT" exec -i "$RESTORE_POSTGRES_CONTAINER" \
  pg_restore -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" \
    --single-transaction --exit-on-error --no-owner --no-privileges < "$DUMP_FILE"

RESTORED_TABLE_COUNT="$(
  docker --context "$RESTORE_DOCKER_CONTEXT" exec "$RESTORE_POSTGRES_CONTAINER" \
    psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc \
    "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
)"
[[ "$RESTORED_TABLE_COUNT" =~ ^[1-9][0-9]*$ ]] || {
  echo "Restore command completed but no user tables were found" >&2
  exit 1
}

echo "Restore verification PASS: backup '$BACKUP_ID', tables=$RESTORED_TABLE_COUNT"
echo "Recreate target-specific roles/grants and compare application invariants before starting any API or Worker."
