#!/usr/bin/env bash
set -euo pipefail

# Triển khai release bất biến theo digest lên EC2 (Staging hoặc Production)
# với kiểm tra health check kép và tự động rollback về digest trước khi lỗi.

ROOT="${INFRA_ROOT:-/opt/supportflow-ai-infra}"
DEPLOY_ENV="${DEPLOY_ENV:?Cần đặt DEPLOY_ENV (staging hoặc production)}"
RELEASE_ID="${RELEASE_ID:?Cần đặt RELEASE_ID}"
API_IMAGE="${API_IMAGE:?Cần đặt API_IMAGE theo digest}"
WORKER_IMAGE="${WORKER_IMAGE:?Cần đặt WORKER_IMAGE theo digest}"
DATABASE_IMAGE="${DATABASE_IMAGE:?Cần đặt DATABASE_IMAGE theo digest}"
WEB_IMAGE="${WEB_IMAGE:-}"
AI_IMAGE="${AI_IMAGE:-}"

case "${DEPLOY_ENV}" in
  staging)
    DEFAULT_ENV_FILE="deploy/.env.staging"
    DEFAULT_HEALTH_URL="https://api-staging.vonguyenanhkiet.id.vn/health/ready"
    ;;
  production)
    DEFAULT_ENV_FILE="deploy/.env.production"
    DEFAULT_HEALTH_URL="https://api.vonguyenanhkiet.id.vn/health/ready"
    ;;
  *)
    echo "ERROR: DEPLOY_ENV không hợp lệ (chỉ chấp nhận staging hoặc production)." >&2
    exit 1
    ;;
esac

ENV_FILE="${ENV_FILE:-${DEFAULT_ENV_FILE}}"
HEALTH_URL="${HEALTH_URL:-${DEFAULT_HEALTH_URL}}"

if [[ ! "${RELEASE_ID}" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$ ]]; then
  echo "ERROR: RELEASE_ID không hợp lệ." >&2
  exit 1
fi

validate_digest_ref() {
  local name="$1"
  local value="$2"
  local regex="^ghcr\\.io/supportflow-ai/${name}@sha256:[a-f0-9]{64}$"
  if [[ ! "${value}" =~ ${regex} ]]; then
    echo "ERROR: ${name} phải dùng digest bất biến dạng ghcr.io/supportflow-ai/${name}@sha256:<64-hex>." >&2
    exit 1
  fi
}

validate_digest_ref "servicedesk-api" "${API_IMAGE}"
validate_digest_ref "servicedesk-worker" "${WORKER_IMAGE}"
validate_digest_ref "servicedesk-database" "${DATABASE_IMAGE}"

if [[ ! -d "${ROOT}" ]]; then
  echo "ERROR: Không tìm thấy thư mục hạ tầng ${ROOT}." >&2
  exit 1
fi
cd "${ROOT}"

if [[ ! -f "deploy/compose.release.yml" ]]; then
  echo "ERROR: Thiếu deploy/compose.release.yml tại ${ROOT}." >&2
  exit 1
fi
if [[ ! -f "${ENV_FILE}" ]]; then
  echo "ERROR: Thiếu tệp cấu hình môi trường ngoài Git: ${ROOT}/${ENV_FILE}." >&2
  exit 1
fi

if ! docker network inspect "supportflow-${DEPLOY_ENV}-ingress" >/dev/null 2>&1; then
  echo "ERROR: Thiếu mạng external Docker supportflow-${DEPLOY_ENV}-ingress." >&2
  exit 1
fi

# AI runtime is a shared, isolated Docker network on this same EC2 host.
# Create it before Compose validation so Backend can be deployed before the AI approval workflow runs.
AI_NETWORK="supportflow-ai-network"
if docker network inspect "${AI_NETWORK}" >/dev/null 2>&1; then
  AI_NETWORK_INTERNAL="$(docker network inspect --format '{{.Internal}}' "${AI_NETWORK}")"
  if [[ "${AI_NETWORK_INTERNAL}" != "true" ]]; then
    echo "ERROR: ${AI_NETWORK} exists but is not internal; refusing unsafe AI connectivity." >&2
    exit 1
  fi
else
  docker network create --driver bridge --internal --attachable "${AI_NETWORK}" >/dev/null
fi

if [[ -n "${GHCR_READ_TOKEN:-}" ]]; then
  printf '%s' "${GHCR_READ_TOKEN}" | docker login ghcr.io -u "${GHCR_READ_USER:-supportflow-ci}" --password-stdin >/dev/null
fi

STATE_DIR="${ROOT}/.deploy-state/${DEPLOY_ENV}"
TARGET_DIR="${STATE_DIR}/releases/${RELEASE_ID}"
TARGET_IMAGES_ENV="${TARGET_DIR}/images.env"
CURRENT_IMAGES_ENV="${STATE_DIR}/current-images.env"
PREV_IMAGES_ENV="${STATE_DIR}/previous-images.env"

umask 077
mkdir -p "${TARGET_DIR}"

# Ghi nhận bản đang chạy trước khi triển khai để phục vụ rollback tự động
if [[ -f "${CURRENT_IMAGES_ENV}" ]]; then
  cp "${CURRENT_IMAGES_ENV}" "${PREV_IMAGES_ENV}"
else
  prev_api="$(docker inspect --format '{{index .RepoDigests 0}}' "supportflow-${DEPLOY_ENV}-api-1-1" 2>/dev/null || true)"
  prev_worker="$(docker inspect --format '{{index .RepoDigests 0}}' "supportflow-${DEPLOY_ENV}-worker-1" 2>/dev/null || true)"
  prev_db="$(docker inspect --format '{{index .RepoDigests 0}}' "supportflow-${DEPLOY_ENV}-migration-1" 2>/dev/null || true)"
  if [[ "${prev_api}" =~ ^ghcr\.io/supportflow-ai/servicedesk-api@sha256:[a-f0-9]{64}$ ]] && \
     [[ "${prev_worker}" =~ ^ghcr\.io/supportflow-ai/servicedesk-worker@sha256:[a-f0-9]{64}$ ]] && \
     [[ "${prev_db}" =~ ^ghcr\.io/supportflow-ai/servicedesk-database@sha256:[a-f0-9]{64}$ ]]; then
    cat > "${PREV_IMAGES_ENV}" <<EOF
API_IMAGE=${prev_api}
WORKER_IMAGE=${prev_worker}
DATABASE_IMAGE=${prev_db}
EOF
    chmod 600 "${PREV_IMAGES_ENV}"
  fi
fi

cat > "${TARGET_IMAGES_ENV}" <<EOF
API_IMAGE=${API_IMAGE}
WORKER_IMAGE=${WORKER_IMAGE}
DATABASE_IMAGE=${DATABASE_IMAGE}
WEB_IMAGE=${WEB_IMAGE}
AI_IMAGE=${AI_IMAGE}
EOF
chmod 600 "${TARGET_IMAGES_ENV}"

compose_cmd() {
  local images_env="$1"
  shift
  docker compose --env-file "${ENV_FILE}" --env-file "${images_env}" -f deploy/compose.release.yml "$@"
}

echo "===== VALIDATE & PULL (${DEPLOY_ENV} / ${RELEASE_ID}) ====="
compose_cmd "${TARGET_IMAGES_ENV}" config --quiet
compose_cmd "${TARGET_IMAGES_ENV}" pull

echo "===== ENSURE POSTGRES & CLAMAV HEALTHY ====="
compose_cmd "${TARGET_IMAGES_ENV}" up -d postgres clamav

echo "===== RUN MIGRATION & SEED ROLES ====="
compose_cmd "${TARGET_IMAGES_ENV}" run --rm migration migrate
compose_cmd "${TARGET_IMAGES_ENV}" run --rm seed-roles

if [[ "${DEPLOY_ENV}" == "production" ]]; then
  echo "===== PRODUCTION PRE-TRAFFIC GATES ====="
  compose_cmd "${TARGET_IMAGES_ENV}" run --rm --no-deps migration check-production
  COMPOSE_ENV_FILE="${ENV_FILE}" RELEASE_IMAGES_ENV_FILE="${TARGET_IMAGES_ENV}" bash scripts/check_admin_count.sh
fi

wait_for_health() {
  local max_attempts="${HEALTH_MAX_ATTEMPTS:-24}"
  local sleep_secs="${HEALTH_SLEEP_SECONDS:-5}"
  for attempt in $(seq 1 "${max_attempts}"); do
    local api1_health api2_health worker_state
    api1_health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "supportflow-${DEPLOY_ENV}-api-1-1" 2>/dev/null || echo "missing")"
    api2_health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "supportflow-${DEPLOY_ENV}-api-2-1" 2>/dev/null || echo "missing")"
    worker_state="$(docker inspect --format '{{.State.Status}}' "supportflow-${DEPLOY_ENV}-worker-1" 2>/dev/null || echo "missing")"

    if [[ "${api1_health}" == "healthy" && "${api2_health}" == "healthy" && "${worker_state}" == "running" ]]; then
      if curl -fsS --max-time 10 "${HEALTH_URL}" >/dev/null 2>&1; then
        echo "Health check PASS (lần ${attempt}/${max_attempts}): api-1=healthy, api-2=healthy, worker=running, ${HEALTH_URL}=200."
        return 0
      fi
    fi
    echo "Chờ health check (${attempt}/${max_attempts}): api-1=${api1_health}, api-2=${api2_health}, worker=${worker_state}..."
    sleep "${sleep_secs}"
  done
  return 1
}

echo "===== ROLLING UPDATE API-1, API-2 & WORKER ====="
if ! compose_cmd "${TARGET_IMAGES_ENV}" up -d api-1 api-2 worker || ! wait_for_health; then
  echo "ERROR: Triển khai hoặc health check thất bại cho ${RELEASE_ID}." >&2
  compose_cmd "${TARGET_IMAGES_ENV}" ps -a || true
  for svc in api-1 api-2 worker; do
    echo "--- Logs ${svc} (30 dòng cuối) ---" >&2
    compose_cmd "${TARGET_IMAGES_ENV}" logs --tail 30 --no-color "${svc}" >&2 || true
  done

  if [[ -f "${PREV_IMAGES_ENV}" ]] && ! cmp -s "${PREV_IMAGES_ENV}" "${TARGET_IMAGES_ENV}"; then
    echo "===== AUTO-ROLLBACK VỀ BẢN TRƯỚC =====" >&2
    if compose_cmd "${PREV_IMAGES_ENV}" up -d --no-deps api-1 api-2 worker && wait_for_health; then
      echo "ROLLBACK SUCCEEDED: Đã khôi phục các container về digest ổn định trước đó." >&2
    else
      echo "ROLLBACK FAILED: Cần kiểm tra thủ công trên EC2 ngay lập tức." >&2
    fi
  else
    echo "Không có previous-images.env khác biệt để rollback tự động." >&2
  fi
  exit 1
fi

cp "${TARGET_IMAGES_ENV}" "${CURRENT_IMAGES_ENV}"
chmod 600 "${CURRENT_IMAGES_ENV}"
echo "===== DEPLOY SUCCEEDED (${DEPLOY_ENV} / ${RELEASE_ID}) ====="
compose_cmd "${CURRENT_IMAGES_ENV}" ps
