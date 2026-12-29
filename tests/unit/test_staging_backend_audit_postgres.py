import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import audit_staging_backend_readonly as audit


EXPECTED_CI_BACKEND_SHA = "d12f89fd51aa97200cb3a5151c0b48521a5ec74c"
INDEPENDENT_READ_ONLY_SQL = """BEGIN READ ONLY;
SET LOCAL statement_timeout = '3s';
SELECT 'CONTROL_VECTOR|' || COALESCE(
    (SELECT extversion FROM pg_extension WHERE extname = 'vector'),
    'NOT_INSTALLED'
);
SELECT 'CONTROL_MIGRATION_COUNT|' || count(*)::text
FROM public."__EFMigrationsHistory";
SELECT 'CONTROL_MIGRATIONS|' || COALESCE(
    json_agg(
        json_build_object(
            'migration_id', "MigrationId",
            'product_version', "ProductVersion"
        )
        ORDER BY "MigrationId"
    ),
    '[]'::json
)::text
FROM public."__EFMigrationsHistory";
ROLLBACK;
"""



class DisposablePostgresAuditIntegrationTests(unittest.TestCase):
    def test_read_only_audit_sql_matches_independent_pinned_ci_database_truth(self):
        container = os.environ.get("AUDIT_TEST_POSTGRES_CONTAINER")
        project = os.environ.get("COMPOSE_PROJECT_NAME", "")
        if not container:
            self.skipTest("only runs from the disposable CI migrator smoke job")

        self.assertRegex(container, r"^[0-9a-f]{12,64}$")
        self.assertRegex(project, r"^supportflow-ci-[0-9]+-[0-9]+-migrator$")

        source_lock = json.loads((ROOT / "sources.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(source_lock["backend"], EXPECTED_CI_BACKEND_SHA)
        backend_path = Path(os.environ["BACKEND_PATH"])
        if not backend_path.is_absolute():
            backend_path = ROOT / backend_path
        pinned_source = subprocess.run(
            ["git", "-C", str(backend_path), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(pinned_source.returncode, 0, "pinned Backend checkout must be readable")
        self.assertEqual(pinned_source.stdout.strip(), EXPECTED_CI_BACKEND_SHA)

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

        self.assertIn("BEGIN READ ONLY;", INDEPENDENT_READ_ONLY_SQL)
        self.assertIn("ROLLBACK;", INDEPENDENT_READ_ONLY_SQL)
        self.assertNotRegex(
            INDEPENDENT_READ_ONLY_SQL,
            r"(?im)^\s*(?:INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)",
        )
        self.assertNotIn("FROM public.articles", INDEPENDENT_READ_ONLY_SQL)

        result = audit._audit_database(subprocess.run, container=container)
        self.assertEqual(result["query_status"], "ok")
        self.assertEqual(result["evidence_status"], "complete")
        self.assertEqual(result["status"], "ok")

        control = subprocess.run(
            [
                "docker",
                "exec",
                "--interactive",
                container,
                "sh",
                "-c",
                'exec psql --no-psqlrc --no-password -X -qAt -v ON_ERROR_STOP=1 -v VERBOSITY=sqlstate -U "${POSTGRES_USER:-servicedesk}" -d "${POSTGRES_DB:-servicedesk}"',
            ],
            input=INDEPENDENT_READ_ONLY_SQL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(control.returncode, 0, "independent read-only PostgreSQL control query failed")
        records = {}
        for line in control.stdout.splitlines():
            key, separator, value = line.partition("|")
            self.assertTrue(separator)
            self.assertNotIn(key, records)
            records[key] = value

        self.assertEqual(
            set(records),
            {"CONTROL_VECTOR", "CONTROL_MIGRATION_COUNT", "CONTROL_MIGRATIONS"},
        )
        truth_rows = json.loads(records["CONTROL_MIGRATIONS"])
        self.assertIsInstance(truth_rows, list)
        truth_by_id = {row["migration_id"]: row["product_version"] for row in truth_rows}
        expected_rows = [
            {"migration_id": migration_id, "product_version": truth_by_id[migration_id]}
            for migration_id in sorted(set(audit.EXPECTED_MIGRATIONS) & set(truth_by_id))
        ]
        missing_expected = sorted(set(audit.EXPECTED_MIGRATIONS) - set(truth_by_id))

        self.assertEqual(result["migration_count"], int(records["CONTROL_MIGRATION_COUNT"]))
        self.assertEqual(result["migrations"], expected_rows)
        self.assertEqual(result["missing_expected_migrations"], missing_expected)
        self.assertEqual(result["migration_history_status"], "missing_expected")
        self.assertEqual(
            result["missing_expected_migrations"],
            sorted(audit.EXPECTED_MIGRATIONS),
        )
        if records["CONTROL_VECTOR"] == "NOT_INSTALLED":
            self.assertEqual(result["vector_status"], "not_installed")
        else:
            self.assertEqual(result["vector_status"], "installed")
            self.assertEqual(result["vector_version"], records["CONTROL_VECTOR"])
        self.assertEqual(result["readiness_status"], "not_ready")


if __name__ == "__main__":
    unittest.main()
