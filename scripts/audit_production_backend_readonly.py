#!/usr/bin/env python3
"""Collect filtered read-only Production Backend/Gateway/AI/Staging audit metadata.

Safety guarantees:
- Strictly read-only (no writes, no restarts, no pulls, no migrations, no exec mutations).
- Filters all output to a strict allowlist directly on the target host.
- Never prints env file contents, raw container logs, raw stderr, IPs, ports, URLs, DSNs, IDs, ARNs, or secrets.
- Distinguishes stopped containers, missing containers, permission failures, daemon unavailability,
  timeouts, staging-only hosts, and unverified destination identity without conflating them.
- Separates DATABASE_IMAGE (migrator/seed-roles) from POSTGRES_IMAGE (postgres server).
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import zlib


SCHEMA_VERSION = 1
TARGET = "production"
EXPECTED_AUDIT_SESSION_NAME = "SupportFlowProductionReadOnlyAudit"
BASE = Path("/opt/supportflow-ai-infra")
MAX_SSM_OUTPUT_BYTES = 24000
MAX_SSM_PARAMETERS_BYTES = 96000
MAX_STATE_BYTES = 64 * 1024
MAX_LOG_SCAN_BYTES = 256 * 1024
MAX_RELEASES = 5
MAX_VOLUMES = 20

PRODUCTION_CORE_CONTAINERS = (
    "supportflow-production-api-1-1",
    "supportflow-production-api-2-1",
    "supportflow-production-worker-1",
    "supportflow-production-postgres-1",
    "supportflow-production-clamav-1",
)
PRODUCTION_JOB_CONTAINERS = (
    "supportflow-production-migration-1",
    "supportflow-production-seed-roles-1",
)
GATEWAY_CONTAINER = "supportflow-gateway-gateway-1"
STAGING_CONTAINERS = (
    "supportflow-staging-api-1-1",
    "supportflow-staging-api-2-1",
    "supportflow-staging-worker-1",
    "supportflow-staging-postgres-1",
    "supportflow-staging-clamav-1",
)
AI_CONTAINER_CANDIDATES = (
    "supportflow-ai-runtime-ai-service-1",
    "supportflow-staging-ai-runtime-ai-service-1",
)
PRODUCTION_CRITICAL_CONTAINERS = PRODUCTION_CORE_CONTAINERS + (GATEWAY_CONTAINER,)
ALL_ALLOWLISTED_CONTAINERS = (
    PRODUCTION_CORE_CONTAINERS
    + PRODUCTION_JOB_CONTAINERS
    + (GATEWAY_CONTAINER,)
    + STAGING_CONTAINERS
    + AI_CONTAINER_CANDIDATES
)
LOG_SCAN_CONTAINERS = (
    "supportflow-production-api-1-1",
    "supportflow-production-api-2-1",
    "supportflow-production-worker-1",
    "supportflow-production-postgres-1",
    "supportflow-production-migration-1",
    "supportflow-production-seed-roles-1",
    GATEWAY_CONTAINER,
)
ALLOWLISTED_NETWORKS = (
    "supportflow-production-ingress",
    "supportflow-production-network",
    "supportflow-production-scanner",
    "supportflow-staging-ingress",
    "supportflow-staging-network",
    "supportflow-ai-network",
    "supportflow-staging-ai-network",
)
STATE_IMAGE_KEYS = ("API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "AI_IMAGE", "POSTGRES_IMAGE")
REQUIRED_BACKEND_IMAGE_KEYS = ("API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE")

ALLOWED_CONTAINER_STATES = frozenset({
    "running", "exited", "created", "restarting", "paused", "dead", "removing", "missing", "unknown"
})
ALLOWED_INSPECT_STATUSES = frozenset({
    "present", "not_found", "permission_denied", "daemon_unavailable", "timeout", "inspect_error"
})
INCOMPLETE_INSPECT_STATUSES = frozenset({
    "permission_denied", "daemon_unavailable", "timeout", "inspect_error"
})
ALLOWED_HEALTH_STATUSES = frozenset({"healthy", "unhealthy", "starting", "none", "missing", "unknown"})
ALLOWED_LOG_SCAN_STATUSES = frozenset({
    "ok", "not_found", "permission_denied", "daemon_unavailable", "timeout", "error"
})
ALLOWED_PROBE_STATUSES = frozenset({
    "ok", "http_error", "dns_failed", "connection_refused", "timeout", "reset",
    "probe_unavailable", "container_not_running", "container_not_found",
    "permission_denied", "daemon_unavailable", "probe_error",
})
INCOMPLETE_PROBE_STATUSES = frozenset({
    "timeout", "permission_denied", "daemon_unavailable", "probe_unavailable", "probe_error"
})
ALLOWED_DNS_STATUSES = frozenset({
    "resolved", "unresolved", "container_not_running", "container_not_found",
    "permission_denied", "daemon_unavailable", "probe_unavailable", "timeout", "probe_error",
})
ALLOWED_CLASSIFICATIONS = frozenset({
    "production_running_ready",
    "production_running_not_ready",
    "production_stopped",
    "production_missing",
    "production_ambiguous_or_wrong_target",
    "inspect_permission_denied",
    "docker_unavailable",
    "audit_incomplete",
})
ALLOWED_READINESS_STATUSES = frozenset({"ready", "not_ready", "unknown"})
ALLOWED_TARGET_EVIDENCE = frozenset({
    "confirmed_production_artifacts",
    "partial_production_artifacts",
    "no_production_artifacts",
    "unknown",
})
ALLOWED_HOST_IDENTITY_STATUSES = frozenset({
    "production_evidence_present",
    "staging_only_detected",
    "no_production_or_staging_evidence",
    "unverified",
})
ALLOWED_DESTINATION_IDENTITY_STATUSES = frozenset({"unverified"})
ALLOWED_DIGEST_MATCH_STATUSES = frozenset({"match", "mismatch", "unknown_missing_evidence"})
ALLOWED_POSTGRES_EXPECTED_SOURCES = frozenset({"state_postgres_image", "compose_release_pin", "missing"})
ALLOWED_NGINX_CHECK_STATUSES = frozenset({
    "ok", "failed", "timeout", "container_not_running", "container_not_found",
    "permission_denied", "daemon_unavailable", "probe_error",
})
ALLOWED_VOLUME_LIST_STATUSES = frozenset({
    "ok", "permission_denied", "daemon_unavailable", "timeout", "inspect_error"
})
ALLOWED_OOM_SCAN_STATUSES = frozenset({"ok", "permission_denied", "unavailable", "timeout", "error"})
ALLOWED_SAFE_ERROR_CODES = frozenset({
    "docker_permission_denied",
    "docker_unavailable",
    "docker_timeout",
    "docker_inspect_error",
    "volume_list_error",
    "volume_list_permission_denied",
    "volume_list_timeout",
    "volume_list_daemon_unavailable",
    "network_inspect_error",
    "probe_incomplete",
    "state_read_error",
    "ram_read_error",
    "disk_read_error",
    "git_sha_unavailable",
    "audit_exception",
})

IMAGE_KEY_REGEXES = {
    "API_IMAGE": re.compile(r"^ghcr\.io/supportflow-ai/servicedesk-api@sha256:[0-9a-f]{64}$"),
    "WORKER_IMAGE": re.compile(r"^ghcr\.io/supportflow-ai/servicedesk-worker@sha256:[0-9a-f]{64}$"),
    "DATABASE_IMAGE": re.compile(r"^ghcr\.io/supportflow-ai/servicedesk-database@sha256:[0-9a-f]{64}$"),
    "AI_IMAGE": re.compile(r"^ghcr\.io/supportflow-ai/ai-service@sha256:[0-9a-f]{64}$"),
    "POSTGRES_IMAGE": re.compile(r"^pgvector/pgvector(?::[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$"),
}
IMAGE_DIGEST_RE = re.compile(
    r"^ghcr\.io/supportflow-ai/(?:servicedesk-api|servicedesk-worker|servicedesk-database|ai-service)@sha256:[0-9a-f]{64}$"
)
INFRA_DIGEST_RE = re.compile(
    r"^(?:pgvector/pgvector|nginx|clamav/clamav)(?::[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$"
)
COMPOSE_POSTGRES_IMAGE_RE = re.compile(
    r"^\s*image:\s*['\"]?(pgvector/pgvector(?::[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64})['\"]?\s*$"
)
IAM_ROLE_ARN_RE = re.compile(
    r"^arn:aws(?:-[a-z0-9-]+)?:iam::([0-9]{12}):role/(?:[A-Za-z0-9+=,.@_-]+/)*([A-Za-z0-9+=,.@_-]+)$"
)
STS_ASSUMED_ROLE_ARN_RE = re.compile(
    r"^arn:aws(?:-[a-z0-9-]+)?:sts::([0-9]{12}):assumed-role/([^/]+)/([^/]+)$"
)
INSTANCE_ID_RE = re.compile(r"^i-[0-9a-f]{8,17}$")
SHA256_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
SAFE_PATH_RE = re.compile(r"^/[A-Za-z0-9/_.-]{0,127}$")
CREATED_AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})?$"
)
RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MODE_OCTAL_RE = re.compile(r"^0[0-7]{3}$")

IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
IPV6_RE = re.compile(r"(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}|(?:[0-9a-fA-F]{0,4}:){1,6}:[0-9a-fA-F]{0,4}")
SECRET_LEAK_RE = re.compile(
    r"(?i)(password=|secret=|accesskey|bearer\s+|://|arn:aws:|-----begin|postgres://|host=|username=|\bi-[0-9a-f]{8,17}\b)"
)

APP_LOG_SIGNATURES = (
    ("db_auth_failed", re.compile(r"(?i)(password authentication failed|\b28P01\b)")),
    ("db_connection_refused", re.compile(r"(?i)(connection refused|failed to connect to|host unreachable|npgsqlexception.*connect)")),
    ("db_dns_failed", re.compile(r"(?i)(name or service not known|no such host|nodename nor servname|temporary failure in name resolution)")),
    ("db_timeout", re.compile(r"(?i)(timeout expired|timeoutexception|command timeout|npgsqlexception.*timeout)")),
    ("db_migration_error", re.compile(r"(?i)(__efmigrationshistory|pending model changes|relation .* does not exist|column .* does not exist|migration.*fail)")),
    ("db_ssl_error", re.compile(r"(?i)(ssl.*(error|fail|handshake)|certificate.*(invalid|verify|untrusted))")),
    ("missing_env_or_config", re.compile(r"(?i)(set\s+[A-Z0-9_]{3,}|is required|argumentnullexception|configurationerrorsexception|missing.*env|connection string.*(empty|missing|null))")),
    ("invalid_jwt_or_otp_key", re.compile(r"(?i)(jwt__secret|otp__key|base-?64.*(invalid|format)|at least 32 bytes)")),
    ("r2_config_error", re.compile(r"(?i)(r2__|r2:|\bs3\b.*(error|fail|invalid)|bucket.*(missing|invalid|not found))")),
    ("clamav_error", re.compile(r"(?i)(clamav|clamd|malware.*scan.*(error|fail))")),
    ("ai_config_error", re.compile(r"(?i)(ai__|ai-service.*(error|fail|refused))")),
    ("port_bind_error", re.compile(r"(?i)(address already in use|failed to bind)")),
    ("permission_error", re.compile(r"(?i)(permission denied|unauthorizedaccessexception|access to the path)")),
    ("oom_or_sigkill", re.compile(r"(?i)(out of memory|\boom\b|killed by signal|exit code 137)")),
    ("reverse_proxy_error", re.compile(r"(?i)(knownproxies|reverseproxy)")),
    ("unhandled_exception", re.compile(r"(?i)(unhandled exception|\bcrit:|\bfatal:|\bfail:)")),
)
GATEWAY_LOG_SIGNATURES = (
    ("upstream_production_dns_failed", re.compile(r"(?i)(production-api could not be resolved|host not found in upstream.*production-api)")),
    ("upstream_production_connect_refused", re.compile(r"(?i)(connection refused.*production-api|production-api.*connection refused)")),
    ("upstream_production_timeout", re.compile(r"(?i)(upstream timed out.*production-api|production-api.*upstream timed out)")),
    ("upstream_production_no_live", re.compile(r"(?i)no live upstreams")),
    ("upstream_502_observed", re.compile(r"(?i)(\b502\b|bad gateway)")),
    ("tls_error", re.compile(r"(?i)(ssl_.*error|certificate.*(invalid|expired|missing))")),
    ("nginx_config_error", re.compile(r"(?i)(\[emerg\]|nginx: configuration file .* failed)")),
)
ALLOWED_ERROR_FLAGS = frozenset(name for name, _ in (APP_LOG_SIGNATURES + GATEWAY_LOG_SIGNATURES))

CONTAINER_INSPECT_FORMAT = (
    "{{.State.Status}}|"
    "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|"
    "{{.State.OOMKilled}}|"
    "{{.State.ExitCode}}|"
    "{{.RestartCount}}|"
    "{{.State.StartedAt}}|"
    "{{.State.FinishedAt}}|"
    "{{.Image}}|"
    "{{.Config.Image}}|"
    "{{range $k, $v := .NetworkSettings.Networks}}{{$k}},{{end}}|"
    "{{range .Mounts}}{{if eq .Type \"volume\"}}{{.Name}}={{.Destination}};{{end}}{{end}}"
)

DNS_PROBE_SH = (
    'if command -v getent >/dev/null 2>&1; then '
    'getent ahostsv4 "$1" 2>/dev/null | awk "{print \\$1}"; '
    'elif command -v nslookup >/dev/null 2>&1; then '
    'nslookup "$1" 127.0.0.11 2>/dev/null | awk "/^Name:/{f=1;next} f && /^Address/{print \\$NF}"; '
    'else echo "__NO_DNS_TOOL__"; fi'
)

HTTP_PROBE_SH = (
    'if command -v curl >/dev/null 2>&1; then '
    'c=$(curl -sS -o /dev/null -w "%{http_code}" --connect-timeout 3 --max-time 5 "$1" 2>/dev/null); '
    'r=$?; echo "CURL:$r:$c"; '
    'elif command -v wget >/dev/null 2>&1; then '
    'o=$(wget -q -S --spider -T 5 -O /dev/null "$1" 2>&1); r=$?; '
    'c=$(printf "%s\\n" "$o" | awk "/^[[:space:]]*HTTP\\//{v=\\$2} END{print v}"); '
    'e="other"; '
    'printf "%s" "$o" | grep -qi "bad address\\|name or service\\|unknown host" && e="dns"; '
    'printf "%s" "$o" | grep -qi "connection refused" && e="refused"; '
    'printf "%s" "$o" | grep -qi "timed out" && e="timeout"; '
    'printf "%s" "$o" | grep -qi "reset by peer" && e="reset"; '
    'echo "WGET:$r:$c:$e"; '
    'else echo "NOTOOL:127::"; fi'
)

AI_PROBE_SH = (
    "python3 -c 'import urllib.request,urllib.error,sys;"
    "u=sys.argv[1];"
    "\ntry:\n r=urllib.request.urlopen(u,timeout=5); print(\"PY:0:\"+str(r.status))"
    "\nexcept urllib.error.HTTPError as e:\n print(\"PY:0:\"+str(e.code))"
    "\nexcept Exception:\n print(\"PY:1:\")' \"$1\" 2>/dev/null || "
    "python -c 'import urllib.request,urllib.error,sys;"
    "u=sys.argv[1];"
    "\ntry:\n r=urllib.request.urlopen(u,timeout=5); print(\"PY:0:\"+str(r.status))"
    "\nexcept urllib.error.HTTPError as e:\n print(\"PY:0:\"+str(e.code))"
    "\nexcept Exception:\n print(\"PY:1:\")' \"$1\" 2>/dev/null || echo 'NOTOOL:127:'"
)


def verify_sts_identity(
    sts_json_text: str,
    configured_role_arn: str,
    expected_session_name: str = EXPECTED_AUDIT_SESSION_NAME,
) -> tuple[bool, str]:
    """Verify STS caller identity against configured IAM role ARN purely in memory."""
    role_match = IAM_ROLE_ARN_RE.fullmatch((configured_role_arn or "").strip())
    if not role_match:
        return False, "configured_role_arn_invalid"
    expected_account, expected_role = role_match.group(1), role_match.group(2)
    try:
        data = json.loads(sts_json_text)
    except (TypeError, json.JSONDecodeError):
        return False, "sts_json_invalid"
    if not isinstance(data, dict):
        return False, "sts_fields_invalid"
    account = data.get("Account")
    arn = data.get("Arn")
    if not isinstance(account, str) or not isinstance(arn, str):
        return False, "sts_fields_invalid"
    if account != expected_account:
        return False, "sts_account_mismatch"
    arn_match = STS_ASSUMED_ROLE_ARN_RE.fullmatch(arn.strip())
    if not arn_match:
        return False, "sts_arn_invalid"
    arn_account, arn_role, arn_session = arn_match.group(1), arn_match.group(2), arn_match.group(3)
    if arn_account != expected_account:
        return False, "sts_account_mismatch"
    if arn_role != expected_role:
        return False, "sts_role_mismatch"
    if arn_session != expected_session_name:
        return False, "sts_session_mismatch"
    return True, "matched_configured_role"


def verify_ssm_destination(ssm_json_text: str, expected_instance_id: str) -> tuple[bool, str]:
    """Verify SSM describe-instance-information JSON matches exact configured Linux Online instance."""
    target = (expected_instance_id or "").strip()
    if not INSTANCE_ID_RE.fullmatch(target):
        return False, "configured_instance_id_invalid"
    try:
        data = json.loads(ssm_json_text)
    except (TypeError, json.JSONDecodeError):
        return False, "ssm_json_invalid"
    if not isinstance(data, dict):
        return False, "ssm_json_invalid"
    items = data.get("InstanceInformationList")
    if not isinstance(items, list) or len(items) == 0:
        return False, "ssm_target_missing"
    if len(items) != 1 or not isinstance(items[0], dict):
        return False, "ssm_target_ambiguous"
    entry = items[0]
    if entry.get("InstanceId") != target:
        return False, "ssm_target_mismatch"
    if entry.get("PingStatus") != "Online":
        return False, "ssm_target_not_online"
    if entry.get("PlatformType") != "Linux":
        return False, "ssm_target_not_linux"
    return True, "online_linux_instance"


def ssm_invocation_lookup_retryable(stderr: str) -> bool:
    return bool(re.search(r"\bInvocationDoesNotExist\b", stderr or ""))


def classify_ssm_send_error(stderr: str) -> str:
    """Map AWS SSM send-command stderr to a fixed safe enum without returning raw text."""
    text = (stderr or "").lower()
    if any(
        token in text
        for token in (
            "maxdocumentsizeexceeded",
            "exceeds the 100kb limit",
            "exceeds maximum allowed size",
            "maximum length",
            "document size",
            "too large",
            "argument list too long",
        )
    ):
        return "max_document_size_exceeded"
    if "invalidparameters" in text or "invalid parameter" in text:
        return "invalid_parameters"
    if "validationexception" in text or "parameter validation failed" in text:
        return "parameter_validation_error"
    if any(token in text for token in ("accessdenied", "unauthorizedoperation", "not authorized")):
        return "access_denied"
    if any(token in text for token in ("throttling", "rate exceeded", "toomanyrequests")):
        return "throttled"
    if any(token in text for token in ("invalidinstanceid", "invalidinstanceinformation")):
        return "invalid_instance"
    if any(token in text for token in ("command not found", "no such file or directory")):
        return "cli_unavailable"
    return "unknown_send_error"


def build_ssm_audit_parameters(
    raw_bytes: bytes, *, max_parameters_bytes: int = MAX_SSM_PARAMETERS_BYTES
) -> tuple[str, dict[str, int]]:
    """Build integrity-checked, zlib-compressed AWS-RunShellScript parameters JSON."""
    if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
        raise ValueError("audit script payload must be non-empty bytes")
    raw = bytes(raw_bytes)
    digest = hashlib.sha256(raw).hexdigest()
    compressed = zlib.compress(raw, level=9)
    encoded = base64.b64encode(compressed).decode("ascii")
    remote_script = (
        "python3 -E -s -c "
        "'import base64,hashlib,zlib;"
        f'raw=zlib.decompress(base64.b64decode("{encoded}"));'
        f'hashlib.sha256(raw).hexdigest()=="{digest}" or (_ for _ in ()).throw(SystemExit("integrity_mismatch"));'
        'exec(compile(raw,"audit_production_backend_readonly.py","exec"),{"__name__":"__main__"})'
        "'"
    )
    parameters_json = json.dumps({"commands": [remote_script]})
    metrics = {
        "raw_bytes": len(raw),
        "compressed_bytes": len(compressed),
        "encoded_bytes": len(encoded),
        "parameters_json_bytes": len(parameters_json.encode("utf-8")),
        "max_parameters_bytes": max_parameters_bytes,
    }
    if metrics["parameters_json_bytes"] > max_parameters_bytes:
        raise ValueError("ssm_parameters_exceed_safe_limit")
    return parameters_json, metrics


def _classify_docker_error(stderr: str, returncode: int) -> str:
    text = (stderr or "").lower()
    if "permission denied" in text or "got permission denied" in text:
        return "permission_denied"
    if any(
        token in text
        for token in (
            "cannot connect to the docker daemon",
            "is the docker daemon running",
            "error during connect",
            "no such file or directory",
            "docker.sock",
        )
    ):
        return "daemon_unavailable"
    if "no such object" in text or "no such container" in text or "no such image" in text:
        return "not_found"
    if returncode == 124:
        return "timeout"
    return "inspect_error"


def _call(argv: list[str], runner=subprocess.run, timeout: int = 5) -> tuple[int, str, str, str | None]:
    try:
        completed = runner(argv, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", "", "timeout"
    except PermissionError:
        return 126, "", "", "permission_denied"
    except OSError:
        return 127, "", "", "daemon_unavailable"
    if completed.returncode != 0:
        return (
            completed.returncode,
            completed.stdout or "",
            completed.stderr or "",
            _classify_docker_error(completed.stderr or "", completed.returncode),
        )
    return 0, completed.stdout or "", completed.stderr or "", None


def _safe_timestamp(value: str) -> str | None:
    v = (value or "").strip()
    if not v or v.startswith("0001-01-01"):
        return None
    return v if CREATED_AT_RE.fullmatch(v) else None


def _safe_image_digest(value: str) -> str | None:
    v = (value or "").strip()
    if IMAGE_DIGEST_RE.fullmatch(v) or INFRA_DIGEST_RE.fullmatch(v) or SHA256_ID_RE.fullmatch(v):
        return v
    return None


def _safe_int(value: str, default: int = 0) -> int:
    try:
        return int((value or "").strip())
    except ValueError:
        return default


def _inspect_image_digest(image_id: str, runner) -> str | None:
    if not SHA256_ID_RE.fullmatch(image_id or ""):
        return None
    rc, out, _, _ = _call(
        ["docker", "image", "inspect", "--format", "{{range .RepoDigests}}{{.}}\n{{end}}", image_id],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        return None
    for line in out.splitlines():
        safe = _safe_image_digest(line)
        if safe and "@sha256:" in safe:
            return safe
    return None


def _inspect_volume_created(volume_name: str, runner) -> str | None:
    if not SAFE_NAME_RE.fullmatch(volume_name or ""):
        return None
    rc, out, _, _ = _call(
        ["docker", "volume", "inspect", "--format", "{{.CreatedAt}}", volume_name],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        return None
    return _safe_timestamp(out)


def _scan_container_logs(container: str, runner) -> tuple[str, list[str]]:
    rc, out, err, err_cls = _call(
        ["docker", "logs", "--tail", "200", container],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        if err_cls in ("not_found", "permission_denied", "daemon_unavailable", "timeout"):
            return err_cls, []
        return "error", []
    combined = (out + "\n" + err)[:MAX_LOG_SCAN_BYTES]
    signatures = GATEWAY_LOG_SIGNATURES if container == GATEWAY_CONTAINER else APP_LOG_SIGNATURES
    flags = sorted(flag for flag, pattern in signatures if pattern.search(combined))
    return "ok", flags


def _empty_container(status: str, *, scan_logs: bool) -> dict:
    is_missing = status == "not_found"
    return {
        "inspect_status": status,
        "state": "missing" if is_missing else "unknown",
        "health": "missing" if is_missing else "unknown",
        "oom_killed": False if is_missing else None,
        "exit_code": None,
        "restart_count": None,
        "started_at": None,
        "finished_at": None,
        "image_id": None,
        "image_digest": None,
        "networks": [],
        "volumes": [],
        "log_scan_status": status if scan_logs else "skipped",
        "error_flags": [],
    }


def _inspect_container(name: str, runner, *, scan_logs: bool = False) -> dict:
    rc, out, _, err_cls = _call(
        ["docker", "inspect", "--format", CONTAINER_INSPECT_FORMAT, name],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        status = err_cls if err_cls in ALLOWED_INSPECT_STATUSES else "inspect_error"
        return _empty_container(status, scan_logs=scan_logs)

    parts = out.strip().split("|")
    if len(parts) < 11:
        return _empty_container("inspect_error", scan_logs=scan_logs)

    raw_state = parts[0].strip().lower()
    raw_health = parts[1].strip().lower()
    state = raw_state if raw_state in ALLOWED_CONTAINER_STATES else "unknown"
    health = raw_health if raw_health in ALLOWED_HEALTH_STATUSES else "unknown"
    image_id = parts[7].strip() if SHA256_ID_RE.fullmatch(parts[7].strip()) else None
    config_image_digest = _safe_image_digest(parts[8])
    image_digest = config_image_digest if (config_image_digest and "@sha256:" in config_image_digest) else None
    if image_digest is None and image_id is not None:
        image_digest = _inspect_image_digest(image_id, runner)

    networks = sorted({n.strip() for n in parts[9].split(",") if n.strip() in ALLOWLISTED_NETWORKS})
    volumes = []
    for entry in parts[10].split(";"):
        if "=" not in entry:
            continue
        vname, vdest = entry.split("=", 1)
        vname, vdest = vname.strip(), vdest.strip()
        if SAFE_NAME_RE.fullmatch(vname) and SAFE_PATH_RE.fullmatch(vdest):
            volumes.append({"name": vname, "destination": vdest, "created_at": _inspect_volume_created(vname, runner)})
        if len(volumes) >= 8:
            break

    log_scan_status = "skipped"
    error_flags: list[str] = []
    if scan_logs:
        log_scan_status, error_flags = _scan_container_logs(name, runner)

    return {
        "inspect_status": "present",
        "state": state,
        "health": health,
        "oom_killed": parts[2].strip().lower() == "true",
        "exit_code": _safe_int(parts[3]),
        "restart_count": max(0, _safe_int(parts[4])),
        "started_at": _safe_timestamp(parts[5]),
        "finished_at": _safe_timestamp(parts[6]),
        "image_id": image_id,
        "image_digest": image_digest,
        "networks": networks,
        "volumes": volumes,
        "log_scan_status": log_scan_status,
        "error_flags": error_flags,
    }


def _container_has_prod_alias(name: str, runner) -> bool | None:
    fmt = '{{with index .NetworkSettings.Networks "supportflow-production-ingress"}}{{range .Aliases}}{{.}},{{end}}{{end}}'
    rc, out, _, _ = _call(["docker", "inspect", "--format", fmt, name], runner=runner, timeout=5)
    if rc != 0:
        return None
    return "production-api" in {item.strip() for item in out.split(",") if item.strip()}


def _get_container_ingress_ipv4_internal(name: str, runner) -> str | None:
    """Internal helper ONLY: never emit the returned IPv4 string in audit output."""
    fmt = '{{with index .NetworkSettings.Networks "supportflow-production-ingress"}}{{.IPAddress}}{{end}}'
    rc, out, _, _ = _call(["docker", "inspect", "--format", fmt, name], runner=runner, timeout=5)
    if rc != 0:
        return None
    try:
        return str(ipaddress.IPv4Address(out.strip()))
    except ipaddress.AddressValueError:
        return None


def _probe_dns_from_gateway(containers: dict, runner) -> dict:
    empty = {
        "status": "container_not_found",
        "address_count": 0,
        "matches_api_1": False,
        "matches_api_2": False,
        "unexpected_address_count": 0,
    }
    gw = containers.get(GATEWAY_CONTAINER, {})
    if gw.get("inspect_status") == "not_found":
        return empty
    if gw.get("inspect_status") in INCOMPLETE_INSPECT_STATUSES:
        return {**empty, "status": "probe_error" if gw["inspect_status"] == "inspect_error" else gw["inspect_status"]}
    if gw.get("state") != "running":
        return {**empty, "status": "container_not_running"}

    api1_ip = _get_container_ingress_ipv4_internal("supportflow-production-api-1-1", runner)
    api2_ip = _get_container_ingress_ipv4_internal("supportflow-production-api-2-1", runner)

    rc, out, _, err_cls = _call(
        ["docker", "exec", GATEWAY_CONTAINER, "sh", "-c", DNS_PROBE_SH, "_", "production-api"],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        status = err_cls if err_cls in ("permission_denied", "daemon_unavailable", "timeout") else "probe_error"
        return {**empty, "status": status}
    if "__NO_DNS_TOOL__" in out:
        return {**empty, "status": "probe_unavailable"}

    resolved_ips: set[str] = set()
    for token in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", out):
        try:
            ip = str(ipaddress.IPv4Address(token))
        except ipaddress.AddressValueError:
            continue
        if ip != "127.0.0.11":
            resolved_ips.add(ip)

    if not resolved_ips:
        return {**empty, "status": "unresolved"}
    expected_ips = {ip for ip in (api1_ip, api2_ip) if ip}
    unexpected = len(resolved_ips - expected_ips) if expected_ips else len(resolved_ips)
    return {
        "status": "resolved",
        "address_count": len(resolved_ips),
        "matches_api_1": bool(api1_ip and api1_ip in resolved_ips),
        "matches_api_2": bool(api2_ip and api2_ip in resolved_ips),
        "unexpected_address_count": unexpected,
    }


def _parse_http_probe_line(line: str) -> dict:
    s = (line or "").strip().splitlines()
    if not s:
        return {"status": "probe_error", "http_code": 0}
    parts = s[-1].split(":")
    tool = parts[0] if parts else ""
    if tool == "NOTOOL":
        return {"status": "probe_unavailable", "http_code": 0}
    rc = _safe_int(parts[1] if len(parts) > 1 else "1", default=1)
    code_raw = parts[2] if len(parts) > 2 else ""
    code = int(code_raw) if re.fullmatch(r"[1-5][0-9]{2}", code_raw) else 0
    if code == 200:
        return {"status": "ok", "http_code": code}
    if code >= 100:
        return {"status": "http_error", "http_code": code}
    if tool == "CURL":
        mapping = {6: "dns_failed", 7: "connection_refused", 28: "timeout", 52: "reset", 56: "reset"}
        return {"status": mapping.get(rc, "probe_error"), "http_code": 0}
    if tool == "WGET":
        reason = parts[3] if len(parts) > 3 else "other"
        mapping = {"dns": "dns_failed", "refused": "connection_refused", "timeout": "timeout", "reset": "reset"}
        return {"status": mapping.get(reason, "probe_error"), "http_code": 0}
    return {"status": "probe_error", "http_code": 0}


def _probe_http_in_container(container: str, containers: dict, url: str, runner, *, use_python: bool = False) -> dict:
    info = containers.get(container, {})
    if info.get("inspect_status") == "not_found":
        return {"status": "container_not_found", "http_code": 0}
    if info.get("inspect_status") in INCOMPLETE_INSPECT_STATUSES:
        return {"status": "probe_error" if info["inspect_status"] in ("timeout", "inspect_error") else info["inspect_status"], "http_code": 0}
    if info.get("state") != "running":
        return {"status": "container_not_running", "http_code": 0}
    script = AI_PROBE_SH if use_python else HTTP_PROBE_SH
    rc, out, _, err_cls = _call(
        ["docker", "exec", container, "sh", "-c", script, "_", url],
        runner=runner,
        timeout=8,
    )
    if rc != 0:
        status = err_cls if err_cls in ("permission_denied", "daemon_unavailable", "timeout") else "probe_error"
        return {"status": status, "http_code": 0}
    return _parse_http_probe_line(out)


def _check_gateway_nginx(containers: dict, runner) -> dict:
    gw = containers.get(GATEWAY_CONTAINER, {})
    if gw.get("inspect_status") == "not_found":
        return {"config_test": "container_not_found", "has_production_upstream": None, "has_staging_upstream": None}
    if gw.get("inspect_status") in INCOMPLETE_INSPECT_STATUSES:
        st = "probe_error" if gw["inspect_status"] == "inspect_error" else gw["inspect_status"]
        return {"config_test": st, "has_production_upstream": None, "has_staging_upstream": None}
    if gw.get("state") != "running":
        return {"config_test": "container_not_running", "has_production_upstream": None, "has_staging_upstream": None}
    rc, _, _, err_cls = _call(["docker", "exec", GATEWAY_CONTAINER, "nginx", "-t"], runner=runner, timeout=5)
    if rc == 0:
        config_test = "ok"
    elif err_cls in ("permission_denied", "daemon_unavailable", "timeout"):
        config_test = err_cls
    else:
        config_test = "failed"
    rc_cfg, out_cfg, _, _ = _call(
        [
            "docker", "exec", GATEWAY_CONTAINER, "sh", "-c",
            "grep -qs 'production-api:8080' /etc/nginx/conf.d/default.conf && echo P; "
            "grep -qs 'staging-api:8080' /etc/nginx/conf.d/default.conf && echo S; true",
        ],
        runner=runner,
        timeout=5,
    )
    if rc_cfg != 0:
        return {"config_test": config_test, "has_production_upstream": None, "has_staging_upstream": None}
    tokens = set(out_cfg.split())
    return {
        "config_test": config_test,
        "has_production_upstream": "P" in tokens,
        "has_staging_upstream": "S" in tokens,
    }


def _file_metadata(path: Path) -> dict:
    try:
        st = path.lstat()
    except OSError:
        return {"exists": False, "is_regular_file": False, "mode_octal": None, "size_bytes": 0}
    is_reg = stat.S_ISREG(st.st_mode)
    mode = f"0{stat.S_IMODE(st.st_mode):03o}"
    return {
        "exists": True,
        "is_regular_file": is_reg,
        "mode_octal": mode if MODE_OCTAL_RE.fullmatch(mode) else None,
        "size_bytes": int(st.st_size) if is_reg else 0,
    }


def _read_state_images_file(path: Path) -> dict:
    meta = _file_metadata(path)
    if not meta["exists"] or not meta["is_regular_file"] or meta["size_bytes"] > MAX_STATE_BYTES:
        return {"exists": bool(meta["exists"]), "valid_backend_digests": False, "mtime": None, "images": {}}
    try:
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"exists": True, "valid_backend_digests": False, "mtime": None, "images": {}}
    images: dict[str, str | None] = {}
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if key not in STATE_IMAGE_KEYS:
            continue
        val = val.strip().strip('"').strip("'")
        images[key] = val if IMAGE_KEY_REGEXES[key].fullmatch(val) else "invalid_digest"
    valid_backend = all(
        isinstance(images.get(k), str) and bool(IMAGE_KEY_REGEXES[k].fullmatch(images[k]))
        for k in REQUIRED_BACKEND_IMAGE_KEYS
    )
    return {"exists": True, "valid_backend_digests": valid_backend, "mtime": mtime, "images": images}


def _read_compose_postgres_pin(compose_path: Path) -> str | None:
    """Extract only the pinned postgres server image digest from compose.release.yml."""
    try:
        if not compose_path.is_file() or compose_path.stat().st_size > MAX_STATE_BYTES:
            return None
        lines = compose_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    in_services = False
    in_postgres = False
    for line in lines:
        if re.match(r"^services:\s*$", line):
            in_services = True
            in_postgres = False
            continue
        if in_services and re.match(r"^[A-Za-z0-9_-]+:", line):
            in_services = False
            in_postgres = False
            continue
        if in_services:
            if re.match(r"^  postgres:\s*$", line):
                in_postgres = True
                continue
            if in_postgres and re.match(r"^  [A-Za-z0-9_-]+:\s*$", line):
                in_postgres = False
                continue
            if in_postgres:
                m = COMPOSE_POSTGRES_IMAGE_RE.match(line)
                if m:
                    return m.group(1)
    return None


def _compare_digest(actual_digest: str | None, expected_digest: str | None, inspect_status: str | None, regex) -> str:
    if inspect_status != "present":
        return "unknown_missing_evidence"
    if not actual_digest or not expected_digest or not regex.fullmatch(expected_digest):
        return "unknown_missing_evidence"
    return "match" if actual_digest == expected_digest else "mismatch"


def _collect_release_state(base: Path, containers: dict, errors: list[str]) -> dict:
    prod_state_dir = base / ".deploy-state/production"
    current = _read_state_images_file(prod_state_dir / "current-images.env")
    previous = _read_state_images_file(prod_state_dir / "previous-images.env")
    ai_current = _read_state_images_file(base / ".deploy-state/ai-runtime/current-images.env")
    ai_previous = _read_state_images_file(base / ".deploy-state/ai-runtime/previous-images.env")

    recent_releases = []
    releases_dir = prod_state_dir / "releases"
    try:
        if releases_dir.is_dir():
            candidates = []
            for child in releases_dir.iterdir():
                if not child.is_dir() or not RELEASE_ID_RE.fullmatch(child.name):
                    continue
                img_file = child / "images.env"
                if img_file.is_file():
                    candidates.append((img_file.stat().st_mtime, child.name, img_file))
            candidates.sort(key=lambda item: item[0], reverse=True)
            for _, rel_id, img_file in candidates[:MAX_RELEASES]:
                info = _read_state_images_file(img_file)
                is_pending = bool(
                    current["mtime"] and info["mtime"] and info["mtime"] > current["mtime"]
                ) or (not current["exists"] and info["valid_backend_digests"])
                recent_releases.append({
                    "release_id": rel_id,
                    "mtime": info["mtime"],
                    "valid_backend_digests": info["valid_backend_digests"],
                    "pending": is_pending,
                    "images": info["images"],
                })
    except OSError:
        errors.append("state_read_error")

    api1 = containers.get("supportflow-production-api-1-1", {})
    api2 = containers.get("supportflow-production-api-2-1", {})
    worker = containers.get("supportflow-production-worker-1", {})
    migration = containers.get("supportflow-production-migration-1", {})
    seed_roles = containers.get("supportflow-production-seed-roles-1", {})
    postgres = containers.get("supportflow-production-postgres-1", {})

    state_pg_img = current["images"].get("POSTGRES_IMAGE")
    compose_pg_pin = _read_compose_postgres_pin(base / "deploy/compose.release.yml")
    if isinstance(state_pg_img, str) and IMAGE_KEY_REGEXES["POSTGRES_IMAGE"].fullmatch(state_pg_img):
        expected_pg_digest = state_pg_img
        expected_pg_source = "state_postgres_image"
    elif compose_pg_pin:
        expected_pg_digest = compose_pg_pin
        expected_pg_source = "compose_release_pin"
    else:
        expected_pg_digest = None
        expected_pg_source = "missing"

    digest_comparison = {
        "api_1_vs_api_image": _compare_digest(api1.get("image_digest"), current["images"].get("API_IMAGE"), api1.get("inspect_status"), IMAGE_KEY_REGEXES["API_IMAGE"]),
        "api_2_vs_api_image": _compare_digest(api2.get("image_digest"), current["images"].get("API_IMAGE"), api2.get("inspect_status"), IMAGE_KEY_REGEXES["API_IMAGE"]),
        "worker_vs_worker_image": _compare_digest(worker.get("image_digest"), current["images"].get("WORKER_IMAGE"), worker.get("inspect_status"), IMAGE_KEY_REGEXES["WORKER_IMAGE"]),
        "migration_vs_database_image_migrator": _compare_digest(migration.get("image_digest"), current["images"].get("DATABASE_IMAGE"), migration.get("inspect_status"), IMAGE_KEY_REGEXES["DATABASE_IMAGE"]),
        "seed_roles_vs_database_image_migrator": _compare_digest(seed_roles.get("image_digest"), current["images"].get("DATABASE_IMAGE"), seed_roles.get("inspect_status"), IMAGE_KEY_REGEXES["DATABASE_IMAGE"]),
        "postgres_server_vs_postgres_image": _compare_digest(postgres.get("image_digest"), expected_pg_digest, postgres.get("inspect_status"), IMAGE_KEY_REGEXES["POSTGRES_IMAGE"]),
        "postgres_expected_source": expected_pg_source,
        "postgres_expected_digest": expected_pg_digest,
    }

    runtime_and_migrator_keys = (
        "api_1_vs_api_image",
        "api_2_vs_api_image",
        "worker_vs_worker_image",
        "migration_vs_database_image_migrator",
    )
    runtime_statuses = [digest_comparison[k] for k in runtime_and_migrator_keys]
    if any(s == "mismatch" for s in runtime_statuses):
        current_matches_running: bool | None = False
    elif all(s == "match" for s in runtime_statuses):
        current_matches_running = True
    else:
        current_matches_running = None

    return {
        "deploy_env_production": _file_metadata(base / "deploy/.env.production"),
        "deploy_env_ai_runtime": _file_metadata(base / "deploy/.env.ai-runtime"),
        "compose_release_exists": (base / "deploy/compose.release.yml").is_file(),
        "current": current,
        "previous": previous,
        "digest_comparison": digest_comparison,
        "current_matches_running": current_matches_running,
        "has_pending_release": any(r["pending"] for r in recent_releases),
        "has_verified_lkg_evidence": bool(
            (current["valid_backend_digests"] and current_matches_running is True)
            or previous["valid_backend_digests"]
        ),
        "recent_releases": recent_releases,
        "ai_runtime": {
            "current_exists": ai_current["exists"],
            "current_image": ai_current["images"].get("AI_IMAGE"),
            "previous_exists": ai_previous["exists"],
            "previous_image": ai_previous["images"].get("AI_IMAGE"),
        },
    }


def _collect_networks(runner, errors: list[str]) -> dict:
    result = {}
    for net in ALLOWLISTED_NETWORKS:
        rc, out, _, err_cls = _call(
            ["docker", "network", "inspect", "--format", "{{.Internal}}", net],
            runner=runner,
            timeout=5,
        )
        if rc == 0:
            result[net] = {"exists": True, "internal": out.strip().lower() == "true"}
        elif err_cls == "not_found":
            result[net] = {"exists": False, "internal": False}
        else:
            errors.append("network_inspect_error")
            result[net] = {"exists": None, "internal": False}
    return result


def _collect_volumes(runner, containers: dict, errors: list[str]) -> dict:
    rc, out, _, err_cls = _call(
        ["docker", "volume", "ls", "--format", "{{.Name}}"],
        runner=runner,
        timeout=5,
    )
    pg_container = containers.get("supportflow-production-postgres-1", {})
    pg_status = pg_container.get("inspect_status")
    if rc != 0:
        status = err_cls if err_cls in ALLOWED_VOLUME_LIST_STATUSES else "inspect_error"
        code_map = {
            "permission_denied": "volume_list_permission_denied",
            "timeout": "volume_list_timeout",
            "daemon_unavailable": "volume_list_daemon_unavailable",
        }
        errors.append(code_map.get(status, "volume_list_error"))
        return {
            "status": status,
            "volumes": [],
            "production_postgres_volume": {"present": None, "created_at": None, "mounted_by_postgres": None},
            "staging_postgres_volume_present": None,
        }
    names = sorted(n.strip() for n in out.splitlines() if n.strip().startswith("supportflow-") and SAFE_NAME_RE.fullmatch(n.strip()))
    volumes = []
    prod_pg_created = None
    for name in names[:MAX_VOLUMES]:
        created = _inspect_volume_created(name, runner)
        volumes.append({"name": name, "created_at": created})
        if name == "supportflow-production-postgres-data":
            prod_pg_created = created
    if pg_status == "present":
        mounted_pg: bool | None = any(
            v.get("name") == "supportflow-production-postgres-data" and v.get("destination") == "/var/lib/postgresql/data"
            for v in pg_container.get("volumes", [])
        )
    elif pg_status == "not_found":
        mounted_pg = False
    else:
        mounted_pg = None
    return {
        "status": "ok",
        "volumes": volumes,
        "production_postgres_volume": {
            "present": "supportflow-production-postgres-data" in names,
            "created_at": prod_pg_created,
            "mounted_by_postgres": mounted_pg,
        },
        "staging_postgres_volume_present": "supportflow-staging-postgres-data" in names,
    }


def _collect_host_resources(runner, errors: list[str]) -> dict:
    ram = {"total_mib": 0, "available_mib": 0, "swap_total_mib": 0, "swap_free_mib": 0}
    try:
        meminfo = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
        mapping = {
            "MemTotal:": "total_mib",
            "MemAvailable:": "available_mib",
            "SwapTotal:": "swap_total_mib",
            "SwapFree:": "swap_free_mib",
        }
        for line in meminfo.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] in mapping:
                ram[mapping[parts[0]]] = _safe_int(parts[1]) // 1024
    except OSError:
        errors.append("ram_read_error")

    disk = {}
    for label, mount in (("root", "/"), ("docker", "/var/lib/docker")):
        try:
            st = os.statvfs(mount)
            total = (st.f_blocks * st.f_frsize) // (1024 * 1024)
            avail = (st.f_bavail * st.f_frsize) // (1024 * 1024)
            used = max(0, total - ((st.f_bfree * st.f_frsize) // (1024 * 1024)))
            pct = int(round((used * 100.0) / total)) if total > 0 else 0
            disk[label] = {"total_mib": total, "used_mib": used, "avail_mib": avail, "use_pct": pct}
        except (AttributeError, OSError):
            if label == "root":
                errors.append("disk_read_error")
            disk[label] = {"total_mib": 0, "used_mib": 0, "avail_mib": 0, "use_pct": 0}

    oom_status = "unavailable"
    oom_events = 0
    rc, out, _, err_cls = _call(["journalctl", "-k", "--no-pager", "-n", "200"], runner=runner, timeout=3)
    if rc == 0:
        oom_status = "ok"
        oom_events = len(re.findall(r"(?i)(out of memory:|killed process|oom-kill)", out))
    elif err_cls == "permission_denied":
        oom_status = "permission_denied"
    elif err_cls == "timeout":
        oom_status = "timeout"
    else:
        rc2, out2, _, err_cls2 = _call(["dmesg"], runner=runner, timeout=3)
        if rc2 == 0:
            oom_status = "ok"
            oom_events = len(re.findall(r"(?i)(out of memory:|killed process|oom-kill)", out2))
        elif err_cls2 == "permission_denied":
            oom_status = "permission_denied"

    return {"ram": ram, "disk": disk, "kernel_oom": {"status": oom_status, "event_count": oom_events}}


def _count_extra_production_containers(runner) -> int | None:
    rc, out, _, _ = _call(
        ["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=supportflow-production", "--format", "{{.Names}}"],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        return None
    allow = set(PRODUCTION_CORE_CONTAINERS + PRODUCTION_JOB_CONTAINERS)
    return len([n.strip() for n in out.splitlines() if n.strip() and n.strip() not in allow])


def _get_infra_git_sha(base: Path, runner, errors: list[str]) -> str | None:
    if not (base / ".git").exists():
        return None
    rc, out, _, _ = _call(["git", "-C", str(base), "rev-parse", "HEAD"], runner=runner, timeout=3)
    sha = out.strip()
    if rc == 0 and SHA40_RE.fullmatch(sha):
        return sha
    errors.append("git_sha_unavailable")
    return None


def _has_incomplete_probe(probes: dict) -> bool:
    dns_st = probes.get("dns_production_api_from_gateway", {}).get("status")
    ng_st = probes.get("gateway_nginx", {}).get("config_test")
    if dns_st in INCOMPLETE_PROBE_STATUSES or ng_st in INCOMPLETE_PROBE_STATUSES:
        return True
    for key in ("api_1_ready", "api_2_ready", "gateway_to_production_ready"):
        if probes.get(key, {}).get("status") in INCOMPLETE_PROBE_STATUSES:
            return True
    return False


def _classify_production(containers: dict, release_state: dict, volumes: dict, probes: dict) -> tuple[str, str, str, str]:
    """Return (classification, target_evidence_status, readiness_status, host_identity_status)."""
    has_env = bool(release_state.get("deploy_env_production", {}).get("exists"))
    has_cur = bool(release_state.get("current", {}).get("exists"))
    has_prev = bool(release_state.get("previous", {}).get("exists"))
    vol_status = volumes.get("status")
    pg_vol_present = volumes.get("production_postgres_volume", {}).get("present")
    staging_vol_present = volumes.get("staging_postgres_volume_present")
    has_staging_container = any(containers.get(n, {}).get("inspect_status") == "present" for n in STAGING_CONTAINERS)
    has_staging_evidence = has_staging_container or (staging_vol_present is True)

    if has_env and (has_cur or has_prev or pg_vol_present is True):
        evidence = "confirmed_production_artifacts"
    elif has_env or has_cur or has_prev or pg_vol_present is True:
        evidence = "partial_production_artifacts"
    elif vol_status != "ok":
        evidence = "unknown"
    else:
        evidence = "no_production_artifacts"

    prod_and_gw = [containers.get(n, {}) for n in PRODUCTION_CRITICAL_CONTAINERS]
    prod_statuses = [c.get("inspect_status") for c in prod_and_gw]
    job_statuses = [containers.get(n, {}).get("inspect_status") for n in PRODUCTION_JOB_CONTAINERS]
    all_relevant_statuses = prod_statuses + job_statuses

    has_any_prod_present = any(
        containers.get(n, {}).get("inspect_status") == "present"
        for n in (PRODUCTION_CORE_CONTAINERS + PRODUCTION_JOB_CONTAINERS)
    )
    has_any_incomplete = any(s in INCOMPLETE_INSPECT_STATUSES for s in all_relevant_statuses) or vol_status != "ok"

    if has_any_prod_present or evidence in ("confirmed_production_artifacts", "partial_production_artifacts"):
        host_identity = "production_evidence_present"
    elif has_any_incomplete:
        host_identity = "unverified"
    elif has_staging_evidence:
        host_identity = "staging_only_detected"
    else:
        host_identity = "no_production_or_staging_evidence"

    # Never conflate permission_denied, daemon_unavailable, timeout, or inspect_error with stopped/missing.
    if any(s == "permission_denied" for s in prod_statuses) or vol_status == "permission_denied":
        return "inspect_permission_denied", evidence, "unknown", host_identity
    if any(s == "daemon_unavailable" for s in prod_statuses) or vol_status == "daemon_unavailable":
        return "docker_unavailable", evidence, "unknown", host_identity
    if any(s in ("timeout", "inspect_error") for s in prod_statuses) or vol_status in ("timeout", "inspect_error"):
        return "audit_incomplete", evidence, "unknown", host_identity

    core = [containers.get(n, {}) for n in PRODUCTION_CORE_CONTAINERS]
    present_core = [c for c in core if c.get("inspect_status") == "present"]
    if not present_core:
        if evidence == "unknown":
            return "audit_incomplete", evidence, "unknown", host_identity
        if evidence == "no_production_artifacts":
            return "production_ambiguous_or_wrong_target", evidence, "not_ready", host_identity
        return "production_missing", evidence, "not_ready", host_identity

    running_core = [c for c in present_core if c.get("state") == "running"]
    if not running_core:
        return "production_stopped", evidence, "not_ready", host_identity

    api1 = containers.get("supportflow-production-api-1-1", {})
    api2 = containers.get("supportflow-production-api-2-1", {})
    worker = containers.get("supportflow-production-worker-1", {})
    pg = containers.get("supportflow-production-postgres-1", {})
    clamav = containers.get("supportflow-production-clamav-1", {})
    gw = containers.get(GATEWAY_CONTAINER, {})
    dns = probes.get("dns_production_api_from_gateway", {})
    gw_ng = probes.get("gateway_nginx", {})
    api1_p = probes.get("api_1_ready", {})
    api2_p = probes.get("api_2_ready", {})
    gw_p = probes.get("gateway_to_production_ready", {})

    definitive_failure = (
        api1.get("state") != "running"
        or api2.get("state") != "running"
        or worker.get("state") != "running"
        or pg.get("state") != "running"
        or clamav.get("state") != "running"
        or gw.get("state") != "running"
        or api1.get("health") != "healthy"
        or api2.get("health") != "healthy"
        or pg.get("health") != "healthy"
        or clamav.get("health") != "healthy"
        or gw.get("health") != "healthy"
        or api1.get("has_production_api_alias") is False
        or api2.get("has_production_api_alias") is False
        or gw_ng.get("config_test") == "failed"
        or gw_ng.get("has_production_upstream") is False
        or dns.get("status") == "unresolved"
        or (
            dns.get("status") == "resolved"
            and (
                dns.get("matches_api_1") is not True
                or dns.get("matches_api_2") is not True
                or dns.get("address_count") != 2
                or dns.get("unexpected_address_count") != 0
            )
        )
        or api1_p.get("status") in ("http_error", "dns_failed", "connection_refused", "reset")
        or api2_p.get("status") in ("http_error", "dns_failed", "connection_refused", "reset")
        or gw_p.get("status") in ("http_error", "dns_failed", "connection_refused", "reset")
    )
    if definitive_failure:
        return "production_running_not_ready", evidence, "not_ready", host_identity

    if _has_incomplete_probe(probes) or api1.get("has_production_api_alias") is None or api2.get("has_production_api_alias") is None or gw_ng.get("has_production_upstream") is None:
        return "audit_incomplete", evidence, "unknown", host_identity

    ready_ok = (
        gw_ng.get("config_test") == "ok"
        and gw_ng.get("has_production_upstream") is True
        and api1.get("has_production_api_alias") is True
        and api2.get("has_production_api_alias") is True
        and dns.get("status") == "resolved"
        and dns.get("matches_api_1") is True
        and dns.get("matches_api_2") is True
        and dns.get("address_count") == 2
        and dns.get("unexpected_address_count") == 0
        and api1_p.get("status") == "ok" and api1_p.get("http_code") == 200
        and api2_p.get("status") == "ok" and api2_p.get("http_code") == 200
        and gw_p.get("status") == "ok" and gw_p.get("http_code") == 200
    )
    if ready_ok:
        return "production_running_ready", evidence, "ready", host_identity
    return "production_running_not_ready", evidence, "not_ready", host_identity


def collect_audit(*, base: Path = BASE, runner=subprocess.run) -> dict:
    errors: list[str] = []
    containers = {
        name: _inspect_container(name, runner, scan_logs=(name in LOG_SCAN_CONTAINERS))
        for name in ALL_ALLOWLISTED_CONTAINERS
    }
    for name in ("supportflow-production-api-1-1", "supportflow-production-api-2-1"):
        if containers[name]["inspect_status"] == "present":
            containers[name]["has_production_api_alias"] = _container_has_prod_alias(name, runner)
        elif containers[name]["inspect_status"] == "not_found":
            containers[name]["has_production_api_alias"] = False
        else:
            containers[name]["has_production_api_alias"] = None

    networks = _collect_networks(runner, errors)
    volumes = _collect_volumes(runner, containers, errors)
    release_state = _collect_release_state(base, containers, errors)
    resources = _collect_host_resources(runner, errors)
    extra_prod_count = _count_extra_production_containers(runner)
    infra_git_sha = _get_infra_git_sha(base, runner, errors)

    probes = {
        "dns_production_api_from_gateway": _probe_dns_from_gateway(containers, runner),
        "gateway_nginx": _check_gateway_nginx(containers, runner),
        "api_1_ready": _probe_http_in_container("supportflow-production-api-1-1", containers, "http://127.0.0.1:8080/health/ready", runner),
        "api_2_ready": _probe_http_in_container("supportflow-production-api-2-1", containers, "http://127.0.0.1:8080/health/ready", runner),
        "gateway_to_production_ready": _probe_http_in_container(GATEWAY_CONTAINER, containers, "http://production-api:8080/health/ready", runner),
        "gateway_to_staging_ready": _probe_http_in_container(GATEWAY_CONTAINER, containers, "http://staging-api:8080/health/ready", runner),
        "ai": {
            ai_name: {
                "ready": _probe_http_in_container(ai_name, containers, "http://127.0.0.1:8000/health/ready", runner, use_python=True),
                "embedding": _probe_http_in_container(ai_name, containers, "http://127.0.0.1:8000/health/embedding", runner, use_python=True),
            }
            for ai_name in AI_CONTAINER_CANDIDATES
        },
    }

    classification, evidence, readiness_status, host_identity_status = _classify_production(
        containers, release_state, volumes, probes
    )
    for c in containers.values():
        s = c.get("inspect_status")
        if s == "permission_denied":
            errors.append("docker_permission_denied")
        elif s == "daemon_unavailable":
            errors.append("docker_unavailable")
        elif s == "timeout":
            errors.append("docker_timeout")
        elif s == "inspect_error":
            errors.append("docker_inspect_error")
    if _has_incomplete_probe(probes):
        errors.append("probe_incomplete")

    unique_errors = sorted(e for e in set(errors) if e in ALLOWED_SAFE_ERROR_CODES)
    partial_error_prefixes = ("docker_", "volume_list_", "network_inspect_")
    evidence_status = "partial" if (
        classification in ("inspect_permission_denied", "docker_unavailable", "audit_incomplete")
        or any(e.startswith(partial_error_prefixes) or e == "probe_incomplete" for e in unique_errors)
    ) else "complete"

    return {
        "schema_version": SCHEMA_VERSION,
        "target": TARGET,
        "readonly": True,
        "status": evidence_status,
        "evidence_status": evidence_status,
        "readiness_status": readiness_status,
        "production_runtime_classification": classification,
        "target_evidence_status": evidence,
        "host_identity_status": host_identity_status,
        "destination_identity_status": "unverified",
        "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "infra_git_sha": infra_git_sha,
        "extra_production_container_count": extra_prod_count,
        "containers": containers,
        "networks": networks,
        "volumes": volumes,
        "release_state": release_state,
        "probes": probes,
        "host_resources": resources,
        "errors": unique_errors,
    }


def _check_safe_string(value: str) -> bool:
    if "\n" in value or "\r" in value or "\x00" in value:
        return False
    if CREATED_AT_RE.fullmatch(value):
        return True
    if IPV4_RE.search(value) or IPV6_RE.search(value) or SECRET_LEAK_RE.search(value):
        return False
    return True


def _walk_validate(obj) -> bool:
    if obj is None or isinstance(obj, (bool, int)):
        return True
    if isinstance(obj, str):
        return _check_safe_string(obj)
    if isinstance(obj, list):
        return all(_walk_validate(item) for item in obj)
    if isinstance(obj, dict):
        return all(
            isinstance(k, str) and _check_safe_string(k) and _walk_validate(v)
            for k, v in obj.items()
        )
    return False


def is_valid_audit_output(payload: str, expected_status: str) -> bool:
    """Strictly validate serialized audit JSON against allowlist and leak guards."""
    if not isinstance(payload, str) or expected_status not in ("complete", "partial"):
        return False
    if len(payload.encode("utf-8")) > MAX_SSM_OUTPUT_BYTES:
        return False
    try:
        data = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict):
        return False
    required_top_keys = {
        "schema_version", "target", "readonly", "status", "evidence_status",
        "readiness_status", "production_runtime_classification", "target_evidence_status",
        "host_identity_status", "destination_identity_status",
        "collected_at", "infra_git_sha", "extra_production_container_count",
        "containers", "networks", "volumes", "release_state", "probes",
        "host_resources", "errors",
    }
    if set(data.keys()) != required_top_keys:
        return False
    if (
        data.get("schema_version") != SCHEMA_VERSION
        or data.get("target") != TARGET
        or data.get("readonly") is not True
        or data.get("status") != expected_status
        or data.get("evidence_status") != expected_status
        or data.get("readiness_status") not in ALLOWED_READINESS_STATUSES
        or data.get("production_runtime_classification") not in ALLOWED_CLASSIFICATIONS
        or data.get("target_evidence_status") not in ALLOWED_TARGET_EVIDENCE
        or data.get("host_identity_status") not in ALLOWED_HOST_IDENTITY_STATUSES
        or data.get("destination_identity_status") not in ALLOWED_DESTINATION_IDENTITY_STATUSES
    ):
        return False
    if not isinstance(data.get("containers"), dict) or set(data["containers"].keys()) != set(ALL_ALLOWLISTED_CONTAINERS):
        return False
    for cdata in data["containers"].values():
        if not isinstance(cdata, dict):
            return False
        if (
            cdata.get("inspect_status") not in ALLOWED_INSPECT_STATUSES
            or cdata.get("state") not in ALLOWED_CONTAINER_STATES
            or cdata.get("health") not in ALLOWED_HEALTH_STATUSES
            or cdata.get("log_scan_status") not in (ALLOWED_LOG_SCAN_STATUSES | {"skipped"})
        ):
            return False
        flags = cdata.get("error_flags", [])
        if not isinstance(flags, list) or not all(f in ALLOWED_ERROR_FLAGS for f in flags):
            return False
    if not isinstance(data.get("errors"), list) or not all(e in ALLOWED_SAFE_ERROR_CODES for e in data["errors"]):
        return False
    if not isinstance(data.get("networks"), dict) or not set(data["networks"].keys()).issubset(set(ALLOWLISTED_NETWORKS)):
        return False
    probes = data.get("probes")
    if not isinstance(probes, dict):
        return False
    if probes.get("dns_production_api_from_gateway", {}).get("status") not in ALLOWED_DNS_STATUSES:
        return False
    if probes.get("gateway_nginx", {}).get("config_test") not in ALLOWED_NGINX_CHECK_STATUSES:
        return False
    for key in ("api_1_ready", "api_2_ready", "gateway_to_production_ready", "gateway_to_staging_ready"):
        if probes.get(key, {}).get("status") not in ALLOWED_PROBE_STATUSES:
            return False
    ai_probes = probes.get("ai")
    if not isinstance(ai_probes, dict) or not set(ai_probes.keys()).issubset(set(AI_CONTAINER_CANDIDATES)):
        return False
    for ai_entry in ai_probes.values():
        if not isinstance(ai_entry, dict):
            return False
        for pkey in ("ready", "embedding"):
            if ai_entry.get(pkey, {}).get("status") not in ALLOWED_PROBE_STATUSES:
                return False
    volumes = data.get("volumes")
    if not isinstance(volumes, dict) or volumes.get("status") not in ALLOWED_VOLUME_LIST_STATUSES:
        return False
    if not isinstance(volumes.get("volumes"), list) or not isinstance(volumes.get("production_postgres_volume"), dict):
        return False
    release_state = data.get("release_state")
    if not isinstance(release_state, dict) or not isinstance(release_state.get("recent_releases"), list):
        return False
    dc = release_state.get("digest_comparison")
    if not isinstance(dc, dict):
        return False
    for key in (
        "api_1_vs_api_image",
        "api_2_vs_api_image",
        "worker_vs_worker_image",
        "migration_vs_database_image_migrator",
        "seed_roles_vs_database_image_migrator",
        "postgres_server_vs_postgres_image",
    ):
        if dc.get(key) not in ALLOWED_DIGEST_MATCH_STATUSES:
            return False
    if dc.get("postgres_expected_source") not in ALLOWED_POSTGRES_EXPECTED_SOURCES:
        return False
    if data.get("host_resources", {}).get("kernel_oom", {}).get("status") not in ALLOWED_OOM_SCAN_STATUSES:
        return False
    extra = data.get("extra_production_container_count")
    if extra is not None and not isinstance(extra, int):
        return False
    return _walk_validate(data)


def main() -> int:
    try:
        report = collect_audit()
        payload = json.dumps(report, sort_keys=True, separators=(",", ":"))
        expected = report.get("status", "partial")
        if len(payload.encode("utf-8")) > MAX_SSM_OUTPUT_BYTES:
            print(json.dumps({"error": "output_exceeds_safe_limit", "target": TARGET}))
            return 1
        if not is_valid_audit_output(payload, expected):
            print(json.dumps({"error": "output_validation_failed", "target": TARGET}))
            return 1
        print(payload)
        return 0 if expected == "complete" else 1
    except Exception:
        print(json.dumps({"error": "audit_exception", "target": TARGET}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
