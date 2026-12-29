import json

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_staging_backend_readonly as audit


class StagingReadOnlyAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        state_dir = self.base / ".deploy-state" / "staging-ai-runtime"
        state_dir.mkdir(parents=True)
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
        self.database_status_result = self.ok("running")
        self.db_result = self.ok(
            "VECTOR|0.8.0\n"
            "MIGRATION_COUNT|31\n"
            "MIGRATIONS|["
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"},'
            '{"migration_id":"20261226075240_AddKnowledgeIndexProfileHash","product_version":"10.0.16"},'
            '{"migration_id":"20261226132240_AddArticleVersionVisibility","product_version":"10.0.16"}]'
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
        if argv[:2] == ["docker", "volume"]:
            return self.volume_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.AI_CONTAINER:
            return self.ai_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.POSTGRES_CONTAINER:
            if argv[3] == "{{.State.Status}}":
                return self.database_status_result
            return self.mount_result
        if argv[:2] == ["docker", "inspect"]:
            return self.database_status_result
        if argv[:2] == ["docker", "exec"]:
            self.database_input = kwargs.get("input")
            return self.db_result
        self.fail(f"unexpected command: {argv!r}")

    def test_collects_only_expected_runtime_metadata_and_read_only_migration_history(self):
        result = audit.collect(self.base, self.runner)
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

        sql = self.database_input
        self.assertIn("BEGIN READ ONLY;", sql)
        self.assertIn("SET LOCAL statement_timeout = '3s';", sql)
        self.assertIn("pg_extension", sql)
        self.assertIn('__EFMigrationsHistory', sql)
        self.assertIn("ROLLBACK;", sql)
        self.assertNotRegex(
            sql,
            r"(?im)^\s*(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b",
        )
        self.assertNotIn("SELECT *", sql.upper())
        self.assertNotIn("FROM public.articles", sql)
        self.assertEqual(
            self.database_input.count("20261219080424_AddKnowledgeRagVectorIndex"),
            1,
        )

    def test_same_postgres_volume_must_be_read_write(self):
        self.mount_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|false;"
        )
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["postgres_volume"]["status"], "mount_read_only")
        self.assertEqual(result["postgres_volume"]["mount_status"], "mount_read_only")
        self.assertFalse(result["postgres_volume"]["mount_rw"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["readiness_status"], "not_ready")

    def test_missing_or_multiple_postgres_mounts_fail_closed(self):
        self.mount_result = self.ok("")
        missing = audit.collect(self.base, self.runner)
        self.assertEqual(
            missing["postgres_volume"]["mount_status"],
            "missing_or_invalid_mount",
        )
        self.assertEqual(missing["status"], "partial")

        self.mount_result = self.ok(
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true;"
            f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true;"
        )
        multiple = audit.collect(self.base, self.runner)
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
        self.db_result = self.ok(
            "VECTOR|NOT_INSTALLED\n"
            "MIGRATION_COUNT|31\n"
            'MIGRATIONS|[{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"}]'
        )
        result = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["query_status"], "ok")
        self.assertEqual(result["evidence_status"], "complete")
        self.assertEqual(result["readiness_status"], "not_ready")
        self.assertEqual(result["vector_status"], "not_installed")
        self.assertEqual(result["migration_history_status"], "missing_expected")
        self.assertEqual(
            set(result["missing_expected_migrations"]),
            set(audit.EXPECTED_MIGRATIONS[1:]),
        )
        self.assertEqual(len(result["migrations"]), 1)
        collected = audit.collect(self.base, self.runner)
        self.assertEqual(collected["status"], "complete")
        self.assertEqual(collected["readiness_status"], "not_ready")
        self.assertTrue(audit.is_valid_audit_output(json.dumps(collected), "complete"))

    def test_missing_table_empty_and_product_versions_do_not_conflate_readiness(self):
        self.db_result = self.ok("VECTOR|0.8.0\nMIGRATIONS|TABLE_MISSING")
        missing = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(missing["query_status"], "ok")
        self.assertEqual(missing["evidence_status"], "complete")
        self.assertEqual(missing["migration_history_status"], "table_missing")
        self.assertEqual(missing["missing_expected_migrations"], sorted(audit.EXPECTED_MIGRATIONS))
        self.assertEqual(missing["readiness_status"], "not_ready")

        self.db_result = self.ok(
            "VECTOR|0.8.0\nMIGRATION_COUNT|0\nMIGRATIONS|[]"
        )
        empty = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(empty["migration_history_status"], "empty")
        self.assertEqual(empty["missing_expected_migrations"], sorted(audit.EXPECTED_MIGRATIONS))
        self.assertEqual(empty["readiness_status"], "not_ready")

        self.db_result = self.ok(
            "VECTOR|0.8.0\nMIGRATION_COUNT|3\n"
            "MIGRATIONS|["
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"9.0.11"},'
            '{"migration_id":"20261226075240_AddKnowledgeIndexProfileHash","product_version":"10.0.15"},'
            '{"migration_id":"20261226132240_AddArticleVersionVisibility","product_version":"10.0.17"}]'
        )
        version_variants = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(version_variants["migration_history_status"], "complete")
        self.assertEqual(version_variants["missing_expected_migrations"], [])
        self.assertEqual(version_variants["product_versions"], ["10.0.15", "10.0.17", "9.0.11"])
        self.assertEqual(version_variants["readiness_status"], "ready")

        self.db_result = self.ok(
            "VECTOR|0.8.0\nMIGRATION_COUNT|3\n"
            'MIGRATIONS|[{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"9.0.11"}]'
        )
        partial = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(partial["migration_history_status"], "missing_expected")
        self.assertEqual(
            partial["missing_expected_migrations"],
            sorted(audit.EXPECTED_MIGRATIONS[1:]),
        )
        self.assertEqual(partial["readiness_status"], "not_ready")


    def test_database_parser_rejects_duplicate_conflicting_and_unexpected_rows(self):
        cases = (
            "VECTOR|0.8.0\nVECTOR|0.8.1\nMIGRATIONS|TABLE_MISSING",
            "VECTOR|0.8.0\nMIGRATION_COUNT|0\nMIGRATIONS|TABLE_MISSING",
            "VECTOR|0.8.0\nMIGRATION_COUNT|0\nMIGRATION_COUNT|3\nMIGRATIONS|[]",
            "VECTOR|0.8.0\nMIGRATIONS|TABLE_MISSING\nUNEXPECTED_NOISE",
            "VECTOR|0.8.0\nMIGRATION_COUNT|31\nMIGRATIONS|[]\nNOISE",
        )
        for output in cases:
            with self.subTest(output=output):
                self.assertEqual(
                    audit._parse_database_output(output)["status"],
                    "invalid_database_metadata",
                )

    def test_vector_prerelease_is_accepted_and_duplicate_migration_ids_are_rejected(self):
        result = audit._parse_database_output(
            "VECTOR|0.8.1-rc1+build.4\n"
            "MIGRATION_COUNT|3\n"
            "MIGRATIONS|["
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"},'
            '{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"10.0.16"}]'
        )
        self.assertEqual(result["status"], "invalid_database_metadata")
        accepted = audit._parse_database_output(
            "VECTOR|0.8.1-rc1+build.4\nMIGRATIONS|TABLE_MISSING"
        )
        self.assertEqual(accepted["vector_status"], "installed")
        self.assertEqual(accepted["status"], "ok")
        self.assertEqual(accepted["readiness_status"], "not_ready")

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
            any(argv[:2] == ["docker", "exec"] for argv, _ in self.commands[before:])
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
        self.assertIn("bash -c", workflow)
        self.assertIn("python3 -E -s -", workflow)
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


if __name__ == "__main__":
    unittest.main()
