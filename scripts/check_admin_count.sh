#!/usr/bin/env bash
set -Eeuo pipefail

: "${COMPOSE_ENV_FILE:?Set COMPOSE_ENV_FILE to the protected environment file}"
: "${RELEASE_IMAGES_ENV_FILE:?Set RELEASE_IMAGES_ENV_FILE to the approved release images.env}"

[[ -f "$COMPOSE_ENV_FILE" ]] || { echo "COMPOSE_ENV_FILE not found" >&2; exit 2; }
[[ -f "$RELEASE_IMAGES_ENV_FILE" ]] || { echo "RELEASE_IMAGES_ENV_FILE not found" >&2; exit 2; }

admin_count="$(
  docker compose \
    --env-file "$COMPOSE_ENV_FILE" \
    --env-file "$RELEASE_IMAGES_ENV_FILE" \
    -f "${RELEASE_COMPOSE_FILE:-deploy/compose.release.yml}" \
    exec -T postgres sh -ec '
      psql -X -v ON_ERROR_STOP=1 \
        -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atqc "
          SELECT COUNT(DISTINCT u.\"Id\")
          FROM \"AspNetUsers\" AS u
          JOIN \"AspNetUserRoles\" AS ur ON ur.\"UserId\" = u.\"Id\"
          JOIN \"AspNetRoles\" AS r ON r.\"Id\" = ur.\"RoleId\"
          WHERE r.\"NormalizedName\" = chr(65) || chr(68) || chr(77) || chr(73) || chr(78);
        "
    '
)"

if [[ "$admin_count" != "1" ]]; then
  printf "Admin gate FAILED: expected exactly one Admin account; found %s\n" "$admin_count" >&2
  exit 1
fi

printf "Admin gate PASS: exactly one Admin account verified in the selected environment.\n"
