#!/bin/sh
set -eu

# Sao lưu PostgreSQL định kỳ (pg_dump custom format) với retention theo ngày.
# Yêu cầu: POSTGRES_CONTAINER, POSTGRES_USER, POSTGRES_DB, BACKUP_DIR.

: "${POSTGRES_CONTAINER:?Set POSTGRES_CONTAINER (e.g. supportflow-production-postgres-1)}"
: "${POSTGRES_USER:?Set POSTGRES_USER}"
: "${POSTGRES_DB:?Set POSTGRES_DB}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/supportflow-postgres}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET="$BACKUP_DIR/${POSTGRES_DB}_${TIMESTAMP}.dump"

echo ">>> Bắt đầu sao lưu $POSTGRES_DB -> $TARGET"
docker exec "$POSTGRES_CONTAINER" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner > "$TARGET"
chmod 600 "$TARGET"

echo ">>> Xóa các bản sao lưu cũ hơn $RETENTION_DAYS ngày trong $BACKUP_DIR"
find "$BACKUP_DIR" -type f -name "${POSTGRES_DB}_*.dump" -mtime "+$RETENTION_DAYS" -delete

echo ">>> Sao lưu hoàn tất: $TARGET"
