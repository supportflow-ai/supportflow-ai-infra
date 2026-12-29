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
        (state_dir / "current.json").write_text(
            json.dumps({"id": "ai-stg-fixture-1", "ai": f"ghcr.io/supportflow-ai/ai-service@sha256:{self.digest}"}),
            encoding="utf-8",
        )
        self.ai_image = f"ghcr.io/supportflow-ai/ai-service@sha256:{self.digest}"
        self.db_result = self.ok(
            'VECTOR|0.8.0\n'
            'MIGRATIONS|[{"migration_id":"20261219080424_AddKnowledgeRagVectorIndex","product_version":"9.0.11"},'
            '{"migration_id":"20261226075240_AddKnowledgeIndexProfileHash","product_version":"9.0.11"},'
            '{"migration_id":"20261226132240_AddArticleVersionVisibility","product_version":"9.0.11"}]'
        )
        self.ai_result = self.ok(f"{self.ai_image}|healthy")
        self.volume_result = self.ok(f"{audit.POSTGRES_VOLUME}|2026-12-01T01:02:03Z")
        self.mount_result = self.ok(f"{audit.POSTGRES_VOLUME}|{audit.POSTGRES_DESTINATION}|true")

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def ok(stdout=""):
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    @staticmethod
    def failed(stderr):
        return SimpleNamespace(returncode=1, stdout="", stderr=stderr)

    def runner(self, argv, **kwargs):
        if argv[:2] == ["docker", "volume"]:
            return self.volume_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.AI_CONTAINER:
            return self.ai_result
        if argv[:2] == ["docker", "inspect"] and argv[-1] == audit.POSTGRES_CONTAINER:
            return self.mount_result
        if argv[:2] == ["docker", "exec"]:
            self.database_input = kwargs.get("input")
            if isinstance(self.db_result, subprocess.TimeoutExpired):
                raise self.db_result
            return self.db_result
        self.fail(f"unexpected command: {argv!r}")

    def test_collects_only_expected_runtime_metadata_and_read_only_migration_history(self):
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["target"], "staging")
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["ai_runtime"]["expected_digest"], "sha256:" + self.digest)
        self.assertEqual(result["ai_runtime"]["running_digest"], "sha256:" + self.digest)
        self.assertTrue(result["ai_runtime"]["digest_matches_state"])
        self.assertEqual(result["ai_runtime"]["health"], "healthy")
        self.assertRegex(result["ai_runtime"]["state_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(result["postgres_volume"]["name"], audit.POSTGRES_VOLUME)
        self.assertEqual(result["postgres_volume"]["created_at"], "2026-12-01T01:02:03Z")
        self.assertEqual(result["postgres_volume"]["mount_destination"], audit.POSTGRES_DESTINATION)
        self.assertTrue(result["postgres_volume"]["mount_rw"])
        self.assertTrue(result["postgres_volume"]["mount_matches_volume"])
        self.assertEqual(result["database"]["vector_version"], "0.8.0")
        self.assertEqual(result["database"]["migration_history_status"], "ok")
        self.assertEqual(len(result["database"]["migrations"]), 3)

        sql = self.database_input
        self.assertIn("BEGIN READ ONLY;", sql)
        self.assertIn("SET LOCAL statement_timeout = '3s';", sql)
        self.assertIn("pg_extension", sql)
        self.assertIn('__EFMigrationsHistory', sql)
        self.assertIn("ROLLBACK;", sql)
        self.assertNotRegex(sql, r"(?im)^\s*(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b")
        self.assertNotIn("SELECT *", sql.upper())
        self.assertNotIn("FROM public.articles", sql)

    def test_missing_history_and_missing_vector_are_distinct_from_empty_history(self):
        self.db_result = self.ok("VECTOR|NOT_INSTALLED\nMIGRATIONS|TABLE_MISSING")
        missing = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(missing["migration_history_status"], "table_missing")
        self.assertEqual(missing["vector_status"], "not_installed")
        self.assertNotIn("migrations", missing)

        self.db_result = self.ok("VECTOR|NOT_INSTALLED\nMIGRATIONS|[]")
        empty = audit.collect(self.base, self.runner)["database"]
        self.assertEqual(empty["migration_history_status"], "empty")
        self.assertEqual(empty["migrations"], [])
        self.assertEqual(empty["vector_status"], "not_installed")

    def test_permission_denied_and_query_timeout_are_classified_without_stderr(self):
        secret_and_host = "permission denied on host 10.0.0.9; password=DO_NOT_PRINT"
        self.db_result = self.failed(f"ERROR: 42501: {secret_and_host}")
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["database"]["status"], "permission_denied")
        rendered = json.dumps(result)
        self.assertNotIn("10.0.0.9", rendered)
        self.assertNotIn("DO_NOT_PRINT", rendered)

        self.db_result = self.failed("ERROR: 57014: canceling statement due to statement timeout")
        timed_out = audit.collect(self.base, self.runner)
        self.assertEqual(timed_out["database"]["status"], "query_timeout")

    def test_ai_mismatch_unhealthy_and_wrong_volume_fail_closed(self):
        self.ai_result = self.ok(f"ghcr.io/supportflow-ai/ai-service@sha256:{'b' * 64}|unhealthy")
        self.mount_result = self.ok(f"another-volume|{audit.POSTGRES_DESTINATION}|false")
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["ai_runtime"]["status"], "incomplete")
        self.assertFalse(result["ai_runtime"]["digest_matches_state"])
        self.assertEqual(result["postgres_volume"]["status"], "mount_mismatch")
        self.assertFalse(result["postgres_volume"]["mount_matches_volume"])
        self.assertEqual(result["postgres_volume"]["mount_rw"], False)

    def test_invalid_migration_rows_are_rejected_without_emitting_untrusted_metadata(self):
        self.db_result = self.ok(
            'VECTOR|0.8.0\nMIGRATIONS|[{"migration_id":"user@example.invalid","product_version":"9.0.11"}]'
        )
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["database"]["status"], "invalid_database_metadata")
        self.assertNotIn("user@example.invalid", json.dumps(result))

    def test_database_command_timeout_and_missing_volume_are_visible_as_status_only(self):
        self.db_result = subprocess.TimeoutExpired(["psql"], 10, stderr="token=DO_NOT_PRINT")
        self.volume_result = self.failed("No such volume: private-volume-name")
        result = audit.collect(self.base, self.runner)
        self.assertEqual(result["database"]["status"], "command_timeout")
        self.assertEqual(result["postgres_volume"]["status"], "volume_missing")
        rendered = json.dumps(result)
        self.assertNotIn("DO_NOT_PRINT", rendered)
        self.assertNotIn("private-volume-name", rendered)

    def test_workflow_is_staging_only_and_has_no_new_registry_or_read_secret_access(self):
        workflow = (ROOT / ".github" / "workflows" / "ec2-deep-audit.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("if: github.ref == 'refs/heads/staging'", workflow)
        self.assertIn("environment: staging", workflow)
        self.assertIn("role-session-name: SupportFlowStagingReadOnlyAudit", workflow)
        self.assertNotIn("SOURCE_REPO_READ_TOKEN", workflow)
        self.assertNotRegex(workflow, r"(?im)^\s*packages\s*:")
        self.assertNotIn("docker ps", workflow)
        self.assertNotIn("docker logs", workflow)
        self.assertNotIn("StandardErrorContent", workflow)
        self.assertIn("scripts/audit_staging_backend_readonly.py", workflow)
        self.assertNotIn("mktemp", workflow)
        self.assertIn("vars.EC2_INSTANCE_ID", workflow)
        self.assertIn("vars.AWS_DEPLOY_ROLE_ARN", workflow)


if __name__ == "__main__":
    unittest.main()
