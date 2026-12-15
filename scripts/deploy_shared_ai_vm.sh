#!/usr/bin/env bash
set -euo pipefail
ROOT="${AI_INFRA_ROOT:-/opt/supportflow-ai-infra}"
ENV_FILE="${AI_ENV_FILE:-deploy/ai-vm.env}"
AI_IMAGE="${AI_IMAGE:?AI_IMAGE is required}"
[[ "${AI_IMAGE}" =~ ^ghcr\.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}$ ]] || { echo "Invalid immutable AI_IMAGE" >&2; exit 1; }
[[ -d "${ROOT}" && -f "${ROOT}/deploy/compose.ai-vm.yml" ]] || { echo "AI infra checkout missing at ${ROOT}" >&2; exit 1; }
[[ -f "${ROOT}/${ENV_FILE}" ]] || { echo "AI VM env missing: ${ROOT}/${ENV_FILE}" >&2; exit 1; }
grep -Eq '^AI_DEPLOY_ENV=sharedcd "${ROOT}"
STATE_DIR="${ROOT}/.deploy-state/ai-shared"
mkdir -p "${STATE_DIR}"; chmod 700 "${STATE_DIR}"
CURRENT_FILE="${STATE_DIR}/current-image.env"; PREVIOUS_FILE="${STATE_DIR}/previous-image.env"; TARGET_FILE="${STATE_DIR}/target-image.env"
umask 077; printf 'AI_IMAGE=%s\n' "${AI_IMAGE}" > "${TARGET_FILE}"
compose_cmd() { local image_file="$1"; shift; docker compose --env-file "${ENV_FILE}" --env-file "${image_file}" -f deploy/compose.ai-vm.yml "$@"; }
PREVIOUS_IMAGE=""
if [[ -f "${CURRENT_FILE}" ]]; then PREVIOUS_IMAGE="$(sed -n 's/^AI_IMAGE=//p' "${CURRENT_FILE}" | head -n 1)"; fi
if [[ -z "${PREVIOUS_IMAGE}" ]]; then CONTAINER_ID="$(compose_cmd "${TARGET_FILE}" ps -q ai-service 2>/dev/null || true)"; [[ -z "${CONTAINER_ID}" ]] || PREVIOUS_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER_ID}" 2>/dev/null || true)"; fi
if [[ "${PREVIOUS_IMAGE}" =~ ^ghcr\.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}$ ]]; then printf 'AI_IMAGE=%s\n' "${PREVIOUS_IMAGE}" > "${PREVIOUS_FILE}"; else PREVIOUS_IMAGE=""; fi
compose_cmd "${TARGET_FILE}" config --quiet
compose_cmd "${TARGET_FILE}" pull
rollback() {
  if [[ -n "${PREVIOUS_IMAGE}" ]]; then
    echo "Deployment failed; restoring previous AI digest."
    printf 'AI_IMAGE=%s\n' "${PREVIOUS_IMAGE}" > "${TARGET_FILE}"
    compose_cmd "${TARGET_FILE}" pull || true
    compose_cmd "${TARGET_FILE}" up -d || true
  else echo "No validated previous AI digest exists; manual recovery is required." >&2; fi
}
trap 'status=$?; if [[ $status -ne 0 ]]; then rollback; fi' EXIT
compose_cmd "${TARGET_FILE}" up -d
CONTAINER_ID="$(compose_cmd "${TARGET_FILE}" ps -q ai-service)"
[[ -n "${CONTAINER_ID}" ]] || { echo "AI container was not created" >&2; exit 1; }
HEALTHY=false
for attempt in $(seq 1 36); do
  STATUS="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${CONTAINER_ID}" 2>/dev/null || echo missing)"
  if [[ "${STATUS}" == "healthy" ]]; then HEALTHY=true; break; fi
  echo "Waiting for shared AI readiness (${attempt}/36): ${STATUS}"; sleep 5
done
if [[ "${HEALTHY}" != true ]]; then compose_cmd "${TARGET_FILE}" logs --tail 80 ai-service >&2 || true; echo "Shared AI readiness timed out" >&2; exit 1; fi
compose_cmd "${TARGET_FILE}" exec -T ai-service python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5)"
compose_cmd "${TARGET_FILE}" exec -T ai-service python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/embedding', timeout=5)"
cp "${TARGET_FILE}" "${CURRENT_FILE}"; chmod 600 "${CURRENT_FILE}"
trap - EXIT
echo "SHARED AI DEPLOY SUCCEEDED: ${AI_IMAGE}"
compose_cmd "${CURRENT_FILE}" ps
 "${ROOT}/${ENV_FILE}" || { echo "AI_DEPLOY_ENV must be shared" >&2; exit 1; }
LEGACY_CONTAINERS="$(docker ps -q --filter label=com.docker.compose.service=ai-service)"
for container in ${LEGACY_CONTAINERS}; do
  PROJECT="$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project" }}' "${container}")"
  if [[ "${PROJECT}" != "supportflow-ai-shared" ]]; then
    echo "ERROR: legacy AI project ${PROJECT} is still running; stop and verify old AI processes before cutover." >&2
    exit 1
  fi
done
cd "${ROOT}"
STATE_DIR="${ROOT}/.deploy-state/ai-shared"
mkdir -p "${STATE_DIR}"; chmod 700 "${STATE_DIR}"
CURRENT_FILE="${STATE_DIR}/current-image.env"; PREVIOUS_FILE="${STATE_DIR}/previous-image.env"; TARGET_FILE="${STATE_DIR}/target-image.env"
umask 077; printf 'AI_IMAGE=%s\n' "${AI_IMAGE}" > "${TARGET_FILE}"
compose_cmd() { local image_file="$1"; shift; docker compose --env-file "${ENV_FILE}" --env-file "${image_file}" -f deploy/compose.ai-vm.yml "$@"; }
PREVIOUS_IMAGE=""
if [[ -f "${CURRENT_FILE}" ]]; then PREVIOUS_IMAGE="$(sed -n 's/^AI_IMAGE=//p' "${CURRENT_FILE}" | head -n 1)"; fi
if [[ -z "${PREVIOUS_IMAGE}" ]]; then CONTAINER_ID="$(compose_cmd "${TARGET_FILE}" ps -q ai-service 2>/dev/null || true)"; [[ -z "${CONTAINER_ID}" ]] || PREVIOUS_IMAGE="$(docker inspect --format '{{.Config.Image}}' "${CONTAINER_ID}" 2>/dev/null || true)"; fi
if [[ "${PREVIOUS_IMAGE}" =~ ^ghcr\.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}$ ]]; then printf 'AI_IMAGE=%s\n' "${PREVIOUS_IMAGE}" > "${PREVIOUS_FILE}"; else PREVIOUS_IMAGE=""; fi
compose_cmd "${TARGET_FILE}" config --quiet
compose_cmd "${TARGET_FILE}" pull
rollback() {
  if [[ -n "${PREVIOUS_IMAGE}" ]]; then
    echo "Deployment failed; restoring previous AI digest."
    printf 'AI_IMAGE=%s\n' "${PREVIOUS_IMAGE}" > "${TARGET_FILE}"
    compose_cmd "${TARGET_FILE}" pull || true
    compose_cmd "${TARGET_FILE}" up -d || true
  else echo "No validated previous AI digest exists; manual recovery is required." >&2; fi
}
trap 'status=$?; if [[ $status -ne 0 ]]; then rollback; fi' EXIT
compose_cmd "${TARGET_FILE}" up -d
CONTAINER_ID="$(compose_cmd "${TARGET_FILE}" ps -q ai-service)"
[[ -n "${CONTAINER_ID}" ]] || { echo "AI container was not created" >&2; exit 1; }
HEALTHY=false
for attempt in $(seq 1 36); do
  STATUS="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${CONTAINER_ID}" 2>/dev/null || echo missing)"
  if [[ "${STATUS}" == "healthy" ]]; then HEALTHY=true; break; fi
  echo "Waiting for shared AI readiness (${attempt}/36): ${STATUS}"; sleep 5
done
if [[ "${HEALTHY}" != true ]]; then compose_cmd "${TARGET_FILE}" logs --tail 80 ai-service >&2 || true; echo "Shared AI readiness timed out" >&2; exit 1; fi
compose_cmd "${TARGET_FILE}" exec -T ai-service python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5)"
compose_cmd "${TARGET_FILE}" exec -T ai-service python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/embedding', timeout=5)"
cp "${TARGET_FILE}" "${CURRENT_FILE}"; chmod 600 "${CURRENT_FILE}"
trap - EXIT
echo "SHARED AI DEPLOY SUCCEEDED: ${AI_IMAGE}"
compose_cmd "${CURRENT_FILE}" ps
