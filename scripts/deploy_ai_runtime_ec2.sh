#!/usr/bin/env bash
set -euo pipefail
TARGET="${DEPLOY_TARGET:-production-ai-runtime}"
case "${TARGET}" in
  production-ai-runtime|staging-ai-runtime) ;;
  *) echo "Unsupported AI runtime target" >&2; exit 2 ;;
esac
exec python3 -E -s "$(dirname "$0")/release_host.py" "${TARGET}" "${RELEASE_ARCHIVE:?}" "${RELEASE_APPROVAL:?}"
