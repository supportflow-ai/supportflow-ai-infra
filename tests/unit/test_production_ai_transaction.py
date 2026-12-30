"""Production AI first-install transaction regression tests.

These tests exercise the real release_host.deploy transaction against a temporary
filesystem and mocked Docker commands. No live Docker daemon or production state
is accessed.
"""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from scripts import release_host as h
from scripts.release_decision import deliver


class ProductionAiTransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state = self.base / ".deploy-state" / "production-ai-runtime"
        self.state.mkdir(parents=True)
        (self.base / "deploy").mkdir()
        self.env = b"AI_PRODUCTION_S2S_TOKEN=synthetic-production-token\n"
        (self.base / "deploy" / ".env.production-ai-runtime").write_bytes(self.env)

        self.release_id = "prd-ai-12345-1"
        self.image = "ghcr.io/supportflow-ai/ai-service@sha256:" + "a" * 64
        self.manifest = {
            "releaseId": self.release_id,
            "sources": {"ai-service": "b" * 40},
            "images": {"ai-service": self.image},
        }
        self.archive = self.base / "candidate.tar.gz"
        self.archive.write_bytes(
            h.b.package(self.manifest, "production-ai-runtime", "c" * 40)
        )
        self.digest = h.b.sha(self.archive.read_bytes())
        self.approval = {
            "project": "production-ai-runtime",
            "baseline": None,
            "first_install": True,
            "schema_compatible": True,
            "sha256": self.digest,
            "infra_sha": "c" * 40,
            "release_id": self.release_id,
            "config_sha256": h.b.sha(self.env),
            "repo": "supportflow-ai/supportflow-ai-infra",
            "workflow": "production-ai-runtime-deploy.yml",
            "run_id": 12345,
            "run_attempt": 1,
        }

        self.commands = Mock()
        self.commands.end = time.monotonic() + 600
        self.commands.side_effect = self.command
        self.new = Mock()
        self.new.manifest = self.manifest
        self.new.config = {
            "networks": {
                "production-ai": {"name": "supportflow-production-ai-network"}
            },
            "services": {"ai-service": {"environment": {}}},
            "volumes": {},
        }
        self.new.healthy.return_value = True
        self.new.compose.return_value = ""
        self.new.smoke_production_ai.return_value = None

        self.change_calls = []

        def change(version, service):
            self.change_calls.append((version, service))
            if self.change_error:
                raise self.change_error

        self.change_error = None
        self.change = change
        self.replaced = set()

        patches = [
            patch.object(h, "BASE", self.base),
            patch.object(h, "Commands", Mock(return_value=self.commands)),
            patch.object(h, "Version", Mock(return_value=self.new)),
            patch.object(
                h, "rolling_change",
                Mock(return_value=(self.change, self.replaced)),
            ),
        ]
        for context in patches:
            context.start()
            self.addCleanup(context.stop)

    def command(self, *args, extra=None):
        if args[:3] == ("docker", "network", "inspect") and "-f" in args:
            return "true" if "{{.Internal}}" in args else "bridge"
        return ""

    def execute(self, acknowledge=True):
        def wait(probe, end):
            if getattr(probe, "__name__", "") == "is_file":
                if not acknowledge:
                    raise TimeoutError("synthetic ACK timeout")
                ready = next((self.state / "runs").glob("*/ready.json"))
                decision = h.read(ready)
                deliver(
                    ready.parent,
                    {
                        "ready": decision,
                        "web": decision["web"],
                        "ai": decision["ai"],
                        "smoke": "success",
                    },
                )
            if not probe():
                raise TimeoutError("synthetic wait timeout")

        with patch.object(h, "wait", wait):
            h.deploy("production-ai-runtime", self.archive, self.approval)

    def test_first_install_commits_only_after_independent_ack(self):
        self.execute()

        current = h.read(self.state / "current.json")
        self.assertEqual(current["id"], self.release_id)
        self.assertEqual(current["ai"], self.image)
        self.assertEqual(current["owner"][-2:], [12345, 1])
        self.assertFalse((self.state / "pending.json").exists())
        self.new.smoke_production_ai.assert_called_once()
        self.assertEqual(self.change_calls, [(self.new, "ai-service")])

    def test_candidate_change_failure_stops_first_install_and_preserves_restored_pending(self):
        self.change_error = RuntimeError("synthetic candidate change failure")

        with self.assertRaisesRegex(RuntimeError, "synthetic candidate change failure"):
            self.execute()

        self.assertFalse((self.state / "current.json").exists())
        pending = h.read(self.state / "pending.json")
        self.assertEqual(pending["phase"], "restored")
        self.assertEqual(self.new.compose.call_args_list[-1].args, ("stop", "ai-service"))

    def test_lost_ack_stops_first_install_and_preserves_restored_pending(self):
        with self.assertRaisesRegex(TimeoutError, "synthetic ACK timeout"):
            self.execute(acknowledge=False)

        self.assertFalse((self.state / "current.json").exists())
        self.assertEqual(h.read(self.state / "pending.json")["phase"], "restored")
        self.assertEqual(self.new.compose.call_args_list[-1].args, ("stop", "ai-service"))

    def test_rolling_journal_failure_is_inside_recovery_boundary(self):
        real_atomic = h.atomic
        failed_once = False

        def atomic(path, data, mode=0o600):
            nonlocal failed_once
            if Path(path).name == "pending.json":
                record = json.loads(data)
                if record.get("phase") == "rolling" and not failed_once:
                    failed_once = True
                    raise OSError("synthetic rolling journal failure")
            return real_atomic(path, data, mode)

        with patch.object(h, "atomic", atomic):
            with self.assertRaisesRegex(OSError, "synthetic rolling journal failure"):
                self.execute()

        self.assertTrue(failed_once)
        self.assertFalse((self.state / "current.json").exists())
        self.assertEqual(h.read(self.state / "pending.json")["phase"], "restored")
        self.assertEqual(self.new.compose.call_args_list[-1].args, ("stop", "ai-service"))
        self.assertEqual(self.change_calls, [])

    def test_first_install_rollback_failure_keeps_pending_and_blocks_commit(self):
        self.change_error = RuntimeError("synthetic candidate change failure")

        def compose(*args):
            if args == ("stop", "ai-service"):
                raise RuntimeError("synthetic stop failure")
            return ""

        self.new.compose.side_effect = compose

        with self.assertRaisesRegex(RuntimeError, "CRITICAL: ROLLBACK FAILED"):
            self.execute()

        self.assertFalse((self.state / "current.json").exists())
        self.assertEqual(h.read(self.state / "pending.json")["phase"], "rolling")
        self.assertEqual(self.new.compose.call_args_list[-1].args, ("stop", "ai-service"))


if __name__ == "__main__":
    unittest.main()
