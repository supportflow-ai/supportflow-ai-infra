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
    (SELECT e.extversion || '|' || n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'),
    'NOT_INSTALLED'
);
SELECT 'CONTROL_UNACCENT|' || COALESCE(
    (SELECT e.extversion || '|' || n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'unaccent'),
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
            {"CONTROL_VECTOR", "CONTROL_UNACCENT", "CONTROL_MIGRATION_COUNT", "CONTROL_MIGRATIONS"},
        )
        truth_rows = json.loads(records["CONTROL_MIGRATIONS"])
        self.assertIsInstance(truth_rows, list)
        truth_by_id = {row["migration_id"]: row["product_version"] for row in truth_rows}
        missing_expected = sorted(set(audit.EXPECTED_MIGRATIONS) - set(truth_by_id))
        unexpected = sorted(set(truth_by_id) - set(audit.EXPECTED_MIGRATIONS))

        self.assertEqual(result["migration_count"], int(records["CONTROL_MIGRATION_COUNT"]))
        self.assertEqual(result["migrations"], truth_rows)
        self.assertEqual(result["missing_expected_migrations"], missing_expected)
        self.assertEqual(result["unexpected_migrations"], unexpected)
        self.assertTrue(missing_expected, "pinned legacy CI Backend must miss newer Staging target migrations")
        self.assertEqual(result["migration_history_status"], "unexpected_migrations" if unexpected else "missing_expected")
        if records["CONTROL_VECTOR"] == "NOT_INSTALLED":
            self.assertEqual(result["vector_status"], "not_installed")
            self.assertFalse(result["vector_schema_ok"])
        else:
            vec_ver, vec_schema = records["CONTROL_VECTOR"].split("|")
            self.assertEqual(result["vector_status"], "installed")
            self.assertEqual(result["vector_version"], vec_ver)
            self.assertEqual(result["vector_schema"], vec_schema)
            self.assertEqual(result["vector_schema_ok"], vec_schema == "public")
        if records["CONTROL_UNACCENT"] == "NOT_INSTALLED":
            self.assertEqual(result["unaccent_status"], "not_installed")
            self.assertFalse(result["unaccent_schema_ok"])
        else:
            una_ver, una_schema = records["CONTROL_UNACCENT"].split("|")
            self.assertEqual(result["unaccent_status"], "installed")
            self.assertEqual(result["unaccent_version"], una_ver)
            self.assertEqual(result["unaccent_schema"], una_schema)
            self.assertEqual(result["unaccent_schema_ok"], una_schema == "public")
        self.assertEqual(result["readiness_status"], "not_ready")


if __name__ == "__main__":
    unittest.main()
