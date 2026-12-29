#!/usr/bin/env python3
"""Collect filtered read-only Production Backend/Gateway/AI/Staging audit metadata.

Safety guarantees:
- Strictly read-only (no writes, no restarts, no pulls, no migrations, no exec mutations).
- Filters all output to a strict allowlist directly on the target host.
- Never prints env file contents, raw container logs, raw stderr, IPs, ports, URLs, DSNs, or secrets.
- Distinguishes stopped containers, missing containers, permission failures, and wrong-target evidence.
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
STATE_IMAGE_KEYS = ("API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "AI_IMAGE")
REQUIRED_BACKEND_IMAGE_KEYS = ("API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE")

ALLOWED_CONTAINER_STATES = frozenset({
    "running", "exited", "created", "restarting", "paused", "dead", "removing", "missing", "unknown"
})
ALLOWED_INSPECT_STATUSES = frozenset({
    "present", "not_found", "permission_denied", "daemon_unavailable", "timeout", "inspect_error"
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
ALLOWED_TARGET_EVIDENCE = frozenset({
    "confirmed_production_artifacts",
    "partial_production_artifacts",
    "no_production_artifacts",
    "unknown",
})
ALLOWED_NGINX_CHECK_STATUSES = frozenset({
    "ok", "failed", "timeout", "container_not_running", "container_not_found",
    "permission_denied", "daemon_unavailable", "probe_error",
})
ALLOWED_OOM_SCAN_STATUSES = frozenset({"ok", "permission_denied", "unavailable", "timeout", "error"})
ALLOWED_SAFE_ERROR_CODES = frozenset({
    "docker_permission_denied",
    "docker_unavailable",
    "docker_timeout",
    "docker_inspect_error",
    "volume_list_error",
    "volume_list_permission_denied",
    "network_inspect_error",
    "state_read_error",
    "ram_read_error",
    "disk_read_error",
    "git_sha_unavailable",
    "audit_exception",
})

IMAGE_DIGEST_RE = re.compile(
    r"^ghcr\.io/supportflow-ai/(?:servicedesk-api|servicedesk-worker|servicedesk-database|ai-service)@sha256:[0-9a-f]{64}$"
)
INFRA_DIGEST_RE = re.compile(
    r"^(?:pgvector/pgvector|nginx|clamav/clamav)(?::[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$"
)
SHA256_ID_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
SAFE_PATH_RE = re.compile(r"^/[A-Za-z0-9/_.-]{0,127}$")
CREATED_AT_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?(?:Z|[+-][0-9]{2}:[0-9]{2})?$"
)
RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MODE_OCTAL_RE = re.compile(r"^0[0-7]{3}$")

# Safety scan patterns used by runner-side output validator to reject leaks.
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
ALLOWED_ERROR_FLAGS = frozenset(
    name for name, _ in (APP_LOG_SIGNATURES + GATEWAY_LOG_SIGNATURES)
)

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
    """Execute a fixed argv command and return (rc, stdout, stderr, err_class)."""
    try:
        completed = runner(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, "", "", "timeout"
    except PermissionError:
        return 126, "", "", "permission_denied"
    except OSError:
        return 127, "", "", "daemon_unavailable"
    if completed.returncode != 0:
        return completed.returncode, completed.stdout or "", completed.stderr or "", _classify_docker_error(completed.stderr or "", completed.returncode)
    return 0, completed.stdout or "", completed.stderr or "", None


def _safe_timestamp(value: str) -> str | None:
    v = (value or "").strip()
    if not v or v.startswith("0001-01-01"):
        return None
    if CREATED_AT_RE.fullmatch(v):
        return v
    return None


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
    """Scan container logs strictly in memory to emit fixed enum flags only."""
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


def _inspect_container(name: str, runner, *, scan_logs: bool = False) -> dict:
    rc, out, _, err_cls = _call(
        ["docker", "inspect", "--format", CONTAINER_INSPECT_FORMAT, name],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        status = err_cls if err_cls in ALLOWED_INSPECT_STATUSES else "inspect_error"
        return {
            "inspect_status": status,
            "state": "missing" if status == "not_found" else "unknown",
            "health": "missing" if status == "not_found" else "unknown",
            "oom_killed": False,
            "exit_code": 0,
            "restart_count": 0,
            "started_at": None,
            "finished_at": None,
            "image_id": None,
            "image_digest": None,
            "networks": [],
            "volumes": [],
            "log_scan_status": status if scan_logs else "skipped",
            "error_flags": [],
        }

    parts = out.strip().split("|")
    if len(parts) < 11:
        return {
            "inspect_status": "inspect_error",
            "state": "unknown",
            "health": "unknown",
            "oom_killed": False,
            "exit_code": 0,
            "restart_count": 0,
            "started_at": None,
            "finished_at": None,
            "image_id": None,
            "image_digest": None,
            "networks": [],
            "volumes": [],
            "log_scan_status": "error" if scan_logs else "skipped",
            "error_flags": [],
        }

    raw_state = parts[0].strip().lower()
    raw_health = parts[1].strip().lower()
    state = raw_state if raw_state in ALLOWED_CONTAINER_STATES else "unknown"
    health = raw_health if raw_health in ALLOWED_HEALTH_STATUSES else "unknown"
    image_id = parts[7].strip() if SHA256_ID_RE.fullmatch(parts[7].strip()) else None
    config_image_digest = _safe_image_digest(parts[8])
    image_digest = config_image_digest if (config_image_digest and "@sha256:" in config_image_digest) else None
    if image_digest is None and image_id is not None:
        image_digest = _inspect_image_digest(image_id, runner)

    networks = sorted({
        n.strip()
        for n in parts[9].split(",")
        if n.strip() in ALLOWLISTED_NETWORKS
    })

    volumes = []
    for entry in parts[10].split(";"):
        if "=" not in entry:
            continue
        vname, vdest = entry.split("=", 1)
        vname, vdest = vname.strip(), vdest.strip()
        if SAFE_NAME_RE.fullmatch(vname) and SAFE_PATH_RE.fullmatch(vdest):
            volumes.append({
                "name": vname,
                "destination": vdest,
                "created_at": _inspect_volume_created(vname, runner),
            })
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


def _container_has_prod_alias(name: str, runner) -> bool:
    fmt = '{{with index .NetworkSettings.Networks "supportflow-production-ingress"}}{{range .Aliases}}{{.}},{{end}}{{end}}'
    rc, out, _, _ = _call(["docker", "inspect", "--format", fmt, name], runner=runner, timeout=5)
    if rc != 0:
        return False
    return "production-api" in {item.strip() for item in out.split(",") if item.strip()}


def _get_container_ingress_ipv4_internal(name: str, runner) -> str | None:
    """Internal helper ONLY: never emit the returned IPv4 string in audit output."""
    fmt = '{{with index .NetworkSettings.Networks "supportflow-production-ingress"}}{{.IPAddress}}{{end}}'
    rc, out, _, _ = _call(["docker", "inspect", "--format", fmt, name], runner=runner, timeout=5)
    if rc != 0:
        return None
    candidate = out.strip()
    try:
        return str(ipaddress.IPv4Address(candidate))
    except ipaddress.AddressValueError:
        return None


def _probe_dns_from_gateway(containers: dict, runner) -> dict:
    gw = containers.get(GATEWAY_CONTAINER, {})
    if gw.get("inspect_status") == "not_found":
        return {"status": "container_not_found", "address_count": 0, "matches_api_1": False, "matches_api_2": False}
    if gw.get("inspect_status") in ("permission_denied", "daemon_unavailable"):
        return {"status": gw["inspect_status"], "address_count": 0, "matches_api_1": False, "matches_api_2": False}
    if gw.get("state") != "running":
        return {"status": "container_not_running", "address_count": 0, "matches_api_1": False, "matches_api_2": False}

    api1_ip = _get_container_ingress_ipv4_internal("supportflow-production-api-1-1", runner)
    api2_ip = _get_container_ingress_ipv4_internal("supportflow-production-api-2-1", runner)

    rc, out, _, err_cls = _call(
        ["docker", "exec", GATEWAY_CONTAINER, "sh", "-c", DNS_PROBE_SH, "_", "production-api"],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        status = err_cls if err_cls in ("permission_denied", "daemon_unavailable", "timeout") else "probe_error"
        return {"status": status, "address_count": 0, "matches_api_1": False, "matches_api_2": False}
    if "__NO_DNS_TOOL__" in out:
        return {"status": "probe_unavailable", "address_count": 0, "matches_api_1": False, "matches_api_2": False}

    resolved_ips: set[str] = set()
    for token in re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", out):
        try:
            ip = str(ipaddress.IPv4Address(token))
        except ipaddress.AddressValueError:
            continue
        if ip != "127.0.0.11":
            resolved_ips.add(ip)

    if not resolved_ips:
        return {"status": "unresolved", "address_count": 0, "matches_api_1": False, "matches_api_2": False}
    return {
        "status": "resolved",
        "address_count": len(resolved_ips),
        "matches_api_1": bool(api1_ip and api1_ip in resolved_ips),
        "matches_api_2": bool(api2_ip and api2_ip in resolved_ips),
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
    if 200 <= code < 300:
        return {"status": "ok", "http_code": code}
    if code >= 300 or (100 <= code < 200):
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
    if info.get("inspect_status") in ("permission_denied", "daemon_unavailable"):
        return {"status": info["inspect_status"], "http_code": 0}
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
        return {"config_test": "container_not_found", "has_production_upstream": False, "has_staging_upstream": False}
    if gw.get("inspect_status") in ("permission_denied", "daemon_unavailable"):
        return {"config_test": gw["inspect_status"], "has_production_upstream": False, "has_staging_upstream": False}
    if gw.get("state") != "running":
        return {"config_test": "container_not_running", "has_production_upstream": False, "has_staging_upstream": False}
    rc, _, _, err_cls = _call(
        ["docker", "exec", GATEWAY_CONTAINER, "nginx", "-t"],
        runner=runner,
        timeout=5,
    )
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
    tokens = set(out_cfg.split()) if rc_cfg == 0 else set()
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
    if not MODE_OCTAL_RE.fullmatch(mode):
        mode = None
    return {
        "exists": True,
        "is_regular_file": is_reg,
        "mode_octal": mode,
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
        images[key] = val if IMAGE_DIGEST_RE.fullmatch(val) else "invalid_digest"
    valid_backend = all(
        isinstance(images.get(k), str) and bool(IMAGE_DIGEST_RE.fullmatch(images[k]))
        for k in REQUIRED_BACKEND_IMAGE_KEYS
    )
    return {"exists": True, "valid_backend_digests": valid_backend, "mtime": mtime, "images": images}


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
    current_matches_running: bool | None = None
    if current["valid_backend_digests"] and all(
        c.get("inspect_status") == "present" for c in (api1, api2, worker)
    ):
        current_matches_running = (
            api1.get("image_digest") == current["images"].get("API_IMAGE")
            and api2.get("image_digest") == current["images"].get("API_IMAGE")
            and worker.get("image_digest") == current["images"].get("WORKER_IMAGE")
        )

    return {
        "deploy_env_production": _file_metadata(base / "deploy/.env.production"),
        "deploy_env_ai_runtime": _file_metadata(base / "deploy/.env.ai-runtime"),
        "compose_release_exists": (base / "deploy/compose.release.yml").is_file(),
        "current": current,
        "previous": previous,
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
    if rc != 0:
        errors.append("volume_list_permission_denied" if err_cls == "permission_denied" else "volume_list_error")
        return {"status": err_cls or "inspect_error", "volumes": [], "production_postgres_volume": {"present": False, "created_at": None, "mounted_by_postgres": False}}
    names = sorted(n.strip() for n in out.splitlines() if n.strip().startswith("supportflow-") and SAFE_NAME_RE.fullmatch(n.strip()))
    volumes = []
    prod_pg_created = None
    for name in names[:MAX_VOLUMES]:
        created = _inspect_volume_created(name, runner)
        volumes.append({"name": name, "created_at": created})
        if name == "supportflow-production-postgres-data":
            prod_pg_created = created
    pg_vols = containers.get("supportflow-production-postgres-1", {}).get("volumes", [])
    mounted_pg = any(
        v.get("name") == "supportflow-production-postgres-data" and v.get("destination") == "/var/lib/postgresql/data"
        for v in pg_vols
    )
    return {
        "status": "ok",
        "volumes": volumes,
        "production_postgres_volume": {
            "present": "supportflow-production-postgres-data" in names,
            "created_at": prod_pg_created,
            "mounted_by_postgres": mounted_pg,
        },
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


def _count_extra_production_containers(runner) -> int:
    rc, out, _, _ = _call(
        ["docker", "ps", "-a", "--filter", "label=com.docker.compose.project=supportflow-production", "--format", "{{.Names}}"],
        runner=runner,
        timeout=5,
    )
    if rc != 0:
        return 0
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


def _classify_production(containers: dict, release_state: dict, volumes: dict, probes: dict) -> tuple[str, str, str]:
    """Return (classification, target_evidence_status, readiness_status)."""
    has_env = bool(release_state.get("deploy_env_production", {}).get("exists"))
    has_cur = bool(release_state.get("current", {}).get("exists"))
    has_prev = bool(release_state.get("previous", {}).get("exists"))
    has_pg_vol = bool(volumes.get("production_postgres_volume", {}).get("present"))

    if has_env and (has_cur or has_prev or has_pg_vol):
        evidence = "confirmed_production_artifacts"
    elif has_env or has_cur or has_prev or has_pg_vol:
        evidence = "partial_production_artifacts"
    else:
        evidence = "no_production_artifacts"

    core = [containers.get(name, {}) for name in PRODUCTION_CORE_CONTAINERS]
    statuses = [c.get("inspect_status") for c in core]

    if any(s == "permission_denied" for s in statuses):
        return "inspect_permission_denied", evidence, "not_ready"
    if any(s == "daemon_unavailable" for s in statuses):
        return "docker_unavailable", evidence, "not_ready"
    if any(s in ("timeout", "inspect_error") for s in statuses):
        return "audit_incomplete", evidence, "not_ready"

    present = [c for c in core if c.get("inspect_status") == "present"]
    if not present:
        if evidence == "no_production_artifacts":
            return "production_ambiguous_or_wrong_target", evidence, "not_ready"
        return "production_missing", evidence, "not_ready"

    running = [c for c in present if c.get("state") == "running"]
    if not running:
        return "production_stopped", evidence, "not_ready"

    api1 = containers.get("supportflow-production-api-1-1", {})
    api2 = containers.get("supportflow-production-api-2-1", {})
    worker = containers.get("supportflow-production-worker-1", {})
    pg = containers.get("supportflow-production-postgres-1", {})
    all_core_running = (
        api1.get("state") == "running"
        and api2.get("state") == "running"
        and worker.get("state") == "running"
        and pg.get("state") == "running"
    )
    ready_ok = (
        all_core_running
        and api1.get("health") == "healthy"
        and api2.get("health") == "healthy"
        and pg.get("health") == "healthy"
        and probes.get("dns_production_api_from_gateway", {}).get("status") == "resolved"
        and probes.get("api_1_ready", {}).get("status") == "ok"
        and probes.get("api_2_ready", {}).get("status") == "ok"
        and probes.get("gateway_to_production_ready", {}).get("status") == "ok"
    )
    if ready_ok:
        return "production_running_ready", evidence, "ready"
    return "production_running_not_ready", evidence, "not_ready"


def collect_audit(*, base: Path = BASE, runner=subprocess.run) -> dict:
    errors: list[str] = []
    containers = {}
    for name in ALL_ALLOWLISTED_CONTAINERS:
        containers[name] = _inspect_container(name, runner, scan_logs=(name in LOG_SCAN_CONTAINERS))

    for name in ("supportflow-production-api-1-1", "supportflow-production-api-2-1"):
        if containers[name]["inspect_status"] == "present":
            containers[name]["has_production_api_alias"] = _container_has_prod_alias(name, runner)
        else:
            containers[name]["has_production_api_alias"] = False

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
    }

    ai_probes = {}
    for ai_name in AI_CONTAINER_CANDIDATES:
        ai_probes[ai_name] = {
            "ready": _probe_http_in_container(ai_name, containers, "http://127.0.0.1:8000/health/ready", runner, use_python=True),
            "embedding": _probe_http_in_container(ai_name, containers, "http://127.0.0.1:8000/health/embedding", runner, use_python=True),
        }
    probes["ai"] = ai_probes

    classification, evidence, readiness_status = _classify_production(containers, release_state, volumes, probes)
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

    unique_errors = sorted(e for e in set(errors) if e in ALLOWED_SAFE_ERROR_CODES)
    evidence_status = "partial" if (
        classification in ("inspect_permission_denied", "docker_unavailable", "audit_incomplete")
        or any(e.startswith("docker_") for e in unique_errors)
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
        or data.get("readiness_status") not in ("ready", "not_ready")
        or data.get("production_runtime_classification") not in ALLOWED_CLASSIFICATIONS
        or data.get("target_evidence_status") not in ALLOWED_TARGET_EVIDENCE
    ):
        return False
    if not isinstance(data.get("containers"), dict) or set(data["containers"].keys()) != set(ALL_ALLOWLISTED_CONTAINERS):
        return False
    for cname, cdata in data["containers"].items():
        if not isinstance(cdata, dict):
            return False
        if cdata.get("inspect_status") not in ALLOWED_INSPECT_STATUSES:
            return False
        if cdata.get("state") not in ALLOWED_CONTAINER_STATES:
            return False
        if cdata.get("health") not in ALLOWED_HEALTH_STATUSES:
            return False
        if cdata.get("log_scan_status") not in (ALLOWED_LOG_SCAN_STATUSES | {"skipped"}):
            return False
        flags = cdata.get("error_flags", [])
        if not isinstance(flags, list) or not all(f in ALLOWED_ERROR_FLAGS for f in flags):
            return False
    if not isinstance(data.get("errors"), list) or not all(e in ALLOWED_SAFE_ERROR_CODES for e in data["errors"]):
        return False
    if not isinstance(data.get("networks"), dict) or not set(data["networks"].keys()).issubset(set(ALLOWLISTED_NETWORKS)):
        return False
    if not isinstance(data.get("probes"), dict):
        return False
    if data["probes"].get("dns_production_api_from_gateway", {}).get("status") not in ALLOWED_DNS_STATUSES:
        return False
    if data["probes"].get("gateway_nginx", {}).get("config_test") not in ALLOWED_NGINX_CHECK_STATUSES:
        return False
    for key in ("api_1_ready", "api_2_ready", "gateway_to_production_ready", "gateway_to_staging_ready"):
        if data["probes"].get(key, {}).get("status") not in ALLOWED_PROBE_STATUSES:
            return False
    if data.get("host_resources", {}).get("kernel_oom", {}).get("status") not in ALLOWED_OOM_SCAN_STATUSES:
        return False
    if not isinstance(data.get("extra_production_container_count"), int):
        return False
    volumes = data.get("volumes")
    if not isinstance(volumes, dict) or not isinstance(volumes.get("volumes"), list):
        return False
    if not isinstance(volumes.get("production_postgres_volume"), dict):
        return False
    release_state = data.get("release_state")
    if not isinstance(release_state, dict) or not isinstance(release_state.get("recent_releases"), list):
        return False
    ai_probes = data["probes"].get("ai")
    if not isinstance(ai_probes, dict) or not set(ai_probes.keys()).issubset(set(AI_CONTAINER_CANDIDATES)):
        return False
    for ai_entry in ai_probes.values():
        if not isinstance(ai_entry, dict):
            return False
        for pkey in ("ready", "embedding"):
            if ai_entry.get(pkey, {}).get("status") not in ALLOWED_PROBE_STATUSES:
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
