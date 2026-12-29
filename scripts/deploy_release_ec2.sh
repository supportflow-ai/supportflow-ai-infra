#!/usr/bin/env bash
set -euo pipefail
case "${DEPLOY_ENV:?}" in
  staging|production) ;;
  *) exit 2 ;;
esac
exec python3 -E -s "$(dirname "$0")/release_host.py" "$DEPLOY_ENV" "${RELEASE_ARCHIVE:?}" "${RELEASE_APPROVAL:?}"
