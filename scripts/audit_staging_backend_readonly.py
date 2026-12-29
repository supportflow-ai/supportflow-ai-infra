#!/usr/bin/env python3
"""Collect only staging Backend/AI/PostgreSQL audit metadata without writes."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


BASE = Path("/opt/supportflow-ai-infra")
AI_STATE = BASE / ".deploy-state/staging-ai-runtime/current.json"
AI_CONTAINER = "supportflow-staging-ai-runtime-ai-service-1"
POSTGRES_CONTAINER = "supportflow-staging-postgres-1"
POSTGRES_VOLUME = "supportflow-staging-postgres-data"
POSTGRES_DESTINATION = "/var/lib/postgresql/data"
AI_IMAGE = re.compile(r"^ghcr\.io/supportflow-ai/ai-service@(sha256:[0-9a-f]{64})$")
MIGRATION_ID = re.compile(r"^[A-Za-z0-9_.-]{1,160}$")
PRODUCT_VERSION = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}$")
CREATED_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z?$")

READ_ONLY_SQL = """BEGIN READ ONLY;
SET LOCAL statement_timeout = '3s';
SELECT 'VECTOR|' || COALESCE((SELECT extversion FROM pg_extension WHERE extname = 'vector'), 'NOT_INSTALLED');
SELECT to_regclass('public."__EFMigrationsHistory"') IS NOT NULL AS history_exists \\gset
\\if :history_exists
SELECT 'MIGRATIONS|' || COALESCE(json_agg(json_build_object('migration_id', "MigrationId", 'product_version', "ProductVersion") ORDER BY "MigrationId"), '[]'::json)::text FROM public."__EFMigrationsHistory";
\\else
\\echo MIGRATIONS|TABLE_MISSING
\\endif
ROLLBACK;
"""


def _error_status(stderr):
    error = (stderr or "").lower()
    if "42501" in error or "28p01" in error or "28000" in error or "permission denied" in error:
        return "permission_denied"
    if "57014" in error or "statement timeout" in error:
        return "query_timeout"
    if "no such container" in error or "no such object" in error:
        return "container_missing"
    if "no such volume" in error:
        return "volume_missing"
    return "command_failed"


def _call(argv, runner, *, input_text=None, timeout=5):
    try:
        completed = runner(
            argv,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "", "command_timeout"
    except OSError:
        return "", "command_unavailable"
    if completed.returncode != 0:
        return "", _error_status(completed.stderr)
    return completed.stdout.strip(), None


def _image_digest(image_ref):
    match = AI_IMAGE.fullmatch(image_ref or "")
    return match.group(1) if match else None


def _audit_ai(base, runner):
    path = base / AI_STATE.relative_to(BASE)
    try:
        raw_state = path.read_bytes()
    except FileNotFoundError:
        state_hash = None
        expected = None
        state_status = "missing"
    except OSError:
        state_hash = None
        expected = None
        state_status = "unavailable"
    else:
        state_hash = hashlib.sha256(raw_state).hexdigest()
        try:
            state = json.loads(raw_state)
        except (UnicodeDecodeError, json.JSONDecodeError):
            state = None
        expected = _image_digest(state.get("ai")) if isinstance(state, dict) else None
        state_status = "valid" if expected else "invalid"

    inspected, error = _call(
        [
            "docker",
            "inspect",
            "--format",
            "{{.Config.Image}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
            AI_CONTAINER,
        ],
        runner,
    )
    if error:
        return {
            "state_status": state_status,
            "state_sha256": state_hash,
            "status": error,
        }

    image_ref, separator, health = inspected.partition("|")
    running = _image_digest(image_ref) if separator else None
    if health not in {"healthy", "unhealthy", "starting", "none"}:
        health = "unknown"
    return {
        "state_status": state_status,
        "state_sha256": state_hash,
        "expected_digest": expected,
        "running_digest": running,
        "digest_matches_state": bool(expected and running and expected == running),
        "health": health,
        "status": (
            "ok"
            if state_status == "valid"
            and expected == running
            and health == "healthy"
            else "incomplete"
        ),
    }


def _audit_postgres_volume(runner):
    volume, volume_error = _call(
        [
            "docker",
            "volume",
            "inspect",
            "--format",
            "{{.Name}}|{{.CreatedAt}}",
            POSTGRES_VOLUME,
        ],
        runner,
    )
    mount, mount_error = _call(
        [
            "docker",
            "inspect",
            "--format",
            "{{range .Mounts}}{{if eq .Destination \"/var/lib/postgresql/data\"}}{{.Name}}|{{.Destination}}|{{.RW}}{{end}}{{end}}",
            POSTGRES_CONTAINER,
        ],
        runner,
    )
    result = {"status": "ok"}
    if volume_error:
        result["status"] = volume_error
    else:
        name, separator, created_at = volume.partition("|")
        if (
            not separator
            or name != POSTGRES_VOLUME
            or not CREATED_AT.fullmatch(created_at)
        ):
            result["status"] = "invalid_volume_metadata"
        else:
            result.update({"name": name, "created_at": created_at})

    if mount_error:
        result["mount_status"] = mount_error
    else:
        parts = mount.split("|")
        if len(parts) != 3 or parts[1] != POSTGRES_DESTINATION or parts[2] not in {"true", "false"}:
            result["mount_status"] = "missing_or_invalid_mount"
        else:
            mount_name = parts[0] if parts[0] == POSTGRES_VOLUME else None
            result.update(
                {
                    "mount_name": mount_name,
                    "mount_destination": parts[1],
                    "mount_rw": parts[2] == "true",
                    "mount_matches_volume": mount_name == result.get("name"),
                }
            )
            result["mount_status"] = "ok"
            if result["status"] == "ok" and not result["mount_matches_volume"]:
                result["status"] = "mount_mismatch"
    return result


def _audit_database(runner):
    command = [
        "docker",
        "exec",
        "--interactive",
        POSTGRES_CONTAINER,
        "sh",
        "-c",
        'exec psql --no-psqlrc --no-password -X -qAt -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate -U "${POSTGRES_USER:-servicedesk}" -d "${POSTGRES_DB:-servicedesk}"',
    ]
    stdout, error = _call(command, runner, input_text=READ_ONLY_SQL, timeout=10)
    if error:
        return {"status": error}

    vector_status = None
    history_status = None
    migrations = None
    for line in stdout.splitlines():
        if line.startswith("VECTOR|"):
            version = line.partition("|")[2]
            vector_status = "not_installed" if version == "NOT_INSTALLED" else "installed"
            if vector_status == "installed" and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", version):
                vector_version = version
            elif vector_status == "installed":
                return {"status": "invalid_database_metadata"}
            else:
                vector_version = None
        elif line == "MIGRATIONS|TABLE_MISSING":
            history_status = "table_missing"
        elif line.startswith("MIGRATIONS|"):
            try:
                rows = json.loads(line.partition("|")[2])
            except json.JSONDecodeError:
                return {"status": "invalid_database_metadata"}
            if not isinstance(rows, list):
                return {"status": "invalid_database_metadata"}
            safe_rows = []
            for row in rows:
                if not isinstance(row, dict):
                    return {"status": "invalid_database_metadata"}
                migration_id = row.get("migration_id")
                product_version = row.get("product_version")
                if not isinstance(migration_id, str) or not MIGRATION_ID.fullmatch(migration_id):
                    return {"status": "invalid_database_metadata"}
                if not isinstance(product_version, str) or not PRODUCT_VERSION.fullmatch(product_version):
                    return {"status": "invalid_database_metadata"}
                safe_rows.append(
                    {"migration_id": migration_id, "product_version": product_version}
                )
            migrations = safe_rows
            history_status = "empty" if not safe_rows else "ok"

    if vector_status is None or history_status is None:
        return {"status": "invalid_database_metadata"}
    result = {
        "status": "ok",
        "vector_status": vector_status,
        "migration_history_status": history_status,
    }
    if vector_version:
        result["vector_version"] = vector_version
    if migrations is not None:
        result["migrations"] = migrations
    return result


def collect(base=BASE, runner=subprocess.run):
    ai = _audit_ai(base, runner)
    postgres_volume = _audit_postgres_volume(runner)
    database = _audit_database(runner)
    errors = {
        "command_failed",
        "command_timeout",
        "command_unavailable",
        "container_missing",
        "volume_missing",
        "permission_denied",
        "query_timeout",
        "invalid_database_metadata",
        "invalid_volume_metadata",
        "missing_or_invalid_mount",
        "mount_mismatch",
        "incomplete",
        "unavailable",
    }
    volume_errors = {postgres_volume.get("status"), postgres_volume.get("mount_status")}
    status = (
        "partial"
        if ai.get("status") in errors
        or database.get("status") in errors
        or bool(volume_errors & errors)
        else "complete"
    )
    return {
        "target": "staging",
        "status": status,
        "ai_runtime": ai,
        "postgres_volume": postgres_volume,
        "database": database,
    }


def main():
    result = collect()
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 1 if result["status"] == "partial" else 0


if __name__ == "__main__":
    raise SystemExit(main())
