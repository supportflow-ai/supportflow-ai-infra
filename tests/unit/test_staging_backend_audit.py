import json

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import adopt_backend_baseline_ssm as adoption_ssm
import audit_staging_backend_readonly as audit


def full_migrations_json(product_version="10.0.16", subset=None):
    ids = audit.EXPECTED_MIGRATIONS if subset is None else subset
    return json.dumps(
        [{"migration_id": mid, "product_version": product_version} for mid in ids]
    )


def migrator_role_line(**overrides):
    data = {
        "exists": True,
        "super": False,
        "db_connect": True,
        "db_temp": True,
        "db_create": False,
        "public_owner": True,
        "public_schema_create": True,
    }
    data.update(overrides)
    return "MIGRATOR_ROLE|" + json.dumps(data)


def app_role_line(**overrides):
    data = {
        "exists": True,
        "login_ok": True,
        "no_super": True,
        "no_createdb": True,
        "no_createrole": True,
        "no_inherit": True,
        "no_replication": True,
        "no_bypassrls": True,
        "no_memberships": True,
        "db_connect": True,
        "no_db_create": True,
        "no_db_temp": True,
        "public_schema_usage": True,
        "no_public_schema_create": True,
        "object_privileges_checked": True,
        "history_table_isolated": True,
        "missing_crud_table_count": 0,
        "forbidden_table_priv_count": 0,
        "missing_seq_priv_count": 0,
        "forbidden_seq_update_count": 0,
        "missing_fn_execute_count": 0,
    }
    data.update(overrides)
    return "APP_ROLE|" + json.dumps(data)


def history_acl_line(**overrides):
    data = {
        "checked": True,
        "acl_readable": True,
        "app_is_owner": False,
        "app_select": False,
        "app_insert": False,
        "app_update": False,
        "app_delete": False,
        "direct_app_select": False,
        "direct_app_insert": False,
        "direct_app_update": False,
        "direct_app_delete": False,
        "public_select": False,
        "public_insert": False,
        "public_update": False,
        "public_delete": False,
    }
    data.update(overrides)
    return "HISTORY_ACL|" + json.dumps(data)


def immutable_unaccent_line(**overrides):
    data = {
        "exists": True,
        "wrong_schema_count": 0,
        "wrong_signature_count": 0,
        "signature_ok": True,
        "owner_ok": True,
    }
    data.update(overrides)
    return "IMMUTABLE_UNACCENT|" + json.dumps(data)


def target_tables_line(all_exists=True, **overrides):
    data = {
        table: {"exists": all_exists, "owner_ok": all_exists}
        for table in audit.MIGRATION_OWNED_TARGET_TABLES
    }
    for table in audit.MIGRATION_FK_TARGET_TABLES:
        data[table] = {"exists": all_exists, "owner_ok": all_exists, "references_ok": all_exists}
    for table, value in overrides.items():
        data[table] = value
    return "TARGET_TABLES|" + json.dumps(data)


def valid_env_text(**overrides):
    values = {k: f"fixture-val-{k.lower()}" for k in audit.REQUIRED_COMPOSE_ENV_KEYS}
    values.update(
        {
            "MIGRATOR_DATABASE_CONNECTION_STRING": (
                "Host=postgres;Port=5432;Database=servicedesk;"
                "Username=servicedesk_migrator;Password=fixture-mig-pw-0000"
            ),
            "API_1_IPV4": "192.0.2.3",
            "API_2_IPV4": "192.0.2.4",
            "REVERSE_PROXY_GATEWAY_IPV4": "192.0.2.2",
            "CLAMAV_CONFIG_PATH": "/etc/supportflow/clamav/clamd.conf",
            "AI_ENABLED": "true",
            "KNOWLEDGE_INDEX_ENABLED": "true",
            "ASPNETCORE_ENVIRONMENT": "Staging",
            "DOTNET_ENVIRONMENT": "Staging",
        }
    )
    values.update(overrides)
    return "\n".join(f"{k}={v}" for k, v in values.items()) + "\n"


def valid_ingress_json():
    return json.dumps(
        [
            {
                "IPAM": {
                    "Config": [
                        {"Subnet": "192.0.2.0/28", "IPRange": "192.0.2.8/29"}
                    ]
                },
                "Containers": {
                    "gw": {
                        "Name": audit.GATEWAY_CONTAINER,
                        "IPv4Address": "192.0.2.2/28",
                    },
                    "a1": {
                        "Name": audit.API_1_CONTAINER,
                        "IPv4Address": "192.0.2.3/28",
                    },
                    "a2": {
                        "Name": audit.API_2_CONTAINER,
                        "IPv4Address": "192.0.2.4/28",
                    },
                },
            }
        ]
    )


class StagingReadOnlyAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        state_dir = self.base / ".deploy-state" / "staging-ai-runtime"
        state_dir.mkdir(parents=True)
        deploy_dir = self.base / "deploy"
        deploy_dir.mkdir(parents=True)
        (deploy_dir / ".env.staging").write_text(valid_env_text(), encoding="utf-8")
        self.pool_file = self.base / "staging.inc"
        self.pool_file.write_text(
            "server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n",
            encoding="utf-8",
        )
        self.digest = "a" * 64
        state = {
            "id": "ai-stg-fixture-1",
            "ai": f"ghcr.io/supportflow-ai/ai-service@sha256:{self.digest}",
        }
        (state_dir / "current.json").write_text(json.dumps(state), encoding="utf-8")
        self.ai_image_id = "sha256:" + "c" * 64
        self.ai_image = state["ai"]
        self.ai_result = self.ok(
            f"running|healthy|{self.ai_image_id}|{self.ai_image}|"
            f"{audit.AI_COMPOSE_PROJECT}|{audit.AI_COMPOSE_SERVICE}|{audit.AI_NETWORK};"
        )
        self.image_result = self.ok(f"{self.ai_image_id}|{self.ai_image}")
        self.volume_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|2026-12-01T01:02:03Z"
        )
        self.mount_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true;"
        )
        self.clamav_mount_result = self.ok("/etc/supportflow/clamav/clamd.conf")
        self.ingress_result = self.ok(valid_ingress_json())
        self.database_status_result = self.ok("running")
        self.db_result = self.ok(
            "AUDIT_DB|servicedesk\n"
            "VECTOR|0.8.0|public\n"
            "UNACCENT|1.1|public\n"
            f"{immutable_unaccent_line()}\n"
            f"{migrator_role_line()}\n"
            f"{app_role_line()}\n"
            f"{history_acl_line()}\n"
            f"{target_tables_line()}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        self.migrator_conn_result = self.ok(
            "IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1"
        )
        self.gateway_inspect_result = self.ok(
            json.dumps([{
                "State": {"Status": "running"},
                "Mounts": [
                    {
                        "Destination": "/etc/nginx/pools",
                        "Source": audit.GATEWAY_POOLS_HOST_DIR,
                        "RW": False,
                    },
                    {
                        "Destination": "/etc/nginx/availability",
                        "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR,
                        "RW": False,
                    },
                ],
            }])
        )
        self.gateway_ready_flag_result = self.ok("PRESENT")
        self.gateway_pool_result = self.ok(
            "server 192.0.2.3:8080;\nserver 192.0.2.4:8080;"
        )
        self.gateway_nginx_result = self.ok(
            "upstream staging_api { include /etc/nginx/pools/staging.inc; }\n"
            "server {\n"
            "  server_name api-staging.example.invalid;\n"
            "  location / { proxy_pass http://staging_api; }\n"
            "}\n"
        )
        self.api_1_inspect_result = self.ok(
            json.dumps([{
                "State": {"Status": "running"},
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-staging",
                        "com.docker.compose.service": "api-1",
                    },
                    "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
                },
                "NetworkSettings": {
                    "Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.3"}}
                },
            }])
        )
        self.api_2_inspect_result = self.ok(
            json.dumps([{
                "State": {"Status": "running"},
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "supportflow-staging",
                        "com.docker.compose.service": "api-2",
                    },
                    "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
                },
                "NetworkSettings": {
                    "Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}
                },
            }])
        )
        self.worker_inspect_result = self.ok(
            json.dumps([{
                "State": {"Status": "running"},
                "Config": {
                    "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
                },
            }])
        )
        self.commands = []

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def ok(stdout=""):
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    @staticmethod
    def failed(stderr):
        return SimpleNamespace(returncode=1, stdout="", stderr=stderr)

    def runner(self, argv, **kwargs):
        self.commands.append((argv, kwargs))
        if argv[:3] == ["docker", "image", "inspect"]:
            return self.image_result
        if argv[:3] == ["docker", "network", "inspect"]:
            return self.ingress_result
        if argv[:2] == ["docker", "volume"]:
            return self.volume_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.AI_CONTAINER:
            return self.ai_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.CLAMAV_CONTAINER:
            return self.clamav_mount_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.GATEWAY_CONTAINER:
            return self.gateway_inspect_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.API_1_CONTAINER:
            return self.api_1_inspect_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.API_2_CONTAINER:
            return self.api_2_inspect_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.WORKER_CONTAINER:
            return self.worker_inspect_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.POSTGRES_CONTAINER:
            if argv[3] == "{{.State.Status}}":
                return self.database_status_result
            return self.mount_result
        if argv[:2] == ["docker", "inspect"]:
            return self.database_status_result
        if argv[:2] == ["docker", "exec"] and argv[2] == audit.GATEWAY_CONTAINER:
            if argv[3:] == ["nginx", "-T"]:
                return self.gateway_nginx_result
            if "staging.ready" in argv[-1]:
                return self.gateway_ready_flag_result
            if "staging.inc" in argv[-1]:
                return self.gateway_pool_result
        if argv[:2] == ["docker", "exec"]:
            if "IDENTITY|" in argv[-1]:
                self.migrator_conn_argv = argv
                self.migrator_conn_input = kwargs.get("input")
                return self.migrator_conn_result
            self.database_input = kwargs.get("input")
            return self.db_result
        self.fail(f"unexpected command: {argv!r}")

    def collect(self, runner=None):
        return audit.collect(self.base, runner or self.runner, pool_file=self.pool_file)

    def test_collects_only_expected_runtime_metadata_and_read_only_migration_history(self):
        result = self.collect()
        self.assertEqual(result["target"], "staging")
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["evidence_status"], "complete")
        self.assertEqual(result["readiness_status"], "ready")
        ai = result["ai_runtime"]
        self.assertEqual(ai["expected_digest"], "sha256:" + self.digest)
        self.assertEqual(ai["configured_digest"], "sha256:" + self.digest)
        self.assertEqual(ai["container_image_id"], self.ai_image_id)
        self.assertEqual(ai["local_image_id"], self.ai_image_id)
        self.assertTrue(ai["image_id_matches_local"])
        self.assertTrue(ai["repository_digest_matches_state"])
        self.assertTrue(ai["compose_project_matches_staging"])
        self.assertTrue(ai["compose_service_matches_ai"])
        self.assertTrue(ai["staging_network_only"])
        self.assertEqual(ai["container_status"], "running")
        self.assertEqual(ai["health"], "healthy")
        self.assertRegex(ai["state_sha256"], r"^[0-9a-f]{64}$")

        volume = result["postgres_volume"]
        self.assertEqual(volume["name"], audit.POSTGRES_VOLUME)
        self.assertEqual(volume["created_at"], "2026-12-01T01:02:03Z")
        self.assertEqual(volume["mount_destination"], audit.POSTGRES_DESTINATION)
        self.assertTrue(volume["mount_rw"])
        self.assertTrue(volume["mount_matches_volume"])
        database = result["database"]
        self.assertEqual(database["migration_count"], 31)
        self.assertEqual(database["migration_history_status"], "complete")
        self.assertEqual(
            {row["migration_id"] for row in database["migrations"]},
            set(audit.EXPECTED_MIGRATIONS),
        )
        self.assertEqual(
            {row["product_version"] for row in database["migrations"]},
            {"10.0.16"},
        )
        self.assertEqual(database["vector_status"], "installed")
        self.assertEqual(database["vector_version"], "0.8.0")
        self.assertEqual(database["vector_schema"], "public")
        self.assertTrue(database["vector_schema_ok"])
        self.assertEqual(database["unaccent_schema"], "public")
        self.assertTrue(database["unaccent_schema_ok"])
        self.assertTrue(database["bootstrap_prerequisites_ready"])
        self.assertTrue(database["schema_migrated"])
        self.assertTrue(database["target_tables_ready"])
        self.assertEqual(database["target_table_phase"], "post_migration")
        self.assertEqual(database["missing_required_target_tables"], [])
        self.assertEqual(database["unowned_target_tables"], [])
        self.assertEqual(database["missing_fk_privilege_tables"], [])
        self.assertTrue(database["immutable_unaccent_ready"])
        self.assertTrue(result["migrator_connection"]["identity_verified"])
        self.assertTrue(result["migrator_connection"]["configured_db_matches_audit_db"])
        self.assertTrue(result["migrator_connection"]["actual_db_matches_audit_db"])
        self.assertEqual(result["migrator_connection"]["status"], "ok")
        self.assertNotIn("fixture-mig-pw-0000", " ".join(self.migrator_conn_argv))
        self.assertNotIn("fixture-mig-pw-0000", json.dumps(result))
        self.assertNotIn("AUDIT_DB", json.dumps(result))
        self.assertNotIn("audit_db_name", json.dumps(result))

        sql = self.database_input
        self.assertIn("BEGIN READ ONLY;", sql)
        self.assertIn("SET LOCAL statement_timeout = '3s';", sql)
        self.assertIn("pg_extension", sql)
        self.assertIn("pg_namespace", sql)
        self.assertIn('__EFMigrationsHistory', sql)
        self.assertIn("ROLLBACK;", sql)
        self.assertNotRegex(
            sql,
            r"(?im)^\s*(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b",
        )
        self.assertNotIn("SELECT *", sql.upper())
        self.assertNotIn("FROM public.articles", sql)
        self.assertIn("extname = 'unaccent'", sql)
        self.assertIn("servicedesk_migrator", sql)
        self.assertEqual(len(audit.EXPECTED_MIGRATIONS), 31)
        serialized = json.dumps(result)
        self.assertNotIn("fixture-val-", serialized)
        self.assertNotIn("/etc/supportflow/clamav/clamd.conf", serialized)
        self.assertNotIn("192.0.2.", serialized)
        self.assertNotIn("/28", serialized)
        self.assertNotIn("/29", serialized)
        for forbidden_key in (
            "subnet",
            "ip_range",
            "expected_gateway_ipv4",
            "expected_api_1_ipv4",
            "expected_api_2_ipv4",
            "live_gateway_ipv4",
            "live_api_1_ipv4",
            "live_api_2_ipv4",
            "pool_ips",
        ):
            self.assertNotIn(forbidden_key, result["ingress_network"])

    def test_same_postgres_volume_must_be_read_write(self):
        self.mount_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|false;"
        )
        result = self.collect()
        self.assertEqual(result["postgres_volume"]["status"], "mount_read_only")
        self.assertEqual(result["postgres_volume"]["mount_status"], "mount_read_only")
        self.assertFalse(result["postgres_volume"]["mount_rw"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["readiness_status"], "not_ready")

    def test_missing_or_multiple_postgres_mounts_fail_closed(self):
        self.mount_result = self.ok("")
        missing = self.collect()
        self.assertEqual(
            missing["postgres_volume"]["mount_status"],
            "missing_or_invalid_mount",
        )
        self.assertEqual(missing["status"], "partial")

        self.mount_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true;"
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true;"
        )
        multiple = self.collect()
        self.assertEqual(
            multiple["postgres_volume"]["mount_status"],
            "missing_or_invalid_mount",
        )

    def test_ai_requires_running_healthy_container_and_matching_local_image_id(self):
        self.ai_result = self.ok(
            f"paused|healthy|{self.ai_image_id}|{self.ai_image}|"
            f"{audit.AI_COMPOSE_PROJECT}|{audit.AI_COMPOSE_SERVICE}|{audit.AI_NETWORK};"
        )
        paused = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(paused["container_status"], "paused")
        self.assertEqual(paused["health"], "healthy")
        self.assertEqual(paused["status"], "incomplete")

        self.ai_result = self.ok(
            f"running|healthy|{'sha256:' + 'd' * 64}|{self.ai_image}|"
            f"{audit.AI_COMPOSE_PROJECT}|{audit.AI_COMPOSE_SERVICE}|{audit.AI_NETWORK};"
        )
        self.image_result = self.ok(f"{self.ai_image_id}|{self.ai_image}")
        mismatch = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertFalse(mismatch["image_id_matches_local"])
        self.assertEqual(mismatch["status"], "incomplete")

        self.ai_result = self.ok(
            f"unexpected-sensitive-state|healthy|{self.ai_image_id}|{self.ai_image}|"
            f"{audit.AI_COMPOSE_PROJECT}|{audit.AI_COMPOSE_SERVICE}|{audit.AI_NETWORK};"
        )
        unknown = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(unknown["container_status"], "unknown")
        self.assertNotIn("unexpected-sensitive-state", json.dumps(unknown))

        self.ai_result = self.ok(
            f"running|unhealthy|{self.ai_image_id}|{self.ai_image}|"
            f"{audit.AI_COMPOSE_PROJECT}|{audit.AI_COMPOSE_SERVICE}|{audit.AI_NETWORK};"
        )
        unhealthy = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(unhealthy["status"], "incomplete")
        self.assertEqual(unhealthy["health"], "unhealthy")

        self.ai_result = self.ok(
            f"running|healthy|{self.ai_image_id}|{self.ai_image}|"
            "supportflow-production-ai-runtime|ai-service|supportflow-production-ai-network;"
        )
        wrong_scope = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertFalse(wrong_scope["compose_project_matches_staging"])
        self.assertFalse(wrong_scope["staging_network_only"])
        self.assertEqual(wrong_scope["status"], "incomplete")

    def test_ai_state_digest_and_repo_digest_must_match(self):
        self.image_result = self.ok(f"{self.ai_image_id}|ghcr.io/supportflow-ai/ai-service@sha256:{'b' * 64}")
        result = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertTrue(result["configured_digest_matches_state"])
        self.assertFalse(result["repository_digest_matches_state"])
        self.assertEqual(result["status"], "incomplete")

    def test_ai_expected_digest_is_retained_when_container_inspect_fails(self):
        self.ai_result = self.failed("No such object: private-container")
        result = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(result["status"], "container_missing")
        self.assertEqual(result["expected_digest"], "sha256:" + self.digest)
        self.assertNotIn("private-container", json.dumps(result))

    def test_missing_expected_migrations_and_vector_are_incomplete(self):
        legacy_22 = audit.EXPECTED_MIGRATIONS[:22]
        legacy_tables = {
            table: {"exists": False, "owner_ok": False}
            for table in audit.MIGRATION_NEW_OWNED_TABLES
        }
        self.db_result = self.ok(
            "AUDIT_DB|servicedesk\n"
            "VECTOR|NOT_INSTALLED\n"
            "UNACCENT|NOT_INSTALLED\n"
            f"{immutable_unaccent_line(exists=False, signature_ok=False, owner_ok=False)}\n"
            f"{migrator_role_line()}\n"
            f"{app_role_line()}\n"
            f"{history_acl_line()}\n"
            f"{target_tables_line(**legacy_tables)}\n"
            "MIGRATION_COUNT|22\n"
            f"MIGRATIONS|{full_migrations_json(subset=legacy_22)}"
        )
        result = self.collect()["database"]
        self.assertEqual(result["target_table_phase"], "pre_upgrade")
        self.assertTrue(result["target_tables_ready"])
        self.assertEqual(result["missing_required_target_tables"], [])
        self.assertTrue(result["immutable_unaccent_ready"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["query_status"], "ok")
        self.assertEqual(result["evidence_status"], "complete")
        self.assertEqual(result["readiness_status"], "not_ready")
        self.assertEqual(result["vector_status"], "not_installed")
        self.assertEqual(result["unaccent_status"], "not_installed")
        self.assertFalse(result["bootstrap_prerequisites_ready"])
        self.assertFalse(result["schema_migrated"])
        self.assertEqual(result["migration_history_status"], "missing_expected")
        self.assertEqual(
            set(result["missing_expected_migrations"]),
            set(audit.EXPECTED_MIGRATIONS[22:]),
        )
        self.assertEqual(result["unexpected_migrations"], [])
        self.assertEqual(len(result["migrations"]), 22)
        collected = self.collect()
        self.assertEqual(collected["status"], "complete")
        self.assertEqual(collected["readiness_status"], "not_ready")
        self.assertTrue(audit.is_valid_audit_output(json.dumps(collected), "complete"))

    def test_missing_table_empty_and_product_versions_do_not_conflate_readiness(self):
        imm = immutable_unaccent_line()
        imm_absent = immutable_unaccent_line(exists=False, signature_ok=False, owner_ok=False)
        tables = target_tables_line()
        tables_none = target_tables_line(all_exists=False)
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm_absent}\n"
            f"{migrator_role_line()}\n{app_role_line(object_privileges_checked=False)}\n{tables_none}\nMIGRATIONS|TABLE_MISSING"
        )
        missing = self.collect()["database"]
        self.assertEqual(missing["query_status"], "ok")
        self.assertEqual(missing["evidence_status"], "complete")
        self.assertEqual(missing["target_table_phase"], "pre_init")
        self.assertTrue(missing["target_tables_ready"])
        self.assertTrue(missing["immutable_unaccent_ready"])
        self.assertTrue(missing["bootstrap_prerequisites_ready"])
        self.assertFalse(missing["schema_migrated"])
        self.assertEqual(missing["migration_history_status"], "table_missing")
        self.assertEqual(missing["missing_expected_migrations"], sorted(audit.EXPECTED_MIGRATIONS))
        self.assertEqual(missing["readiness_status"], "not_ready")

        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm_absent}\n"
            f"{migrator_role_line()}\n{app_role_line(object_privileges_checked=False)}\n{tables_none}\nMIGRATION_COUNT|0\nMIGRATIONS|[]"
        )
        empty = self.collect()["database"]
        self.assertEqual(empty["target_table_phase"], "pre_init")
        self.assertTrue(empty["bootstrap_prerequisites_ready"])
        self.assertFalse(empty["schema_migrated"])
        self.assertEqual(empty["migration_history_status"], "empty")
        self.assertEqual(empty["missing_expected_migrations"], sorted(audit.EXPECTED_MIGRATIONS))
        self.assertEqual(empty["readiness_status"], "not_ready")

        variant_rows = [
            {"migration_id": mid, "product_version": ("9.0.11" if idx == 0 else "10.0.15" if idx == 1 else "10.0.17")}
            for idx, mid in enumerate(audit.EXPECTED_MIGRATIONS)
        ]
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
            f"MIGRATION_COUNT|{len(variant_rows)}\n"
            f"MIGRATIONS|{json.dumps(variant_rows)}"
        )
        version_variants = self.collect()["database"]
        self.assertEqual(version_variants["migration_history_status"], "complete")
        self.assertEqual(version_variants["missing_expected_migrations"], [])
        self.assertEqual(version_variants["product_versions"], ["10.0.15", "10.0.17", "9.0.11"])
        self.assertEqual(version_variants["readiness_status"], "ready")

        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
            "MIGRATION_COUNT|1\n"
            f'MIGRATIONS|[{{"migration_id":"{audit.EXPECTED_MIGRATIONS[0]}","product_version":"9.0.11"}}]'
        )
        partial = self.collect()["database"]
        self.assertEqual(partial["migration_history_status"], "missing_expected")
        self.assertEqual(
            partial["missing_expected_migrations"],
            sorted(audit.EXPECTED_MIGRATIONS[1:]),
        )
        self.assertEqual(partial["readiness_status"], "not_ready")

    def test_database_parser_rejects_duplicate_conflicting_and_unexpected_rows(self):
        imm = immutable_unaccent_line()
        role = migrator_role_line()
        app_role = app_role_line()
        tables = target_tables_line()
        prefix = f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{app_role}\n{tables}\n"
        cases = (
            f"{prefix}VECTOR|0.8.1|public\nMIGRATIONS|TABLE_MISSING",
            f"{prefix}MIGRATION_COUNT|0\nMIGRATIONS|TABLE_MISSING",
            f"{prefix}MIGRATION_COUNT|0\nMIGRATION_COUNT|3\nMIGRATIONS|[]",
            f"{prefix}MIGRATIONS|TABLE_MISSING\nUNEXPECTED_NOISE",
            f"{prefix}MIGRATION_COUNT|31\nMIGRATIONS|[]\nNOISE",
            f"VECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|bad db name\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\nIMMUTABLE_UNACCENT|{{}}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\nMIGRATOR_ROLE|{{}}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{app_role}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\nAPP_ROLE|{{}}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public\n{imm}\n{role}\nTARGET_TABLES|{{}}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0\nUNACCENT|1.1|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|bad schema\nUNACCENT|1.1|public\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.0|public\nUNACCENT|1.1|public|extra\n{imm}\n{role}\n{tables}\nMIGRATIONS|TABLE_MISSING",
        )
        for output in cases:
            with self.subTest(output=output):
                self.assertEqual(
                    audit._parse_database_output(output)["status"],
                    "invalid_database_metadata",
                )

    def test_vector_prerelease_is_accepted_and_duplicate_migration_ids_are_rejected(self):
        imm = immutable_unaccent_line()
        role = migrator_role_line()
        app_role = app_role_line()
        tables = target_tables_line(all_exists=False)
        result = audit._parse_database_output(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1-rc1+build.4|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{app_role}\n{tables}\n"
            "MIGRATION_COUNT|2\n"
            "MIGRATIONS|["
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"},'
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"}]'
        )
        self.assertEqual(result["status"], "invalid_database_metadata")
        accepted = audit._parse_database_output(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1-rc1+build.4|public\nUNACCENT|1.1|public\n{imm}\n{role}\n{app_role}\n{tables}\nMIGRATIONS|TABLE_MISSING"
        )
        self.assertEqual(accepted["vector_status"], "installed")
        self.assertEqual(accepted["vector_schema"], "public")
        self.assertTrue(accepted["vector_schema_ok"])
        self.assertEqual(accepted["status"], "ok")
        self.assertEqual(accepted["readiness_status"], "not_ready")

    def test_required_compose_env_keys_match_compose_release_file(self):
        compose_text = (ROOT / "deploy" / "compose.release.yml").read_text(encoding="utf-8")
        compose_required = set(re.findall(r"\$\{([A-Z0-9_]+):\?[^}]*\}", compose_text))
        external_or_images = {"DEPLOY_ENV", "API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE"}
        expected = compose_required - external_or_images
        self.assertEqual(set(audit.REQUIRED_COMPOSE_ENV_KEYS), expected)
        self.assertEqual(set(adoption_ssm.REQUIRED_COMPOSE_ENV_KEYS), expected)
        self.assertEqual(audit.STAGING_REQUIRED_ENV_KEYS, adoption_ssm.STAGING_REQUIRED_ENV_KEYS)

    def test_deploy_env_missing_empty_duplicate_and_legacy_dotenv_are_reported_safely(self):
        env_path = self.base / "deploy" / ".env.staging"
        text = valid_env_text(API_1_IPV4="", JWT_SECRET_KEY="DO_NOT_LEAK_THIS_JWT")
        text = "\n".join(line for line in text.splitlines() if not line.startswith("API_2_IPV4="))
        text += "\nAPI_1_IPV4=\nbad_line_without_equals\n"
        env_path.write_text(text, encoding="utf-8")
        (self.base / "deploy" / ".env").write_text("API_1_IPV4=192.0.2.3\n", encoding="utf-8")

        result = self.collect()
        serialized = json.dumps(result)
        self.assertNotIn("DO_NOT_LEAK_THIS_JWT", serialized)
        env = result["deploy_env"]
        self.assertEqual(env["status"], "ambiguous")
        self.assertEqual(env["missing_required_keys"], ["API_2_IPV4"])
        self.assertEqual(env["empty_required_keys"], ["API_1_IPV4"])
        self.assertEqual(env["duplicate_keys"], ["API_1_IPV4"])
        self.assertEqual(env["malformed_line_count"], 1)
        self.assertTrue(env["legacy_dotenv_present"])
        self.assertEqual(result["readiness_status"], "not_ready")

        # Duplicate MIGRATOR_DATABASE_CONNECTION_STRING must fail closed without verifying identity.
        dup_mig_text = valid_env_text() + (
            "MIGRATOR_DATABASE_CONNECTION_STRING="
            "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=placeholder-dup\n"
        )
        env_path.write_text(dup_mig_text, encoding="utf-8")
        dup_res = self.collect()
        self.assertEqual(dup_res["migrator_connection"]["status"], "ambiguous_connection_string")
        self.assertFalse(dup_res["migrator_connection"]["identity_verified"])
        self.assertEqual(dup_res["readiness_status"], "not_ready")
        self.assertNotIn("placeholder-dup", json.dumps(dup_res))

    def test_ingress_mismatch_and_ambiguous_ipam_fail_closed(self):
        self.pool_file.write_text("server 192.0.2.9:8080;\n", encoding="utf-8")
        result = self.collect()
        self.assertEqual(result["ingress_network"]["status"], "mismatch")
        self.assertFalse(result["ingress_network"]["pool_matches_expected"])
        self.assertEqual(result["readiness_status"], "not_ready")
        self.assertNotIn("192.0.2.", json.dumps(result["ingress_network"]))

        self.ingress_result = self.ok(
            json.dumps([{"IPAM": {"Config": [{"Subnet": "192.0.2.0/24", "IPRange": "192.0.2.0/25"}]}}])
        )
        invalid_ipam = self.collect()
        self.assertEqual(invalid_ipam["ingress_network"]["status"], "invalid_ipam")
        self.assertNotIn("192.0.2.", json.dumps(invalid_ipam["ingress_network"]))
        self.assertNotIn("/24", json.dumps(invalid_ipam["ingress_network"]))
        self.assertNotIn("subnet", invalid_ipam["ingress_network"])
        self.assertNotIn("ip_range", invalid_ipam["ingress_network"])
        self.assertEqual(invalid_ipam["readiness_status"], "not_ready")

        self.ingress_result = self.ok(json.dumps([{"IPAM": {"Config": [{}, {}]}}]))
        ambiguous = self.collect()
        self.assertEqual(ambiguous["ingress_network"]["status"], "ambiguous")
        self.assertEqual(ambiguous["readiness_status"], "not_ready")

    def test_missing_unaccent_and_unready_migrator_mark_database_not_ready(self):
        imm = immutable_unaccent_line()
        tables = target_tables_line()
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|NOT_INSTALLED\n{imm}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        missing_unaccent = self.collect()
        self.assertEqual(missing_unaccent["database"]["unaccent_status"], "not_installed")
        self.assertFalse(missing_unaccent["database"]["unaccent_schema_ok"])
        self.assertFalse(missing_unaccent["database"]["bootstrap_prerequisites_ready"])
        self.assertTrue(missing_unaccent["database"]["schema_migrated"])
        self.assertEqual(missing_unaccent["database"]["readiness_status"], "not_ready")
        self.assertEqual(missing_unaccent["readiness_status"], "not_ready")

        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line(public_schema_create=False)}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        bad_role = self.collect()
        self.assertFalse(bad_role["database"]["migrator_ready"])
        self.assertFalse(bad_role["database"]["bootstrap_prerequisites_ready"])
        self.assertEqual(bad_role["database"]["readiness_status"], "not_ready")

    def test_migrator_role_contract_and_extension_schema_regressions(self):
        imm = immutable_unaccent_line()
        tables = target_tables_line()
        for overrides in (
            {"super": True},
            {"public_owner": False},
            {"exists": False},
            {"db_connect": False},
            {"db_temp": False},
            {"public_schema_create": False},
        ):
            with self.subTest(role_override=overrides):
                self.db_result = self.ok(
                    f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
                    f"{migrator_role_line(**overrides)}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
                    f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
                    f"MIGRATIONS|{full_migrations_json()}"
                )
                result = self.collect()
                self.assertFalse(result["database"]["migrator_ready"])
                self.assertFalse(result["database"]["bootstrap_prerequisites_ready"])
                self.assertEqual(result["database"]["readiness_status"], "not_ready")
                self.assertEqual(result["readiness_status"], "not_ready")

        for vector_raw, unaccent_raw, expected_vec_ok, expected_una_ok in (
            ("0.8.1|extensions", "1.1|public", False, True),
            ("0.8.1|public", "1.1|extensions", True, False),
        ):
            with self.subTest(vector=vector_raw, unaccent=unaccent_raw):
                self.db_result = self.ok(
                    f"AUDIT_DB|servicedesk\nVECTOR|{vector_raw}\nUNACCENT|{unaccent_raw}\n{imm}\n"
                    f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{tables}\n"
                    f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
                    f"MIGRATIONS|{full_migrations_json()}"
                )
                result = self.collect()
                self.assertEqual(result["database"]["vector_schema_ok"], expected_vec_ok)
                self.assertEqual(result["database"]["unaccent_schema_ok"], expected_una_ok)
                self.assertFalse(result["database"]["bootstrap_prerequisites_ready"])
                self.assertEqual(result["database"]["readiness_status"], "not_ready")
                self.assertEqual(result["readiness_status"], "not_ready")

    def test_target_table_ownership_fk_privileges_and_migrator_connection_identity(self):
        imm = immutable_unaccent_line()
        # Bug 1 regression: 31 migrations complete with ALL target tables missing must NOT be ready.
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n{app_role_line(object_privileges_checked=False)}\n{target_tables_line(all_exists=False)}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        all_missing = self.collect()
        self.assertEqual(all_missing["database"]["target_table_phase"], "post_migration")
        self.assertFalse(all_missing["database"]["target_tables_ready"])
        self.assertEqual(
            set(all_missing["database"]["missing_required_target_tables"]),
            set(audit.MIGRATION_OWNED_TARGET_TABLES) | set(audit.MIGRATION_FK_TARGET_TABLES),
        )
        self.assertFalse(all_missing["database"]["bootstrap_prerequisites_ready"])
        self.assertEqual(all_missing["readiness_status"], "not_ready")

        # Legacy #22 missing a required legacy table fails closed; missing new #23..#31 table is allowed.
        legacy_22 = audit.EXPECTED_MIGRATIONS[:22]
        missing_legacy_article = {
            t: {"exists": False, "owner_ok": False}
            for t in (*audit.MIGRATION_NEW_OWNED_TABLES, "articles")
        }
        self.db_result = self.ok(
            "AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
            f"{immutable_unaccent_line(exists=False, signature_ok=False, owner_ok=False)}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{target_tables_line(**missing_legacy_article)}\n"
            "MIGRATION_COUNT|22\n"
            f"MIGRATIONS|{full_migrations_json(subset=legacy_22)}"
        )
        pre_missing = self.collect()["database"]
        self.assertEqual(pre_missing["target_table_phase"], "pre_upgrade")
        self.assertFalse(pre_missing["target_tables_ready"])
        self.assertEqual(pre_missing["missing_required_target_tables"], ["articles"])
        self.assertTrue(pre_missing["immutable_unaccent_ready"])

        # Unowned existing target table fails closed.
        for table in ("articles", "article_versions", "knowledge_index_jobs", "user_profiles", "__EFMigrationsHistory"):
            with self.subTest(unowned=table):
                self.db_result = self.ok(
                    f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
                    f"{migrator_role_line()}\n"
                    f"{app_role_line()}\n"
                    f"{history_acl_line()}\n"
                    f"{target_tables_line(**{table: {'exists': True, 'owner_ok': False}})}\n"
                    f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
                    f"MIGRATIONS|{full_migrations_json()}"
                )
                res = self.collect()
                self.assertFalse(res["database"]["target_tables_ready"])
                self.assertEqual(res["database"]["unowned_target_tables"], [table])
                self.assertFalse(res["database"]["bootstrap_prerequisites_ready"])
                self.assertEqual(res["readiness_status"], "not_ready")

        # FK principal table with REFERENCES privilege passes even without ownership.
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n"
            f"{app_role_line()}\n"
            f"{history_acl_line()}\n"
            f"{target_tables_line(AspNetUsers={'exists': True, 'owner_ok': False, 'references_ok': True})}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        ref_ok = self.collect()
        self.assertTrue(ref_ok["database"]["target_tables_ready"])
        self.assertEqual(ref_ok["readiness_status"], "ready")

        # FK principal table lacking BOTH ownership and REFERENCES fails closed.
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n"
            f"{app_role_line()}\n"
            f"{history_acl_line()}\n"
            f"{target_tables_line(support_teams={'exists': True, 'owner_ok': False, 'references_ok': False})}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        ref_bad = self.collect()
        self.assertFalse(ref_bad["database"]["target_tables_ready"])
        self.assertEqual(ref_bad["database"]["missing_fk_privilege_tables"], ["support_teams"])
        self.assertEqual(ref_bad["readiness_status"], "not_ready")

        # Bug 2 regression: wrong current_user/session_user OR wrong database fails closed without leaking names.
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{target_tables_line()}\n"
            f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
            f"MIGRATIONS|{full_migrations_json()}"
        )
        self.migrator_conn_result = self.ok(
            "IDENTITY|servicedesk|servicedesk|servicedesk|true|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1"
        )
        wrong_id = self.collect()
        self.assertFalse(wrong_id["migrator_connection"]["identity_verified"])
        self.assertEqual(wrong_id["migrator_connection"]["status"], "identity_mismatch")
        self.assertEqual(wrong_id["readiness_status"], "not_ready")

        self.migrator_conn_result = self.ok(
            "IDENTITY|servicedesk_migrator|servicedesk_migrator|other_fixture_db|true|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1"
        )
        wrong_actual_db = self.collect()
        self.assertFalse(wrong_actual_db["migrator_connection"]["identity_verified"])
        self.assertFalse(wrong_actual_db["migrator_connection"]["actual_db_matches_audit_db"])
        self.assertEqual(wrong_actual_db["migrator_connection"]["status"], "database_mismatch")
        self.assertNotIn("other_fixture_db", json.dumps(wrong_actual_db))
        self.assertEqual(wrong_actual_db["readiness_status"], "not_ready")

        # Wrong DB in DSN, missing expected_database, wrong username, unexpected host all fail closed without leaks.
        for conn, exp_db, expected_status in (
            ("Host=postgres;Port=5432;Database=other_fixture_db;Username=servicedesk_migrator;Password=placeholder-pw", "servicedesk", "database_mismatch"),
            ("Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=placeholder-pw", None, "database_unverified"),
            ("Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk;Password=placeholder-pw", "servicedesk", "username_mismatch"),
            ("Host=other.invalid;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=placeholder-pw", "servicedesk", "unexpected_host"),
        ):
            res = audit._audit_migrator_connection(
                self.runner,
                {"MIGRATOR_DATABASE_CONNECTION_STRING": conn},
                expected_database=exp_db,
            )
            self.assertEqual(res["status"], expected_status)
            self.assertFalse(res["identity_verified"])
            serialized = json.dumps(res)
            self.assertNotIn("placeholder-pw", serialized)
            self.assertNotIn("other_fixture_db", serialized)
            self.assertNotIn("servicedesk", serialized)

        # Bug 3 regression: immutable_unaccent contract pre- and post-migration.
        for overrides in (
            {"exists": False, "signature_ok": False, "owner_ok": False},
            {"signature_ok": False},
            {"owner_ok": False},
            {"wrong_schema_count": 1},
            {"wrong_signature_count": 1},
        ):
            with self.subTest(post_imm=overrides):
                self.db_result = self.ok(
                    "AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
                    f"{immutable_unaccent_line(**overrides)}\n"
                    f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{target_tables_line()}\n"
                    f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\n"
                    f"MIGRATIONS|{full_migrations_json()}"
                )
                res = self.collect()
                self.assertFalse(res["database"]["immutable_unaccent_ready"])
                self.assertFalse(res["database"]["bootstrap_prerequisites_ready"])
                self.assertEqual(res["readiness_status"], "not_ready")

        for pre_overrides in (
            {"signature_ok": False},
            {"owner_ok": False},
            {"wrong_schema_count": 1},
            {"wrong_signature_count": 1},
        ):
            with self.subTest(pre_imm=pre_overrides):
                self.db_result = self.ok(
                    "AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
                    f"{immutable_unaccent_line(**pre_overrides)}\n"
                    f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{target_tables_line(**{t: {'exists': False, 'owner_ok': False} for t in audit.MIGRATION_NEW_OWNED_TABLES})}\n"
                    "MIGRATION_COUNT|22\n"
                    f"MIGRATIONS|{full_migrations_json(subset=legacy_22)}"
                )
                res = self.collect()
                self.assertFalse(res["database"]["immutable_unaccent_ready"])
                self.assertFalse(res["database"]["bootstrap_prerequisites_ready"])

    def test_unexpected_migration_id_is_flagged_not_ready(self):
        with_extra = list(audit.EXPECTED_MIGRATIONS) + ["20261230000000_UnknownMigration"]
        self.db_result = self.ok(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{immutable_unaccent_line()}\n"
            f"{migrator_role_line()}\n{app_role_line()}\n{history_acl_line()}\n{target_tables_line()}\n"
            f"MIGRATION_COUNT|{len(with_extra)}\n"
            f"MIGRATIONS|{full_migrations_json(subset=with_extra)}"
        )
        extra = self.collect()["database"]
        self.assertEqual(extra["migration_history_status"], "unexpected_migrations")
        self.assertEqual(extra["unexpected_migrations"], ["20261230000000_UnknownMigration"])
        self.assertFalse(extra["schema_migrated"])
        self.assertEqual(extra["readiness_status"], "not_ready")

    def test_permission_authentication_timeout_and_stopped_container_are_classified(self):
        for stderr in (
            "FATAL: password authentication failed for user",
            "fe_sendauth: no password supplied",
            "ERROR: 28P01: invalid password",
        ):
            with self.subTest(stderr=stderr):
                self.db_result = self.failed(stderr)
                collected = audit.collect(self.base, self.runner)
                result = collected["database"]
                self.assertEqual(collected["status"], "partial")
                self.assertEqual(result["status"], "authentication_failed")
                self.assertEqual(result["query_status"], "failed")
                self.assertEqual(result["evidence_status"], "partial")
                self.assertEqual(result["readiness_status"], "not_ready")
                self.assertNotIn(stderr, json.dumps(result))

        self.db_result = self.failed("ERROR: 42501: permission denied for relation")
        self.assertEqual(
            audit.collect(self.base, self.runner)["database"]["status"],
            "permission_denied",
        )
        self.db_result = self.failed("ERROR: 57014: statement timeout")
        self.assertEqual(
            audit.collect(self.base, self.runner)["database"]["status"],
            "query_timeout",
        )

        self.database_status_result = self.ok("exited")
        before = len(self.commands)
        stopped = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(stopped["status"], "container_not_running")
        self.assertEqual(stopped["query_status"], "not_run")
        self.assertFalse(
            any(
                argv[:2] == ["docker", "exec"] and audit.POSTGRES_CONTAINER in argv
                for argv, _ in self.commands[before:]
            )
        )

    def test_missing_volume_and_command_timeout_emit_only_classifications(self):
        self.volume_result = self.failed(
            "No such volume: private-volume-name"
        )
        result = audit.collect(self.base, self.runner)
        self.assertEqual(
            result["postgres_volume"]["status"],
            "volume_missing",
        )
        self.assertNotIn("private-volume-name", json.dumps(result))

        self.db_result = subprocess.TimeoutExpired(
            ["psql"], 10, stderr="token=DO_NOT_PRINT"
        )
        timeout_runner = self.runner
        def raise_timeout(argv, **kwargs):
            if argv[:2] == ["docker", "exec"]:
                raise self.db_result
            return timeout_runner(argv, **kwargs)
        result = audit.collect(self.base, raise_timeout)
        self.assertEqual(result["database"]["status"], "command_timeout")
        self.assertNotIn("DO_NOT_PRINT", json.dumps(result))

    def test_ai_state_size_limit_and_symlink_fail_closed(self):
        state_path = (
            self.base / ".deploy-state" / "staging-ai-runtime" / "current.json"
        )
        state_path.write_bytes(b"x" * (audit.MAX_STATE_BYTES + 1))
        result = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(result["state_status"], "too_large")
        self.assertIsNone(result["state_sha256"])
        self.assertEqual(result["status"], "incomplete")

        state_path.unlink()
        target = self.base / "other-state.json"
        target.write_text(json.dumps({"ai": self.ai_image}), encoding="utf-8")
        try:
            state_path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable on this platform")
        symlink_result = audit.collect(self.base, self.runner)["ai_runtime"]
        self.assertEqual(symlink_result["state_status"], "invalid")
        self.assertEqual(symlink_result["status"], "incomplete")

    def test_ssm_output_requires_bounded_valid_staging_json(self):
        complete = json.dumps(
            {
                "target": "staging",
                "status": "complete",
                "evidence_status": "complete",
                "readiness_status": "not_ready",
            }
        )
        partial = json.dumps(
            {
                "target": "staging",
                "status": "partial",
                "evidence_status": "partial",
                "readiness_status": "not_ready",
            }
        )
        self.assertTrue(audit.is_valid_audit_output(complete, "complete"))
        self.assertTrue(audit.is_valid_audit_output(partial, "partial"))
        self.assertFalse(
            audit.is_valid_audit_output(
                json.dumps({"target": "staging", "status": "complete"}),
                "complete",
            )
        )
        self.assertFalse(audit.is_valid_audit_output("{", "complete"))
        self.assertFalse(
            audit.is_valid_audit_output(
                json.dumps({"target": "production", "status": "complete"}),
                "complete",
            )
        )
        self.assertFalse(audit.is_valid_audit_output(partial, "complete"))
        oversized = " " * (audit.MAX_SSM_OUTPUT_BYTES + 1)
        self.assertFalse(audit.is_valid_audit_output(oversized, "complete"))

    def test_only_invocation_does_not_exist_is_retryable(self):
        self.assertTrue(
            audit.ssm_invocation_lookup_retryable(
                "An error occurred (InvocationDoesNotExist)"
            )
        )
        self.assertFalse(
            audit.ssm_invocation_lookup_retryable(
                "An error occurred (AccessDeniedException)"
            )
        )
        self.assertFalse(
            audit.ssm_invocation_lookup_retryable("InvalidCommandId")
        )

    def test_workflow_is_staging_only_bounded_and_does_not_read_extra_credentials(self):
        workflow = (
            ROOT / ".github" / "workflows" / "ec2-deep-audit.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("if: github.ref == 'refs/heads/staging'", workflow)
        self.assertIn("environment: staging", workflow)
        self.assertIn("role-session-name: SupportFlowStagingReadOnlyAudit", workflow)
        self.assertIn("cancel-in-progress: false", workflow)
        self.assertIn("--timeout-seconds 60", workflow)
        self.assertIn("ssm_invocation_lookup_retryable", workflow)
        self.assertIn("describe-instance-information", workflow)
        self.assertIn("11d5960a326750d5838078e36cf38b85af677262", workflow)
        self.assertIn("7474bc4690e29a8392af63c5b98e7449536d5c3a", workflow)
        self.assertIn("build_ssm_audit_parameters", workflow)
        self.assertIn('--parameters "file://$PARAMS_FILE"', workflow)
        self.assertIn("classify_ssm_send_error", workflow)
        self.assertIn("is_valid_audit_output", workflow)
        self.assertNotIn("SOURCE_REPO_READ_TOKEN", workflow)
        self.assertNotRegex(workflow, r"(?im)^\s*packages\s*:")
        self.assertNotIn("docker ps", workflow)
        self.assertNotIn("docker logs", workflow)
        self.assertNotIn("StandardErrorContent", workflow)
        self.assertIn("scripts/audit_staging_backend_readonly.py", workflow)
        self.assertNotIn("AUDIT_SCRIPT", workflow)
        self.assertIn("vars.EC2_INSTANCE_ID", workflow)
        self.assertIn("vars.AWS_DEPLOY_ROLE_ARN", workflow)
        ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("Verify read-only audit SQL against disposable PostgreSQL", ci)
        self.assertIn("test_staging_backend_audit_postgres.py", ci)
        self.assertIn("legacy-schema-upgrade-check:", ci)

    def test_drift_diagnostics_classify_duplicates_syntax_gateway_pool_and_never_leak(self):
        # 1. Duplicate keys: identical vs conflicting + malformed syntax classes + zero raw/hash leak.
        env_path = self.base / "deploy" / ".env.staging"
        app_conn_a = "Host=postgres;Database=servicedesk;Username=app;Password=placeholder-a"
        app_conn_b = "Host=postgres;Database=servicedesk;Username=app;Password=placeholder-b"
        mig_conn = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=placeholder-m"
        env_lines = [
            line for line in valid_env_text().splitlines()
            if not line.startswith(("APP_DATABASE_CONNECTION_STRING=", "MIGRATOR_DATABASE_CONNECTION_STRING="))
        ]
        env_lines.extend([
            f"APP_DATABASE_CONNECTION_STRING={app_conn_a}",
            f"APP_DATABASE_CONNECTION_STRING={app_conn_b}",
            f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_conn}",
            f'MIGRATOR_DATABASE_CONNECTION_STRING="{mig_conn}"',
            "export EXTRA_FLAG=placeholder-export",
            "\ufeffBOM_KEY=placeholder-bom",
            "lowercase_key=placeholder-lower",
            "yaml_like: placeholder-yaml",
            "CONN_COLON: Host=postgres;Database=servicedesk",
            "malformed-marker-0000",
            "bad-ident=dummy-0000",
            "UNKNOWN_DUP=placeholder-u1",
            "UNKNOWN_DUP=placeholder-u2",
        ])
        env_path.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
        self.api_1_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-1"},
                "Env": [f"Database__ConnectionString={app_conn_a}"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.10"}}},
        }]))
        self.api_2_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "other-project", "com.docker.compose.service": "api-2"},
                "Env": [f"Database__ConnectionString={app_conn_b}"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.5"}}},
        }]))
        self.worker_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {"Env": ["Database__ConnectionString=placeholder-other-live"]},
        }]))
        self.ingress_result = self.ok(json.dumps([{
            "IPAM": {"Config": [{"Subnet": "192.0.2.0/28", "IPRange": "192.0.2.8/29"}]},
            "Containers": {
                "gw": {"Name": audit.GATEWAY_CONTAINER, "IPv4Address": "192.0.2.2/28"},
                "a1": {"Name": audit.API_1_CONTAINER, "IPv4Address": "192.0.2.10/28"},
                "a2": {"Name": audit.API_2_CONTAINER, "IPv4Address": "192.0.2.5/28"},
                "rogue": {"Name": "legacy-rogue-container", "IPv4Address": "192.0.2.3/28"},
            },
        }]))
        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": "/opt/private-legacy-pools", "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": "/opt/private-legacy-avail", "RW": True},
            ],
        }]))
        self.gateway_ready_flag_result = self.ok("MISSING")
        self.gateway_pool_result = self.ok("server legacy-api-dns.internal:8080;")
        self.gateway_nginx_result = self.ok(
            "upstream staging_api { include /opt/private-other/staging.inc; }\n"
            "server {\n"
            "  server_name api-staging.example.invalid;\n"
            "  location / { proxy_pass http://staging_api; }\n"
            "}\n"
        )
        self.pool_file.unlink()

        result = self.collect()
        serialized = json.dumps(result)
        self.assertLess(len(serialized.encode("utf-8")), audit.MAX_SSM_OUTPUT_BYTES)
        self.assertTrue(audit.is_valid_audit_output(serialized, "partial"))
        self.assertEqual(result["readiness_status"], "not_ready")

        # Anti-leakage checks: zero values, hashes, paths, hostnames, IPs, CIDRs, container names, raw lines.
        for forbidden in (
            "placeholder-a", "placeholder-b", "placeholder-m",
            "placeholder-export", "placeholder-bom", "placeholder-lower",
            "placeholder-yaml", "dummy-0000", "placeholder-u1", "placeholder-u2",
            "placeholder-other-live", "malformed-marker-0000",
            "/opt/private-legacy-pools", "/opt/private-legacy-avail",
            "/opt/private-other/staging.inc", "legacy-api-dns.internal",
            "legacy-rogue-container", "other-project",
            "192.0.2.", "/28", "/29",
        ):
            self.assertNotIn(forbidden, serialized)

        dep = result["deploy_env"]
        dup_status = dep["duplicate_key_status"]
        self.assertFalse(dup_status["APP_DATABASE_CONNECTION_STRING"]["all_identical"])
        self.assertFalse(dup_status["MIGRATOR_DATABASE_CONNECTION_STRING"]["all_identical"])
        self.assertTrue(dup_status["MIGRATOR_DATABASE_CONNECTION_STRING"]["all_identical_unquoted"])
        self.assertNotIn("UNKNOWN_DUP", dup_status)
        self.assertEqual(dep["colon_syntax_key_count"], 1)
        self.assertEqual(dep["malformed_line_classes"], {
            "export_prefix": 1,
            "invalid_key_syntax": 1,
            "lowercase_or_mixed_key": 1,
            "missing_equals": 1,
            "utf8_bom_prefix": 1,
            "yaml_colon_syntax": 1,
        })
        self.assertEqual(dep["malformed_compose_syntax_likely_count"], 4)

        ing = result["ingress_network"]
        self.assertTrue(ing["expected_ip_conflict"])
        self.assertEqual(ing["unexpected_container_count"], 1)
        self.assertEqual(ing["gateway"]["pools_mount_status"], "other_host_path_ro")
        self.assertEqual(ing["gateway"]["availability_mount_status"], "other_host_path_rw")
        self.assertEqual(ing["gateway"]["ready_flag_status"], "missing")
        self.assertEqual(ing["gateway"]["pool_file_status"], "dns_upstream_entry")
        self.assertEqual(ing["gateway"]["upstream_mode"], "pool_include_other")
        self.assertEqual(ing["gateway"]["staging_proxy_mode"], "upstream_staging_api")
        self.assertEqual(ing["api_replicas"]["api_1"]["ingress_offset_status"], "dynamic_upper_half")
        self.assertTrue(ing["api_replicas"]["api_1"]["compose_labels_match"])
        self.assertEqual(ing["api_replicas"]["api_2"]["ingress_offset_status"], "other_lower_half")
        self.assertFalse(ing["api_replicas"]["api_2"]["compose_labels_match"])
        self.assertTrue(ing["app_db_conn_matches_live"]["api_1"]["matched_any"])
        self.assertEqual(ing["app_db_conn_matches_live"]["api_1"]["matched_count"], 1)
        self.assertTrue(ing["app_db_conn_matches_live"]["api_2"]["matched_any"])
        self.assertFalse(ing["app_db_conn_matches_live"]["worker"]["matched_any"])

        # 2. Pure helper edge cases: nginx upstream modes, pool contents, offsets, and stderr redaction.
        self.assertEqual(
            audit._classify_nginx_staging_config(
                "upstream staging_api { server legacy-dns:8080; } "
                "server { server_name api-staging.example.invalid; location / { proxy_pass http://staging_api; } }"
            ),
            ("dns_upstream", "upstream_staging_api"),
        )
        self.assertEqual(
            audit._classify_nginx_staging_config(
                "upstream staging_api { server 192.0.2.9:8080; } "
                "server { server_name api-staging.example.invalid; location / { proxy_pass http://192.0.2.9:8080; } }"
            ),
            ("static_ip_upstream", "direct_ip"),
        )
        self.assertEqual(
            audit._classify_nginx_staging_config("server { server_name other.example.invalid; }"),
            ("missing_upstream", "missing"),
        )
        self.assertEqual(
            audit._classify_pool_contents("server 127.0.0.1:1;\n", ("192.0.2.3", "192.0.2.4"))[0],
            "placeholder_closed",
        )
        net = audit.ipaddress.ip_network("192.0.2.0/28")
        upper = list(net.subnets())[1]
        self.assertEqual(audit._classify_ingress_offset("192.0.2.3", "192.0.2.3", net, upper), "expected_offset")
        self.assertEqual(audit._classify_ingress_offset("192.0.2.9", "192.0.2.3", net, upper), "dynamic_upper_half")
        self.assertEqual(audit._classify_ingress_offset("192.0.2.5", "192.0.2.3", net, upper), "other_lower_half")
        self.assertEqual(audit._classify_ingress_offset("198.51.100.5", "192.0.2.3", net, upper), "outside_subnet")
        self.assertEqual(audit._classify_ingress_offset("", "192.0.2.3", net, upper), "unattached")

        # 3. Quoted-empty detection vs quoted spaces + valid KEY: value end-to-end through collect().
        q_env = valid_env_text(SMTP_HOST='""', ALLOWED_ORIGIN="''", R2_BUCKET='"   "')
        (self.base / "deploy" / ".env.staging").write_text(q_env, encoding="utf-8")
        q_report, _ = audit._audit_deploy_env(self.base)
        self.assertEqual(q_report["status"], "incomplete")
        self.assertEqual(q_report["empty_required_keys"], ["ALLOWED_ORIGIN", "SMTP_HOST"])
        self.assertNotIn("R2_BUCKET", q_report["empty_required_keys"])

        # Valid uppercase KEY: value (including '=' in connection string and URL ':') works end-to-end.
        colon_lines = []
        for ln in valid_env_text().splitlines():
            if ln.startswith("SMTP_HOST="):
                colon_lines.append("SMTP_HOST: smtp.example.invalid")
            elif ln.startswith("ALLOWED_ORIGIN="):
                colon_lines.append("ALLOWED_ORIGIN: https://staging.example.invalid")
            elif ln.startswith("APP_DATABASE_CONNECTION_STRING="):
                colon_lines.append("APP_DATABASE_CONNECTION_STRING: fixture-val-app_database_connection_string")
            elif ln.startswith("MIGRATOR_DATABASE_CONNECTION_STRING="):
                colon_lines.append(
                    "MIGRATOR_DATABASE_CONNECTION_STRING: "
                    "Host=postgres;Port=5432;Database=servicedesk;"
                    "Username=servicedesk_migrator;Password=fixture-mig-pw-0000"
                )
            else:
                colon_lines.append(ln)
        (self.base / "deploy" / ".env.staging").write_text("\n".join(colon_lines) + "\n", encoding="utf-8")
        self.pool_file.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")
        self.ingress_result = self.ok(valid_ingress_json())
        self.gateway_ready_flag_result = self.ok("PRESENT")
        self.gateway_pool_result = self.ok("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;")
        default_conf_for_colon = (ROOT / "nginx" / "conf.d" / "default.conf").read_text(encoding="utf-8")
        self.gateway_nginx_result = self.ok("http {\n" + default_conf_for_colon + "\n}\n")
        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": audit.GATEWAY_POOLS_HOST_DIR, "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR, "RW": False},
            ],
        }]))
        self.api_1_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-1"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.3"}}},
        }]))
        self.api_2_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-2"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}},
        }]))
        self.worker_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {"Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"]},
        }]))
        colon_res = self.collect()
        self.assertEqual(colon_res["deploy_env"]["status"], "ok")
        self.assertEqual(colon_res["deploy_env"]["malformed_line_count"], 0)
        self.assertEqual(colon_res["deploy_env"]["colon_syntax_key_count"], 4)
        self.assertEqual(colon_res["deploy_env"]["missing_required_keys"], [])
        self.assertEqual(colon_res["deploy_env"]["empty_required_keys"], [])
        self.assertTrue(colon_res["migrator_connection"]["identity_verified"])
        self.assertEqual(colon_res["status"], "complete")
        self.assertEqual(colon_res["readiness_status"], "ready")

        # Colon quoted-empty / blank / invalid dash key / duplicate mixed '=' and ':'.
        colon_edge = [
            ln for ln in valid_env_text().splitlines()
            if not ln.startswith(("SMTP_HOST=", "ALLOWED_ORIGIN=", "R2_BUCKET=", "R2_ENDPOINT="))
        ] + [
            'SMTP_HOST: ""',
            "ALLOWED_ORIGIN: ''",
            "R2_BUCKET:",
            'R2_ENDPOINT: "   "',
            "API_1_IPV4: 192.0.2.9",
            "BAD-DASH: dummy-0000",
        ]
        (self.base / "deploy" / ".env.staging").write_text("\n".join(colon_edge) + "\n", encoding="utf-8")
        edge_res = self.collect()
        self.assertEqual(edge_res["deploy_env"]["status"], "ambiguous")
        self.assertEqual(edge_res["deploy_env"]["empty_required_keys"], ["ALLOWED_ORIGIN", "R2_BUCKET", "SMTP_HOST"])
        self.assertNotIn("R2_ENDPOINT", edge_res["deploy_env"]["empty_required_keys"])
        self.assertEqual(edge_res["deploy_env"]["duplicate_keys"], ["API_1_IPV4"])
        self.assertFalse(edge_res["deploy_env"]["duplicate_key_status"]["API_1_IPV4"]["all_identical"])
        self.assertEqual(edge_res["deploy_env"]["malformed_line_count"], 1)
        self.assertEqual(edge_res["deploy_env"]["malformed_line_classes"], {"invalid_key_syntax": 1})
        self.assertEqual(edge_res["readiness_status"], "not_ready")
        self.assertNotIn("192.0.2.", json.dumps(edge_res))

        # 4. Real repo NGINX config (standalone and wrapped in http {} like real nginx -T).
        default_conf = (ROOT / "nginx" / "conf.d" / "default.conf").read_text(encoding="utf-8")
        self.assertEqual(
            audit._classify_nginx_staging_config(default_conf),
            ("pool_include_contract", "upstream_staging_api"),
        )
        wrapped_nginx_t = (
            "# configuration file /etc/nginx/nginx.conf:\n"
            "http {\n"
            "# configuration file /etc/nginx/conf.d/default.conf:\n"
            + default_conf
            + "\n}\n"
        )
        self.assertEqual(
            audit._classify_nginx_staging_config(wrapped_nginx_t),
            ("pool_include_contract", "upstream_staging_api"),
        )
        # Wrong upstream alias mapping (api-staging pointing to production_api).
        head, sep, tail = default_conf.partition("server_name api-staging.")
        self.assertTrue(sep)
        wrong_map_conf = head + sep + tail.replace(
            "proxy_pass http://staging_api;", "proxy_pass http://production_api;", 1
        )
        self.assertEqual(
            audit._classify_nginx_staging_config(wrong_map_conf),
            ("pool_include_contract", "wrong_upstream_alias"),
        )
        # Other pool include.
        self.assertEqual(
            audit._classify_nginx_staging_config(
                "http { upstream staging_api { include /etc/other/staging.inc; } "
                "server { server_name api-staging.example.invalid; location / { if ($a) { return 503; } proxy_pass http://staging_api; } } }"
            ),
            ("pool_include_other", "upstream_staging_api"),
        )

        # 5. Readiness fails closed on any broken gateway mount/upstream/proxy/flag/pool or API label.
        self.pool_file.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")
        (self.base / "deploy" / ".env.staging").write_text(valid_env_text(), encoding="utf-8")
        self.ingress_result = self.ok(valid_ingress_json())
        self.gateway_ready_flag_result = self.ok("PRESENT")
        self.gateway_pool_result = self.ok("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;")
        self.gateway_nginx_result = self.ok(wrapped_nginx_t)
        self.api_1_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-1"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.3"}}},
        }]))
        self.api_2_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-2"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}},
        }]))
        self.worker_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {"Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"]},
        }]))
        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": audit.GATEWAY_POOLS_HOST_DIR, "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR, "RW": False},
            ],
        }]))
        baseline_ok = self.collect()
        self.assertEqual(baseline_ok["status"], "complete")
        self.assertEqual(baseline_ok["readiness_status"], "ready")
        self.assertTrue(baseline_ok["ingress_network"]["gateway_contract_ok"])
        self.assertTrue(baseline_ok["ingress_network"]["api_replicas_contract_ok"])

        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": "/opt/wrong-pools", "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR, "RW": False},
            ],
        }]))
        bad_mount = self.collect()
        self.assertFalse(bad_mount["ingress_network"]["gateway_contract_ok"])
        self.assertEqual(bad_mount["ingress_network"]["status"], "mismatch")
        self.assertEqual(bad_mount["readiness_status"], "not_ready")
        self.assertNotIn("/opt/wrong-pools", json.dumps(bad_mount))

        # Restore mount, break upstream (wrong proxy mapping).
        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": audit.GATEWAY_POOLS_HOST_DIR, "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR, "RW": False},
            ],
        }]))
        self.gateway_nginx_result = self.ok(wrong_map_conf)
        bad_proxy = self.collect()
        self.assertFalse(bad_proxy["ingress_network"]["gateway_contract_ok"])
        self.assertEqual(bad_proxy["ingress_network"]["gateway"]["staging_proxy_mode"], "wrong_upstream_alias")
        self.assertEqual(bad_proxy["readiness_status"], "not_ready")

        # Unavailable nginx -T marks evidence partial and readiness not_ready.
        self.gateway_nginx_result = self.failed("nginx: stderr-marker-0000")
        err_res = self.collect()
        self.assertEqual(err_res["ingress_network"]["gateway"]["upstream_mode"], "unavailable")
        self.assertEqual(err_res["ingress_network"]["evidence_status"], "partial")
        self.assertEqual(err_res["status"], "partial")
        self.assertEqual(err_res["readiness_status"], "not_ready")
        self.assertNotIn("stderr-marker-0000", json.dumps(err_res))

        # 6. Top-level evidence_status distinguishes inspect failure (partial) vs valid read mismatch (complete).
        self.gateway_nginx_result = self.ok(wrapped_nginx_t)
        self.api_1_inspect_result = self.failed("No such object: api-1-hidden")
        api1_err = self.collect()
        self.assertEqual(api1_err["ingress_network"]["evidence_status"], "partial")
        self.assertEqual(api1_err["evidence_status"], "partial")
        self.assertEqual(api1_err["status"], "partial")
        self.assertEqual(api1_err["readiness_status"], "not_ready")
        self.assertNotIn("api-1-hidden", json.dumps(api1_err))

        # Restore api-1, fail api-2 inspect -> also partial.
        self.api_1_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-1"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.3"}}},
        }]))
        self.api_2_inspect_result = self.failed("permission denied: api-2-hidden")
        api2_err = self.collect()
        self.assertEqual(api2_err["ingress_network"]["evidence_status"], "partial")
        self.assertEqual(api2_err["evidence_status"], "partial")
        self.assertEqual(api2_err["status"], "partial")
        self.assertEqual(api2_err["readiness_status"], "not_ready")
        self.assertNotIn("api-2-hidden", json.dumps(api2_err))

        # Valid api-2 read with wrong Compose label -> evidence complete, status mismatch, readiness not_ready.
        self.api_2_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "other-project", "com.docker.compose.service": "api-2"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}},
        }]))
        api2_mismatch = self.collect()
        self.assertEqual(api2_mismatch["ingress_network"]["evidence_status"], "complete")
        self.assertEqual(api2_mismatch["ingress_network"]["status"], "mismatch")
        self.assertEqual(api2_mismatch["evidence_status"], "complete")
        self.assertEqual(api2_mismatch["status"], "complete")
        self.assertEqual(api2_mismatch["readiness_status"], "not_ready")

        # Worker inspect failure -> partial and not_ready.
        self.api_2_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Config": {
                "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-2"},
                "Env": ["Database__ConnectionString=fixture-val-app_database_connection_string"],
            },
            "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}},
        }]))
        self.worker_inspect_result = self.failed("No such object: worker-hidden")
        worker_err = self.collect()
        self.assertEqual(worker_err["ingress_network"]["evidence_status"], "partial")
        self.assertEqual(worker_err["evidence_status"], "partial")
        self.assertEqual(worker_err["status"], "partial")
        self.assertEqual(worker_err["readiness_status"], "not_ready")
        self.assertNotIn("worker-hidden", json.dumps(worker_err))

        # Confirm no write or reload command was ever issued.
        for argv, _ in self.commands:
            self.assertNotIn("reload", argv)
            self.assertNotIn("restart", argv)
            self.assertNotIn("up", argv)
            self.assertNotIn("rm", argv)

    def test_shared_app_conn_candidate_and_safe_migrator_candidate_verification(self):
        # 1. Unique shared APP candidate across api-1, api-2, worker (even while env stays ambiguous).
        app_good = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_app;Password=dummy-app-a"
        app_stale = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_app;Password=dummy-app-b"
        mig_good = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=dummy-mig-ok"
        mig_bad_pw = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=dummy-mig-old"
        mig_evil_host = "Host=untrusted.invalid;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=dummy-mig-x"
        mig_bad_port = "Host=postgres;Port=5433;Database=servicedesk;Username=servicedesk_migrator;Password=dummy-mig-p"
        mig_wrong_db = "Host=postgres;Port=5432;Database=other_db;Username=servicedesk_migrator;Password=dummy-mig-d"
        mig_shell_pw = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=p$(id)"

        base_lines = [
            ln for ln in valid_env_text().splitlines()
            if not ln.startswith(("APP_DATABASE_CONNECTION_STRING=", "MIGRATOR_DATABASE_CONNECTION_STRING="))
        ]
        self.pool_file.write_text("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;\n", encoding="utf-8")
        default_conf = (ROOT / "nginx" / "conf.d" / "default.conf").read_text(encoding="utf-8")
        self.gateway_nginx_result = self.ok("http {\n" + default_conf + "\n}\n")
        self.gateway_ready_flag_result = self.ok("PRESENT")
        self.gateway_pool_result = self.ok("server 192.0.2.3:8080;\nserver 192.0.2.4:8080;")
        self.gateway_inspect_result = self.ok(json.dumps([{
            "State": {"Status": "running"},
            "Mounts": [
                {"Destination": "/etc/nginx/pools", "Source": audit.GATEWAY_POOLS_HOST_DIR, "RW": False},
                {"Destination": "/etc/nginx/availability", "Source": audit.GATEWAY_AVAILABILITY_HOST_DIR, "RW": False},
            ],
        }]))

        def set_container_conns(c1, c2, cw):
            self.api_1_inspect_result = self.ok(json.dumps([{
                "State": {"Status": "running"},
                "Config": {
                    "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-1"},
                    "Env": [f"Database__ConnectionString={c1}"],
                },
                "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.3"}}},
            }]))
            self.api_2_inspect_result = self.ok(json.dumps([{
                "State": {"Status": "running"},
                "Config": {
                    "Labels": {"com.docker.compose.project": "supportflow-staging", "com.docker.compose.service": "api-2"},
                    "Env": [f"Database__ConnectionString={c2}"],
                },
                "NetworkSettings": {"Networks": {audit.INGRESS_NETWORK: {"IPAddress": "192.0.2.4"}}},
            }]))
            self.worker_inspect_result = self.ok(json.dumps([{
                "State": {"Status": "running"},
                "Config": {"Env": [f"Database__ConnectionString={cw}"]},
            }]))

        (self.base / "deploy" / ".env.staging").write_text(
            "\n".join(base_lines + [
                f"APP_DATABASE_CONNECTION_STRING={app_stale}",
                f"APP_DATABASE_CONNECTION_STRING={app_good}",
                f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_bad_pw}",
                f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_good}",
            ]) + "\n",
            encoding="utf-8",
        )
        set_container_conns(app_good, app_good, app_good)

        cand_calls = []

        def cand_runner(argv, **kwargs):
            if argv and argv[0] == "docker" and "exec" in argv and "CAND_IDENTITY|" in argv[-1]:
                cand_calls.append((argv, kwargs.get("input", "")))
                pw = kwargs.get("input", "").strip()
                self.assertIn("BEGIN TRANSACTION READ ONLY;", argv[-1])
                self.assertIn("SET LOCAL statement_timeout = '3s';", argv[-1])
                self.assertIn("ROLLBACK;", argv[-1])
                self.assertNotIn(pw, " ".join(argv))
                if pw == "dummy-mig-ok":
                    return subprocess.CompletedProcess(
                        argv, 0,
                        "CAND_IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1\n",
                        "",
                    )
                return subprocess.CompletedProcess(
                    argv, 2, "", "psql: error: FATAL: 28P01: password authentication failed secret-stderr-marker\n"
                )
            return self.runner(argv, **kwargs)

        res = audit.collect(self.base, cand_runner, pool_file=self.pool_file)
        shared = res["ingress_network"]["app_db_conn_shared_match"]
        self.assertEqual(shared["status"], "unique_shared_match")
        self.assertTrue(shared["all_three_containers_checked"])
        self.assertTrue(shared["all_three_matched_same_candidate"])
        self.assertTrue(shared["unique_occurrence_match"])
        self.assertEqual(shared["shared_occurrence_match_count"], 1)
        self.assertEqual(shared["shared_distinct_value_match_count"], 1)

        # Env conflict MUST NOT probe any migrator candidate; only classify in memory and block readiness.
        self.assertEqual(cand_calls, [])
        self.assertEqual(res["deploy_env"]["status"], "ambiguous")
        self.assertEqual(res["migrator_connection"]["status"], "ambiguous_connection_string")
        self.assertFalse(res["migrator_connection"]["identity_verified"])
        self.assertEqual(res["migrator_connection"]["evidence_status"], "complete")
        self.assertNotIn("candidate_verification", res["migrator_connection"])
        self.assertEqual(
            res["migrator_connection"]["duplicate_classification"],
            {
                "all_passwords_identical": False,
                "non_auth_options_differ": False,
                "duplicate_diff_class": "different_passwords",
            },
        )
        self.assertEqual(res["readiness_status"], "not_ready")

        serialized = json.dumps(res)
        for forbidden in (
            "dummy-app-a", "dummy-app-b", "dummy-mig-ok", "dummy-mig-old",
            "secret-stderr-marker", "192.0.2.", "servicedesk_migrator",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertNotIn("index", json.dumps(shared).lower())
        self.assertNotIn("index", json.dumps(res["migrator_connection"]).lower())
        self.assertNotIn("hash", json.dumps(shared).lower())
        self.assertNotIn("hash", json.dumps(res["migrator_connection"]).lower())
        self.assertLessEqual(len(serialized.encode("utf-8")), audit.MAX_SSM_OUTPUT_BYTES)

        # 2. Split APP candidates across containers: per-container matched_count=1 but NO common candidate.
        set_container_conns(app_good, app_stale, app_good)
        split_res = audit.collect(self.base, cand_runner, pool_file=self.pool_file)
        self.assertEqual(split_res["ingress_network"]["app_db_conn_matches_live"]["api_1"]["matched_count"], 1)
        self.assertEqual(split_res["ingress_network"]["app_db_conn_matches_live"]["api_2"]["matched_count"], 1)
        self.assertEqual(split_res["ingress_network"]["app_db_conn_matches_live"]["worker"]["matched_count"], 1)
        split_shared = split_res["ingress_network"]["app_db_conn_shared_match"]
        self.assertEqual(split_shared["status"], "no_common_candidate")
        self.assertFalse(split_shared["all_three_matched_same_candidate"])
        self.assertFalse(split_shared["unique_occurrence_match"])
        self.assertEqual(split_shared["shared_occurrence_match_count"], 0)

        # 3. Identical duplicate APP values matching all 3.
        (self.base / "deploy" / ".env.staging").write_text(
            "\n".join(base_lines + [
                f"APP_DATABASE_CONNECTION_STRING={app_good}",
                f"APP_DATABASE_CONNECTION_STRING={app_good}",
                f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_good}",
            ]) + "\n",
            encoding="utf-8",
        )
        set_container_conns(app_good, app_good, app_good)
        dup_id_res = audit.collect(self.base, cand_runner, pool_file=self.pool_file)
        dup_shared = dup_id_res["ingress_network"]["app_db_conn_shared_match"]
        self.assertEqual(dup_shared["status"], "duplicate_identical_shared_match")
        self.assertTrue(dup_shared["all_three_matched_same_candidate"])
        self.assertFalse(dup_shared["unique_occurrence_match"])
        self.assertEqual(dup_shared["shared_occurrence_match_count"], 2)
        self.assertEqual(dup_shared["shared_distinct_value_match_count"], 1)

        # 4. Untrusted host, non-5432 port, wrong DB, and shell-metacharacter password are handled safely.
        attempted = []

        def strict_runner(argv, **kwargs):
            attempted.append((argv, kwargs.get("input", "")))
            pw = kwargs.get("input", "").strip()
            self.assertNotIn("untrusted.invalid", " ".join(argv))
            self.assertNotIn("other_db", " ".join(argv))
            self.assertNotIn("5433", " ".join(argv))
            self.assertNotIn("$(id)", " ".join(argv))
            self.assertIn("BEGIN TRANSACTION READ ONLY;", argv[-1])
            self.assertIn("ROLLBACK;", argv[-1])
            if pw == "p$(id)":
                return subprocess.CompletedProcess(argv, 2, "", "28P01 authentication failed")
            return subprocess.CompletedProcess(
                argv, 0,
                "CAND_IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|true|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1\n",
                "",
            )

        cv_neg, ev_neg = audit._verify_migrator_candidates(
            strict_runner,
            [mig_evil_host, mig_bad_port, mig_wrong_db, mig_shell_pw, mig_good],
            expected_database="servicedesk",
            env_values={"POSTGRES_DB": "servicedesk"},
        )
        self.assertEqual(ev_neg, "complete")
        self.assertEqual(len(attempted), 2)
        self.assertEqual(cv_neg["rejected_untrusted_host_count"], 2)
        self.assertEqual(cv_neg["rejected_mismatch_count"], 1)
        self.assertEqual(cv_neg["auth_failed_count"], 1)
        self.assertEqual(cv_neg["role_mismatch_count"], 1)
        self.assertEqual(cv_neg["verified_count"], 0)
        self.assertFalse(cv_neg["unique_verified"])
        self.assertEqual(cv_neg["status"], "none_verified")

        # 5. Multiple verified candidates fail uniqueness; execution error marks evidence partial.
        def multi_runner(argv, **kwargs):
            return subprocess.CompletedProcess(
                argv, 0,
                "CAND_IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1\n",
                "",
            )

        cv_multi, ev_multi = audit._verify_migrator_candidates(
            multi_runner, [mig_good, mig_bad_pw], expected_database="servicedesk"
        )
        self.assertEqual(ev_multi, "complete")
        self.assertEqual(cv_multi["status"], "multiple_verified")
        self.assertEqual(cv_multi["verified_count"], 2)
        self.assertFalse(cv_multi["unique_verified"])

        def err_runner(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 10)

        cv_err, ev_err = audit._verify_migrator_candidates(
            err_runner, [mig_good], expected_database="servicedesk"
        )
        self.assertEqual(ev_err, "partial")
        self.assertEqual(cv_err["execution_error_count"], 1)
        self.assertFalse(cv_err["unique_verified"])

        # 6. Duplicated POSTGRES_DB blocks candidate verification completely.
        zero_calls = []
        cv_pgdb, ev_pgdb = audit._verify_migrator_candidates(
            lambda argv, **kw: zero_calls.append(argv),
            [mig_good],
            expected_database="servicedesk",
            postgres_db_duplicated=True,
        )
        self.assertEqual(ev_pgdb, "complete")
        self.assertEqual(cv_pgdb["status"], "ambiguous_postgres_db")
        self.assertEqual(zero_calls, [])

        # 7. Backend 7d942217 role, PUBLIC & pg_default_acl contract: test every deviation individually.
        valid_fields = [
            "CAND_IDENTITY", "servicedesk_migrator", "servicedesk_migrator", "servicedesk",
            "true",   # 4: rolcanlogin
            "false",  # 5: rolsuper
            "false",  # 6: rolcreatedb
            "false",  # 7: rolcreaterole
            "false",  # 8: rolinherit
            "false",  # 9: rolreplication
            "false",  # 10: rolbypassrls
            "0",      # 11: pg_auth_members count
            "true",   # 12: public_owner
            "true",   # 13: db_connect
            "true",   # 14: db_temp
            "false",  # 15: db_create
            "true",   # 16: public_schema_create
            "true",   # 17: public_schema_usage
            "0",      # 18: PUBLIC direct DB ACL count
            "0",      # 19: PUBLIC schema public ACL count
            "0",      # 20: PUBLIC default ACL count (migrator in public)
            "4",      # 21: app default table privs (SELECT/INSERT/UPDATE/DELETE)
            "2",      # 22: app default sequence privs (USAGE/SELECT)
            "1",      # 23: app default function privs (EXECUTE)
        ]
        deviations = (
            (4, "false", "login_ok"),
            (5, "true", "no_super"),
            (6, "true", "no_createdb"),
            (7, "true", "no_createrole"),
            (8, "true", "no_inherit"),
            (9, "true", "no_replication"),
            (10, "true", "no_bypassrls"),
            (11, "1", "no_memberships"),
            (12, "false", "public_owner"),
            (13, "false", "db_connect"),
            (14, "false", "db_temp"),
            (15, "true", "no_db_create"),
            (16, "false", "public_schema_create"),
            (17, "false", "public_schema_usage"),
            (18, "1", "no_public_db_acl"),
            (19, "1", "no_public_schema_acl"),
            (20, "1", "default_acl_no_public"),
            (21, "3", "default_acl_tables_app_ok"),
            (22, "1", "default_acl_sequences_app_ok"),
            (23, "0", "default_acl_functions_app_ok"),
        )
        for idx, bad_val, attr_key in deviations:
            bad_fields = list(valid_fields)
            bad_fields[idx] = bad_val
            bad_line = "|".join(bad_fields) + "\n"
            cv_dev, ev_dev = audit._verify_migrator_candidates(
                lambda argv, line=bad_line, **kw: subprocess.CompletedProcess(argv, 0, line, ""),
                [mig_good],
                expected_database="servicedesk",
            )
            self.assertEqual(ev_dev, "complete", attr_key)
            self.assertEqual(cv_dev["role_mismatch_count"], 1, attr_key)
            self.assertEqual(cv_dev["verified_count"], 0, attr_key)
            self.assertFalse(cv_dev["unique_verified"], attr_key)

            single_line = bad_line.replace("CAND_IDENTITY|", "IDENTITY|", 1)
            single_res = audit._audit_migrator_connection(
                lambda argv, line=single_line, **kw: subprocess.CompletedProcess(argv, 0, line, ""),
                {"MIGRATOR_DATABASE_CONNECTION_STRING": mig_good, "POSTGRES_DB": "servicedesk"},
                expected_database="servicedesk",
            )
            self.assertFalse(single_res["identity_verified"], attr_key)
            self.assertFalse(single_res["role_contract_ok"], attr_key)
            self.assertFalse(single_res["role_contract"][attr_key], attr_key)
            self.assertEqual(single_res["status"], "role_contract_mismatch", attr_key)
            self.assertNotIn("dummy-mig-ok", json.dumps(single_res))

        # Missing / malformed metadata must be distinguished from contract mismatch.
        for bad_meta in (
            "IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|false\n",
            "IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|maybe|false|false|false|false|false|false|0|true|true|true|false|true|true|0|0|0|4|2|1\n",
            "IDENTITY|servicedesk_migrator|servicedesk_migrator|servicedesk|true|false|false|false|false|false|false|x|true|true|true|false|true|true|0|0|0|4|2|1\n",
        ):
            bad_single = audit._audit_migrator_connection(
                lambda argv, line=bad_meta, **kw: subprocess.CompletedProcess(argv, 0, line, ""),
                {"MIGRATOR_DATABASE_CONNECTION_STRING": mig_good, "POSTGRES_DB": "servicedesk"},
                expected_database="servicedesk",
            )
            self.assertEqual(bad_single["status"], "invalid_identity_metadata")
            self.assertEqual(bad_single["evidence_status"], "failed")
            self.assertFalse(bad_single["identity_verified"])

            bad_cand = bad_meta.replace("IDENTITY|", "CAND_IDENTITY|", 1)
            cv_bad, ev_bad = audit._verify_migrator_candidates(
                lambda argv, line=bad_cand, **kw: subprocess.CompletedProcess(argv, 0, line, ""),
                [mig_good],
                expected_database="servicedesk",
            )
            self.assertEqual(ev_bad, "partial")
            self.assertEqual(cv_bad["execution_error_count"], 1)
            self.assertEqual(cv_bad["role_mismatch_count"], 0)
            self.assertFalse(cv_bad["unique_verified"])

        # 8. Missing env or inspect failure yields appropriate shared match status.
        self.worker_inspect_result = self.failed("No such object: hidden-worker")
        unavail_res = audit.collect(self.base, cand_runner, pool_file=self.pool_file)
        self.assertEqual(unavail_res["ingress_network"]["app_db_conn_shared_match"]["status"], "unavailable")
        self.assertFalse(unavail_res["ingress_network"]["app_db_conn_shared_match"]["all_three_containers_checked"])

    def test_ssm_audit_parameters_compressed_verified_and_error_classification_safe(self):
        script_bytes = (ROOT / "scripts" / "audit_staging_backend_readonly.py").read_bytes()
        params_json, metrics = audit.build_ssm_audit_parameters(script_bytes)
        self.assertEqual(metrics["raw_bytes"], len(script_bytes))
        self.assertLess(metrics["parameters_json_bytes"], audit.MAX_SSM_PARAMETERS_BYTES)
        self.assertLess(metrics["parameters_json_bytes"], 102400)
        parsed = json.loads(params_json)
        self.assertEqual(list(parsed.keys()), ["commands"])
        self.assertEqual(len(parsed["commands"]), 1)
        cmd = parsed["commands"][0]
        self.assertTrue(cmd.startswith("python3 -E -s -c '"))

        # Extract the Python snippet passed to -c and run it against a tiny benign payload to verify SHA-256 + exec.
        marker = "OK_PAYLOAD_42"
        mini_payload = f"if __name__ == '__main__':\n    print('{marker}')\n".encode("utf-8")
        mini_json, _ = audit.build_ssm_audit_parameters(mini_payload)
        mini_cmd = json.loads(mini_json)["commands"][0]
        py_code = mini_cmd.split("python3 -E -s -c '", 1)[1][:-1]
        ok_proc = subprocess.run([sys.executable, "-E", "-s", "-c", py_code], capture_output=True, text=True, check=False)
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        self.assertEqual(ok_proc.stdout.strip(), marker)

        # Tampered digest MUST abort without executing payload.
        import hashlib
        tampered = py_code.replace(hashlib.sha256(mini_payload).hexdigest(), "0" * 64)
        bad_proc = subprocess.run([sys.executable, "-E", "-s", "-c", tampered], capture_output=True, text=True, check=False)
        self.assertNotEqual(bad_proc.returncode, 0)
        self.assertNotIn(marker, bad_proc.stdout)

        # Oversized payload fails closed before calling aws ssm send-command.
        with self.assertRaisesRegex(ValueError, "ssm_parameters_exceed_safe_limit"):
            audit.build_ssm_audit_parameters(script_bytes, max_parameters_bytes=1024)

        # Error classification returns fixed safe enums only, never raw stderr/ARNs/IDs/IPs.
        for raw_err, expected_class in (
            ("An error occurred (MaxDocumentSizeExceeded): exceeds the 100KB limit i-0123456789abcdef0", "max_document_size_exceeded"),
            ("ValidationException: Parameter validation failed arn:aws:ssm:ap-southeast-2:123456789012", "parameter_validation_error"),
            ("InvalidParameters: bad input 192.0.2.1", "invalid_parameters"),
            ("AccessDeniedException: secret-marker", "access_denied"),
            ("ThrottlingException: Rate exceeded", "throttled"),
            ("InvalidInstanceId: i-0123456789abcdef0", "invalid_instance"),
            ("aws: command not found", "cli_unavailable"),
            ("weird unknown detail secret-marker", "unknown_send_error"),
        ):
            classified = audit.classify_ssm_send_error(raw_err)
            self.assertEqual(classified, expected_class)
            for forbidden in ("i-0123456789abcdef0", "arn:aws:", "192.0.2.", "secret-marker"):
                self.assertNotIn(forbidden, classified)

        workflow = (ROOT / ".github" / "workflows" / "ec2-deep-audit.yml").read_text(encoding="utf-8")
        self.assertIn('--parameters "file://$PARAMS_FILE"', workflow)
        self.assertIn("build_ssm_audit_parameters", workflow)
        self.assertIn("classify_ssm_send_error", workflow)
        self.assertIn('--output text 2>"$SEND_ERROR_FILE"', workflow) if '--output text 2>"$SEND_ERROR_FILE"' in workflow else self.assertIn('2>"$SEND_ERROR_FILE"', workflow)
        self.assertNotIn('--output text 2>/dev/null', workflow.split("send-command", 1)[1])

    def test_app_role_contract_and_in_memory_duplicate_dsn_diff_classification(self):
        imm = immutable_unaccent_line()
        mig = migrator_role_line()
        tables = target_tables_line()
        migs = f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\nMIGRATIONS|{full_migrations_json()}"

        def parse_with_app(app_line, hist_line=None):
            hist = history_acl_line() if hist_line is None else hist_line
            return audit._parse_database_output(
                f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
                f"{imm}\n{mig}\n{app_line}\n{hist}\n{tables}\n{migs}"
            )

        ok_db = parse_with_app(app_role_line())
        self.assertEqual(ok_db["evidence_status"], "complete")
        self.assertTrue(ok_db["app_role_ready"])
        self.assertEqual(ok_db["readiness_status"], "ready")

        # Every single attribute, membership, DB/schema privilege, and object-privilege violation fails closed.
        bool_failures = (
            "exists", "login_ok", "no_super", "no_createdb", "no_createrole",
            "no_inherit", "no_replication", "no_bypassrls", "no_memberships",
            "db_connect", "no_db_create", "no_db_temp", "public_schema_usage",
            "no_public_schema_create", "history_table_isolated",
        )
        for field in bool_failures:
            hist_line = (
                history_acl_line(app_select=True, direct_app_select=True)
                if field == "history_table_isolated"
                else None
            )
            bad = parse_with_app(app_role_line(**{field: False}), hist_line=hist_line)
            self.assertEqual(bad["evidence_status"], "complete", field)
            self.assertFalse(bad["app_role_ready"], field)
            self.assertEqual(bad["readiness_status"], "not_ready", field)

        for count_field in (
            "missing_crud_table_count",
            "forbidden_table_priv_count",
            "missing_seq_priv_count",
            "forbidden_seq_update_count",
            "missing_fn_execute_count",
        ):
            bad = parse_with_app(app_role_line(**{count_field: 1}))
            self.assertEqual(bad["evidence_status"], "complete", count_field)
            self.assertFalse(bad["app_role_ready"], count_field)
            self.assertEqual(bad["readiness_status"], "not_ready", count_field)

        # In pre_init (object_privileges_checked=False), object counts are not required.
        pre_init = audit._parse_database_output(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
            f"{imm}\n{mig}\n{app_role_line(object_privileges_checked=False, history_table_isolated=True)}\n"
            f"{target_tables_line(all_exists=False)}\nMIGRATIONS|TABLE_MISSING"
        )
        self.assertTrue(pre_init["app_role_ready"])
        self.assertEqual(pre_init["readiness_status"], "not_ready")

        # Missing or malformed APP_ROLE line is distinguished as failed evidence, not mismatch.
        missing_app = audit._parse_database_output(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n{imm}\n{mig}\n{tables}\n{migs}"
        )
        self.assertEqual(missing_app["evidence_status"], "failed")
        self.assertEqual(missing_app["status"], "invalid_database_metadata")
        bad_app_type = parse_with_app(app_role_line(missing_crud_table_count="0"))
        self.assertEqual(bad_app_type["evidence_status"], "failed")

        # Pure in-memory duplicate DSN diff classification (zero probes, zero values/indices/hashes leaked).
        dsn_cases = (
            (
                ['"Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a"',
                 "'Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a'"],
                "identical_unquoted", True, False,
            ),
            (
                ["Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a;Timeout=30",
                 "Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a;Timeout=60"],
                "same_password_different_options", True, True,
            ),
            (
                ["Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a",
                 "Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-b"],
                "different_passwords", False, False,
            ),
            (
                ["Host=postgres;Port=5432;Database=servicedesk;Username=u;Password=dummy-a",
                 "Server=postgres;Database=servicedesk;User ID=u;Port=5432;Password=dummy-a"],
                "same_credentials_formatting_only", True, False,
            ),
            (
                ["Host=postgres;Password=dummy-a;Pwd=dummy-b",
                 "Host=postgres;Password=dummy-a"],
                "unparseable_candidate", None, None,
            ),
        )
        for items, exp_class, exp_pw_same, exp_opt_diff in dsn_cases:
            summary = audit._classify_duplicate_dsn_in_memory(items)
            self.assertEqual(summary["duplicate_diff_class"], exp_class)
            self.assertEqual(summary["all_passwords_identical"], exp_pw_same)
            self.assertEqual(summary["non_auth_options_differ"], exp_opt_diff)
            serialized = json.dumps(summary)
            for forbidden in ("dummy-a", "dummy-b", "index", "hash", "servicedesk"):
                self.assertNotIn(forbidden, serialized.lower())

        # Verify compressed SSM payload & JSON output remain strictly within bounds.
        script_bytes = (ROOT / "scripts" / "audit_staging_backend_readonly.py").read_bytes()
        _, metrics = audit.build_ssm_audit_parameters(script_bytes)
        self.assertLess(metrics["parameters_json_bytes"], audit.MAX_SSM_PARAMETERS_BYTES)
        self.assertLessEqual(len(json.dumps(self.collect()).encode("utf-8")), audit.MAX_SSM_OUTPUT_BYTES)

    def test_collect_never_probes_migrator_on_duplicate_missing_or_invalid_dsn(self):
        base_lines = [
            ln for ln in valid_env_text().splitlines()
            if not ln.startswith("MIGRATOR_DATABASE_CONNECTION_STRING=")
        ]
        mig_a = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=probe-ban-a"
        mig_b = "Host=postgres;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=probe-ban-b"
        mig_opt = f"{mig_a};Timeout=45"

        cases = (
            (
                "duplicate_identical",
                [f'MIGRATOR_DATABASE_CONNECTION_STRING="{mig_a}"', f"MIGRATOR_DATABASE_CONNECTION_STRING='{mig_a}'"],
                "ambiguous_connection_string",
                "identical_unquoted",
            ),
            (
                "duplicate_different_passwords",
                [f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_a}", f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_b}"],
                "ambiguous_connection_string",
                "different_passwords",
            ),
            (
                "duplicate_same_password_different_options",
                [f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_a}", f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_opt}"],
                "ambiguous_connection_string",
                "same_password_different_options",
            ),
            (
                "duplicate_with_empty_occurrence",
                [f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_a}", "MIGRATOR_DATABASE_CONNECTION_STRING="],
                "ambiguous_connection_string",
                "unparseable_candidate",
            ),
            (
                "duplicate_with_invalid_occurrence",
                [f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_a}", "MIGRATOR_DATABASE_CONNECTION_STRING=not-a-dsn"],
                "ambiguous_connection_string",
                "unparseable_candidate",
            ),
            (
                "missing",
                [],
                "missing_connection_string",
                None,
            ),
            (
                "invalid_single",
                ["MIGRATOR_DATABASE_CONNECTION_STRING=not-a-dsn"],
                "invalid_connection_string",
                None,
            ),
            (
                "untrusted_host_single",
                ["MIGRATOR_DATABASE_CONNECTION_STRING=Host=evil.invalid;Port=5432;Database=servicedesk;Username=servicedesk_migrator;Password=probe-ban-a"],
                "unexpected_host",
                None,
            ),
        )

        env_path = self.base / "deploy" / ".env.staging"
        for name, mig_lines, expected_status, expected_diff_class in cases:
            with self.subTest(case=name):
                env_path.write_text("\n".join(base_lines + mig_lines) + "\n", encoding="utf-8")
                probe_calls = []

                def tracking_runner(argv, **kwargs):
                    joined = " ".join(argv)
                    if "PGPASSWORD" in joined or "CAND_IDENTITY|" in joined or "IDENTITY|" in joined:
                        probe_calls.append((argv, kwargs.get("input", "")))
                    return self.runner(argv, **kwargs)

                with unittest.mock.patch.object(
                    audit,
                    "_verify_migrator_candidates",
                    side_effect=AssertionError("_verify_migrator_candidates must not be called from collect"),
                ):
                    res = audit.collect(self.base, tracking_runner, pool_file=self.pool_file)

                self.assertEqual(probe_calls, [], name)
                mig_res = res["migrator_connection"]
                self.assertEqual(mig_res["status"], expected_status, name)
                self.assertFalse(mig_res["identity_verified"], name)
                self.assertEqual(res["readiness_status"], "not_ready", name)
                self.assertNotIn("candidate_verification", mig_res, name)
                if expected_diff_class is not None:
                    self.assertEqual(
                        mig_res["duplicate_classification"]["duplicate_diff_class"],
                        expected_diff_class,
                        name,
                    )
                    self.assertEqual(mig_res["evidence_status"], "complete", name)
                serialized = json.dumps(res)
                for forbidden in ("probe-ban-a", "probe-ban-b", "evil.invalid", "not-a-dsn"):
                    self.assertNotIn(forbidden, serialized, name)
                self.assertNotIn("index", json.dumps(mig_res).lower(), name)
                self.assertNotIn("hash", json.dumps(mig_res).lower(), name)

        # Unique valid MIGRATOR_DATABASE_CONNECTION_STRING still verifies identity once with expected role.
        env_path.write_text("\n".join(base_lines + [f"MIGRATOR_DATABASE_CONNECTION_STRING={mig_a}"]) + "\n", encoding="utf-8")
        unique_calls = []

        def unique_runner(argv, **kwargs):
            joined = " ".join(argv)
            if "PGPASSWORD" in joined or "IDENTITY|" in joined:
                unique_calls.append(argv)
            return self.runner(argv, **kwargs)

        ok_res = audit.collect(self.base, unique_runner, pool_file=self.pool_file)
        self.assertEqual(len(unique_calls), 1)
        self.assertEqual(ok_res["migrator_connection"]["status"], "ok")
        self.assertTrue(ok_res["migrator_connection"]["identity_verified"])
        self.assertEqual(ok_res["readiness_status"], "ready")

    def test_history_table_isolation_crud_flags_sources_and_partial_evidence(self):
        imm = immutable_unaccent_line()
        mig = migrator_role_line()
        tables = target_tables_line()
        migs = f"MIGRATION_COUNT|{len(audit.EXPECTED_MIGRATIONS)}\nMIGRATIONS|{full_migrations_json()}"

        def parse_case(app_line, hist_line=None):
            parts = [
                "AUDIT_DB|servicedesk",
                "VECTOR|0.8.1|public",
                "UNACCENT|1.1|public",
                imm,
                mig,
                app_line,
            ]
            if hist_line is not None:
                parts.append(hist_line)
            parts.extend([tables, migs])
            return audit._parse_database_output("\n".join(parts))

        clean = parse_case(app_role_line(), history_acl_line())
        self.assertEqual(clean["evidence_status"], "complete")
        self.assertTrue(clean["app_role_ready"])
        self.assertEqual(clean["history_table_isolation"]["grant_source"], "none")
        self.assertEqual(clean["history_table_isolation"]["evidence_status"], "complete")

        cases = (
            (
                "direct_app",
                app_role_line(history_table_isolated=False),
                history_acl_line(
                    app_select=True, app_update=True,
                    direct_app_select=True, direct_app_update=True,
                ),
                "direct_app",
                "complete",
            ),
            (
                "public_role",
                app_role_line(history_table_isolated=False),
                history_acl_line(
                    app_insert=True, app_delete=True,
                    public_insert=True, public_delete=True,
                ),
                "public_role",
                "complete",
            ),
            (
                "direct_app_and_public",
                app_role_line(history_table_isolated=False),
                history_acl_line(
                    app_select=True, app_delete=True,
                    direct_app_delete=True, public_select=True,
                ),
                "direct_app_and_public",
                "complete",
            ),
            (
                "unknown_inherited_source",
                app_role_line(history_table_isolated=False),
                history_acl_line(app_select=True),
                "unknown_or_other",
                "partial",
            ),
            (
                "owner_source_partial",
                app_role_line(history_table_isolated=False),
                history_acl_line(app_is_owner=True, app_select=True, direct_app_select=True),
                "unknown_or_other",
                "partial",
            ),
            (
                "acl_unreadable_partial",
                app_role_line(history_table_isolated=False),
                history_acl_line(acl_readable=False),
                "unknown_or_other",
                "partial",
            ),
            (
                "contradictory_flags_partial",
                app_role_line(history_table_isolated=False),
                history_acl_line(),
                "unknown_or_other",
                "partial",
            ),
            (
                "missing_history_acl_line_partial",
                app_role_line(history_table_isolated=False),
                None,
                "unknown_or_other",
                "partial",
            ),
        )
        for name, app_line, hist_line, exp_source, exp_ev in cases:
            with self.subTest(case=name):
                res = parse_case(app_line, hist_line)
                hi = res["history_table_isolation"]
                self.assertEqual(hi["grant_source"], exp_source, name)
                self.assertEqual(hi["evidence_status"], exp_ev, name)
                self.assertEqual(res["evidence_status"], exp_ev, name)
                self.assertFalse(res["app_role_ready"], name)
                self.assertEqual(res["readiness_status"], "not_ready", name)
                serialized = json.dumps(hi)
                for forbidden in ("servicedesk", "__efmigrationshistory", "relacl", "grantor", "grantee", "owner="):
                    self.assertNotIn(forbidden, serialized.lower(), name)

        # Pre-init without HISTORY_ACL| line stays complete with grant_source=not_checked.
        pre_init = audit._parse_database_output(
            f"AUDIT_DB|servicedesk\nVECTOR|0.8.1|public\nUNACCENT|1.1|public\n"
            f"{imm}\n{mig}\n{app_role_line(object_privileges_checked=False, history_table_isolated=True)}\n"
            f"{target_tables_line(all_exists=False)}\nMIGRATIONS|TABLE_MISSING"
        )
        self.assertEqual(pre_init["evidence_status"], "complete")
        self.assertEqual(pre_init["history_table_isolation"]["grant_source"], "not_checked")
        self.assertEqual(pre_init["history_table_isolation"]["evidence_status"], "complete")

        # Malformed HISTORY_ACL| is invalid metadata (failed evidence).
        for bad_hist in (
            "HISTORY_ACL|not-json",
            "HISTORY_ACL|{}",
            history_acl_line(app_select="true"),
        ):
            with self.subTest(bad_hist=bad_hist):
                bad = parse_case(app_role_line(), bad_hist)
                self.assertEqual(bad["status"], "invalid_database_metadata")
                self.assertEqual(bad["evidence_status"], "failed")


class StagingAiPreflightAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / ".deploy-state").mkdir()
        self.meminfo = self.base / "proc_meminfo"
        self.vmstat = self.base / "proc_vmstat"
        self.docker_dir = self.base / "docker_dir"
        self.docker_dir.mkdir()
        self.meminfo.write_text(
            "MemTotal:        16384000 kB\n"
            "MemAvailable:     8192000 kB\n"
            "SwapTotal:        2048000 kB\n"
            "SwapFree:         2048000 kB\n",
            encoding="utf-8",
        )
        self.vmstat.write_text("nr_free_pages 123\noom_kill 0\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _statvfs(free_mib, total_mib=50000):
        return SimpleNamespace(
            f_frsize=4096,
            f_bavail=(free_mib * 1024 * 1024) // 4096,
            f_blocks=(total_mib * 1024 * 1024) // 4096,
        )

    @staticmethod
    def _oom_runner(stdout="false|0\n", returncode=0, stderr="", raise_exc=None):
        def _run(argv, **kwargs):
            if raise_exc is not None:
                raise raise_exc
            return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

        return _run

    def _preflight(self, *, ai_status="ok", runner=None, free_mib=20000, docker_free_mib=20000):
        def _stat(path):
            if Path(path) == self.docker_dir:
                return self._statvfs(docker_free_mib)
            return self._statvfs(free_mib)

        return audit._audit_staging_ai_preflight(
            self.base,
            runner or self._oom_runner(),
            {"status": ai_status},
            proc_meminfo=self.meminfo,
            proc_vmstat=self.vmstat,
            docker_dir=self.docker_dir,
            statvfs_fn=_stat,
        )

    def test_pending_states_check_four_projects_without_reading_contents(self):
        prod_dir = self.base / ".deploy-state" / "production"
        prod_dir.mkdir()
        prod_pending = prod_dir / "pending.json"
        prod_pending.write_text("TOP_SECRET_PRODUCTION_PENDING", encoding="utf-8")
        (self.base / ".deploy-state" / "staging").mkdir()
        (self.base / ".deploy-state" / "staging-ai-runtime").mkdir()

        real_open = open
        real_os_open = audit.os.open
        opened = []

        def guarded_open(file, *args, **kwargs):
            opened.append(str(file))
            if "pending.json" in str(file):
                raise AssertionError("pending.json must never be opened")
            return real_open(file, *args, **kwargs)

        def guarded_os_open(path, *args, **kwargs):
            opened.append(str(path))
            if "pending.json" in str(path):
                raise AssertionError("pending.json must never be opened")
            return real_os_open(path, *args, **kwargs)

        with unittest.mock.patch("builtins.open", side_effect=guarded_open), unittest.mock.patch.object(
            audit.os, "open", side_effect=guarded_os_open
        ):
            states, summary = audit._audit_pending_states(self.base)

        self.assertEqual(
            states,
            {
                "staging": "absent",
                "production": "present",
                "production-ai-runtime": "absent",
                "staging-ai-runtime": "absent",
            },
        )
        self.assertEqual(summary, "blocked")
        self.assertFalse(any("pending.json" in item for item in opened))
        result = self._preflight()
        self.assertEqual(result["preflight_status"], "blocked")
        self.assertNotIn("TOP_SECRET_PRODUCTION_PENDING", json.dumps(result))

    def test_pending_states_permission_error_and_missing_root_and_symlink_are_safe(self):
        # Missing .deploy-state fails closed as unknown for all four projects.
        empty_base = self.base / "no-state-base"
        empty_base.mkdir()
        states, summary = audit._audit_pending_states(empty_base)
        self.assertEqual(states, {p: "unknown" for p in audit.DEPLOY_PROJECTS})
        self.assertEqual(summary, "unknown")

        # PermissionError on production/pending.json yields unknown (not absent).
        prod_dir = self.base / ".deploy-state" / "production"
        prod_dir.mkdir()
        real_lstat = audit.os.lstat

        def deny_prod_pending(path):
            if Path(path) == prod_dir / "pending.json":
                raise PermissionError("denied")
            return real_lstat(path)

        with unittest.mock.patch.object(audit.os, "lstat", side_effect=deny_prod_pending):
            states, summary = audit._audit_pending_states(self.base)
        self.assertEqual(states["production"], "unknown")
        self.assertEqual(summary, "unknown")

        # Symlink pending.json is reported present without following it.
        ai_dir = self.base / ".deploy-state" / "staging-ai-runtime"
        ai_dir.mkdir()
        target = self.base / "outside.txt"
        target.write_text("DO_NOT_READ_OUTSIDE", encoding="utf-8")
        try:
            (ai_dir / "pending.json").symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable on this platform")
        states, summary = audit._audit_pending_states(self.base)
        self.assertEqual(states["staging-ai-runtime"], "present")
        self.assertEqual(summary, "blocked")

    def test_pending_states_symlink_project_dir_is_unknown(self):
        real_dir = self.base / "real-prod"
        real_dir.mkdir()
        (real_dir / "pending.json").write_text("{}", encoding="utf-8")
        try:
            (self.base / ".deploy-state" / "production").symlink_to(real_dir)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable on this platform")
        states, summary = audit._audit_pending_states(self.base)
        self.assertEqual(states["production"], "unknown")
        self.assertEqual(summary, "unknown")

    def test_deploy_log_classification_enums_and_strict_redaction(self):
        log_path = self.base / audit.AI_FAILED_DEPLOY_LOG_REL
        self.assertEqual(audit._classify_failed_ai_deploy_log(self.base), "missing")
        log_path.parent.mkdir(parents=True)

        cases = [
            ("", "empty_log"),
            ("   \n\t ", "empty_log"),
            ("Cần đối soát project dùng chung", "pending_state_conflict"),
            ("Deployment lock wait exceeded 15 minutes", "lock_timeout"),
            ("write /var/lib/docker: no space left on device", "disk_space_exhausted"),
            ("container killed: out of memory (exit code 137)", "oom_killed"),
            ("error from registry: unauthorized: authentication required", "registry_auth_failed"),
            ("manifest unknown: manifest unknown", "registry_pull_failed"),
            ("AI network phải là internal bridge network", "network_isolation_failed"),
            ("Compose config failed (exit 1): required variable AI_IMAGE", "compose_config_failed"),
            ("Sai phiên bản cấu hình ngoài Git", "config_hash_mismatch"),
            ("Thiếu căn cứ tương thích hoặc sai baseline", "baseline_mismatch"),
            ("Stack chưa đồng nhất", "stack_unhealthy"),
            ("Gói lưu trữ đã đổi", "bundle_integrity_failed"),
            ("Sai embedding cache mount Staging", "container_unhealthy"),
            ("Staging AI Runtime smoke failed: AssertionError", "smoke_failed"),
            ("Sai ACK", "ack_failed"),
            ("CRITICAL: ROLLBACK FAILED", "rollback_failed"),
            ("ROLLBACK SUCCEEDED", "rollback_succeeded"),
            ("unrelated diagnostic line without known token", "unclassified"),
        ]
        secret = "SUPER_SECRET_TOKEN_1234567890"
        fake_ip = "203.0.113.42"
        fake_path = "/opt/supportflow-ai-infra/deploy/.env.staging"
        fake_email = "user@example.invalid"

        for content, expected in cases:
            with self.subTest(expected=expected):
                payload_text = (
                    content
                    if expected == "empty_log"
                    else f"token={secret} ip={fake_ip} path={fake_path} mail={fake_email}\n{content}\n"
                )
                log_path.write_text(payload_text, encoding="utf-8")
                label = audit._classify_failed_ai_deploy_log(self.base)
                self.assertEqual(label, expected)
                self.assertIn(label, audit.VALID_DEPLOY_LOG_CLASSES)
                serialized = json.dumps(self._preflight())
                for forbidden in (secret, fake_ip, fake_path, fake_email):
                    self.assertNotIn(forbidden, serialized)
                if content.strip():
                    self.assertNotIn(content.strip(), serialized)

    def test_deploy_log_oversized_and_symlink_handling(self):
        log_path = self.base / audit.AI_FAILED_DEPLOY_LOG_REL
        log_path.parent.mkdir(parents=True)

        # Oversized without known marker -> unclassified_truncated.
        log_path.write_bytes(b"x" * (audit.MAX_DEPLOY_LOG_BYTES + 2048))
        self.assertEqual(audit._classify_failed_ai_deploy_log(self.base), "unclassified_truncated")

        # Oversized with marker in tail -> classified accurately from tail.
        log_path.write_bytes(
            b"x" * (audit.MAX_DEPLOY_LOG_BYTES + 1024) + b"\nStack ch\xc6\xb0a \xc4\x91\xe1\xbb\x93ng nh\xe1\xba\xa5t\n"
        )
        self.assertEqual(audit._classify_failed_ai_deploy_log(self.base), "stack_unhealthy")

        # Symlink deploy.log -> unavailable (never followed).
        log_path.unlink()
        outside = self.base / "outside.log"
        outside.write_text("ROLLBACK SUCCEEDED", encoding="utf-8")
        try:
            log_path.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation is unavailable on this platform")
        self.assertEqual(audit._classify_failed_ai_deploy_log(self.base), "unavailable")

    def test_host_resources_ram_disk_oom_and_preflight_status(self):
        ready = self._preflight()
        self.assertEqual(ready["preflight_status"], "ready")
        self.assertEqual(ready["resources"]["ram_status"], "ok")
        self.assertEqual(ready["resources"]["disk_status"], "ok")
        self.assertEqual(ready["resources"]["oom_status"], "clear")
        self.assertIs(ready["resources"]["ai_container_oom_killed"], False)
        self.assertEqual(ready["resources"]["host_oom_kill_count"], 0)
        self.assertNotIn(str(self.docker_dir), json.dumps(ready))
        self.assertNotIn(str(self.base), json.dumps(ready))

        # Low RAM blocks.
        self.meminfo.write_text(
            "MemTotal: 4096000 kB\nMemAvailable: 1024000 kB\n", encoding="utf-8"
        )
        low_ram = self._preflight()
        self.assertEqual(low_ram["resources"]["ram_status"], "low")
        self.assertEqual(low_ram["preflight_status"], "blocked")

        # Warn RAM still allows ready (if everything else clear).
        self.meminfo.write_text(
            "MemTotal: 8192000 kB\nMemAvailable: 3072000 kB\n", encoding="utf-8"
        )
        warn_ram = self._preflight()
        self.assertEqual(warn_ram["resources"]["ram_status"], "warn")
        self.assertEqual(warn_ram["preflight_status"], "ready")

        # Low disk blocks.
        low_disk = self._preflight(free_mib=2000, docker_free_mib=20000)
        self.assertEqual(low_disk["resources"]["disk_status"], "low")
        self.assertEqual(low_disk["preflight_status"], "blocked")

        # Partial statvfs OSError fails closed to low when known disk is low, else unknown.
        def fail_docker_stat(path):
            if Path(path) == self.docker_dir:
                raise OSError("unavailable")
            return self._statvfs(1000)

        partial_low = audit._audit_host_resources(
            self.base,
            self._oom_runner(),
            proc_meminfo=self.meminfo,
            proc_vmstat=self.vmstat,
            docker_dir=self.docker_dir,
            statvfs_fn=fail_docker_stat,
        )
        self.assertEqual(partial_low["disk_status"], "low")

        # AI container OOMKilled true blocks.
        oom_true = self._preflight(runner=self._oom_runner("true|3\n"))
        self.assertIs(oom_true["resources"]["ai_container_oom_killed"], True)
        self.assertEqual(oom_true["resources"]["ai_container_restart_count"], 3)
        self.assertEqual(oom_true["resources"]["oom_status"], "detected")
        self.assertEqual(oom_true["preflight_status"], "blocked")

        # Host vmstat oom_kill > 0 marks oom_status detected.
        self.vmstat.write_text("oom_kill 2\n", encoding="utf-8")
        host_oom = self._preflight()
        self.assertEqual(host_oom["resources"]["host_oom_kill_count"], 2)
        self.assertEqual(host_oom["resources"]["oom_status"], "detected")

        # Malformed or timeout docker inspect yields unknown -> needs_review.
        bad_oom = self._preflight(runner=self._oom_runner("running|healthy|extra|fields\n"))
        self.assertEqual(bad_oom["resources"]["ai_container_oom_killed"], "unknown")
        self.assertEqual(bad_oom["preflight_status"], "needs_review")
        timeout_oom = self._preflight(
            runner=self._oom_runner(raise_exc=subprocess.TimeoutExpired(["docker"], 5))
        )
        self.assertEqual(timeout_oom["resources"]["ai_container_oom_killed"], "unknown")
        self.assertEqual(timeout_oom["preflight_status"], "needs_review")

    def test_is_valid_audit_output_enforces_preflight_schema_and_ssm_limits(self):
        preflight = self._preflight()
        payload = {
            "target": "staging",
            "status": "complete",
            "evidence_status": "complete",
            "readiness_status": "not_ready",
            "staging_ai_preflight": preflight,
        }
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        self.assertTrue(audit.is_valid_audit_output(serialized, "complete"))

        # Reject invalid pending state enum.
        bad = json.loads(serialized)
        bad["staging_ai_preflight"]["pending_states"]["production"] = "raw_content"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad), "complete"))

        # Reject unexpected extra key in preflight.
        bad = json.loads(serialized)
        bad["staging_ai_preflight"]["raw_log"] = "leaked"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad), "complete"))

        # Reject unknown deploy log class.
        bad = json.loads(serialized)
        bad["staging_ai_preflight"]["failed_run_52339991634_class"] = "arbitrary_text"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad), "complete"))

        # Reject missing project key.
        bad = json.loads(serialized)
        del bad["staging_ai_preflight"]["pending_states"]["production-ai-runtime"]
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad), "complete"))

        # Reject non-bool / non-unknown ai_container_oom_killed.
        bad = json.loads(serialized)
        bad["staging_ai_preflight"]["resources"]["ai_container_oom_killed"] = "yes"
        self.assertFalse(audit.is_valid_audit_output(json.dumps(bad), "complete"))

        # SSM compressed parameters payload must stay strictly under 96 KB limit.
        script_bytes = (ROOT / "scripts" / "audit_staging_backend_readonly.py").read_bytes()
        _, metrics = audit.build_ssm_audit_parameters(script_bytes)
        self.assertLess(metrics["parameters_json_bytes"], audit.MAX_SSM_PARAMETERS_BYTES)
        self.assertLess(len(serialized.encode("utf-8")), audit.MAX_SSM_OUTPUT_BYTES)


if __name__ == "__main__":
    unittest.main()
