import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import release_host as host


class ProductionBackendRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "production"
        self.state.mkdir()
        self.owner = [
            "supportflow-ai/supportflow-ai-infra",
            "production-backend-deploy.yml",
            "production",
            53325468188,
            1,
        ]
        self.baseline = {
            "id": "baseline",
            "sha256": "a" * 64,
            "config_sha256": host.b.sha(b"CONFIG"),
            "owner": ["old-owner"],
            "ai": "ghcr.io/supportflow-ai/ai-service@sha256:" + "b" * 64,
            "ai_network": "supportflow-production-ai-network",
            "web": None,
        }
        self.record = {
            "id": "candidate",
            "sha256": "c" * 64,
            "config_sha256": "d" * 64,
            "owner": self.owner,
            "ai": self.baseline["ai"],
            "ai_network": self.baseline["ai_network"],
            "before": None,
            "after": None,
            "baseline": self.baseline,
            "deadline": 9999999999,
            "phase": "preparing",
        }
        (self.state / "current.json").write_text(json.dumps(self.baseline))
        (self.state / "pending.json").write_text(json.dumps(self.record))
        self.job = self.state / "runs" / host.b.sha(json.dumps(self.owner).encode())
        self.job.mkdir(parents=True)
        self.release_root = self.state / "releases" / "baseline" / ("a" * 64)
        self.release_root.mkdir(parents=True)
        (self.release_root / "protected.env").write_bytes(b"CONFIG")
        self.previous = Mock()
        self.previous.env.read_bytes.return_value = b"CONFIG"
        self.previous.manifest = {"releaseId": "baseline"}
        self.previous.healthy.return_value = True
        self.run = Mock()
        postgres = [{
            "Config": {
                "Env": ["POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"]
            }
        }]
        self.run.side_effect = lambda *args: (
            json.dumps(postgres) if args[:3] == ("docker", "inspect", "supportflow-production-postgres-1")
            else "\n".join(host.PRODUCTION_SCHEMA_MIGRATIONS)
        )

    def execute(self):
        with patch.object(host, "Version", return_value=self.previous):
            return host.recover_abandoned_backend_upgrade_pending(
                "production", self.state, self.run
            )

    def test_approved_production_schema_contains_all_23_migrations(self):
        self.assertEqual(len(host.PRODUCTION_SCHEMA_MIGRATIONS), 23)
        self.assertEqual(
            host.PRODUCTION_SCHEMA_MIGRATIONS[-2:],
            (
                "20261219080424_AddKnowledgeRagVectorIndex",
                "20261221203459_AddIdentityUserProfiles",
            ),
        )

    def test_missing_latest_migration_preserves_pending_evidence(self):
        postgres = [{
            "Config": {
                "Env": ["POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"]
            }
        }]
        self.run.side_effect = lambda *args: (
            json.dumps(postgres)
            if args[:3] == ("docker", "inspect", "supportflow-production-postgres-1")
            else "\\n".join(host.PRODUCTION_SCHEMA_MIGRATIONS[:-1])
        )
        with self.assertRaisesRegex(ValueError, "migration history differs"):
            self.execute()
        self.assertTrue((self.state / "pending.json").exists())
        self.assertFalse((self.job / "result.json").exists())

    def test_reconciles_only_when_baseline_runtime_and_schema_match(self):
        self.assertTrue(self.execute())
        self.assertFalse((self.state / "pending.json").exists())
        result = json.loads((self.job / "result.json").read_text())
        self.assertEqual(result["phase"], "restored")
        self.assertEqual(
            result["action"],
            "verified-baseline-runtime-and-schema-no-backend-activation",
        )
        self.previous.healthy.assert_any_call(
            "api-1", allow_registration_drift=True
        )
        self.previous.healthy.assert_any_call(
            "worker", allow_registration_drift=False
        )

    def test_schema_mismatch_preserves_pending_evidence(self):
        self.run.side_effect = lambda *args: (
            json.dumps([{"Config": {"Env": [
                "POSTGRES_USER=servicedesk", "POSTGRES_DB=servicedesk"
            ]}}])
            if args[:3] == ("docker", "inspect", "supportflow-production-postgres-1")
            else "unexpected-migration"
        )
        with self.assertRaisesRegex(ValueError, "migration history differs"):
            self.execute()
        self.assertTrue((self.state / "pending.json").exists())
        self.assertFalse((self.job / "result.json").exists())

    def test_unhealthy_baseline_preserves_pending_evidence(self):
        self.previous.healthy.return_value = False
        with self.assertRaisesRegex(ValueError, "baseline runtime is not fully healthy"):
            self.execute()
        self.assertTrue((self.state / "pending.json").exists())
        self.assertFalse((self.job / "result.json").exists())

    def test_pointer_mismatch_preserves_pending_evidence(self):
        (self.state / "current.json").write_text(json.dumps({"id": "unexpected"}))
        with self.assertRaisesRegex(ValueError, "pointer changed"):
            self.execute()
        self.assertTrue((self.state / "pending.json").exists())
        self.assertFalse((self.job / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
