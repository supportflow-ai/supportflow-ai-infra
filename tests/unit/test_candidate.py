import unittest
from pathlib import Path

class WorkflowTests(unittest.TestCase):
    def test_ci(self):
        for name in ("production-backend-deploy", "staging-backend-deploy",
                     "production-ai-candidate", "staging-ai-candidate"):
            flow = Path(".github/workflows", name + ".yml").read_text(encoding="utf8")
            if name == "staging-backend-deploy":
                self.assertIn("scripts/wait_staging_ci.py", flow)
                gate = Path("scripts/backend_release_gate.py").read_text(encoding="utf8")
                self.assertIn('run.get("head_sha")', gate)
            else:
                self.assertIn("head_sha", flow)
            self.assertNotIn("send-command", flow)
            self.assertNotIn("DEPLOY_HOOK", flow)
        for name in ("staging-release",):
            flow = Path(".github/workflows", name + ".yml").read_text(encoding="utf8")
            self.assertIn("Disabled", flow)
            self.assertIn("exit 1", flow)
        self.assertFalse(Path(".github/workflows/production-deploy.yml").exists())

from scripts import verify_candidate as gate
from unittest.mock import patch
import json


class CandidateTests(unittest.TestCase):
    def setUp(self):
        self.pin = dict(repo=gate.WEB, ref="refs/heads/staging", run_id=34, attempt=2, sha="1"*40)
        self.run = dict(repository=dict(full_name=gate.WEB), head_repository=dict(full_name=gate.WEB),
                        path=".github/workflows/ci.yml", event="push", head_branch="staging",
                        head_sha=self.pin["sha"], id=34, run_attempt=2, status="completed", conclusion="success")

    def test_run(self):
        with patch.object(gate, "api", return_value=self.run):
            gate.check_run(self.pin, gate.WEB, "ci.yml")
            for key, bad in dict(id=12, run_attempt=1, event="pull_request", conclusion="failure",
                                 path="other", head_branch="main", head_sha="2"*40, status="queued").items():
                with self.subTest(key=key), patch.dict(self.run, {key: bad}), self.assertRaises(ValueError):
                    gate.check_run(self.pin, gate.WEB, "ci.yml")

    def test_artifact(self):
        self.pin["artifact"] = {"id": 32, "hash": gate.digest(b"expected")}
        meta = dict(name="candidate", expired=False, workflow_run=dict(id=34),
                    digest="sha256:" + self.pin["artifact"]["hash"])
        for changes in ({}, {"expired": True}, {"workflow_run": dict(id=3)}, {"name": "other"}):
            with patch.object(gate, "api", side_effect=[meta | changes, b"wrong bytes"]), self.assertRaises(ValueError):
                gate.fetch(self.pin, "artifact", "candidate")

    def test_manifest(self):
        lock = {k: "2"*40 for k in gate.KEYS.values()}
        lock["digests"] = {k: "sha256:" + "a"*64 for k in gate.IMAGES}
        contract = dict(sha256="a"*64, sourceRepository="supportflow-ai/ai-it-service-desk",
                        path="contracts/ai/v1/openapi.yaml")
        release = dict(releaseId="test", sources=dict.fromkeys(gate.KEYS, "2"*40), aiContractSha256="a"*64,
                       images={k: "ghcr.io/supportflow-ai/" + k + "@" + d for k, d in lock["digests"].items()})
        gate.manifest(release, lock, contract, "test")
        for field, bad in dict(releaseId="wrong", sources={}, images={}, aiContractSha256="b"*64).items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                gate.manifest(release | {field: bad}, lock, contract, "test")

    def test_web(self):
        def pair(pin, target, name):
            base = f"https://assets.{target}.test/{pin['sha']}-{pin['run_id']}-{pin['attempt']}/"
            api = "https://api"+("-staging" if target=="staging" else "")+".vonguyenanhkiet.id.vn/api"
            files = {"output/config.json": b"{}", "output/static/index.html": base.encode(),
                     "output/static/main.js":api.encode()}
            manifest = json.dumps({k: gate.digest(v) for k,v in files.items()}).encode()
            provenance = dict(pin, base=base,api=api,target=target, manifest_sha256=gate.digest(manifest))
            return files | {"manifest.json": manifest, "provenance.json": json.dumps(provenance).encode()}
        with patch.object(gate, "api", return_value=self.run):
            with patch.object(gate, "fetch", side_effect=pair):
                gate.verify_web(self.pin)
            for bad in [pair(self.pin, "production", ""), pair(self.pin, "staging", "") | {"output/static/index.html": b"bad"}]:
                with patch.object(gate, "fetch", return_value=bad), self.assertRaises(ValueError):
                    gate.verify_web(self.pin)


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        ref = {"id": 4, "hash": "a"*64}
        self.source = dict(repo="org/infra", ref="refs/heads/staging", sha="c"*40, run_id=5,
                           attempt=1, release_id="stg-5-1", artifact=ref, smoke=ref, bundles={})
        self.web = {"sha": "d"*40}
        self.runtime = dict(images={"ai-service": "digest"}, web_sha=self.web["sha"], deployment_id="preview",
                            artifact=ref,gateway="gateway",schema="v1",classifier="rule",embedding="local-e5",ai_enabled=True)
        self.receipt = dict(project="staging", state="committed", level="candidate", conclusion="success",
                            logs="log", source=self.source, runtime=self.runtime, web=self.web)

    def objects(self):
        blob = json.dumps(self.receipt).encode()
        self.anchor = dict(pointer_version="v2", receipt_version="v1", hash=gate.digest(blob))
        pointer = dict(project="staging", state="committed", release_id="stg-5-1",
                       receipt=dict(version="v1", hash=gate.digest(blob)))
        return [("v2", json.dumps(pointer).encode()), ("v1", blob)]

    def test_pointer_read_once_and_versions_pinned(self):
        with patch.object(gate, "s3_object", side_effect=self.objects()) as fetch:
            receipt, anchor = gate.current_receipt("org/infra")
            self.assertEqual(self.anchor, anchor)
            self.assertEqual(receipt["web"], self.web)
            self.assertEqual(fetch.call_count, 2)
            fetch.assert_called_with("releases/staging/receipts/" + anchor["hash"] + ".json", "v1")

    def test_pointer_drift_and_corrupt_receipt(self):
        pair = self.objects()
        for objects in [[("v3", pair[0][1]), pair[1]], [pair[0], ("v1", b"corrupt")]]:
            with patch.object(gate, "s3_object", side_effect=objects), self.assertRaises(ValueError):
                gate.current_receipt("org/infra", self.anchor)

    def test_reject_partial_or_untrusted_receipt(self):
        for field, bad in dict(state="pending", level="infra", project="production", conclusion="failed").items():
            with patch.dict(self.receipt, {field: bad}), patch.object(gate, "s3_object", side_effect=self.objects()), self.assertRaises(ValueError):
                gate.current_receipt("org/infra")

    def test_production_requires_same_source_and_runtime(self):
        with patch.object(gate, "s3_object", side_effect=self.objects()):
            pin = self.source | dict(staging=self.anchor, staging_deployment_id="preview")
            gate.verify_receipt(pin, self.web, self.runtime["images"], dict(self.runtime, deployment_id="isolated"))
        for source, runtime in [(pin | {"attempt": 2}, self.runtime), (pin | {"staging_deployment_id": "other"}, self.runtime)]:
            with patch.object(gate, "s3_object", side_effect=self.objects()), self.assertRaises(ValueError):
                gate.verify_receipt(source, self.web, self.runtime["images"], runtime)
