#!/usr/bin/env bash
set -euo pipefail
exec python3 -E -s "$(dirname "$0")/release_host.py" ai-runtime "${RELEASE_ARCHIVE:?}" "${RELEASE_APPROVAL:?}"
