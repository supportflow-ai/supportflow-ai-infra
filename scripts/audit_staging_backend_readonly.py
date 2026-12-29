#!/usr/bin/env python3
"""Collect filtered staging Backend/AI/PostgreSQL audit metadata without writes."""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import zlib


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
GATEWAY_POOLS_HOST_DIR = "/var/lib/supportflow/pools"
GATEWAY_AVAILABILITY_HOST_DIR = "/var/lib/supportflow/availability"
WORKER_CONTAINER = "supportflow-staging-worker-1"
BACKEND_COMPOSE_PROJECT = "supportflow-staging"
CONNECTION_STRING_KEYS = (
    "APP_DATABASE_CONNECTION_STRING",
    "MIGRATOR_DATABASE_CONNECTION_STRING",
)
POSTGRES_CONTAINER = "supportflow-staging-postgres-1"
POSTGRES_VOLUME = "supportflow-staging-postgres-data"
POSTGRES_DESTINATION = "/var/lib/postgresql/data"
CLAMAV_CONFIG_DESTINATION = "/etc/clamav/clamd.conf"
MAX_STATE_BYTES = 64 * 1024
MAX_DEPLOY_LOG_BYTES = 256 * 1024
MAX_PROC_BYTES = 64 * 1024
MAX_SSM_OUTPUT_BYTES = 24000
MAX_SSM_PARAMETERS_BYTES = 96000
DEPLOY_PROJECTS = (
    "staging",
    "production",
    "production-ai-runtime",
    "staging-ai-runtime",
)
AI_FAILED_RUN_ID = "52339991634-1"
AI_FAILED_DEPLOY_LOG_REL = (
    Path(".deploy-state/staging-ai-runtime/incoming") / AI_FAILED_RUN_ID / "deploy.log"
)
DOCKER_STATE_DIR = Path("/var/lib/docker")
PROC_MEMINFO = Path("/proc/meminfo")
PROC_VMSTAT = Path("/proc/vmstat")
RAM_OK_MIB = 4096
RAM_WARN_MIB = 2048
DISK_OK_MIB = 10240
DISK_WARN_MIB = 5120
PENDING_STATE_VALUES = frozenset({"present", "absent", "unknown"})
PENDING_SUMMARY_VALUES = frozenset({"clear", "blocked", "unknown"})
RESOURCE_LEVEL_VALUES = frozenset({"ok", "warn", "low", "unknown"})
OOM_SUMMARY_VALUES = frozenset({"clear", "detected", "unknown"})
PREFLIGHT_STATUS_VALUES = frozenset({"ready", "blocked", "needs_review"})
AI_HEALTH_DIGEST_VALUES = frozenset({"ok", "incomplete"})
# Finite classification rules evaluated locally on the host; raw log lines are never returned.
DEPLOY_LOG_CLASSES = (
    (re.compile(r"CRITICAL:\s*ROLLBACK\s+FAILED", re.IGNORECASE), "rollback_failed"),
    (re.compile(r"ROLLBACK\s+SUCCEEDED", re.IGNORECASE), "rollback_succeeded"),
    (
        re.compile(
            r"Cần đối soát project dùng chung|Cần đối soát lượt trước",
            re.IGNORECASE,
        ),
        "pending_state_conflict",
    ),
    (re.compile(r"Deployment lock wait exceeded", re.IGNORECASE), "lock_timeout"),
    (
        re.compile(r"no space left on device|disk quota exceeded", re.IGNORECASE),
        "disk_space_exhausted",
    ),
    (
        re.compile(r"out of memory|oom[-_\s]?kill|exit(?:\s+code|\s+status)?\s+137\b", re.IGNORECASE),
        "oom_killed",
    ),
    (
        re.compile(
            r"unauthorized|authentication required|no basic auth credentials|"
            r"insufficient_scope|access\s+denied|forbidden|\bhttp\s*40[13]\b",
            re.IGNORECASE,
        ),
        "registry_auth_failed",
    ),
    (
        re.compile(
            r"manifest unknown|toomanyrequests|failed to resolve reference|"
            r"error pulling image|tls handshake timeout|pull access denied",
            re.IGNORECASE,
        ),
        "registry_pull_failed",
    ),
    (
        re.compile(r"AI network phải là internal bridge network", re.IGNORECASE),
        "network_isolation_failed",
    ),
    (
        re.compile(
            r"Compose config failed|Compose project name does not match|"
            r"Sai nội suy image|Sai cấu hình hoặc ranh giới AI Staging độc lập|"
            r"Staging AI Compose network mismatch|AI Runtime Staging dùng sai network",
            re.IGNORECASE,
        ),
        "compose_config_failed",
    ),
    (
        re.compile(
            r"Sai phiên bản cấu hình ngoài Git|Cấu hình đã đổi",
            re.IGNORECASE,
        ),
        "config_hash_mismatch",
    ),
    (
        re.compile(
            r"Thiếu căn cứ tương thích hoặc sai baseline|Thiếu bản A|"
            r"Đích chưa trống|Sai tham chiếu A",
            re.IGNORECASE,
        ),
        "baseline_mismatch",
    ),
    (re.compile(r"Stack chưa đồng nhất", re.IGNORECASE), "stack_unhealthy"),
    (
        re.compile(
            r"Thiếu tệp gói|Gói lưu trữ đã đổi|Sai SHA Infra|"
            r"Sai release ID|Sai định danh lượt triển khai|Sai project",
            re.IGNORECASE,
        ),
        "bundle_integrity_failed",
    ),
    (
        re.compile(
            r"Lỗi sau smoke|Sai embedding cache mount Staging|"
            r"Sai AI Runtime Staging độc lập|AI runtime không được publish port ra host",
            re.IGNORECASE,
        ),
        "container_unhealthy",
    ),
    (
        re.compile(
            r"Staging AI Runtime smoke|Smoke chỉ áp dụng|liveness timeout|"
            r"AssertionError|HTTPError|URLError",
            re.IGNORECASE,
        ),
        "smoke_failed",
    ),
    (
        re.compile(r"Sai ACK|Hết thời gian kiểm tra|TimeoutError", re.IGNORECASE),
        "ack_failed",
    ),
)
VALID_DEPLOY_LOG_CLASSES = frozenset(name for _, name in DEPLOY_LOG_CLASSES) | frozenset(
    {"missing", "unavailable", "empty_log", "unclassified", "unclassified_truncated"}
)
PREFLIGHT_KEYS = frozenset(
    {
        "pending_states",
        "pending_status",
        "failed_run_52339991634_class",
        "resources",
        "ai_health_digest_status",
        "preflight_status",
    }
)
RESOURCE_KEYS = frozenset(
    {
        "mem_total_mib",
        "mem_available_mib",
        "swap_total_mib",
        "swap_free_mib",
        "ram_status",
        "infra_disk_free_mib",
        "infra_disk_total_mib",
        "docker_disk_free_mib",
        "docker_disk_total_mib",
        "disk_status",
        "host_oom_kill_count",
        "ai_container_oom_killed",
        "ai_container_restart_count",
        "oom_status",
    }
)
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
    "AI_S2S_BEARER_TOKEN",
    "AI_ENABLED",
    "KNOWLEDGE_INDEX_ENABLED",
    "ASPNETCORE_ENVIRONMENT",
    "DOTNET_ENVIRONMENT",
)
KNOWN_ENV_KEYS = frozenset(REQUIRED_COMPOSE_ENV_KEYS) | frozenset(STAGING_REQUIRED_ENV_KEYS)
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


def _history_acl_sql_expr():
    hist_exists = "to_regclass('public.\"__EFMigrationsHistory\"') IS NOT NULL"
    app_exists = "EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')"
    guard = f"({hist_exists} AND {app_exists})"
    parts = [
        f"'checked', {guard}",
        (
            f"'acl_readable', CASE WHEN NOT {guard} THEN false "
            "ELSE EXISTS (SELECT 1 FROM pg_class c "
            "WHERE c.oid = to_regclass('public.\"__EFMigrationsHistory\"')) END"
        ),
        (
            f"'app_is_owner', CASE WHEN NOT {guard} THEN false "
            "ELSE COALESCE((SELECT c.relowner = r.oid FROM pg_class c "
            "JOIN pg_roles r ON r.rolname = 'servicedesk_app' "
            "WHERE c.oid = to_regclass('public.\"__EFMigrationsHistory\"')), false) END"
        ),
    ]
    for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        key = priv.lower()
        parts.append(
            f"'app_{key}', CASE WHEN NOT {guard} THEN false "
            f"ELSE has_table_privilege('servicedesk_app'::name, 'public.\"__EFMigrationsHistory\"'::text, '{priv}'::text) END"
        )
        parts.append(
            f"'direct_app_{key}', CASE WHEN NOT {guard} THEN false "
            "ELSE EXISTS ("
            "SELECT 1 FROM ("
            "SELECT c.relacl FROM pg_class c "
            "WHERE c.oid = to_regclass('public.\"__EFMigrationsHistory\"') AND c.relacl IS NOT NULL "
            "OFFSET 0"
            ") h "
            "CROSS JOIN LATERAL aclexplode(h.relacl) a "
            "JOIN pg_roles r ON r.rolname = 'servicedesk_app' "
            f"WHERE a.grantee = r.oid AND a.privilege_type = '{priv}') END"
        )
        parts.append(
            f"'public_{key}', CASE WHEN NOT {guard} THEN false "
            "ELSE EXISTS ("
            "SELECT 1 FROM ("
            "SELECT c.relacl FROM pg_class c "
            "WHERE c.oid = to_regclass('public.\"__EFMigrationsHistory\"') AND c.relacl IS NOT NULL "
            "OFFSET 0"
            ") h "
            "CROSS JOIN LATERAL aclexplode(h.relacl) a "
            f"WHERE a.grantee = 0::oid AND a.privilege_type = '{priv}') END"
        )
    return "json_build_object(" + ", ".join(parts) + ")::text"


def _evaluate_history_table_isolation(raw_json, app_role):
    """Classify CRUD privilege bits and finite grant source for __EFMigrationsHistory without raw ACLs."""
    bool_fields = (
        "checked",
        "acl_readable",
        "app_is_owner",
        "app_select",
        "app_insert",
        "app_update",
        "app_delete",
        "direct_app_select",
        "direct_app_insert",
        "direct_app_update",
        "direct_app_delete",
        "public_select",
        "public_insert",
        "public_update",
        "public_delete",
    )
    if raw_json is None:
        if not app_role["object_privileges_checked"] or not app_role["exists"]:
            return {
                "checked": False,
                "evidence_status": "complete",
                "grant_source": "not_checked",
                **{f: False for f in bool_fields[1:]},
            }, True
        return {
            "checked": False,
            "evidence_status": "partial",
            "grant_source": "unknown_or_other",
            **{f: False for f in bool_fields[1:]},
        }, True
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError:
        return None, False
    if not isinstance(parsed, dict) or set(parsed) != set(bool_fields):
        return None, False
    if not all(isinstance(parsed[f], bool) for f in bool_fields):
        return None, False

    item = {f: parsed[f] for f in bool_fields}
    if not item["checked"]:
        if app_role["object_privileges_checked"] and app_role["exists"]:
            item["evidence_status"] = "partial"
            item["grant_source"] = "unknown_or_other"
        else:
            item["evidence_status"] = "complete"
            item["grant_source"] = "not_checked"
        return item, True

    if not item["acl_readable"]:
        item["evidence_status"] = "partial"
        item["grant_source"] = "unknown_or_other"
        return item, True

    eff_flags = (
        (item["app_select"], item["direct_app_select"], item["public_select"]),
        (item["app_insert"], item["direct_app_insert"], item["public_insert"]),
        (item["app_update"], item["direct_app_update"], item["public_update"]),
        (item["app_delete"], item["direct_app_delete"], item["public_delete"]),
    )
    effective_any = any(eff for eff, _, _ in eff_flags)
    if effective_any == app_role["history_table_isolated"]:
        item["evidence_status"] = "partial"
        item["grant_source"] = "unknown_or_other"
        return item, True

    if not effective_any:
        item["evidence_status"] = "complete"
        item["grant_source"] = "none"
        return item, True

    direct_any = any(d for _, d, _ in eff_flags)
    public_any = any(p for _, _, p in eff_flags)
    uncovered = any(eff and not (d or p) for eff, d, p in eff_flags)
    if item["app_is_owner"] or uncovered:
        item["evidence_status"] = "partial"
        item["grant_source"] = "unknown_or_other"
    elif direct_any and public_any:
        item["evidence_status"] = "complete"
        item["grant_source"] = "direct_app_and_public"
    elif direct_any:
        item["evidence_status"] = "complete"
        item["grant_source"] = "direct_app"
    elif public_any:
        item["evidence_status"] = "complete"
        item["grant_source"] = "public_role"
    else:
        item["evidence_status"] = "partial"
        item["grant_source"] = "unknown_or_other"
    return item, True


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
SELECT 'APP_ROLE|' || json_build_object(
    'exists', EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app'),
    'login_ok', COALESCE((SELECT rolcanlogin FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_super', COALESCE((SELECT NOT rolsuper FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_createdb', COALESCE((SELECT NOT rolcreatedb FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_createrole', COALESCE((SELECT NOT rolcreaterole FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_inherit', COALESCE((SELECT NOT rolinherit FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_replication', COALESCE((SELECT NOT rolreplication FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_bypassrls', COALESCE((SELECT NOT rolbypassrls FROM pg_roles WHERE rolname = 'servicedesk_app'), false),
    'no_memberships', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN (SELECT count(*) = 0 FROM pg_auth_members am
              JOIN pg_roles r ON r.oid = am.roleid
              JOIN pg_roles m ON m.oid = am.member
              WHERE m.rolname = 'servicedesk_app' OR r.rolname = 'servicedesk_app')
        ELSE false END,
    'db_connect', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN has_database_privilege('servicedesk_app'::name, current_database()::text, 'CONNECT'::text) ELSE false END,
    'no_db_create', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN NOT has_database_privilege('servicedesk_app'::name, current_database()::text, 'CREATE'::text) ELSE false END,
    'no_db_temp', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN NOT has_database_privilege('servicedesk_app'::name, current_database()::text, 'TEMP'::text) ELSE false END,
    'public_schema_usage', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN has_schema_privilege('servicedesk_app'::name, 'public'::text, 'USAGE'::text) ELSE false END,
    'no_public_schema_create', CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app')
        THEN NOT has_schema_privilege('servicedesk_app'::name, 'public'::text, 'CREATE'::text) ELSE false END,
    'object_privileges_checked', to_regclass('public."__EFMigrationsHistory"') IS NOT NULL,
    'history_table_isolated', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL THEN true
        WHEN NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN false
        ELSE NOT (
            has_table_privilege('servicedesk_app'::name, 'public."__EFMigrationsHistory"'::text, 'SELECT'::text)
            OR has_table_privilege('servicedesk_app'::name, 'public."__EFMigrationsHistory"'::text, 'INSERT'::text)
            OR has_table_privilege('servicedesk_app'::name, 'public."__EFMigrationsHistory"'::text, 'UPDATE'::text)
            OR has_table_privilege('servicedesk_app'::name, 'public."__EFMigrationsHistory"'::text, 'DELETE'::text)
        ) END,
    'missing_crud_table_count', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL
          OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN 0
        ELSE (SELECT count(*)::int FROM (
                  SELECT c.oid FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relname <> '__EFMigrationsHistory'
                  OFFSET 0
              ) t
              WHERE NOT (has_table_privilege('servicedesk_app'::name, t.oid, 'SELECT'::text)
                     AND has_table_privilege('servicedesk_app'::name, t.oid, 'INSERT'::text)
                     AND has_table_privilege('servicedesk_app'::name, t.oid, 'UPDATE'::text)
                     AND has_table_privilege('servicedesk_app'::name, t.oid, 'DELETE'::text)))
        END,
    'forbidden_table_priv_count', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL
          OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN 0
        ELSE (SELECT count(*)::int FROM (
                  SELECT c.oid FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND c.relname <> '__EFMigrationsHistory'
                  OFFSET 0
              ) t
              WHERE has_table_privilege('servicedesk_app'::name, t.oid, 'TRUNCATE'::text)
                 OR has_table_privilege('servicedesk_app'::name, t.oid, 'REFERENCES'::text)
                 OR has_table_privilege('servicedesk_app'::name, t.oid, 'TRIGGER'::text))
        END,
    'missing_seq_priv_count', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL
          OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN 0
        ELSE (SELECT count(*)::int FROM (
                  SELECT c.oid FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relkind = 'S'
                  OFFSET 0
              ) s
              WHERE NOT (has_sequence_privilege('servicedesk_app'::name, s.oid, 'USAGE'::text)
                     AND has_sequence_privilege('servicedesk_app'::name, s.oid, 'SELECT'::text)))
        END,
    'forbidden_seq_update_count', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL
          OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN 0
        ELSE (SELECT count(*)::int FROM (
                  SELECT c.oid FROM pg_class c
                  JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE n.nspname = 'public' AND c.relkind = 'S'
                  OFFSET 0
              ) s
              WHERE has_sequence_privilege('servicedesk_app'::name, s.oid, 'UPDATE'::text))
        END,
    'missing_fn_execute_count', CASE
        WHEN to_regclass('public."__EFMigrationsHistory"') IS NULL
          OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'servicedesk_app') THEN 0
        ELSE (SELECT count(*)::int FROM pg_proc p
              JOIN pg_namespace n ON n.oid = p.pronamespace
              WHERE n.nspname = 'public'
                AND NOT has_function_privilege('servicedesk_app'::name, p.oid, 'EXECUTE'::text))
        END
)::text;
SELECT 'HISTORY_ACL|' || """ + _history_acl_sql_expr() + """;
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


def classify_ssm_send_error(stderr):
    """Map AWS SSM send-command stderr to a fixed safe enum without ever returning raw text."""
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


def build_ssm_audit_parameters(raw_bytes, *, max_parameters_bytes=MAX_SSM_PARAMETERS_BYTES):
    """Build integrity-checked, zlib-compressed AWS-RunShellScript parameters JSON.

    Keeps the payload strictly below the AWS SSM 100 KB Parameters limit without adding S3 writes
    or extra IAM permissions. Verifies exact SHA-256 on the target before compile/exec.
    """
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
        'exec(compile(raw,"audit_staging_backend_readonly.py","exec"),{"__name__":"__main__"})'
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


def _is_non_negative_int_or_none(value):
    return value is None or (type(value) is int and value >= 0)


def _is_valid_staging_ai_preflight(preflight):
    if not isinstance(preflight, dict) or set(preflight) != PREFLIGHT_KEYS:
        return False
    pending = preflight.get("pending_states")
    if not isinstance(pending, dict) or set(pending) != set(DEPLOY_PROJECTS):
        return False
    if any(pending[project] not in PENDING_STATE_VALUES for project in DEPLOY_PROJECTS):
        return False
    if preflight.get("pending_status") not in PENDING_SUMMARY_VALUES:
        return False
    if preflight.get("failed_run_52339991634_class") not in VALID_DEPLOY_LOG_CLASSES:
        return False
    if preflight.get("ai_health_digest_status") not in AI_HEALTH_DIGEST_VALUES:
        return False
    if preflight.get("preflight_status") not in PREFLIGHT_STATUS_VALUES:
        return False
    resources = preflight.get("resources")
    if not isinstance(resources, dict) or set(resources) != RESOURCE_KEYS:
        return False
    if resources.get("ram_status") not in RESOURCE_LEVEL_VALUES:
        return False
    if resources.get("disk_status") not in RESOURCE_LEVEL_VALUES:
        return False
    if resources.get("oom_status") not in OOM_SUMMARY_VALUES:
        return False
    oom_killed = resources.get("ai_container_oom_killed")
    if not (oom_killed is True or oom_killed is False or oom_killed == "unknown"):
        return False
    for key in (
        "mem_total_mib",
        "mem_available_mib",
        "swap_total_mib",
        "swap_free_mib",
        "infra_disk_free_mib",
        "infra_disk_total_mib",
        "docker_disk_free_mib",
        "docker_disk_total_mib",
        "host_oom_kill_count",
        "ai_container_restart_count",
    ):
        if not _is_non_negative_int_or_none(resources.get(key)):
            return False
    return True


def is_valid_audit_output(payload, expected_status):
    if not isinstance(payload, str):
        return False
    if len(payload.encode("utf-8")) > MAX_SSM_OUTPUT_BYTES:
        return False
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    if not (
        isinstance(result, dict)
        and result.get("target") == "staging"
        and result.get("status") == expected_status
        and result.get("evidence_status") == expected_status
        and result.get("readiness_status") in {"ready", "not_ready"}
    ):
        return False
    if "staging_ai_preflight" in result and not _is_valid_staging_ai_preflight(
        result["staging_ai_preflight"]
    ):
        return False
    return True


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
        elif line.startswith("APP_ROLE|"):
            key = "app_role"
        elif line.startswith("HISTORY_ACL|"):
            key = "history_acl"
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
        "app_role",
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
        app_role_raw = json.loads(records["app_role"])
    except json.JSONDecodeError:
        return invalid_metadata()
    app_bool_fields = (
        "exists",
        "login_ok",
        "no_super",
        "no_createdb",
        "no_createrole",
        "no_inherit",
        "no_replication",
        "no_bypassrls",
        "no_memberships",
        "db_connect",
        "no_db_create",
        "no_db_temp",
        "public_schema_usage",
        "no_public_schema_create",
        "object_privileges_checked",
        "history_table_isolated",
    )
    app_int_fields = (
        "missing_crud_table_count",
        "forbidden_table_priv_count",
        "missing_seq_priv_count",
        "forbidden_seq_update_count",
        "missing_fn_execute_count",
    )
    if not isinstance(app_role_raw, dict) or set(app_role_raw) != set(app_bool_fields) | set(app_int_fields):
        return invalid_metadata()
    if not all(isinstance(app_role_raw[f], bool) for f in app_bool_fields):
        return invalid_metadata()
    if not all(type(app_role_raw[f]) is int and app_role_raw[f] >= 0 for f in app_int_fields):
        return invalid_metadata()
    app_role = {f: app_role_raw[f] for f in (*app_bool_fields, *app_int_fields)}
    app_attr_fields = app_bool_fields[:14]
    app_role_attributes_ok = all(app_role[f] for f in app_attr_fields)
    if app_role["object_privileges_checked"]:
        app_object_privileges_ok = app_role["history_table_isolated"] and all(
            app_role[f] == 0 for f in app_int_fields
        )
    else:
        app_object_privileges_ok = True
    app_role_ready = app_role_attributes_ok and app_object_privileges_ok

    history_table_isolation, history_acl_valid = _evaluate_history_table_isolation(
        records.get("history_acl"), app_role
    )
    if not history_acl_valid:
        return invalid_metadata()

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
        if bootstrap_prerequisites_ready and schema_migrated and app_role_ready
        else "not_ready"
    )
    db_evidence_status = (
        "partial"
        if history_table_isolation["evidence_status"] == "partial"
        else "complete"
    )
    result = {
        "status": "ok",
        "query_status": "ok",
        "evidence_status": db_evidence_status,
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
        "app_role": app_role,
        "app_role_attributes_ok": app_role_attributes_ok,
        "app_object_privileges_ok": app_object_privileges_ok,
        "app_role_ready": app_role_ready,
        "history_table_isolation": history_table_isolation,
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


def _parse_compose_env_assignment(raw_line):
    if any(ord(ch) < 32 and ch != "\t" for ch in raw_line):
        return None
    if raw_line.startswith("\ufeff"):
        return None
    stripped = raw_line.strip()
    eq_idx = stripped.find("=")
    col_idx = stripped.find(":")
    if eq_idx != -1 and (col_idx == -1 or eq_idx < col_idx):
        key = stripped[:eq_idx].strip()
        if re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            return key, stripped[eq_idx + 1:].strip(), "equals"
        return None
    if col_idx != -1:
        key = stripped[:col_idx].strip()
        if re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            return key, stripped[col_idx + 1:].strip(), "colon"
        return None
    return None


def _classify_malformed_env_line(raw_line):
    if any(ord(ch) < 32 and ch != "\t" for ch in raw_line):
        return "control_character"
    if raw_line.startswith("\ufeff"):
        return "utf8_bom_prefix"
    stripped = raw_line.strip()
    if stripped.startswith("export ") and "=" in stripped[7:]:
        key = stripped[7:].split("=", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            return "export_prefix"
        return "invalid_key_syntax"
    # Check valid KEY=val (e.g. lowercase key with URL colon in value) before colon syntax.
    if "=" in stripped:
        eq_key = stripped.split("=", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", eq_key):
            return "lowercase_or_mixed_key"
    # Check Compose YAML-like VAR: value before rejecting '=' inside connection-string values.
    if ":" in stripped:
        colon_key = stripped.split(":", 1)[0].strip()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", colon_key):
            return "yaml_colon_syntax"
        if re.fullmatch(r"[A-Za-z0-9_.-]+", colon_key) and (": " in stripped or stripped.endswith(":")):
            return "invalid_key_syntax"
    if "=" not in stripped:
        return "missing_equals"
    return "invalid_key_syntax"


def _strip_matching_quotes(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def _all_bytes_equal(items):
    if len(items) <= 1:
        return True
    first = items[0]
    return all(hmac.compare_digest(first, other) for other in items[1:])


def _classify_duplicate_dsn_in_memory(raw_items):
    """Compare duplicate DSN occurrences purely in memory without DB probes, values, indices, or hashes."""
    if not raw_items:
        return {
            "all_passwords_identical": None,
            "non_auth_options_differ": None,
            "duplicate_diff_class": "unparseable_candidate",
        }
    unquoted_items = [_strip_matching_quotes(item) for item in raw_items]
    unquoted_bytes = [item.encode("utf-8") for item in unquoted_items]
    if _all_bytes_equal(unquoted_bytes):
        return {
            "all_passwords_identical": True,
            "non_auth_options_differ": False,
            "duplicate_diff_class": "identical_unquoted",
        }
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
    passwords = []
    non_pw_maps = []
    for raw in unquoted_items:
        if not raw.strip() or any(ch in raw for ch in ("\r", "\n", "\x00")):
            return {
                "all_passwords_identical": None,
                "non_auth_options_differ": None,
                "duplicate_diff_class": "unparseable_candidate",
            }
        parsed = {}
        for segment in raw.split(";"):
            piece = segment.strip()
            if not piece:
                continue
            if "=" not in piece:
                return {
                    "all_passwords_identical": None,
                    "non_auth_options_differ": None,
                    "duplicate_diff_class": "unparseable_candidate",
                }
            k, v = piece.split("=", 1)
            k_norm = k.strip().lower()
            canonical = aliases.get(k_norm, k_norm)
            val = _strip_matching_quotes(v.strip())
            if canonical in parsed:
                return {
                    "all_passwords_identical": None,
                    "non_auth_options_differ": None,
                    "duplicate_diff_class": "unparseable_candidate",
                }
            parsed[canonical] = val
        if "password" not in parsed:
            return {
                "all_passwords_identical": None,
                "non_auth_options_differ": None,
                "duplicate_diff_class": "unparseable_candidate",
            }
        passwords.append(parsed["password"].encode("utf-8"))
        non_pw_maps.append(tuple(sorted((k, v) for k, v in parsed.items() if k != "password")))

    all_pw_same = _all_bytes_equal(passwords)
    non_pw_differ = len(set(non_pw_maps)) > 1
    if not all_pw_same:
        diff_class = "different_passwords"
    elif non_pw_differ:
        diff_class = "same_password_different_options"
    else:
        diff_class = "same_credentials_formatting_only"
    return {
        "all_passwords_identical": all_pw_same,
        "non_auth_options_differ": non_pw_differ,
        "duplicate_diff_class": diff_class,
    }


def _audit_deploy_env_with_context(base):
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
            None,
        )

    values = {}
    occurrences = {}
    duplicates = set()
    malformed = 0
    malformed_classes = {}
    colon_syntax_count = 0
    for line in raw.decode("utf-8", "replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parsed = _parse_compose_env_assignment(line)
        if parsed is None:
            malformed += 1
            cls = _classify_malformed_env_line(line)
            malformed_classes[cls] = malformed_classes.get(cls, 0) + 1
            continue
        key, clean_val, syntax = parsed
        if syntax == "colon":
            colon_syntax_count += 1
        if key in values:
            duplicates.add(key)
        values[key] = _strip_matching_quotes(clean_val)
        occurrences.setdefault(key, []).append(clean_val)

    duplicate_key_status = {}
    for key in sorted(duplicates):
        if key not in KNOWN_ENV_KEYS:
            continue
        raw_items = occurrences[key]
        raw_bytes = [item.encode("utf-8") for item in raw_items]
        unquoted_bytes = [_strip_matching_quotes(item).encode("utf-8") for item in raw_items]
        entry = {
            "occurrence_count": len(raw_items),
            "all_identical": _all_bytes_equal(raw_bytes),
            "all_identical_unquoted": _all_bytes_equal(unquoted_bytes),
            "has_empty_occurrence": any(not _strip_matching_quotes(item) for item in raw_items),
        }
        if key in CONNECTION_STRING_KEYS:
            entry.update(_classify_duplicate_dsn_in_memory(raw_items))
        duplicate_key_status[key] = entry

    compose_syntax_likely = sum(
        malformed_classes.get(cls, 0)
        for cls in ("export_prefix", "utf8_bom_prefix", "lowercase_or_mixed_key", "yaml_colon_syntax")
    )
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
    env_context = {
        "connection_occurrences": {
            key: list(occurrences.get(key, ()))
            for key in CONNECTION_STRING_KEYS
        },
        "postgres_db_duplicated": "POSTGRES_DB" in duplicates,
    }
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
            "duplicate_key_status": duplicate_key_status,
            "colon_syntax_key_count": colon_syntax_count,
            "malformed_line_count": malformed,
            "malformed_line_classes": dict(sorted(malformed_classes.items())),
            "malformed_compose_syntax_likely_count": compose_syntax_likely,
            "legacy_dotenv_present": legacy_present,
        },
        values,
        env_context,
    )


def _audit_deploy_env(base):
    report, values, _ = _audit_deploy_env_with_context(base)
    return report, values


def _classify_ingress_offset(ip_text, expected_ip, subnet, upper_range):
    if not ip_text:
        return "unattached"
    try:
        addr = ipaddress.IPv4Address(ip_text)
    except ValueError:
        return "invalid_ip"
    if str(addr) == expected_ip:
        return "expected_offset"
    if addr in upper_range:
        return "dynamic_upper_half"
    if addr in subnet:
        return "other_lower_half"
    return "outside_subnet"


def _classify_mount_status(mounts, destination, expected_source):
    matches = [m for m in mounts if m.get("Destination") == destination]
    if not matches:
        return "missing"
    if len(matches) != 1:
        return "ambiguous"
    entry = matches[0]
    source = entry.get("Source")
    rw = entry.get("RW")
    if not isinstance(source, str) or not isinstance(rw, bool):
        return "unavailable"
    if source == expected_source:
        return "contract_ro" if not rw else "contract_rw"
    return "other_host_path_ro" if not rw else "other_host_path_rw"


def _classify_pool_contents(text, expected_api_ips):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "invalid", False, set()
    if lines == ["server 127.0.0.1:1;"]:
        return "placeholder_closed", False, set()
    parsed_ips = []
    has_dns = False
    for line in lines:
        match = re.fullmatch(r"server\s+([^\s:;]+):([0-9]{1,5});", line)
        if not match:
            return "invalid", False, set()
        host = match.group(1)
        port = match.group(2)
        if port != "8080":
            return "mismatch", False, set()
        try:
            ipaddress.IPv4Address(host)
            parsed_ips.append(host)
        except ValueError:
            has_dns = True
    if has_dns:
        return "dns_upstream_entry", False, set()
    matches = parsed_ips == list(expected_api_ips)
    return ("matches_expected" if matches else "mismatch"), matches, set(parsed_ips)


def _strip_nginx_comments(config_text):
    out = []
    in_quote = None
    escaped = False
    i = 0
    n = len(config_text)
    while i < n:
        ch = config_text[i]
        if in_quote:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            i += 1
        elif ch in ("'", '"'):
            in_quote = ch
            out.append(ch)
            i += 1
        elif ch == "#":
            while i < n and config_text[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _iter_nginx_blocks(text, target_keywords):
    # Brace-depth parser handling arbitrary nesting (http -> server -> location -> if).
    cleaned = _strip_nginx_comments(text)
    n = len(cleaned)
    i = 0
    in_quote = None
    escaped = False
    stack = []  # list of (header, start_idx, is_match)
    header_start = 0
    while i < n:
        ch = cleaned[i]
        if in_quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_quote = ch
            i += 1
            continue
        if ch == ";":
            header_start = i + 1
            i += 1
            continue
        if ch == "{":
            header = cleaned[header_start:i].strip()
            keyword = header.split(None, 1)[0] if header else ""
            parent_ok = (not stack) or all(item[0].split(None, 1)[0] == "http" for item in stack)
            is_match = parent_ok and keyword in target_keywords
            stack.append((header, i + 1, is_match))
            header_start = i + 1
            i += 1
            continue
        if ch == "}":
            if stack:
                header, body_start, is_match = stack.pop()
                if is_match:
                    yield header, cleaned[body_start:i]
            header_start = i + 1
            i += 1
            continue
        i += 1


def _classify_nginx_staging_config(config_text):
    # Parse in memory only; return fixed enums, never raw config, paths, hostnames, or IPs.
    blocks = []
    upstream_names = set()
    staging_servers = []
    for header, body in _iter_nginx_blocks(config_text, {"upstream", "server"}):
        parts = header.split()
        if len(parts) >= 2 and parts[0] == "upstream":
            name = parts[1]
            upstream_names.add(name)
            if name == "staging_api":
                blocks.append(body)
        elif parts and parts[0] == "server":
            for match in re.finditer(r"(?:^|[;\s])server_name\s+([^;]+);", body):
                tokens = match.group(1).split()
                if any(tok.startswith("api-staging.") for tok in tokens):
                    staging_servers.append(body)
                    break

    if not blocks:
        upstream_mode = "missing_upstream"
    elif len(blocks) > 1:
        upstream_mode = "ambiguous"
    else:
        body = blocks[0]
        includes = [
            _strip_matching_quotes(p)
            for p in re.findall(r"(?:^|[;\s])include\s+([^;\s]+)\s*;", body)
        ]
        servers = re.findall(r"(?:^|[;\s])server\s+([^;\s:]+)(?::[0-9]+)?[^;]*;", body)
        if includes and servers:
            upstream_mode = "ambiguous"
        elif includes:
            if includes == ["/etc/nginx/pools/staging.inc"]:
                upstream_mode = "pool_include_contract"
            else:
                upstream_mode = "pool_include_other"
        elif servers:
            ip_count = 0
            dns_count = 0
            for host in servers:
                try:
                    ipaddress.IPv4Address(host)
                    ip_count += 1
                except ValueError:
                    dns_count += 1
            if ip_count and dns_count:
                upstream_mode = "ambiguous"
            elif dns_count:
                upstream_mode = "dns_upstream"
            else:
                upstream_mode = "static_ip_upstream"
        else:
            upstream_mode = "ambiguous"

    proxy_targets = []
    for server_block in staging_servers:
        proxy_targets.extend(
            re.findall(r"(?:^|[;\s])proxy_pass\s+https?://([^/;\s]+)", server_block)
        )
    if not proxy_targets:
        proxy_mode = "missing"
    elif len(set(proxy_targets)) > 1:
        proxy_mode = "ambiguous"
    else:
        target = proxy_targets[0]
        if target == "staging_api":
            proxy_mode = "upstream_staging_api"
        elif target in upstream_names:
            proxy_mode = "wrong_upstream_alias"
        else:
            try:
                ipaddress.IPv4Address(target.split(":", 1)[0])
                proxy_mode = "direct_ip"
            except ValueError:
                proxy_mode = "direct_dns"
    return upstream_mode, proxy_mode


def _match_live_db_conn_indices(container_env_list, app_occurrences):
    if not app_occurrences:
        return "no_env_occurrence", ()
    live_conn = None
    for item in container_env_list or ():
        if isinstance(item, str) and item.startswith("Database__ConnectionString="):
            live_conn = item.split("=", 1)[1]
            break
    if live_conn is None:
        return "missing_in_container", ()
    live_bytes = live_conn.encode("utf-8")
    indices = tuple(
        idx
        for idx, occ in enumerate(app_occurrences)
        if hmac.compare_digest(live_bytes, _strip_matching_quotes(occ).encode("utf-8"))
        or hmac.compare_digest(live_bytes, occ.encode("utf-8"))
    )
    return ("matched" if indices else "mismatch"), indices


def _match_live_db_conn(container_env_list, app_occurrences):
    status, indices = _match_live_db_conn_indices(container_env_list, app_occurrences)
    matched = len(indices)
    return {
        "status": status,
        "matched_any": matched > 0,
        "matched_count": matched,
    }


def _summarize_shared_app_conn_matches(per_container_indices, app_occurrences, statuses):
    labels = ("api_1", "api_2", "worker")
    base = {
        "status": "unavailable",
        "all_three_containers_checked": False,
        "all_three_matched_same_candidate": False,
        "unique_occurrence_match": False,
        "shared_occurrence_match_count": 0,
        "shared_distinct_value_match_count": 0,
    }
    if any(statuses.get(label) == "unavailable" for label in labels):
        return base
    if not app_occurrences:
        base["status"] = "no_env_occurrence"
        base["all_three_containers_checked"] = True
        return base
    base["all_three_containers_checked"] = True
    if any(statuses.get(label) == "missing_in_container" for label in labels):
        base["status"] = "missing_in_container"
        return base
    sets = [set(per_container_indices.get(label, ())) for label in labels]
    shared = sorted(sets[0] & sets[1] & sets[2])
    distinct_shared = []
    for idx in shared:
        candidate = _strip_matching_quotes(app_occurrences[idx]).encode("utf-8")
        if not any(hmac.compare_digest(candidate, prev) for prev in distinct_shared):
            distinct_shared.append(candidate)
    all_same_set = sets[0] == sets[1] == sets[2]
    base["shared_occurrence_match_count"] = len(shared)
    base["shared_distinct_value_match_count"] = len(distinct_shared)
    if len(distinct_shared) == 1 and len(shared) == 1 and all_same_set:
        base["status"] = "unique_shared_match"
        base["all_three_matched_same_candidate"] = True
        base["unique_occurrence_match"] = True
    elif len(distinct_shared) == 1 and len(shared) > 1 and all_same_set:
        base["status"] = "duplicate_identical_shared_match"
        base["all_three_matched_same_candidate"] = True
    elif len(distinct_shared) > 1:
        base["status"] = "ambiguous_shared_match"
    elif len(distinct_shared) == 1 and not all_same_set:
        base["status"] = "inconsistent_container_matches"
    else:
        base["status"] = "no_common_candidate"
    return base


def _audit_gateway_and_apis(
    runner,
    subnet,
    upper_range,
    expected_api_1,
    expected_api_2,
    owners,
    app_occurrences,
):
    gw_raw, gw_error = _call(["docker", "inspect", GATEWAY_CONTAINER], runner)
    if gw_error:
        gateway_diag = {
            "container_status": gw_error,
            "pools_mount_status": "unavailable",
            "availability_mount_status": "unavailable",
            "ready_flag_status": "unavailable",
            "pool_file_status": "unavailable",
            "pool_matches_expected": False,
            "upstream_mode": "unavailable",
            "staging_proxy_mode": "unavailable",
        }
        gw_pool_ips = set()
    else:
        gw_pool_ips = set()
        try:
            gw_obj = json.loads(gw_raw)[0]
            gw_state = ((gw_obj.get("State") or {}).get("Status")) or "unknown"
            if gw_state not in {
                "created", "running", "paused", "restarting", "removing", "exited", "dead"
            }:
                gw_state = "unknown"
            gw_mounts = gw_obj.get("Mounts") or []
            pools_mount = _classify_mount_status(
                gw_mounts, "/etc/nginx/pools", GATEWAY_POOLS_HOST_DIR
            )
            avail_mount = _classify_mount_status(
                gw_mounts, "/etc/nginx/availability", GATEWAY_AVAILABILITY_HOST_DIR
            )
        except (json.JSONDecodeError, IndexError, TypeError, AttributeError):
            gw_state = "invalid_metadata"
            pools_mount = "unavailable"
            avail_mount = "unavailable"

        ready_flag = "unavailable"
        gw_pool_status = "unavailable"
        gw_pool_matches = False
        upstream_mode = "unavailable"
        proxy_mode = "unavailable"
        if gw_state == "running":
            flag_out, flag_err = _call(
                [
                    "docker", "exec", GATEWAY_CONTAINER, "sh", "-c",
                    "if [ -f /etc/nginx/availability/staging.ready ]; then echo PRESENT; else echo MISSING; fi",
                ],
                runner,
            )
            if not flag_err and flag_out in ("PRESENT", "MISSING"):
                ready_flag = "present" if flag_out == "PRESENT" else "missing"

            pool_out, pool_err = _call(
                [
                    "docker", "exec", GATEWAY_CONTAINER, "sh", "-c",
                    "if [ -f /etc/nginx/pools/staging.inc ]; then cat /etc/nginx/pools/staging.inc; else echo __MISSING__; fi",
                ],
                runner,
            )
            if not pool_err:
                if pool_out == "__MISSING__":
                    gw_pool_status = "missing"
                elif len(pool_out) > 16384:
                    gw_pool_status = "invalid"
                else:
                    gw_pool_status, gw_pool_matches, gw_pool_ips = _classify_pool_contents(
                        pool_out, (expected_api_1, expected_api_2)
                    )

            nginx_out, nginx_err = _call(
                ["docker", "exec", GATEWAY_CONTAINER, "nginx", "-T"],
                runner,
                timeout=10,
            )
            if not nginx_err and nginx_out:
                upstream_mode, proxy_mode = _classify_nginx_staging_config(nginx_out)

        gateway_diag = {
            "container_status": gw_state,
            "pools_mount_status": pools_mount,
            "availability_mount_status": avail_mount,
            "ready_flag_status": ready_flag,
            "pool_file_status": gw_pool_status,
            "pool_matches_expected": gw_pool_matches,
            "upstream_mode": upstream_mode,
            "staging_proxy_mode": proxy_mode,
        }

    api_diagnostics = {}
    app_conn_matches = {}
    app_conn_indices = {}
    app_conn_statuses = {}
    for label, container_name, service_name, expected_ip in (
        ("api_1", API_1_CONTAINER, "api-1", expected_api_1),
        ("api_2", API_2_CONTAINER, "api-2", expected_api_2),
    ):
        raw_c, c_err = _call(["docker", "inspect", container_name], runner)
        if c_err:
            api_diagnostics[label] = {
                "container_status": c_err,
                "compose_labels_match": False,
                "ingress_offset_status": "unattached",
                "owner_matches_container": owners.get(expected_ip) == container_name,
                "matches_gateway_pool_entry": False,
            }
            app_conn_matches[label] = {
                "status": "unavailable",
                "matched_any": False,
                "matched_count": 0,
            }
            app_conn_statuses[label] = "unavailable"
            app_conn_indices[label] = ()
            continue
        try:
            c_obj = json.loads(raw_c)[0]
            c_state = ((c_obj.get("State") or {}).get("Status")) or "unknown"
            if c_state not in {
                "created", "running", "paused", "restarting", "removing", "exited", "dead"
            }:
                c_state = "unknown"
            cfg = c_obj.get("Config") or {}
            labels = cfg.get("Labels") or {}
            labels_ok = (
                labels.get("com.docker.compose.project") == BACKEND_COMPOSE_PROJECT
                and labels.get("com.docker.compose.service") == service_name
            )
            net_entry = ((c_obj.get("NetworkSettings") or {}).get("Networks") or {}).get(
                INGRESS_NETWORK
            )
            ip_addr = (net_entry or {}).get("IPAddress") or ""
            offset_status = _classify_ingress_offset(
                ip_addr, expected_ip, subnet, upper_range
            )
            api_diagnostics[label] = {
                "container_status": c_state,
                "compose_labels_match": labels_ok,
                "ingress_offset_status": offset_status,
                "owner_matches_container": owners.get(expected_ip) == container_name,
                "matches_gateway_pool_entry": bool(ip_addr) and ip_addr in gw_pool_ips,
            }
            m_status, m_indices = _match_live_db_conn_indices(cfg.get("Env"), app_occurrences)
            app_conn_statuses[label] = m_status
            app_conn_indices[label] = m_indices
            app_conn_matches[label] = {
                "status": m_status,
                "matched_any": len(m_indices) > 0,
                "matched_count": len(m_indices),
            }
        except (json.JSONDecodeError, IndexError, TypeError, AttributeError):
            api_diagnostics[label] = {
                "container_status": "invalid_metadata",
                "compose_labels_match": False,
                "ingress_offset_status": "invalid_ip",
                "owner_matches_container": False,
                "matches_gateway_pool_entry": False,
            }
            app_conn_matches[label] = {
                "status": "unavailable",
                "matched_any": False,
                "matched_count": 0,
            }
            app_conn_statuses[label] = "unavailable"
            app_conn_indices[label] = ()

    raw_w, w_err = _call(["docker", "inspect", WORKER_CONTAINER], runner)
    if w_err:
        app_conn_matches["worker"] = {
            "status": "unavailable",
            "matched_any": False,
            "matched_count": 0,
        }
        app_conn_statuses["worker"] = "unavailable"
        app_conn_indices["worker"] = ()
    else:
        try:
            w_cfg = json.loads(raw_w)[0].get("Config") or {}
            m_status, m_indices = _match_live_db_conn_indices(
                w_cfg.get("Env"), app_occurrences
            )
            app_conn_statuses["worker"] = m_status
            app_conn_indices["worker"] = m_indices
            app_conn_matches["worker"] = {
                "status": m_status,
                "matched_any": len(m_indices) > 0,
                "matched_count": len(m_indices),
            }
        except (json.JSONDecodeError, IndexError, TypeError, AttributeError):
            app_conn_matches["worker"] = {
                "status": "unavailable",
                "matched_any": False,
                "matched_count": 0,
            }
            app_conn_statuses["worker"] = "unavailable"
            app_conn_indices["worker"] = ()

    shared_app_conn = _summarize_shared_app_conn_matches(
        app_conn_indices, app_occurrences, app_conn_statuses
    )
    return gateway_diag, api_diagnostics, app_conn_matches, shared_app_conn


def _audit_ingress_network(runner, env_values, pool_file=POOL_FILE, env_context=None):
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
        upper_range = list(subnet.subnets())[1]
    except (KeyError, ValueError, TypeError, IndexError):
        return {"status": "invalid_network_metadata", "evidence_status": "partial"}
    if subnet.version != 4 or subnet.prefixlen != 28 or ip_range != str(upper_range):
        return {
            "status": "invalid_ipam",
            "evidence_status": "complete",
        }

    expected_gateway = str(subnet[2])
    expected_api_1 = str(subnet[3])
    expected_api_2 = str(subnet[4])
    owners = {}
    duplicate_ip_owner = False
    unexpected_containers = 0
    expected_names = {GATEWAY_CONTAINER, API_1_CONTAINER, API_2_CONTAINER}
    for entry in (net.get("Containers") or {}).values():
        addr = (entry.get("IPv4Address") or "").split("/", 1)[0]
        name = entry.get("Name")
        if name and name not in expected_names:
            unexpected_containers += 1
        if addr and name:
            if addr in owners and owners[addr] != name:
                duplicate_ip_owner = True
            owners[addr] = name
    by_name = {name: ip for ip, name in owners.items()}

    expected_ip_conflict = any(
        owners.get(ip) is not None and owners.get(ip) != cname
        for ip, cname in (
            (expected_gateway, GATEWAY_CONTAINER),
            (expected_api_1, API_1_CONTAINER),
            (expected_api_2, API_2_CONTAINER),
        )
    )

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

    app_occurrences = (
        (env_context or {}).get("connection_occurrences", {}).get(
            "APP_DATABASE_CONNECTION_STRING", ()
        )
    )
    gateway_diag, api_diagnostics, app_conn_matches, shared_app_conn = _audit_gateway_and_apis(
        runner,
        subnet,
        upper_range,
        expected_api_1,
        expected_api_2,
        owners,
        app_occurrences,
    )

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
    gateway_contract_ok = (
        gateway_diag["container_status"] == "running"
        and gateway_diag["pools_mount_status"] == "contract_ro"
        and gateway_diag["availability_mount_status"] == "contract_ro"
        and gateway_diag["ready_flag_status"] == "present"
        and gateway_diag["pool_file_status"] == "matches_expected"
        and gateway_diag["pool_matches_expected"] is True
        and gateway_diag["upstream_mode"] == "pool_include_contract"
        and gateway_diag["staging_proxy_mode"] == "upstream_staging_api"
    )
    api_replicas_contract_ok = all(
        api_diagnostics[label]["container_status"] == "running"
        and api_diagnostics[label]["compose_labels_match"] is True
        and api_diagnostics[label]["ingress_offset_status"] == "expected_offset"
        and api_diagnostics[label]["owner_matches_container"] is True
        and api_diagnostics[label]["matches_gateway_pool_entry"] is True
        for label in ("api_1", "api_2")
    )
    gateway_evidence_complete = (
        gateway_diag["pools_mount_status"] != "unavailable"
        and gateway_diag["availability_mount_status"] != "unavailable"
        and gateway_diag["ready_flag_status"] != "unavailable"
        and gateway_diag["pool_file_status"] != "unavailable"
        and gateway_diag["upstream_mode"] != "unavailable"
        and gateway_diag["staging_proxy_mode"] != "unavailable"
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
        and not expected_ip_conflict
        and not duplicate_ip_owner
        and gateway_contract_ok
        and api_replicas_contract_ok
    )
    valid_container_states = {
        "created", "running", "paused", "restarting", "removing", "exited", "dead"
    }
    api_replicas_evidence_complete = all(
        api_diagnostics[label]["container_status"] in valid_container_states
        for label in ("api_1", "api_2")
    )
    worker_evidence_complete = app_conn_matches["worker"]["status"] != "unavailable"
    evidence_complete = (
        pool_ips is not None
        and live_clamav_source is not None
        and gateway_evidence_complete
        and api_replicas_evidence_complete
        and worker_evidence_complete
    )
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
        "expected_ip_conflict": expected_ip_conflict,
        "duplicate_ip_owner": duplicate_ip_owner,
        "unexpected_container_count": unexpected_containers,
        "gateway_contract_ok": gateway_contract_ok,
        "api_replicas_contract_ok": api_replicas_contract_ok,
        "gateway": gateway_diag,
        "api_replicas": api_diagnostics,
        "app_db_conn_matches_live": app_conn_matches,
        "app_db_conn_shared_match": shared_app_conn,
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


_MIGRATOR_CONTRACT_SELECT_PREFIX = "CAND_IDENTITY"


def _migrator_contract_sql(marker):
    return (
        "BEGIN TRANSACTION READ ONLY;\n"
        "SET LOCAL statement_timeout = '3s';\n"
        f"SELECT '{marker}|' || current_user || '|' || session_user || '|' || current_database()"
        " || '|' || COALESCE((SELECT rolcanlogin::text FROM pg_roles WHERE rolname = current_user), 'false')"
        " || '|' || COALESCE((SELECT rolsuper::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || COALESCE((SELECT rolcreatedb::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || COALESCE((SELECT rolcreaterole::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || COALESCE((SELECT rolinherit::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || COALESCE((SELECT rolreplication::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || COALESCE((SELECT rolbypassrls::text FROM pg_roles WHERE rolname = current_user), 'true')"
        " || '|' || (SELECT count(*)::text FROM pg_auth_members am"
        " JOIN pg_roles r ON r.oid = am.roleid"
        " JOIN pg_roles m ON m.oid = am.member"
        " WHERE m.rolname = current_user OR r.rolname = current_user)"
        " || '|' || COALESCE((SELECT pg_get_userbyid(nspowner) = current_user FROM pg_namespace WHERE nspname = 'public'), false)::text"
        " || '|' || has_database_privilege(current_user, current_database(), 'CONNECT')::text"
        " || '|' || has_database_privilege(current_user, current_database(), 'TEMP')::text"
        " || '|' || has_database_privilege(current_user, current_database(), 'CREATE')::text"
        " || '|' || has_schema_privilege(current_user, 'public', 'CREATE')::text"
        " || '|' || has_schema_privilege(current_user, 'public', 'USAGE')::text"
        " || '|' || (SELECT count(*)::text FROM pg_database d"
        " CROSS JOIN LATERAL aclexplode(COALESCE(d.datacl, ARRAY[]::aclitem[])) a"
        " WHERE d.datname = current_database() AND a.grantee = 0)"
        " || '|' || (SELECT count(*)::text FROM pg_namespace n"
        " CROSS JOIN LATERAL aclexplode(COALESCE(n.nspacl, ARRAY[]::aclitem[])) a"
        " WHERE n.nspname = 'public' AND a.grantee = 0)"
        " || '|' || (SELECT count(*)::text FROM pg_default_acl d"
        " JOIN pg_namespace n ON n.oid = d.defaclnamespace"
        " CROSS JOIN LATERAL aclexplode(COALESCE(d.defaclacl, ARRAY[]::aclitem[])) a"
        " WHERE n.nspname = 'public'"
        " AND d.defaclrole = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
        " AND a.grantee = 0)"
        " || '|' || (SELECT count(DISTINCT a.privilege_type)::text FROM pg_default_acl d"
        " JOIN pg_namespace n ON n.oid = d.defaclnamespace"
        " CROSS JOIN LATERAL aclexplode(COALESCE(d.defaclacl, ARRAY[]::aclitem[])) a"
        " JOIN pg_roles gr ON gr.oid = a.grantee"
        " WHERE n.nspname = 'public'"
        " AND d.defaclrole = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
        " AND d.defaclobjtype = 'r'"
        " AND gr.rolname = 'servicedesk_app'"
        " AND a.privilege_type IN ('SELECT', 'INSERT', 'UPDATE', 'DELETE'))"
        " || '|' || (SELECT count(DISTINCT a.privilege_type)::text FROM pg_default_acl d"
        " JOIN pg_namespace n ON n.oid = d.defaclnamespace"
        " CROSS JOIN LATERAL aclexplode(COALESCE(d.defaclacl, ARRAY[]::aclitem[])) a"
        " JOIN pg_roles gr ON gr.oid = a.grantee"
        " WHERE n.nspname = 'public'"
        " AND d.defaclrole = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
        " AND d.defaclobjtype = 'S'"
        " AND gr.rolname = 'servicedesk_app'"
        " AND a.privilege_type IN ('USAGE', 'SELECT'))"
        " || '|' || (SELECT count(DISTINCT a.privilege_type)::text FROM pg_default_acl d"
        " JOIN pg_namespace n ON n.oid = d.defaclnamespace"
        " CROSS JOIN LATERAL aclexplode(COALESCE(d.defaclacl, ARRAY[]::aclitem[])) a"
        " JOIN pg_roles gr ON gr.oid = a.grantee"
        " WHERE n.nspname = 'public'"
        " AND d.defaclrole = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
        " AND d.defaclobjtype = 'f'"
        " AND gr.rolname = 'servicedesk_app'"
        " AND a.privilege_type = 'EXECUTE');\n"
        "ROLLBACK;\n"
    )


def _evaluate_migrator_contract_parts(parts):
    if len(parts) != 24:
        return None, None
    bool_indices = (4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17)
    int_indices = (11, 18, 19, 20, 21, 22, 23)
    if any(parts[i] not in ("true", "false") for i in bool_indices):
        return None, None
    if any(not re.fullmatch(r"[0-9]+", parts[i]) for i in int_indices):
        return None, None
    attrs = {
        "login_ok": parts[4] == "true",
        "no_super": parts[5] == "false",
        "no_createdb": parts[6] == "false",
        "no_createrole": parts[7] == "false",
        "no_inherit": parts[8] == "false",
        "no_replication": parts[9] == "false",
        "no_bypassrls": parts[10] == "false",
        "no_memberships": int(parts[11]) == 0,
        "public_owner": parts[12] == "true",
        "db_connect": parts[13] == "true",
        "db_temp": parts[14] == "true",
        "no_db_create": parts[15] == "false",
        "public_schema_create": parts[16] == "true",
        "public_schema_usage": parts[17] == "true",
        "no_public_db_acl": int(parts[18]) == 0,
        "no_public_schema_acl": int(parts[19]) == 0,
        "default_acl_no_public": int(parts[20]) == 0,
        "default_acl_tables_app_ok": int(parts[21]) == 4,
        "default_acl_sequences_app_ok": int(parts[22]) == 2,
        "default_acl_functions_app_ok": int(parts[23]) == 1,
    }
    return all(attrs.values()), attrs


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
        + _migrator_contract_sql("IDENTITY")
        + "SQL"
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
    role_ok, role_contract = _evaluate_migrator_contract_parts(parts)
    if role_contract is None:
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
    identity_ok = current_user_ok and session_user_ok and actual_db_ok
    verified = identity_ok and role_ok
    if verified:
        status = "ok"
    elif not actual_db_ok:
        status = "database_mismatch"
    elif not identity_ok:
        status = "identity_mismatch"
    else:
        status = "role_contract_mismatch"
    return {
        "status": status,
        "evidence_status": "complete",
        "configured_user_is_migrator": True,
        "configured_db_matches_audit_db": True,
        "current_user_is_migrator": current_user_ok,
        "session_user_is_migrator": session_user_ok,
        "actual_db_matches_audit_db": actual_db_ok,
        "role_contract_ok": role_ok,
        "role_contract": role_contract,
        "identity_verified": verified,
    }


def _verify_migrator_candidates(
    runner,
    migrator_occurrences,
    expected_database=None,
    env_values=None,
    postgres_db_duplicated=False,
    container=POSTGRES_CONTAINER,
):
    """Verify duplicate MIGRATOR DSN candidates strictly read-only without exposing secrets, indices, or hashes."""
    summary = {
        "status": "none_verified",
        "occurrence_count": len(migrator_occurrences or ()),
        "distinct_candidate_count": 0,
        "eligible_count": 0,
        "rejected_untrusted_host_count": 0,
        "rejected_mismatch_count": 0,
        "rejected_invalid_count": 0,
        "auth_failed_count": 0,
        "identity_mismatch_count": 0,
        "role_mismatch_count": 0,
        "execution_error_count": 0,
        "verified_count": 0,
        "unique_verified": False,
    }
    if not isinstance(expected_database, str) or not DATABASE_NAME.fullmatch(expected_database):
        summary["status"] = "database_unverified"
        return summary, "partial"
    if postgres_db_duplicated:
        summary["status"] = "ambiguous_postgres_db"
        return summary, "complete"
    configured_env_db = (env_values or {}).get("POSTGRES_DB")
    if configured_env_db and configured_env_db != expected_database:
        summary["status"] = "database_mismatch"
        return summary, "complete"

    distinct_candidates = []
    for raw_occ in migrator_occurrences or ():
        unquoted = _strip_matching_quotes(raw_occ)
        raw_bytes = unquoted.encode("utf-8")
        if not any(hmac.compare_digest(raw_bytes, prev.encode("utf-8")) for prev in distinct_candidates):
            distinct_candidates.append(unquoted)
    summary["distinct_candidate_count"] = len(distinct_candidates)

    # Fixed SQL with zero candidate data interpolated; password is sent strictly on stdin.
    shell_script = (
        "IFS= read -r pw; "
        "PGPASSWORD=\"$pw\" exec psql --no-psqlrc -h 127.0.0.1 "
        f"-p 5432 -U servicedesk_migrator -d {shlex.quote(expected_database)} "
        "-X -qAt -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate <<'SQL'\n"
        + _migrator_contract_sql("CAND_IDENTITY")
        + "SQL"
    )
    command = ["docker", "exec", "--interactive", container, "sh", "-c", shell_script]

    for candidate in distinct_candidates:
        parsed, parse_error = _parse_migrator_connection_string(candidate)
        if parse_error:
            if parse_error == "unexpected_host":
                summary["rejected_untrusted_host_count"] += 1
            else:
                summary["rejected_invalid_count"] += 1
            continue
        if parsed["port"] != 5432:
            summary["rejected_untrusted_host_count"] += 1
            continue
        if parsed["username"] != "servicedesk_migrator" or parsed["database"] != expected_database:
            summary["rejected_mismatch_count"] += 1
            continue
        summary["eligible_count"] += 1
        stdout, error = _call(command, runner, input_text=parsed["password"] + "\n", timeout=10)
        if error:
            if error == "authentication_failed":
                summary["auth_failed_count"] += 1
            else:
                summary["execution_error_count"] += 1
            continue
        lines = [line for line in stdout.splitlines() if line]
        if len(lines) != 1 or not lines[0].startswith("CAND_IDENTITY|"):
            summary["execution_error_count"] += 1
            continue
        parts = lines[0].split("|")
        role_ok, role_contract = _evaluate_migrator_contract_parts(parts)
        if role_contract is None:
            summary["execution_error_count"] += 1
            continue
        current_user_ok = parts[1] == "servicedesk_migrator"
        session_user_ok = parts[2] == "servicedesk_migrator"
        actual_db_ok = parts[3] == expected_database
        if not (current_user_ok and session_user_ok and actual_db_ok):
            summary["identity_mismatch_count"] += 1
            continue
        if not role_ok:
            summary["role_mismatch_count"] += 1
            continue
        summary["verified_count"] += 1

    if summary["execution_error_count"] > 0:
        evidence = "partial"
        summary["status"] = "unavailable" if summary["verified_count"] == 0 else "multiple_or_partial"
        summary["unique_verified"] = False
    elif summary["verified_count"] == 1:
        evidence = "complete"
        summary["status"] = "unique_verified"
        summary["unique_verified"] = True
    elif summary["verified_count"] > 1:
        evidence = "complete"
        summary["status"] = "multiple_verified"
        summary["unique_verified"] = False
    else:
        evidence = "complete"
        summary["status"] = "none_verified"
        summary["unique_verified"] = False
    return summary, evidence


def _audit_pending_states(base):
    """Inspect existence only for pending.json across all four deploy projects.

    Never opens, reads, parses, or writes any pending.json file (especially production).
    """
    state_root = Path(base) / ".deploy-state"
    try:
        root_meta = os.lstat(state_root)
    except OSError:
        states = {project: "unknown" for project in DEPLOY_PROJECTS}
        return states, "unknown"
    if not stat.S_ISDIR(root_meta.st_mode):
        states = {project: "unknown" for project in DEPLOY_PROJECTS}
        return states, "unknown"

    states = {}
    for project in DEPLOY_PROJECTS:
        project_dir = state_root / project
        try:
            dir_meta = os.lstat(project_dir)
        except FileNotFoundError:
            states[project] = "absent"
            continue
        except OSError:
            states[project] = "unknown"
            continue
        if not stat.S_ISDIR(dir_meta.st_mode):
            states[project] = "unknown"
            continue
        try:
            os.lstat(project_dir / "pending.json")
        except FileNotFoundError:
            states[project] = "absent"
        except OSError:
            states[project] = "unknown"
        else:
            states[project] = "present"

    if any(value == "present" for value in states.values()):
        summary = "blocked"
    elif any(value == "unknown" for value in states.values()):
        summary = "unknown"
    else:
        summary = "clear"
    return states, summary


def _classify_failed_ai_deploy_log(base):
    """Classify the retained deploy.log for run 52339991634 into a finite enum on host."""
    base_path = Path(base)
    current = base_path
    for part in AI_FAILED_DEPLOY_LOG_REL.parts[:-1]:
        current = current / part
        try:
            meta = os.lstat(current)
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "unavailable"
        if not stat.S_ISDIR(meta.st_mode):
            return "unavailable"

    log_path = current / AI_FAILED_DEPLOY_LOG_REL.name
    descriptor = None
    truncated = False
    try:
        meta = os.lstat(log_path)
        if not stat.S_ISREG(meta.st_mode):
            return "unavailable"
        descriptor = os.open(log_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = None
            fmeta = os.fstat(stream.fileno())
            if not stat.S_ISREG(fmeta.st_mode):
                return "unavailable"
            if fmeta.st_size > MAX_DEPLOY_LOG_BYTES:
                stream.seek(fmeta.st_size - MAX_DEPLOY_LOG_BYTES)
                raw = stream.read(MAX_DEPLOY_LOG_BYTES)
                truncated = True
            else:
                raw = stream.read(MAX_DEPLOY_LOG_BYTES + 1)
                if len(raw) > MAX_DEPLOY_LOG_BYTES:
                    raw = raw[-MAX_DEPLOY_LOG_BYTES:]
                    truncated = True
    except FileNotFoundError:
        return "missing"
    except OSError:
        return "unavailable"
    finally:
        if descriptor is not None:
            os.close(descriptor)

    text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        return "empty_log"
    for pattern, label in DEPLOY_LOG_CLASSES:
        if pattern.search(text):
            return label
    return "unclassified_truncated" if truncated else "unclassified"


def _read_bounded_proc_file(path, max_bytes=MAX_PROC_BYTES):
    descriptor = None
    try:
        meta = os.lstat(path)
        if not stat.S_ISREG(meta.st_mode):
            return None
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = None
            raw = stream.read(max_bytes + 1)
            if len(raw) > max_bytes:
                return None
            return raw.decode("utf-8", errors="replace")
    except OSError:
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _parse_meminfo_mib(text):
    values = {}
    mapping = {
        "MemTotal": "mem_total_mib",
        "MemAvailable": "mem_available_mib",
        "SwapTotal": "swap_total_mib",
        "SwapFree": "swap_free_mib",
    }
    if text:
        for line in text.splitlines():
            match = re.match(r"^(MemTotal|MemAvailable|SwapTotal|SwapFree):\s+(\d+)\s+kB$", line.strip())
            if match:
                values[mapping[match.group(1)]] = int(match.group(2)) // 1024
    return {target: values.get(target) for target in mapping.values()}


def _parse_vmstat_oom_kill(text):
    if not text:
        return None
    for line in text.splitlines():
        match = re.match(r"^oom_kill\s+(\d+)$", line.strip())
        if match:
            return int(match.group(1))
    return None


def _classify_level(available_mib, ok_mib, warn_mib):
    if available_mib is None:
        return "unknown"
    if available_mib >= ok_mib:
        return "ok"
    if available_mib >= warn_mib:
        return "warn"
    return "low"


def _stat_disk_mib(path, statvfs_fn):
    if statvfs_fn is None:
        return None, None
    try:
        info = statvfs_fn(path)
        free_mib = (int(info.f_bavail) * int(info.f_frsize)) // (1024 * 1024)
        total_mib = (int(info.f_blocks) * int(info.f_frsize)) // (1024 * 1024)
    except (OSError, AttributeError, ValueError, TypeError):
        return None, None
    if free_mib < 0 or total_mib < 0:
        return None, None
    return free_mib, total_mib


def _audit_host_resources(
    base,
    runner,
    *,
    proc_meminfo=PROC_MEMINFO,
    proc_vmstat=PROC_VMSTAT,
    docker_dir=DOCKER_STATE_DIR,
    statvfs_fn=None,
):
    mem = _parse_meminfo_mib(_read_bounded_proc_file(proc_meminfo))
    ram_status = _classify_level(mem["mem_available_mib"], RAM_OK_MIB, RAM_WARN_MIB)

    if statvfs_fn is None:
        statvfs_fn = getattr(os, "statvfs", None)
    infra_free_mib, infra_total_mib = _stat_disk_mib(base, statvfs_fn)
    docker_free_mib, docker_total_mib = _stat_disk_mib(docker_dir, statvfs_fn)
    if infra_free_mib is not None and docker_free_mib is not None:
        disk_status = _classify_level(min(infra_free_mib, docker_free_mib), DISK_OK_MIB, DISK_WARN_MIB)
    else:
        known = [value for value in (infra_free_mib, docker_free_mib) if value is not None]
        if known and min(known) < DISK_WARN_MIB:
            disk_status = "low"
        else:
            disk_status = "unknown"

    host_oom_kill_count = _parse_vmstat_oom_kill(_read_bounded_proc_file(proc_vmstat))
    oom_out, oom_err = _call(
        [
            "docker",
            "inspect",
            "--format",
            "{{.State.OOMKilled}}|{{.RestartCount}}",
            AI_CONTAINER,
        ],
        runner,
    )
    ai_container_oom_killed = "unknown"
    ai_container_restart_count = None
    if not oom_err and oom_out:
        parts = oom_out.split("|")
        if len(parts) == 2 and parts[0] in {"true", "false"} and parts[1].isdigit():
            ai_container_oom_killed = parts[0] == "true"
            ai_container_restart_count = int(parts[1])

    if ai_container_oom_killed is True or (
        host_oom_kill_count is not None and host_oom_kill_count > 0
    ):
        oom_status = "detected"
    elif ai_container_oom_killed is False and host_oom_kill_count == 0:
        oom_status = "clear"
    else:
        oom_status = "unknown"

    return {
        **mem,
        "ram_status": ram_status,
        "infra_disk_free_mib": infra_free_mib,
        "infra_disk_total_mib": infra_total_mib,
        "docker_disk_free_mib": docker_free_mib,
        "docker_disk_total_mib": docker_total_mib,
        "disk_status": disk_status,
        "host_oom_kill_count": host_oom_kill_count,
        "ai_container_oom_killed": ai_container_oom_killed,
        "ai_container_restart_count": ai_container_restart_count,
        "oom_status": oom_status,
    }


def _audit_staging_ai_preflight(
    base,
    runner,
    ai_result,
    *,
    proc_meminfo=PROC_MEMINFO,
    proc_vmstat=PROC_VMSTAT,
    docker_dir=DOCKER_STATE_DIR,
    statvfs_fn=None,
):
    pending_states, pending_status = _audit_pending_states(base)
    failed_run_class = _classify_failed_ai_deploy_log(base)
    resources = _audit_host_resources(
        base,
        runner,
        proc_meminfo=proc_meminfo,
        proc_vmstat=proc_vmstat,
        docker_dir=docker_dir,
        statvfs_fn=statvfs_fn,
    )
    ai_health_digest_status = "ok" if ai_result.get("status") == "ok" else "incomplete"
    if (
        pending_status == "blocked"
        or resources["ram_status"] == "low"
        or resources["disk_status"] == "low"
        or resources["ai_container_oom_killed"] is True
        or ai_health_digest_status != "ok"
    ):
        preflight_status = "blocked"
    elif (
        pending_status == "unknown"
        or resources["ram_status"] == "unknown"
        or resources["disk_status"] == "unknown"
        or resources["ai_container_oom_killed"] == "unknown"
        or failed_run_class not in {"missing", "empty_log"}
    ):
        preflight_status = "needs_review"
    else:
        preflight_status = "ready"
    return {
        "pending_states": pending_states,
        "pending_status": pending_status,
        "failed_run_52339991634_class": failed_run_class,
        "resources": resources,
        "ai_health_digest_status": ai_health_digest_status,
        "preflight_status": preflight_status,
    }


def collect(base=BASE, runner=subprocess.run, pool_file=POOL_FILE):
    ai = _audit_ai(base, runner)
    staging_ai_preflight = _audit_staging_ai_preflight(base, runner, ai)
    postgres_volume = _audit_postgres_volume(runner)
    database, audit_db_name = _audit_database_with_context(runner)
    deploy_env, env_values, env_context = _audit_deploy_env_with_context(base)
    if database.get("query_status") != "ok":
        migrator_connection = {
            "status": "not_run",
            "evidence_status": "partial",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
        }
    elif "MIGRATOR_DATABASE_CONNECTION_STRING" in deploy_env.get("duplicate_keys", []):
        migrator_occurrences = (
            (env_context or {}).get("connection_occurrences", {}).get(
                "MIGRATOR_DATABASE_CONNECTION_STRING", ()
            )
        )
        migrator_connection = {
            "status": "ambiguous_connection_string",
            "evidence_status": "complete",
            "configured_user_is_migrator": False,
            "configured_db_matches_audit_db": False,
            "identity_verified": False,
            "duplicate_classification": _classify_duplicate_dsn_in_memory(
                migrator_occurrences
            ),
        }
    else:
        migrator_connection = _audit_migrator_connection(
            runner, env_values, expected_database=audit_db_name
        )
    ingress_network = _audit_ingress_network(
        runner, env_values, pool_file=pool_file, env_context=env_context
    )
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
        evidence_complete
        and ai.get("status") == "ok"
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
        "staging_ai_preflight": staging_ai_preflight,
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
