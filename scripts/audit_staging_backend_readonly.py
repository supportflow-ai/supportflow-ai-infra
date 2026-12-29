#!/usr/bin/env python3
"""Collect filtered staging Backend/AI/PostgreSQL audit metadata without writes."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess


BASE = Path("/opt/supportflow-ai-infra")
AI_STATE = BASE / ".deploy-state/staging-ai-runtime/current.json"
AI_CONTAINER = "supportflow-staging-ai-runtime-ai-service-1"
AI_COMPOSE_PROJECT = "supportflow-staging-ai-runtime"
AI_COMPOSE_SERVICE = "ai-service"
AI_NETWORK = "supportflow-staging-ai-network"
POSTGRES_CONTAINER = "supportflow-staging-postgres-1"
POSTGRES_VOLUME = "supportflow-staging-postgres-data"
POSTGRES_DESTINATION = "/var/lib/postgresql/data"
MAX_STATE_BYTES = 64 * 1024
MAX_SSM_OUTPUT_BYTES = 24000
AI_IMAGE = re.compile(r"^ghcr\.io/supportflow-ai/ai-service@(sha256:[0-9a-f]{64})$")
IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
MIGRATION_ID = re.compile(r"^[A-Za-z0-9_.-]{1,160}$")
PRODUCT_VERSION = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}$")
VECTOR_VERSION = re.compile(
    r"^[0-9]+(?:\.[0-9]+){1,3}(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
CREATED_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z?$")
EXPECTED_MIGRATIONS = (
    "20261219080424_AddKnowledgeRagVectorIndex",
    "20261226075240_AddKnowledgeIndexProfileHash",
    "20261226132240_AddArticleVersionVisibility",
)

READ_ONLY_SQL = """BEGIN READ ONLY;
SET LOCAL statement_timeout = '3s';
SELECT 'VECTOR|' || COALESCE((SELECT extversion FROM pg_extension WHERE extname = 'vector'), 'NOT_INSTALLED');
SELECT to_regclass('public."__EFMigrationsHistory"') IS NOT NULL AS history_exists \\gset
\\if :history_exists
SELECT 'MIGRATION_COUNT|' || count(*)::text FROM public."__EFMigrationsHistory";
SELECT 'MIGRATIONS|' || COALESCE(json_agg(json_build_object('migration_id', "MigrationId", 'product_version', "ProductVersion") ORDER BY "MigrationId") FILTER (WHERE "MigrationId" IN ('20261219080424_AddKnowledgeRagVectorIndex', '20261226075240_AddKnowledgeIndexProfileHash', '20261226132240_AddArticleVersionVisibility')), '[]'::json)::text FROM public."__EFMigrationsHistory";
\\else
\\echo MIGRATIONS|TABLE_MISSING
\\endif
ROLLBACK;
"""


def _error_status(stderr):
    error = (stderr or "").lower()
    if any(
        phrase in error
        for phrase in (
            "28p01",
            "28000",
            "password authentication failed",
            "fe_sendauth",
            "no password supplied",
            "authentication failed",
        )
    ):
        return "authentication_failed"
    if "42501" in error or "permission denied" in error:
        return "permission_denied"
    if "57014" in error or "statement timeout" in error:
        return "query_timeout"
    if "no such container" in error or "no such object" in error:
        return "container_missing"
    if "container is not running" in error or "is not running" in error:
        return "container_not_running"
    if "no such volume" in error:
        return "volume_missing"
    return "command_failed"


def ssm_invocation_lookup_retryable(stderr):
    return bool(re.search(r"\bInvocationDoesNotExist\b", stderr or ""))


def is_valid_audit_output(payload, expected_status):
    if not isinstance(payload, str):
        return False
    if len(payload.encode("utf-8")) > MAX_SSM_OUTPUT_BYTES:
        return False
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return (
        isinstance(result, dict)
        and result.get("target") == "staging"
        and result.get("status") == expected_status
        and result.get("evidence_status") == expected_status
        and result.get("readiness_status") in {"ready", "not_ready"}
    )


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


def _read_state(path):
    descriptor = None
    try:
        if path.is_symlink():
            return None, "invalid"
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = None
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                return None, "invalid"
            if metadata.st_size > MAX_STATE_BYTES:
                return None, "too_large"
            raw = stream.read(MAX_STATE_BYTES + 1)
            if len(raw) > MAX_STATE_BYTES:
                return None, "too_large"
            return raw, "read"
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "unavailable"
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _audit_ai(base, runner):
    path = base / AI_STATE.relative_to(BASE)
    raw_state, read_status = _read_state(path)
    state_hash = hashlib.sha256(raw_state).hexdigest() if raw_state is not None else None
    if raw_state is None:
        state = None
        expected = None
        state_status = read_status
    else:
        try:
            state = json.loads(raw_state)
        except (UnicodeDecodeError, json.JSONDecodeError):
            state = None
        expected = _image_digest(state.get("ai")) if isinstance(state, dict) else None
        state_status = "valid" if expected else "invalid"

    result = {
        "state_status": state_status,
        "state_sha256": state_hash,
        "evidence_status": "partial",
    }
    if expected:
        result["expected_digest"] = expected

    inspected, error = _call(
        [
            "docker",
            "inspect",
            "--format",
            '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Image}}|{{.Config.Image}}|{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.service"}}|{{range $name, $network := .NetworkSettings.Networks}}{{$name}};{{end}}',
            AI_CONTAINER,
        ],
        runner,
    )
    if error:
        result["status"] = error
        return result

    parts = inspected.split("|")
    if len(parts) != 7:
        result["status"] = "invalid_container_metadata"
        return result
    (
        container_status,
        health,
        container_image_id,
        config_image,
        compose_project,
        compose_service,
        networks_text,
    ) = parts
    networks = {name for name in networks_text.split(";") if name}
    compose_project_matches = compose_project == AI_COMPOSE_PROJECT
    compose_service_matches = compose_service == AI_COMPOSE_SERVICE
    staging_network_only = networks == {AI_NETWORK}
    if container_status not in {
        "created",
        "running",
        "paused",
        "restarting",
        "removing",
        "exited",
        "dead",
    }:
        container_status = "unknown"
    configured_digest = _image_digest(config_image)
    image_id_valid = bool(IMAGE_ID.fullmatch(container_image_id))
    if health not in {"healthy", "unhealthy", "starting", "none"}:
        health = "unknown"
    result.update(
        {
            "container_status": container_status,
            "health": health,
            "container_image_id": container_image_id if image_id_valid else None,
            "configured_digest": configured_digest,
            "configured_digest_matches_state": bool(
                expected and configured_digest and expected == configured_digest
            ),
            "compose_project_matches_staging": compose_project_matches,
            "compose_service_matches_ai": compose_service_matches,
            "staging_network_only": staging_network_only,
        }
    )

    image_inspect_error = "invalid_state"
    local_image_id = None
    repository_digest_matches_state = False
    if expected and image_id_valid:
        expected_ref = f"ghcr.io/supportflow-ai/ai-service@{expected}"
        image_info, image_error = _call(
            [
                "docker",
                "image",
                "inspect",
                "--format",
                "{{.Id}}{{range .RepoDigests}}|{{.}}{{end}}",
                expected_ref,
            ],
            runner,
        )
        if image_error:
            image_inspect_error = image_error
        else:
            image_parts = image_info.split("|")
            local_image_id = image_parts[0] if image_parts else None
            if local_image_id and not IMAGE_ID.fullmatch(local_image_id):
                local_image_id = None
            repository_digest_matches_state = expected_ref in image_parts[1:]
            image_inspect_error = None

    image_id_matches_local = bool(
        image_id_valid and local_image_id and container_image_id == local_image_id
    )
    result.update(
        {
            "local_image_id": local_image_id,
            "image_id_matches_local": image_id_matches_local,
            "repository_digest_matches_state": repository_digest_matches_state,
        }
    )
    if image_inspect_error:
        result["image_inspect_status"] = image_inspect_error

    result["status"] = (
        "ok"
        if state_status == "valid"
        and container_status == "running"
        and health == "healthy"
        and expected == configured_digest
        and compose_project_matches
        and compose_service_matches
        and staging_network_only
        and image_id_matches_local
        and repository_digest_matches_state
        else "incomplete"
    )
    result["evidence_status"] = (
        "complete" if state_status == "valid" and image_inspect_error is None else "partial"
    )
    return result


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
            '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}|{{.Destination}}|{{.RW}};{{end}}{{end}}',
            POSTGRES_CONTAINER,
        ],
        runner,
    )
    result = {"status": "ok", "evidence_status": "partial"}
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
        if result["status"] == "ok":
            result["status"] = mount_error
        return result

    records = [entry for entry in mount.split(";") if entry]
    if len(records) != 1:
        result["mount_status"] = "missing_or_invalid_mount"
        if result["status"] == "ok":
            result["status"] = "missing_or_invalid_mount"
        return result

    parts = records[0].split("|")
    if len(parts) != 3 or parts[1] != POSTGRES_DESTINATION or parts[2] not in {"true", "false"}:
        result["mount_status"] = "missing_or_invalid_mount"
        if result["status"] == "ok":
            result["status"] = "missing_or_invalid_mount"
        return result

    mount_name = parts[0] if parts[0] == POSTGRES_VOLUME else None
    mount_rw = parts[2] == "true"
    mount_matches_volume = mount_name == result.get("name")
    result.update(
        {
            "mount_name": mount_name,
            "mount_destination": parts[1],
            "mount_rw": mount_rw,
            "mount_matches_volume": mount_matches_volume,
        }
    )
    result["mount_status"] = "ok" if mount_rw else "mount_read_only"
    if result["status"] == "ok":
        if not mount_matches_volume:
            result["status"] = "mount_mismatch"
        elif not mount_rw:
            result["status"] = "mount_read_only"
    result["evidence_status"] = (
        "complete"
        if result.get("name") == POSTGRES_VOLUME and "mount_destination" in result
        else "partial"
    )
    return result


def _parse_database_output(stdout):
    def invalid_metadata():
        return {
            "status": "invalid_database_metadata",
            "query_status": "ok",
            "evidence_status": "failed",
            "readiness_status": "not_ready",
        }

    records = {}
    for line in stdout.splitlines():
        if line.startswith("VECTOR|"):
            key = "vector"
        elif line.startswith("MIGRATION_COUNT|"):
            key = "migration_count"
        elif line.startswith("MIGRATIONS|"):
            key = "migrations"
        else:
            return invalid_metadata()
        if key in records:
            return invalid_metadata()
        records[key] = line.partition("|")[2]

    if "vector" not in records or "migrations" not in records:
        return invalid_metadata()

    vector_version = records["vector"]
    if vector_version == "NOT_INSTALLED":
        vector_status = "not_installed"
    elif VECTOR_VERSION.fullmatch(vector_version):
        vector_status = "installed"
    else:
        return invalid_metadata()

    expected = set(EXPECTED_MIGRATIONS)
    if records["migrations"] == "TABLE_MISSING":
        if "migration_count" in records:
            return invalid_metadata()
        history_status = "table_missing"
        migration_count = None
        migrations = []
        missing_expected = sorted(expected)
    else:
        if (
            "migration_count" not in records
            or not re.fullmatch(r"[0-9]{1,19}", records["migration_count"])
        ):
            return invalid_metadata()
        migration_count = int(records["migration_count"])
        try:
            rows = json.loads(records["migrations"])
        except json.JSONDecodeError:
            return invalid_metadata()
        if not isinstance(rows, list):
            return invalid_metadata()

        migrations = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                return invalid_metadata()
            migration_id = row.get("migration_id")
            product_version = row.get("product_version")
            if not isinstance(migration_id, str) or not MIGRATION_ID.fullmatch(migration_id):
                return invalid_metadata()
            if migration_id not in expected or migration_id in seen:
                return invalid_metadata()
            if not isinstance(product_version, str) or not PRODUCT_VERSION.fullmatch(product_version):
                return invalid_metadata()
            seen.add(migration_id)
            migrations.append(
                {"migration_id": migration_id, "product_version": product_version}
            )

        missing_expected = sorted(expected - seen)
        if migration_count < len(seen):
            return invalid_metadata()
        if migration_count == 0:
            history_status = "empty"
        elif missing_expected:
            history_status = "missing_expected"
        else:
            history_status = "complete"

    readiness_status = (
        "ready"
        if vector_status == "installed" and history_status == "complete"
        else "not_ready"
    )
    result = {
        "status": "ok",
        "query_status": "ok",
        "evidence_status": "complete",
        "readiness_status": readiness_status,
        "vector_status": vector_status,
        "migration_history_status": history_status,
        "expected_migrations": list(EXPECTED_MIGRATIONS),
        "missing_expected_migrations": missing_expected,
        "migration_count": migration_count,
        "migrations": migrations,
        "product_versions": sorted({row["product_version"] for row in migrations}),
    }
    if vector_status == "installed":
        result["vector_version"] = vector_version
    return result


def _audit_database(runner, container=POSTGRES_CONTAINER):
    container_status, container_error = _call(
        ["docker", "inspect", "--format", "{{.State.Status}}", container],
        runner,
    )
    if container_error:
        return {
            "status": container_error,
            "query_status": "not_run",
            "evidence_status": "partial",
            "readiness_status": "not_ready",
        }
    if container_status != "running":
        return {
            "status": "container_not_running",
            "query_status": "not_run",
            "evidence_status": "partial",
            "readiness_status": "not_ready",
        }

    command = [
        "docker",
        "exec",
        "--interactive",
        container,
        "sh",
        "-c",
        'exec psql --no-psqlrc --no-password -X -qAt -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate -U "${POSTGRES_USER:-servicedesk}" -d "${POSTGRES_DB:-servicedesk}"',
    ]
    stdout, error = _call(command, runner, input_text=READ_ONLY_SQL, timeout=10)
    if error:
        return {
            "status": error,
            "query_status": "failed",
            "evidence_status": "partial",
            "readiness_status": "not_ready",
        }
    return _parse_database_output(stdout)


def collect(base=BASE, runner=subprocess.run):
    ai = _audit_ai(base, runner)
    postgres_volume = _audit_postgres_volume(runner)
    database = _audit_database(runner)
    evidence_complete = all(
        component.get("evidence_status") == "complete"
        for component in (ai, postgres_volume, database)
    )
    readiness = (
        ai.get("status") == "ok"
        and postgres_volume.get("status") == "ok"
        and postgres_volume.get("mount_status") == "ok"
        and database.get("readiness_status") == "ready"
    )
    collection_status = "complete" if evidence_complete else "partial"
    return {
        "target": "staging",
        "status": collection_status,
        "evidence_status": collection_status,
        "readiness_status": "ready" if readiness else "not_ready",
        "ai_runtime": ai,
        "postgres_volume": postgres_volume,
        "database": database,
    }


def main():
    result = collect()
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 1 if result["status"] != "complete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
