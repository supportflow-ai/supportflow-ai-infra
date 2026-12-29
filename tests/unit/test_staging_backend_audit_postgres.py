import os
from pathlib import Path

import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_staging_backend_readonly as audit


class DisposablePostgresAuditIntegrationTests(unittest.TestCase):
    def test_read_only_audit_sql_against_migrated_disposable_ci_database(self):
        container = os.environ.get("AUDIT_TEST_POSTGRES_CONTAINER")
        project = os.environ.get("COMPOSE_PROJECT_NAME", "")
        if not container:
            self.skipTest("only runs from the disposable CI migrator smoke job")

        self.assertRegex(container, r"^[0-9a-f]{12,64}$")
        self.assertRegex(project, r"^supportflow-ci-[0-9]+-[0-9]+-migrator$")
        ownership = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                '{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.service"}}',
                container,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(ownership.returncode, 0)
        self.assertEqual(ownership.stdout.strip(), f"{project}|postgres")

        result = audit._audit_database(subprocess.run, container=container)
        self.assertEqual(result["query_status"], "ok")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["migration_history_status"], "complete")
        self.assertEqual(result["missing_expected_migrations"], [])
        self.assertEqual(result["vector_status"], "installed")
        self.assertEqual(
            {row["product_version"] for row in result["migrations"]},
            {"10.0.16"},
        )


if __name__ == "__main__":
    unittest.main()
