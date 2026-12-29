#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# Restores one encrypted R2 PostgreSQL archive into a freshly created,
# network-isolated ephemeral PostgreSQL 17 container with its own empty volume.
# Pre-existing target containers are refused because context names, DB names,
# and caller-declared variables cannot prove storage isolation from a live source.
# Required: RESTORE_TARGET_CONFIRMATION=DISPOSABLE_TARGET_ONLY,
# RESTORE_DOCKER_CONTEXT, RESTORE_POSTGRES_USER,
# RESTORE_POSTGRES_DB (must start restore_ or disposable_), R2_ENDPOINT,
# R2_BACKUP_BUCKET, BACKUP_MANIFEST_KEY, AGE_IDENTITY_FILE and read-only R2 credentials.
# Optional: RESTORE_POSTGRES_IMAGE (defaults to postgres:17-alpine),
# SOURCE_PG_SYSTEM_IDENTIFIER (optional defense-in-depth cluster ID check).

[[ "${RESTORE_TARGET_CONFIRMATION:-}" == "DISPOSABLE_TARGET_ONLY" ]] || {
  echo "Refusing restore: set RESTORE_TARGET_CONFIRMATION=DISPOSABLE_TARGET_ONLY" >&2
  exit 2
}
if [[ -n "${RESTORE_POSTGRES_CONTAINER:-}" ]]; then
  echo "Refusing restore: pre-existing RESTORE_POSTGRES_CONTAINER is disabled because isolation from source daemon and volumes cannot be proven independently; omit it to launch a fresh ephemeral PG17 target" >&2
  exit 2
fi
: "${RESTORE_DOCKER_CONTEXT:?RESTORE_DOCKER_CONTEXT is required}"
: "${RESTORE_POSTGRES_USER:?RESTORE_POSTGRES_USER is required}"
: "${RESTORE_POSTGRES_DB:?RESTORE_POSTGRES_DB is required}"
: "${R2_ENDPOINT:?R2_ENDPOINT is required}"
: "${R2_BACKUP_BUCKET:?R2_BACKUP_BUCKET is required}"
: "${BACKUP_MANIFEST_KEY:?BACKUP_MANIFEST_KEY is required}"
: "${AGE_IDENTITY_FILE:?AGE_IDENTITY_FILE is required}"
: "${AWS_ACCESS_KEY_ID:?AWS_ACCESS_KEY_ID is required}"
: "${AWS_SECRET_ACCESS_KEY:?AWS_SECRET_ACCESS_KEY is required}"

RESTORE_POSTGRES_IMAGE="${RESTORE_POSTGRES_IMAGE:-postgres:17-alpine}"

[[ "$R2_ENDPOINT" == https://* ]] || {
  echo "R2_ENDPOINT must use HTTPS" >&2
  exit 2
}
[[ "$RESTORE_DOCKER_CONTEXT" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] || {
  echo "Refusing restore: RESTORE_DOCKER_CONTEXT contains unsupported characters" >&2
  exit 2
}
[[ "$RESTORE_POSTGRES_USER" =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,62}$ ]] || {
  echo "Refusing restore: RESTORE_POSTGRES_USER contains unsupported characters" >&2
  exit 2
}
[[ "$RESTORE_POSTGRES_DB" =~ ^(restore|disposable)_[A-Za-z0-9_.-]+$ ]] || {
  echo "Refusing restore: target database name must start with restore_ or disposable_" >&2
  exit 2
}
[[ "$RESTORE_POSTGRES_IMAGE" =~ ^postgres:17(\.[0-9]+)?-alpine(@sha256:[0-9a-f]{64})?$|^postgres@sha256:[0-9a-f]{64}$ ]] || {
  echo "Refusing restore: RESTORE_POSTGRES_IMAGE must be a pinned postgres:17-alpine tag or digest" >&2
  exit 2
}
if [[ -n "${SOURCE_PG_SYSTEM_IDENTIFIER:-}" && ! "$SOURCE_PG_SYSTEM_IDENTIFIER" =~ ^[0-9]+$ ]]; then
  echo "Refusing restore: SOURCE_PG_SYSTEM_IDENTIFIER must be numeric" >&2
  exit 2
fi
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
EPHEMERAL_NONCE=""
EPHEMERAL_CONTAINER=""
EPHEMERAL_VOLUME=""
cleanup() {
  if [[ -n "$EPHEMERAL_CONTAINER" && -n "$EPHEMERAL_NONCE" ]]; then
    local c_label
    c_label="$(docker --context "$RESTORE_DOCKER_CONTEXT" inspect --format '{{index .Config.Labels "supportflow.ephemeral-restore"}}' "$EPHEMERAL_CONTAINER" 2>/dev/null || true)"
    if [[ "$c_label" == "$EPHEMERAL_NONCE" ]]; then
      docker --context "$RESTORE_DOCKER_CONTEXT" rm -f "$EPHEMERAL_CONTAINER" >/dev/null 2>&1 || true
    fi
  fi
  if [[ -n "$EPHEMERAL_VOLUME" && -n "$EPHEMERAL_NONCE" ]]; then
    local v_label
    v_label="$(docker --context "$RESTORE_DOCKER_CONTEXT" volume inspect --format '{{index .Labels "supportflow.ephemeral-restore"}}' "$EPHEMERAL_VOLUME" 2>/dev/null || true)"
    if [[ "$v_label" == "$EPHEMERAL_NONCE" ]]; then
      docker --context "$RESTORE_DOCKER_CONTEXT" volume rm "$EPHEMERAL_VOLUME" >/dev/null 2>&1 || true
    fi
  fi
  rm -rf -- "$WORK_DIR"
}
trap cleanup EXIT

MANIFEST_FILE="$WORK_DIR/manifest.json"
ENCRYPTED_FILE="$WORK_DIR/database.dump.age"
DUMP_FILE="$WORK_DIR/database.dump"
PG_ENV_FILE="$WORK_DIR/ephemeral-pg.env"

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

# Independently resolve Docker daemon ID (never trust context alias string alone).
DAEMON_ID="$(docker --context "$RESTORE_DOCKER_CONTEXT" info --format '{{.ID}}')"
[[ -n "$DAEMON_ID" && "$DAEMON_ID" =~ ^[A-Za-z0-9:_-]{8,128}$ ]] || {
  echo "Refusing restore: could not verify independent Docker daemon ID" >&2
  exit 2
}

# Provision a brand-new, nonce-labeled empty volume and network-isolated PG17 container.
# This prevents aliasing any existing daemon context or attaching any live/source volume.
EPHEMERAL_NONCE="$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
EPHEMERAL_CONTAINER="supportflow-r2-restore-${EPHEMERAL_NONCE}"
EPHEMERAL_VOLUME="supportflow-r2-restore-vol-${EPHEMERAL_NONCE}"

if docker --context "$RESTORE_DOCKER_CONTEXT" inspect "$EPHEMERAL_CONTAINER" >/dev/null 2>&1; then
  EPHEMERAL_CONTAINER=""
  echo "Refusing restore: ephemeral container name unexpectedly already exists" >&2
  exit 2
fi
if docker --context "$RESTORE_DOCKER_CONTEXT" volume inspect "$EPHEMERAL_VOLUME" >/dev/null 2>&1; then
  EPHEMERAL_VOLUME=""
  echo "Refusing restore: ephemeral volume name unexpectedly already exists" >&2
  exit 2
fi

docker --context "$RESTORE_DOCKER_CONTEXT" volume create \
  --label "supportflow.ephemeral-restore=${EPHEMERAL_NONCE}" \
  "$EPHEMERAL_VOLUME" >/dev/null

VOL_LABEL="$(docker --context "$RESTORE_DOCKER_CONTEXT" volume inspect \
  --format '{{index .Labels "supportflow.ephemeral-restore"}}' "$EPHEMERAL_VOLUME")"
[[ "$VOL_LABEL" == "$EPHEMERAL_NONCE" ]] || {
  echo "Refusing restore: created volume label could not be independently verified" >&2
  exit 2
}

# Keep ephemeral PostgreSQL password in a 0600 file inside WORK_DIR, never on argv or stdout.
EPHEMERAL_PW="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
{
  printf 'POSTGRES_DB=%s\n' "$RESTORE_POSTGRES_DB"
  printf 'POSTGRES_USER=%s\n' "$RESTORE_POSTGRES_USER"
  printf 'POSTGRES_PASSWORD=%s\n' "$EPHEMERAL_PW"
} > "$PG_ENV_FILE"
chmod 600 "$PG_ENV_FILE"
unset EPHEMERAL_PW

CONTAINER_FULL_ID="$(docker --context "$RESTORE_DOCKER_CONTEXT" run -d \
  --name "$EPHEMERAL_CONTAINER" \
  --label "supportflow.ephemeral-restore=${EPHEMERAL_NONCE}" \
  --network none \
  --mount "type=volume,source=${EPHEMERAL_VOLUME},target=/var/lib/postgresql/data" \
  --env-file "$PG_ENV_FILE" \
  "$RESTORE_POSTGRES_IMAGE")"
[[ -n "$CONTAINER_FULL_ID" ]] || {
  echo "Refusing restore: ephemeral PG17 container did not return an ID" >&2
  exit 2
}

# Independently verify container isolation BEFORE any PostgreSQL command or write.
INSPECT_FILE="$WORK_DIR/ephemeral-inspect.json"
docker --context "$RESTORE_DOCKER_CONTEXT" inspect "$EPHEMERAL_CONTAINER" > "$INSPECT_FILE"
python3 - "$EPHEMERAL_NONCE" "$EPHEMERAL_VOLUME" "$INSPECT_FILE" <<'PY'
import json
import sys

expected_nonce, expected_volume, inspect_path = sys.argv[1], sys.argv[2], sys.argv[3]
with open(inspect_path, encoding="utf-8") as source:
    items = json.load(source)
if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
    raise SystemExit("Refusing restore: unexpected docker inspect response")
container = items[0]
labels = (container.get("Config") or {}).get("Labels") or {}
if labels.get("supportflow.ephemeral-restore") != expected_nonce:
    raise SystemExit("Refusing restore: ephemeral container label mismatch")
net_mode = (container.get("HostConfig") or {}).get("NetworkMode")
if net_mode != "none":
    raise SystemExit("Refusing restore: ephemeral container must run with --network none")
networks = set(((container.get("NetworkSettings") or {}).get("Networks") or {}).keys())
if not networks <= {"none"}:
    raise SystemExit("Refusing restore: ephemeral container is attached to an external network")
mounts = container.get("Mounts")
if not isinstance(mounts, list) or len(mounts) != 1:
    raise SystemExit("Refusing restore: ephemeral container must have exactly one isolated data mount")
mount = mounts[0]
if (
    mount.get("Type") != "volume"
    or mount.get("Destination") != "/var/lib/postgresql/data"
    or mount.get("Name") != expected_volume
    or mount.get("RW") is not True
):
    raise SystemExit("Refusing restore: ephemeral container mount does not match freshly created isolated volume")
PY

# Wait for the brand-new PG17 instance to complete initdb and accept local connections.
READY=0
for _ in $(seq 1 60); do
  if docker --context "$RESTORE_DOCKER_CONTEXT" exec "$EPHEMERAL_CONTAINER" \
       pg_isready -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" >/dev/null 2>&1 \
     && docker --context "$RESTORE_DOCKER_CONTEXT" exec "$EPHEMERAL_CONTAINER" \
       psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc "SELECT 1" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done
[[ "$READY" == "1" ]] || {
  echo "Refusing restore: ephemeral PG17 container did not become ready in time" >&2
  exit 1
}

TARGET_SYS_ID="$(
  docker --context "$RESTORE_DOCKER_CONTEXT" exec "$EPHEMERAL_CONTAINER" \
    psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc \
    "SELECT system_identifier FROM pg_control_system();"
)"
[[ "$TARGET_SYS_ID" =~ ^[0-9]+$ ]] || {
  echo "Refusing restore: could not read independent target PostgreSQL system_identifier" >&2
  exit 2
}
if [[ -n "${SOURCE_PG_SYSTEM_IDENTIFIER:-}" && "$TARGET_SYS_ID" == "$SOURCE_PG_SYSTEM_IDENTIFIER" ]]; then
  echo "Refusing restore: target PostgreSQL system_identifier matches source cluster" >&2
  exit 2
fi

docker --context "$RESTORE_DOCKER_CONTEXT" exec -i "$EPHEMERAL_CONTAINER" \
  pg_restore --list < "$DUMP_FILE" >/dev/null

USER_TABLE_COUNT="$(
  docker --context "$RESTORE_DOCKER_CONTEXT" exec "$EPHEMERAL_CONTAINER" \
    psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc \
    "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
)"
[[ "$USER_TABLE_COUNT" == "0" ]] || {
  echo "Refusing restore: target database is not empty (user tables: $USER_TABLE_COUNT)" >&2
  exit 2
}

echo "Restoring '$SOURCE_DATABASE' into fresh isolated ephemeral target '$RESTORE_POSTGRES_DB'"
docker --context "$RESTORE_DOCKER_CONTEXT" exec -i "$EPHEMERAL_CONTAINER" \
  pg_restore -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" \
    --single-transaction --exit-on-error --no-owner --no-privileges < "$DUMP_FILE"

RESTORED_TABLE_COUNT="$(
  docker --context "$RESTORE_DOCKER_CONTEXT" exec "$EPHEMERAL_CONTAINER" \
    psql -X -v ON_ERROR_STOP=1 -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB" -Atc \
    "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
)"
[[ "$RESTORED_TABLE_COUNT" =~ ^[1-9][0-9]*$ ]] || {
  echo "Restore command completed but no user tables were found" >&2
  exit 1
}

python3 - "$BACKUP_ID" "$DAEMON_ID" "${CONTAINER_FULL_ID:0:12}" "$EPHEMERAL_VOLUME" "$TARGET_SYS_ID" "$USER_TABLE_COUNT" "$RESTORED_TABLE_COUNT" <<'PY'
import json
import sys

backup_id, daemon_id, container_prefix, volume_name, sys_id, initial_tables, restored_tables = sys.argv[1:]
proof = {
    "target_mode": "ephemeral",
    "backup_id": backup_id,
    "daemon_id": daemon_id,
    "container_id_prefix": container_prefix,
    "volume_name": volume_name,
    "volume_isolated": True,
    "network_mode": "none",
    "bind_mounts": 0,
    "pg_system_identifier": sys_id,
    "initial_user_tables": int(initial_tables),
    "restored_user_tables": int(restored_tables),
}
print("RESTORE_ISOLATION_PROOF: " + json.dumps(proof, sort_keys=True, separators=(",", ":")))
PY
echo "Restore verification PASS: backup '$BACKUP_ID', tables=$RESTORED_TABLE_COUNT"
echo "Ephemeral PG17 target and its isolated volume will be removed automatically on exit."
