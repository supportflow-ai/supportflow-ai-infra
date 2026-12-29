#!/usr/bin/env python3
"""Collect filtered staging Backend/AI/PostgreSQL audit metadata without writes."""

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess


BASE = Path("/opt/supportflow-ai-infra")
AI_STATE = BASE / ".deploy-state/staging-ai-runtime/current.json"
DEPLOY_ENV_FILE = BASE / "deploy/.env.staging"
LEGACY_DOTENV_FILE = BASE / "deploy/.env"
AI_CONTAINER = "supportflow-staging-ai-runtime-ai-service-1"
AI_COMPOSE_PROJECT = "supportflow-staging-ai-runtime"
AI_COMPOSE_SERVICE = "ai-service"
AI_NETWORK = "supportflow-staging-ai-network"
INGRESS_NETWORK = "supportflow-staging-ingress"
GATEWAY_CONTAINER = "supportflow-gateway-gateway-1"
API_1_CONTAINER = "supportflow-staging-api-1-1"
API_2_CONTAINER = "supportflow-staging-api-2-1"
CLAMAV_CONTAINER = "supportflow-staging-clamav-1"
POOL_FILE = Path("/var/lib/supportflow/pools/staging.inc")
POSTGRES_CONTAINER = "supportflow-staging-postgres-1"
POSTGRES_VOLUME = "supportflow-staging-postgres-data"
POSTGRES_DESTINATION = "/var/lib/postgresql/data"
CLAMAV_CONFIG_DESTINATION = "/etc/clamav/clamd.conf"
MAX_STATE_BYTES = 64 * 1024
MAX_SSM_OUTPUT_BYTES = 24000
AI_IMAGE = re.compile(r"^ghcr\.io/supportflow-ai/ai-service@(sha256:[0-9a-f]{64})$")
IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
MIGRATION_ID = re.compile(r"^[A-Za-z0-9_.-]{1,160}$")
PRODUCT_VERSION = re.compile(r"^[0-9]{1,3}(?:\.[0-9]{1,3}){1,3}$")
VECTOR_VERSION = re.compile(
    r"^[0-9]+(?:\.[0-9]+){1,3}(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
SCHEMA_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_$-]{0,62}$")
CREATED_AT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+-]+Z?$")
REQUIRED_COMPOSE_ENV_KEYS = (
    "AI_S2S_BEARER_TOKEN",
    "ALLOWED_ORIGIN",
    "API_1_IPV4",
    "API_2_IPV4",
    "APP_DATABASE_CONNECTION_STRING",
    "CLAMAV_CONFIG_PATH",
    "JWT_SECRET_KEY",
    "MIGRATOR_DATABASE_CONNECTION_STRING",
    "OTP_KEY",
    "POSTGRES_PASSWORD",
    "R2_ACCESS_KEY_ID",
    "R2_BUCKET",
    "R2_ENDPOINT",
    "R2_SECRET_ACCESS_KEY",
    "REVERSE_PROXY_GATEWAY_IPV4",
    "SMTP_FROM_ADDRESS",
    "SMTP_HOST",
)
STAGING_REQUIRED_ENV_KEYS = (
    "AI_ENABLED",
    "KNOWLEDGE_INDEX_ENABLED",
    "ASPNETCORE_ENVIRONMENT",
    "DOTNET_ENVIRONMENT",
)
# Exact [Migration("...")] IDs for ApplicationDbContext at ai-it-service-desk@7d942217.
EXPECTED_MIGRATIONS = (
    "20260918143000_AddTicketTable",
    "20261009120000_AddTicketIdempotency",
    "20261014230000_AddRequesterCreatedAtIdIndex",
    "20261015153303_RestoreIdentitySchema",
    "20261018000100_FixTicketNumberWidth",
    "20261030055303_AddTicketAssignmentPriorityAndCollaboration",
    "20261103090000_AddAttachmentUploadGrant",
    "20261103090001_LinkAttachmentUploadGrant",
    "20261104100000_AddKnowledgeArticles",
    "20261106100000_AddIdentityManagementAndDepartments",
    "20261107090000_AddOtpFailedAttempts",
    "20261107160000_AddRefreshTokenFamily",
    "20261108010000_DefaultRefreshTokenFamilyForLegacyWriters",
    "20261108120000_AddSupportTeams",
    "20261108130000_BackfillLegacyTicketsToManualTriage",
    "20261116180130_AddTicketSlaSupport",
    "20261128074418_AddDurableAiTriage",
    "20261128075838_PreserveAiOutcomeAndDecisionRevision",
    "20261128112618_AddDurablePasswordResetJobs",
    "20261128152942_AddAttachmentConfirmationLease",
    "20261218000549_ConversationReceipts",
    "20261219080424_AddKnowledgeRagVectorIndex",
    "20261221203459_AddIdentityUserProfiles",
    "20261221205651_AddKnowledgeVisibilityAndFts",
    "20261221210944_AddCategoryRoutingRules",
    "20261221212856_AddNotificationsAndEmailOutbox",
    "20261222095729_AddIdentityAvatarAndKnowledgeVotes",
    "20261222115805_AddRevokedAccessTokens",
    "20261223100617_AddIdentityEnterpriseAuth",
    "20261226075240_AddKnowledgeIndexProfileHash",
    "20261226132240_AddArticleVersionVisibility",
)

# Legacy tables required before upgrading from BE 8f4627ba (22 migrations) to 7d942217 (31 migrations).
# PostgreSQL requires ownership by servicedesk_migrator for ALTER/INDEX/UPDATE.
MIGRATION_LEGACY_OWNED_TABLES = (
    "__EFMigrationsHistory",
    "articles",
    "article_versions",
    "knowledge_index_jobs",
)
# Tables created by BE 7d942217 migrations #23..#31; required only after migration completes,
# but if present early (partial upgrade) they must also be owned by servicedesk_migrator.
MIGRATION_NEW_OWNED_TABLES = (
    "article_votes",
    "category_routing_rules",
    "email_verification_codes",
    "mfa_login_challenges",
    "notification_email_outbox",
    "notifications",
    "revoked_access_tokens",
    "security_audit_logs",
    "user_mfa_recovery_codes",
    "user_mfa_settings",
    "user_profiles",
)
MIGRATION_OWNED_TARGET_TABLES = MIGRATION_LEGACY_OWNED_TABLES + MIGRATION_NEW_OWNED_TABLES
# Existing legacy tables referenced by foreign keys in BE 7d942217 migrations #23..#31.
# PostgreSQL requires REFERENCES privilege (or ownership) for servicedesk_migrator.
MIGRATION_LEGACY_FK_TABLES = (
    "AspNetUsers",
    "departments",
    "support_teams",
)
MIGRATION_FK_TARGET_TABLES = MIGRATION_LEGACY_FK_TABLES
DATABASE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,63}$")


def _target_tables_sql_expr():
    entries = []
    for table in MIGRATION_OWNED_TARGET_TABLES:
        reg = f"public.\"{table}\""
        entries.append(
            f"'{table}', json_build_object("
            f"'exists', to_regclass('{reg}') IS NOT NULL, "
            f"'owner_ok', COALESCE((SELECT pg_get_userbyid(c.relowner) = 'servicedesk_migrator' "
            f"FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE n.nspname = 'public' AND c.relname = '{table}'), false))"
        )
    for table in MIGRATION_FK_TARGET_TABLES:
        reg = f"public.\"{table}\""
        entries.append(
            f"'{table}', json_build_object("
            f"'exists', to_regclass('{reg}') IS NOT NULL, "
            f"'owner_ok', COALESCE((SELECT pg_get_userbyid(c.relowner) = 'servicedesk_migrator' "
            f"FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE n.nspname = 'public' AND c.relname = '{table}'), false), "
            f"'references_ok', CASE WHEN to_regclass('{reg}') IS NOT NULL "
            f"AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator') "
            f"THEN has_table_privilege('servicedesk_migrator', '{reg}', 'REFERENCES') ELSE false END)"
        )
    return "json_build_object(" + ", ".join(entries) + ")::text"


READ_ONLY_SQL = """BEGIN READ ONLY;
SET LOCAL statement_timeout = '3s';
SELECT 'AUDIT_DB|' || current_database();
SELECT 'VECTOR|' || COALESCE((SELECT e.extversion || '|' || n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'), 'NOT_INSTALLED');
SELECT 'UNACCENT|' || COALESCE((SELECT e.extversion || '|' || n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'unaccent'), 'NOT_INSTALLED');
SELECT 'IMMUTABLE_UNACCENT|' || json_build_object(
    'exists', EXISTS (
        SELECT 1 FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.proname = 'immutable_unaccent' AND n.nspname = 'public'
          AND pg_get_function_identity_arguments(p.oid) = 'text'
    ),
    'wrong_schema_count', (
        SELECT count(*)::int FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.proname = 'immutable_unaccent' AND n.nspname <> 'public'
    ),
    'wrong_signature_count', (
        SELECT count(*)::int FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.proname = 'immutable_unaccent' AND n.nspname = 'public'
          AND pg_get_function_identity_arguments(p.oid) <> 'text'
    ),
    'signature_ok', COALESCE((
        SELECT format_type(p.prorettype, NULL) = 'text'
           AND l.lanname = 'sql'
           AND p.provolatile = 'i'
           AND p.proparallel = 's'
           AND p.proisstrict = true
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        JOIN pg_language l ON l.oid = p.prolang
        WHERE p.proname = 'immutable_unaccent' AND n.nspname = 'public'
          AND pg_get_function_identity_arguments(p.oid) = 'text'
        LIMIT 1
    ), false),
    'owner_ok', COALESCE((
        SELECT pg_get_userbyid(p.proowner) = 'servicedesk_migrator'
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE p.proname = 'immutable_unaccent' AND n.nspname = 'public'
          AND pg_get_function_identity_arguments(p.oid) = 'text'
        LIMIT 1
    ), false)
)::text;
SELECT 'MIGRATOR_ROLE|' || json_build_object(
    'exists', EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator'),
    'super', COALESCE((SELECT rolsuper FROM pg_roles WHERE rolname = 'servicedesk_migrator'), false),
    'db_connect', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator')
        THEN has_database_privilege('servicedesk_migrator', current_database(), 'CONNECT') ELSE false END,
    'db_temp', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator')
        THEN has_database_privilege('servicedesk_migrator', current_database(), 'TEMP') ELSE false END,
    'db_create', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator')
        THEN has_database_privilege('servicedesk_migrator', current_database(), 'CREATE') ELSE false END,
    'public_owner', COALESCE((SELECT pg_get_userbyid(nspowner) = 'servicedesk_migrator' FROM pg_namespace WHERE nspname = 'public'), false),
    'public_schema_create', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_migrator')
        THEN has_schema_privilege('servicedesk_migrator', 'public', 'CREATE') ELSE false END
)::text;
SELECT 'TARGET_TABLES|' || """ + _target_tables_sql_expr() + """;
SELECT to_regclass('public."__EFMigrationsHistory"') IS NOT NULL AS history_exists \\gset
\\if :history_exists
SELECT 'MIGRATION_COUNT|' || count(*)::text FROM public."__EFMigrationsHistory";
SELECT 'MIGRATIONS|' || COALESCE(json_agg(json_build_object('migration_id', "MigrationId", 'product_version', "ProductVersion") ORDER BY "MigrationId"), '[]'::json)::text FROM public."__EFMigrationsHistory";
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


def _parse_database_output_with_context(stdout):
    def invalid_metadata():
        return (
            {
                "status": "invalid_database_metadata",
                "query_status": "ok",
                "evidence_status": "failed",
                "readiness_status": "not_ready",
            },
            None,
        )

    records = {}
    for line in stdout.splitlines():
        if line.startswith("AUDIT_DB|"):
            key = "audit_db"
        elif line.startswith("VECTOR|"):
            key = "vector"
        elif line.startswith("UNACCENT|"):
            key = "unaccent"
        elif line.startswith("IMMUTABLE_UNACCENT|"):
            key = "immutable_unaccent"
        elif line.startswith("MIGRATOR_ROLE|"):
            key = "migrator_role"
        elif line.startswith("TARGET_TABLES|"):
            key = "target_tables"
        elif line.startswith("MIGRATION_COUNT|"):
            key = "migration_count"
        elif line.startswith("MIGRATIONS|"):
            key = "migrations"
        else:
            return invalid_metadata()
        if key in records:
            return invalid_metadata()
        records[key] = line.partition("|")[2]

    required_keys = {
        "audit_db",
        "vector",
        "unaccent",
        "immutable_unaccent",
        "migrator_role",
        "target_tables",
        "migrations",
    }
    if not required_keys.issubset(records):
        return invalid_metadata()

    audit_db_name = records["audit_db"]
    if not DATABASE_NAME.fullmatch(audit_db_name):
        return invalid_metadata()

    def parse_extension(raw):
        if raw == "NOT_INSTALLED":
            return "not_installed", None, None
        parts = raw.split("|")
        if len(parts) != 2:
            return None, None, None
        version, schema = parts
        if not VECTOR_VERSION.fullmatch(version) or not SCHEMA_NAME.fullmatch(schema):
            return None, None, None
        return "installed", version, schema

    vector_status, vector_version, vector_schema = parse_extension(records["vector"])
    if vector_status is None:
        return invalid_metadata()

    unaccent_status, unaccent_version, unaccent_schema = parse_extension(records["unaccent"])
    if unaccent_status is None:
        return invalid_metadata()

    try:
        imm_raw = json.loads(records["immutable_unaccent"])
    except json.JSONDecodeError:
        return invalid_metadata()
    imm_bool_fields = ("exists", "signature_ok", "owner_ok")
    imm_int_fields = ("wrong_schema_count", "wrong_signature_count")
    if not isinstance(imm_raw, dict) or set(imm_raw) != set(imm_bool_fields) | set(imm_int_fields):
        return invalid_metadata()
    if not all(isinstance(imm_raw[f], bool) for f in imm_bool_fields):
        return invalid_metadata()
    if not all(type(imm_raw[f]) is int and imm_raw[f] >= 0 for f in imm_int_fields):
        return invalid_metadata()
    immutable_unaccent = {f: imm_raw[f] for f in (*imm_bool_fields, *imm_int_fields)}

    try:
        role_raw = json.loads(records["migrator_role"])
    except json.JSONDecodeError:
        return invalid_metadata()
    role_fields = (
        "exists",
        "super",
        "db_connect",
        "db_temp",
        "db_create",
        "public_owner",
        "public_schema_create",
    )
    if not isinstance(role_raw, dict) or set(role_raw) != set(role_fields):
        return invalid_metadata()
    if not all(isinstance(role_raw[field], bool) for field in role_fields):
        return invalid_metadata()
    migrator_role = {field: role_raw[field] for field in role_fields}
    migrator_ready = (
        migrator_role["exists"]
        and not migrator_role["super"]
        and migrator_role["db_connect"]
        and migrator_role["db_temp"]
        and migrator_role["public_owner"]
        and migrator_role["public_schema_create"]
    )

    try:
        tables_raw = json.loads(records["target_tables"])
    except json.JSONDecodeError:
        return invalid_metadata()
    expected_tables = set(MIGRATION_OWNED_TARGET_TABLES) | set(MIGRATION_FK_TARGET_TABLES)
    if not isinstance(tables_raw, dict) or set(tables_raw) != expected_tables:
        return invalid_metadata()
    target_tables = {}
    unowned_target_tables = []
    missing_fk_privilege_tables = []
    for table in MIGRATION_OWNED_TARGET_TABLES:
        entry = tables_raw[table]
        if (
            not isinstance(entry, dict)
            or set(entry) != {"exists", "owner_ok"}
            or not all(isinstance(entry[k], bool) for k in ("exists", "owner_ok"))
        ):
            return invalid_metadata()
        target_tables[table] = {"exists": entry["exists"], "owner_ok": entry["owner_ok"]}
        if entry["exists"] and not entry["owner_ok"]:
            unowned_target_tables.append(table)
    for table in MIGRATION_FK_TARGET_TABLES:
        entry = tables_raw[table]
        if (
            not isinstance(entry, dict)
            or set(entry) != {"exists", "owner_ok", "references_ok"}
            or not all(isinstance(entry[k], bool) for k in ("exists", "owner_ok", "references_ok"))
        ):
            return invalid_metadata()
        target_tables[table] = {
            "exists": entry["exists"],
            "owner_ok": entry["owner_ok"],
            "references_ok": entry["references_ok"],
        }
        if entry["exists"] and not (entry["owner_ok"] or entry["references_ok"]):
            missing_fk_privilege_tables.append(table)
    expected = set(EXPECTED_MIGRATIONS)
    if records["migrations"] == "TABLE_MISSING":
        if "migration_count" in records:
            return invalid_metadata()
        history_status = "table_missing"
        migration_count = None
        migrations = []
        missing_expected = sorted(expected)
        unexpected_migrations = []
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
            if migration_id in seen:
                return invalid_metadata()
            if not isinstance(product_version, str) or not PRODUCT_VERSION.fullmatch(product_version):
                return invalid_metadata()
            seen.add(migration_id)
            migrations.append(
                {"migration_id": migration_id, "product_version": product_version}
            )

        if migration_count != len(seen):
            return invalid_metadata()
        missing_expected = sorted(expected - seen)
        unexpected_migrations = sorted(seen - expected)
        if migration_count == 0:
            history_status = "empty"
        elif unexpected_migrations:
            history_status = "unexpected_migrations"
        elif missing_expected:
            history_status = "missing_expected"
        else:
            history_status = "complete"

    if history_status in ("table_missing", "empty"):
        target_table_phase = "pre_init"
        required_existing_tables = set()
    elif history_status == "missing_expected":
        target_table_phase = "pre_upgrade"
        required_existing_tables = set(MIGRATION_LEGACY_OWNED_TABLES) | set(MIGRATION_LEGACY_FK_TABLES)
    else:
        target_table_phase = "post_migration"
        required_existing_tables = (
            set(MIGRATION_LEGACY_OWNED_TABLES)
            | set(MIGRATION_NEW_OWNED_TABLES)
            | set(MIGRATION_LEGACY_FK_TABLES)
        )

    missing_required_target_tables = sorted(
        table for table in required_existing_tables if not target_tables[table]["exists"]
    )
    target_tables_ready = (
        not missing_required_target_tables
        and not unowned_target_tables
        and not missing_fk_privilege_tables
    )

    imm_no_conflicts = (
        immutable_unaccent["wrong_schema_count"] == 0
        and immutable_unaccent["wrong_signature_count"] == 0
    )
    if target_table_phase == "post_migration":
        immutable_unaccent_ready = (
            immutable_unaccent["exists"]
            and immutable_unaccent["signature_ok"]
            and immutable_unaccent["owner_ok"]
            and imm_no_conflicts
        )
    else:
        # Before migration #24 runs, public.immutable_unaccent(text) need not exist yet;
        # if it already exists, it must match the BE schema, signature, and ownership contract.
        immutable_unaccent_ready = imm_no_conflicts and (
            not immutable_unaccent["exists"]
            or (immutable_unaccent["signature_ok"] and immutable_unaccent["owner_ok"])
        )

    vector_schema_ok = vector_status == "installed" and vector_schema == "public"
    unaccent_schema_ok = unaccent_status == "installed" and unaccent_schema == "public"
    bootstrap_prerequisites_ready = (
        vector_schema_ok
        and unaccent_schema_ok
        and migrator_ready
        and target_tables_ready
        and immutable_unaccent_ready
    )
    schema_migrated = history_status == "complete"
    readiness_status = (
        "ready"
        if bootstrap_prerequisites_ready and schema_migrated
        else "not_ready"
    )
    result = {
        "status": "ok",
        "query_status": "ok",
        "evidence_status": "complete",
        "target_table_phase": target_table_phase,
        "bootstrap_prerequisites_ready": bootstrap_prerequisites_ready,
        "schema_migrated": schema_migrated,
        "readiness_status": readiness_status,
        "vector_status": vector_status,
        "vector_schema_ok": vector_schema_ok,
        "unaccent_status": unaccent_status,
        "unaccent_schema_ok": unaccent_schema_ok,
        "immutable_unaccent": immutable_unaccent,
        "immutable_unaccent_ready": immutable_unaccent_ready,
        "migrator_role": migrator_role,
        "migrator_ready": migrator_ready,
        "target_tables": target_tables,
        "target_tables_ready": target_tables_ready,
        "missing_required_target_tables": missing_required_target_tables,
        "unowned_target_tables": sorted(unowned_target_tables),
        "missing_fk_privilege_tables": sorted(missing_fk_privilege_tables),
        "migration_history_status": history_status,
        "expected_migrations": list(EXPECTED_MIGRATIONS),
        "missing_expected_migrations": missing_expected,
        "unexpected_migrations": unexpected_migrations,
        "migration_count": migration_count,
        "migrations": migrations,
        "product_versions": sorted({row["product_version"] for row in migrations}),
    }
    if vector_status == "installed":
        result["vector_version"] = vector_version
        result["vector_schema"] = vector_schema
    if unaccent_status == "installed":
        result["unaccent_version"] = unaccent_version
        result["unaccent_schema"] = unaccent_schema
    return result, audit_db_name


def _parse_database_output(stdout):
    return _parse_database_output_with_context(stdout)[0]


def _audit_database_with_context(runner, container=POSTGRES_CONTAINER):
    container_status, container_error = _call(
        ["docker", "inspect", "--format", "{{.State.Status}}", container],
        runner,
    )
    if container_error:
        return (
            {
                "status": container_error,
                "query_status": "not_run",
                "evidence_status": "partial",
                "readiness_status": "not_ready",
            },
            None,
        )
    if container_status != "running":
        return (
            {
                "status": "container_not_running",
                "query_status": "not_run",
                "evidence_status": "partial",
                "readiness_status": "not_ready",
            },
            None,
        )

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
        return (
            {
                "status": error,
                "query_status": "failed",
                "evidence_status": "partial",
                "readiness_status": "not_ready",
            },
            None,
        )
    return _parse_database_output_with_context(stdout)


def _audit_database(runner, container=POSTGRES_CONTAINER):
    return _audit_database_with_context(runner, container=container)[0]


def _audit_deploy_env(base):
    env_path = base / DEPLOY_ENV_FILE.relative_to(BASE)
    legacy_path = base / LEGACY_DOTENV_FILE.relative_to(BASE)
    raw, read_status = _read_state(env_path)
    legacy_present = legacy_path.exists() or legacy_path.is_symlink()
    if raw is None:
        return (
            {
                "status": read_status,
                "evidence_status": "partial",
                "file_present": read_status != "missing",
                "required_key_count": len(REQUIRED_COMPOSE_ENV_KEYS),
                "legacy_dotenv_present": legacy_present,
            },
            None,
        )

    values = {}
    duplicates = set()
    malformed = 0
    for line in raw.decode("utf-8", "replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            malformed += 1
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            malformed += 1
            continue
        if key in values:
            duplicates.add(key)
        values[key] = value.strip()

    missing_required = sorted(k for k in REQUIRED_COMPOSE_ENV_KEYS if k not in values)
    empty_required = sorted(
        k for k in REQUIRED_COMPOSE_ENV_KEYS if k in values and not values[k]
    )
    missing_staging = sorted(k for k in STAGING_REQUIRED_ENV_KEYS if k not in values)
    empty_staging = sorted(
        k for k in STAGING_REQUIRED_ENV_KEYS if k in values and not values[k]
    )
    if duplicates or malformed:
        status = "ambiguous"
    elif missing_required or empty_required or missing_staging or empty_staging:
        status = "incomplete"
    else:
        status = "ok"
    return (
        {
            "status": status,
            "evidence_status": "complete",
            "file_present": True,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "required_key_count": len(REQUIRED_COMPOSE_ENV_KEYS),
            "missing_required_keys": missing_required,
            "empty_required_keys": empty_required,
            "missing_staging_keys": missing_staging,
            "empty_staging_keys": empty_staging,
            "duplicate_keys": sorted(duplicates),
            "malformed_line_count": malformed,
            "legacy_dotenv_present": legacy_present,
        },
        values,
    )


def _audit_ingress_network(runner, env_values, pool_file=POOL_FILE):
    raw_net, net_error = _call(
        ["docker", "network", "inspect", INGRESS_NETWORK],
        runner,
    )
    if net_error:
        return {"status": net_error, "evidence_status": "partial"}
    try:
        nets = json.loads(raw_net)
        net = nets[0]
        ipam = (net.get("IPAM") or {}).get("Config") or []
    except (json.JSONDecodeError, IndexError, TypeError, AttributeError):
        return {"status": "invalid_network_metadata", "evidence_status": "partial"}

    if len(ipam) != 1:
        return {"status": "ambiguous", "evidence_status": "complete"}
    try:
        subnet = ipaddress.ip_network(ipam[0]["Subnet"])
        ip_range = ipam[0].get("IPRange")
    except (KeyError, ValueError, TypeError):
        return {"status": "invalid_network_metadata", "evidence_status": "partial"}
    if subnet.version != 4 or subnet.prefixlen != 28 or ip_range != str(list(subnet.subnets())[1]):
        return {
            "status": "invalid_ipam",
            "evidence_status": "complete",
        }

    expected_gateway = str(subnet[2])
    expected_api_1 = str(subnet[3])
    expected_api_2 = str(subnet[4])
    owners = {}
    for entry in (net.get("Containers") or {}).values():
        addr = (entry.get("IPv4Address") or "").split("/", 1)[0]
        name = entry.get("Name")
        if addr and name:
            owners[addr] = name
    by_name = {name: ip for ip, name in owners.items()}

    live_gateway = by_name.get(GATEWAY_CONTAINER)
    live_api_1 = by_name.get(API_1_CONTAINER)
    live_api_2 = by_name.get(API_2_CONTAINER)

    clamav_mount, clamav_error = _call(
        [
            "docker",
            "inspect",
            "--format",
            '{{range .Mounts}}{{if eq .Destination "/etc/clamav/clamd.conf"}}{{.Source}}{{end}}{{end}}',
            CLAMAV_CONTAINER,
        ],
        runner,
    )
    live_clamav_source = clamav_mount if not clamav_error and clamav_mount else None

    pool_raw, pool_read_status = _read_state(pool_file)
    pool_ips = None
    if pool_raw is not None:
        parsed_ips = []
        pool_valid = True
        for line in pool_raw.decode("utf-8", "replace").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            match = re.fullmatch(r"server\s+([0-9.]+):8080;", stripped)
            if not match:
                pool_valid = False
                break
            parsed_ips.append(match.group(1))
        if pool_valid:
            pool_ips = parsed_ips

    gateway_matches = live_gateway == expected_gateway
    api_1_matches = live_api_1 == expected_api_1
    api_2_matches = live_api_2 == expected_api_2
    pool_matches = pool_ips == [expected_api_1, expected_api_2]
    env_gateway_matches = (
        env_values is not None and env_values.get("REVERSE_PROXY_GATEWAY_IPV4") == expected_gateway
    )
    env_api_1_matches = (
        env_values is not None and env_values.get("API_1_IPV4") == expected_api_1
    )
    env_api_2_matches = (
        env_values is not None and env_values.get("API_2_IPV4") == expected_api_2
    )
    env_clamav_matches = (
        env_values is not None
        and live_clamav_source is not None
        and env_values.get("CLAMAV_CONFIG_PATH") == live_clamav_source
    )
    all_ok = (
        gateway_matches
        and api_1_matches
        and api_2_matches
        and pool_matches
        and env_gateway_matches
        and env_api_1_matches
        and env_api_2_matches
        and env_clamav_matches
    )
    evidence_complete = pool_ips is not None and live_clamav_source is not None
    return {
        "status": "ok" if all_ok else "mismatch",
        "evidence_status": "complete" if evidence_complete else "partial",
        "pool_status": "read" if pool_ips is not None else pool_read_status,
        "gateway_matches_expected": gateway_matches,
        "api_1_matches_expected": api_1_matches,
        "api_2_matches_expected": api_2_matches,
        "pool_matches_expected": pool_matches,
        "env_gateway_matches_live": env_gateway_matches,
        "env_api_1_matches_live": env_api_1_matches,
        "env_api_2_matches_live": env_api_2_matches,
        "env_clamav_config_matches_live": env_clamav_matches,
    }


def _parse_migrator_connection_string(raw):
    if not isinstance(raw, str) or not raw.strip():
        return None, "missing_connection_string"
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        return None, "invalid_connection_string"
    aliases = {
        "host": "host",
        "server": "host",
        "port": "port",
        "database": "database",
        "initial catalog": "database",
        "username": "username",
        "user id": "username",
        "userid": "username",
        "uid": "username",
        "password": "password",
        "pwd": "password",
    }
    parsed = {}
    for segment in raw.split(";"):
        piece = segment.strip()
        if not piece:
            continue
        if "=" not in piece:
            return None, "invalid_connection_string"
        key, val = piece.split("=", 1)
        canonical = aliases.get(key.strip().lower())
        if canonical is None:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if canonical in parsed:
            return None, "invalid_connection_string"
        parsed[canonical] = val
    host = parsed.get("host", "")
    database = parsed.get("database", "")
    username = parsed.get("username", "")
    password = parsed.get("password", "")
    port_text = parsed.get("port", "5432")
    if not host or not database or not username or not password:
        return None, "invalid_connection_string"
    if host != "postgres":
        return None, "unexpected_host"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,63}", database):
        return None, "invalid_connection_string"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,63}", username):
        return None, "invalid_connection_string"
    if not re.fullmatch(r"[0-9]{1,5}", port_text) or not (1 <= int(port_text) <= 65535):
        return None, "invalid_connection_string"
    return {
        "host": host,
        "port": int(port_text),
        "database": database,
        "username": username,
        "password": password,
    }, None


def _audit_migrator_connection(
    runner, env_values, container=POSTGRES_CONTAINER, expected_database=None
):
    if not isinstance(expected_database, str) or not DATABASE_NAME.fullmatch(expected_database):
        return {
            "status": "database_unverified",
            "evidence_status": "partial",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    configured_env_db = (env_values or {}).get("POSTGRES_DB")
    if configured_env_db and configured_env_db != expected_database:
        return {
            "status": "database_mismatch",
            "evidence_status": "complete",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    conn_str = (env_values or {}).get("MIGRATOR_DATABASE_CONNECTION_STRING")
    parsed, parse_error = _parse_migrator_connection_string(conn_str)
    if parse_error:
        return {
            "status": parse_error,
            "evidence_status": "complete" if env_values is not None else "partial",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    if parsed["username"] != "servicedesk_migrator":
        return {
            "status": "username_mismatch",
            "evidence_status": "complete",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": parsed["database"] == expected_database,
            "identity_verified": False,
        }
    if parsed["database"] != expected_database:
        return {
            "status": "database_mismatch",
            "evidence_status": "complete",
            "configured_user_is_migrator": True,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    # Pass password only as the first line on stdin so it never appears in argv, env, or logs.
    shell_script = (
        "IFS= read -r pw; "
        "PGPASSWORD=\"$pw\" exec psql --no-psqlrc -h 127.0.0.1 "
        f"-p {parsed['port']} -U servicedesk_migrator -d {shlex.quote(parsed['database'])} "
        "-X -qAt -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate <<'SQL'\n"
        "BEGIN READ ONLY;\n"
        "SET LOCAL statement_timeout = '3s';\n"
        "SELECT 'IDENTITY|' || current_user || '|' || session_user || '|' || current_database();\n"
        "ROLLBACK;\n"
        "SQL"
    )
    command = ["docker", "exec", "--interactive", container, "sh", "-c", shell_script]
    stdout, error = _call(command, runner, input_text=parsed["password"] + "\n", timeout=10)
    if error:
        return {
            "status": error,
            "evidence_status": "partial",
            "configured_user_is_migrator": True,
            "configured_db_matches_audit_db": True,
            "identity_verified": False,
        }
    lines = [line for line in stdout.splitlines() if line]
    if len(lines) != 1 or not lines[0].startswith("IDENTITY|"):
        return {
            "status": "invalid_identity_metadata",
            "evidence_status": "failed",
            "configured_user_is_migrator": True,
            "configured_db_matches_audit_db": True,
            "identity_verified": False,
        }
    parts = lines[0].split("|")
    if len(parts) != 4:
        return {
            "status": "invalid_identity_metadata",
            "evidence_status": "failed",
            "configured_user_is_migrator": True,
            "configured_db_matches_audit_db": True,
            "identity_verified": False,
        }
    current_user_ok = parts[1] == "servicedesk_migrator"
    session_user_ok = parts[2] == "servicedesk_migrator"
    actual_db_ok = parts[3] == expected_database
    verified = current_user_ok and session_user_ok and actual_db_ok
    if verified:
        status = "ok"
    elif not actual_db_ok:
        status = "database_mismatch"
    else:
        status = "identity_mismatch"
    return {
        "status": status,
        "evidence_status": "complete",
        "configured_user_is_migrator": True,
        "configured_db_matches_audit_db": True,
        "current_user_is_migrator": current_user_ok,
        "session_user_is_migrator": session_user_ok,
        "actual_db_matches_audit_db": actual_db_ok,
        "identity_verified": verified,
    }


def collect(base=BASE, runner=subprocess.run, pool_file=POOL_FILE):
    ai = _audit_ai(base, runner)
    postgres_volume = _audit_postgres_volume(runner)
    database, audit_db_name = _audit_database_with_context(runner)
    deploy_env, env_values = _audit_deploy_env(base)
    if database.get("query_status") != "ok":
        migrator_connection = {
            "status": "not_run",
            "evidence_status": "partial",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    elif "MIGRATOR_DATABASE_CONNECTION_STRING" in deploy_env.get("duplicate_keys", []):
        migrator_connection = {
            "status": "ambiguous_connection_string",
            "evidence_status": "complete",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    else:
        migrator_connection = _audit_migrator_connection(
            runner, env_values, expected_database=audit_db_name
        )
    ingress_network = _audit_ingress_network(runner, env_values, pool_file=pool_file)
    evidence_complete = all(
        component.get("evidence_status") == "complete"
        for component in (
            ai,
            postgres_volume,
            database,
            migrator_connection,
            deploy_env,
            ingress_network,
        )
    )
    readiness = (
        ai.get("status") == "ok"
        and postgres_volume.get("status") == "ok"
        and postgres_volume.get("mount_status") == "ok"
        and database.get("readiness_status") == "ready"
        and migrator_connection.get("identity_verified") is True
        and deploy_env.get("status") == "ok"
        and ingress_network.get("status") == "ok"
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
        "migrator_connection": migrator_connection,
        "deploy_env": deploy_env,
        "ingress_network": ingress_network,
    }


def main():
    result = collect()
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 1 if result["status"] != "complete" else 0


if __name__ == "__main__":
    raise SystemExit(main())
