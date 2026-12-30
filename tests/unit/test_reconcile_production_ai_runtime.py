"""Host-local Production AI reconciliation tests; no Docker or EC2 access."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import reconcile_production_ai_runtime as reconcile
from scripts.release_bundle import sha


class ProductionAiReconciliationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / ".deploy-state"
        self.locks = Path(temporary.name) / "locks"
        self.state = self.root / "production-ai-runtime"
        self.state.mkdir(parents=True)
        self.locks.mkdir()

        self.owner = [
            "supportflow-ai/supportflow-ai-infra",
            "production-ai-runtime-deploy.yml",
            "production-ai-runtime",
            12345,
            1,
        ]
        self.job = self.state / "runs" / sha(json.dumps(self.owner).encode())
        self.job.mkdir(parents=True)
        self.image = (
            "ghcr.io/supportflow-ai/ai-service@sha256:" + "a" * 64
        )
        self.record = {
            "owner": self.owner,
            "before": None,
            "after": None,
            "baseline": None,
            "phase": "restored",
            "id": "prd-ai-12345-1",
            "sha256": "b" * 64,
            "config_sha256": "c" * 64,
            "ai": self.image,
        }
        self.pending = self.state / "pending.json"
        self.save_pending()

    def save_pending(self):
        self.pending.write_text(json.dumps(self.record), encoding="utf-8")

    def test_no_pending_is_a_read_only_noop(self):
        self.pending.unlink()
        self.assertEqual(reconcile.reconcile(self.root, self.locks), "no-pending")
        self.assertFalse((self.state / "current.json").exists())

    def test_restored_first_install_is_verified_without_touching_web_alias(self):
        with patch.object(reconcile, "_no_running_runtime", return_value=True):
            result = reconcile.reconcile(self.root, self.locks)

        self.assertEqual(result, "verify")
        self.assertFalse(self.pending.exists())
        saved = json.loads((self.job / "result.json").read_bytes())
        self.assertEqual(saved["phase"], "restored")
        self.assertEqual(saved["action"], "verify")
        self.assertFalse((self.state / "current.json").exists())

    def test_committed_pointer_is_verified_before_pending_is_cleared(self):
        pointer = {
            "id": self.record["id"],
            "sha256": self.record["sha256"],
            "config_sha256": self.record["config_sha256"],
            "owner": self.owner,
            "ai": self.image,
        }
        (self.state / "current.json").write_text(json.dumps(pointer), encoding="utf-8")
        self.record["phase"] = "ready"
        self.save_pending()
        runtime = Mock(return_value=True)
        smoke = Mock(return_value=True)

        with patch.object(reconcile, "verify_runtime", runtime), patch.object(
            reconcile, "smoke_runtime", smoke
        ):
            result = reconcile.reconcile(self.root, self.locks)

        self.assertEqual(result, "verify")
        runtime.assert_called_once_with("production-ai-runtime", pointer)
        smoke.assert_called_once_with("production-ai-runtime", pointer)
        self.assertFalse(self.pending.exists())
        saved = json.loads((self.job / "result.json").read_bytes())
        self.assertEqual(saved["phase"], "committed")

    def test_unknown_rolling_state_is_preserved_for_manual_intervention(self):
        self.record["phase"] = "rolling"
        self.save_pending()

        with self.assertRaisesRegex(ValueError, "Cần đối soát AI Runtime trên host"):
            reconcile.reconcile(self.root, self.locks)

        self.assertTrue(self.pending.is_file())
        self.assertEqual(json.loads(self.pending.read_bytes())["phase"], "rolling")

    def test_wrong_pending_owner_is_rejected_without_mutation(self):
        self.record["owner"] = self.owner[:1] + ["untrusted-workflow.yml"] + self.owner[2:]
        self.save_pending()

        with self.assertRaisesRegex(ValueError, "Sai chủ lượt"):
            reconcile.reconcile(self.root, self.locks)

        self.assertTrue(self.pending.is_file())


if __name__ == "__main__":
    unittest.main()
