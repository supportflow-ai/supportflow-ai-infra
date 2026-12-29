#!/usr/bin/env bash
set -euo pipefail

ROOT="${INFRA_ROOT:-/opt/supportflow-ai-infra}"
AI_ENVIRONMENT="${AI_ENVIRONMENT:?Set AI_ENVIRONMENT (staging or production)}"
AI_ENV_FILE="${AI_ENV_FILE:?Set environment-specific AI_ENV_FILE}"
AI_IMAGE="${AI_IMAGE:?Set AI_IMAGE to an immutable GHCR digest}"
HEALTH_MAX_ATTEMPTS="${HEALTH_MAX_ATTEMPTS:-48}"
HEALTH_SLEEP_SECONDS="${HEALTH_SLEEP_SECONDS:-5}"

case "${AI_ENVIRONMENT}" in
  staging|production) ;;
  *) echo "ERROR: AI_ENVIRONMENT must be staging or production." >&2; exit 1 ;;
esac
if [[ ! "${AI_IMAGE}" =~ ^ghcr\\.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}$ ]]; then
  echo "ERROR: AI_IMAGE must be an immutable ai-service digest." >&2
  exit 1
fi
if [[ ! -d "${ROOT}" ]]; then
  echo "ERROR: Infra root not found: ${ROOT}" >&2
  exit 1
fi
cd "${ROOT}"
if [[ ! -f "${AI_ENV_FILE}" ]]; then
  echo "ERROR: Missing protected AI env file: ${ROOT}/${AI_ENV_FILE}" >&2
  exit 1
fi
if [[ ! -f deploy/compose.ai-ec2.yml ]]; then
  echo "ERROR: Missing deploy/compose.ai-ec2.yml." >&2
  exit 1
fi

if [[ -n "${GHCR_READ_TOKEN:-}" ]]; then
  printf '%s' "${GHCR_READ_TOKEN}" | docker login ghcr.io -u "${GHCR_READ_USER:-supportflow-ci}" --password-stdin >/dev/null
fi

NETWORK="supportflow-ai-${AI_ENVIRONMENT}-network"
if docker network inspect "${NETWORK}" >/dev/null 2>&1; then
  INTERNAL="$(docker network inspect --format '{{.Internal}}' "${NETWORK}")"
  if [[ "${INTERNAL}" != "true" ]]; then
    echo "ERROR: Existing ${NETWORK} is not internal; refusing unsafe AI connectivity." >&2
    exit 1
  fi
else
  docker network create --driver bridge --internal --attachable "${NETWORK}" >/dev/null
fi

STATE_DIR="${ROOT}/.deploy-state/ai-${AI_ENVIRONMENT}"
mkdir -p "${STATE_DIR}/releases"
chmod 700 "${STATE_DIR}"
CURRENT_IMAGES_ENV="${STATE_DIR}/current-images.env"
PREVIOUS_IMAGES_ENV="${STATE_DIR}/previous-images.env"
TARGET_IMAGES_ENV="${STATE_DIR}/releases/$(date -u +%Y%m%dT%H%M%SZ).env"
umask 077

if [[ -f "${CURRENT_IMAGES_ENV}" ]]; then
  cp "${CURRENT_IMAGES_ENV}" "${PREVIOUS_IMAGES_ENV}"
fi
printf 'AI_IMAGE=%s\\n' "${AI_IMAGE}" > "${TARGET_IMAGES_ENV}"
chmod 600 "${TARGET_IMAGES_ENV}"

compose_cmd() {
  local images_env="$1"
  shift
  AI_ENVIRONMENT="${AI_ENVIRONMENT}" docker compose --project-name "supportflow-ai-${AI_ENVIRONMENT}" \\
    --env-file "${AI_ENV_FILE}" --env-file "${images_env}" \\
    -f deploy/compose.ai-ec2.yml "$@"
}

CONTAINER="supportflow-ai-${AI_ENVIRONMENT}-ai-service-1"
echo "===== VALIDATE & PULL AI ${AI_ENVIRONMENT^^} RUNTIME ====="
compose_cmd "${TARGET_IMAGES_ENV}" config --quiet
compose_cmd "${TARGET_IMAGES_ENV}" pull

wait_for_ai_health() {
  local attempt status
  for attempt in $(seq 1 "${HEALTH_MAX_ATTEMPTS}"); do
    status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${CONTAINER}" 2>/dev/null || echo missing)"
    if [[ "${status}" == "healthy" ]]; then
      echo "AI ${AI_ENVIRONMENT} runtime healthy: readiness + embedding probes passed."
      return 0
    fi
    echo "Waiting for AI ${AI_ENVIRONMENT} health (${attempt}/${HEALTH_MAX_ATTEMPTS}): ${status}"
    sleep "${HEALTH_SLEEP_SECONDS}"
  done
  return 1
}

echo "===== DEPLOY AI ${AI_ENVIRONMENT^^} RUNTIME ONLY ====="
if compose_cmd "${TARGET_IMAGES_ENV}" up -d ai-service && wait_for_ai_health; then
  cp "${TARGET_IMAGES_ENV}" "${CURRENT_IMAGES_ENV}"
  chmod 600 "${CURRENT_IMAGES_ENV}"
  echo "AI ${AI_ENVIRONMENT} deploy succeeded: ${AI_IMAGE}"
  compose_cmd "${CURRENT_IMAGES_ENV}" ps
  exit 0
fi

echo "ERROR: AI ${AI_ENVIRONMENT} failed health checks; attempting environment-local rollback." >&2
compose_cmd "${TARGET_IMAGES_ENV}" logs --tail 80 --no-color ai-service >&2 || true
if [[ -f "${PREVIOUS_IMAGES_ENV}" ]]; then
  if compose_cmd "${PREVIOUS_IMAGES_ENV}" up -d ai-service && wait_for_ai_health; then
    echo "AI ${AI_ENVIRONMENT} rollback succeeded." >&2
  else
    echo "CRITICAL: AI ${AI_ENVIRONMENT} rollback failed; manual intervention required." >&2
  fi
else
  compose_cmd "${TARGET_IMAGES_ENV}" stop ai-service || true
  echo "No previous AI ${AI_ENVIRONMENT} image was recorded; stopped the failed first deployment." >&2
fi
exit 1
