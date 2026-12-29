import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
import yaml


ROOT = Path(__file__).resolve().parents[2]
DIGEST_A = "sha256:" + "a" * 64
DIGEST_B = "sha256:" + "b" * 64
DIGEST_C = "sha256:" + "c" * 64
DIGEST_D = "sha256:" + "d" * 64


def _extract_prod_resolve_python() -> str:
    wf_path = ROOT / ".github/workflows/production-deploy.yml"
    wf = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
    steps = wf["jobs"]["prepare-and-validate"]["steps"]
    run_text = next(s["run"] for s in steps if s.get("id") == "resolve")
    m = re.search(r"python3 - <<'PY'\n(.*?)\nPY", run_text, re.S)
    if not m:
        raise AssertionError("Could not find Python block in resolve step")
    return textwrap.dedent(m.group(1))


def _run_resolve(tmp: Path, release_id: str = "", run_id: str = "999") -> subprocess.CompletedProcess:
    code = _extract_prod_resolve_python()
    out_file = tmp / "github_output.txt"
    out_file.write_text("", encoding="utf-8")
    env = dict(os.environ)
    env["INPUT_RELEASE_ID"] = release_id
    env["GITHUB_EVENT_NAME"] = "push"
    env["GITHUB_RUN_ID"] = run_id
    env["GITHUB_OUTPUT"] = str(out_file)
    return subprocess.run([sys.executable, "-c", code], cwd=tmp, env=env, capture_output=True, text=True)


def _write_lock(tmp: Path, digests: dict):
    (tmp / "sources.lock.json").write_text(json.dumps({"digests": digests}), encoding="utf-8")


def _write_release(tmp: Path, rel_id: str, images: dict):
    d = tmp / "releases" / rel_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "release.json").write_text(json.dumps({"images": images}), encoding="utf-8")


def _valid_digests() -> dict:
    return {
        "servicedesk-api": DIGEST_A,
        "servicedesk-worker": DIGEST_B,
        "servicedesk-database": DIGEST_C,
        "ai-service": DIGEST_D,
    }


def _valid_images() -> dict:
    return {
        "servicedesk-api": f"ghcr.io/supportflow-ai/servicedesk-api@{DIGEST_A}",
        "servicedesk-worker": f"ghcr.io/supportflow-ai/servicedesk-worker@{DIGEST_B}",
        "servicedesk-database": f"ghcr.io/supportflow-ai/servicedesk-database@{DIGEST_C}",
        "ai-service": f"ghcr.io/supportflow-ai/ai-service@{DIGEST_D}",
    }


class ProductionPipelineSafetyTests(unittest.TestCase):
    def test_all_production_workflows_are_valid_yaml_and_never_auto_deploy(self):
        prod_full = yaml.safe_load((ROOT / ".github/workflows/production-deploy.yml").read_text(encoding="utf-8"))
        prod_be = yaml.safe_load((ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8"))
        prod_ai = yaml.safe_load((ROOT / ".github/workflows/ai-service-deploy.yml").read_text(encoding="utf-8"))

        # YAML safe_load parses `on:` as boolean True in YAML 1.1
        on_full = prod_full[True]
        self.assertEqual(on_full["push"]["branches"], ["main"])
        self.assertIn("workflow_dispatch", on_full)

        for label, wf in (("backend", prod_be), ("ai", prod_ai)):
            with self.subTest(workflow=label):
                on_block = wf[True]
                self.assertEqual(list(on_block.keys()), ["workflow_dispatch"])

        # Explicit defense-in-depth approval gates (not relying on empty Environment protection rules)
        approval_if = prod_full["jobs"]["production-approval"]["if"]
        deploy_if = prod_full["jobs"]["deploy-production-ec2"]["if"]
        for expr in (approval_if, deploy_if):
            self.assertIn("github.event_name == 'workflow_dispatch'", expr)
            self.assertIn("github.ref == 'refs/heads/main'", expr)
            self.assertIn("inputs.confirm_production == 'DEPLOY-PRODUCTION'", expr)
            self.assertIn("inputs.skip_ec2_deploy != true", expr)

        self.assertIn("github.event_name == 'workflow_dispatch'", prod_be["jobs"]["validate-backend-candidate"]["if"])
        self.assertIn("github.ref == 'refs/heads/main'", prod_be["jobs"]["validate-backend-candidate"]["if"])
        be_deploy_if = prod_be["jobs"]["deploy-backend-production"]["if"]
        self.assertIn("github.event_name == 'workflow_dispatch'", be_deploy_if)
        self.assertIn("github.ref == 'refs/heads/main'", be_deploy_if)
        self.assertIn("inputs.confirm_production == 'DEPLOY-PRODUCTION'", be_deploy_if)

        self.assertIn("github.event_name == 'workflow_dispatch'", prod_ai["jobs"]["validate-candidate"]["if"])
        self.assertIn("github.ref == 'refs/heads/main'", prod_ai["jobs"]["validate-candidate"]["if"])
        ai_deploy_if = prod_ai["jobs"]["deploy-shared-ai"]["if"]
        self.assertIn("github.event_name == 'workflow_dispatch'", ai_deploy_if)
        self.assertIn("github.ref == 'refs/heads/main'", ai_deploy_if)
        self.assertIn("inputs.confirm_ai_production == 'DEPLOY-PRODUCTION-AI'", ai_deploy_if)

    def test_full_production_workflow_checks_all_four_images_including_ai(self):
        wf = yaml.safe_load((ROOT / ".github/workflows/production-deploy.yml").read_text(encoding="utf-8"))
        steps = wf["jobs"]["prepare-and-validate"]["steps"]
        verify_step = next(s for s in steps if s.get("name") == "Verify immutable digests on GHCR")
        summary_step = next(s for s in steps if s.get("name") == "Write approval gate summary")
        for key in ("API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "AI_IMAGE"):
            self.assertIn(key, verify_step["env"])
            self.assertIn(f'"${{{key}}}"', verify_step["run"])
            self.assertIn(key, summary_step["env"])
            self.assertIn(f"${{{key}}}", summary_step["run"])

    def test_resolve_accepts_valid_lock_and_valid_release_manifest(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _write_lock(tmp, _valid_digests())
            proc = _run_resolve(tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = (tmp / "github_output.txt").read_text(encoding="utf-8")
            self.assertIn("release_id=prod-999", out)
            self.assertIn(f"ai_image=ghcr.io/supportflow-ai/ai-service@{DIGEST_D}", out)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _write_release(tmp, "rc-20261215-01", _valid_images())
            proc = _run_resolve(tmp, release_id="rc-20261215-01")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = (tmp / "github_output.txt").read_text(encoding="utf-8")
            self.assertIn("release_id=rc-20261215-01", out)
            self.assertIn(f"api_image=ghcr.io/supportflow-ai/servicedesk-api@{DIGEST_A}", out)

    def test_manual_production_dispatch_requires_explicit_release_manifest(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            _write_lock(tmp, _valid_digests())
            env = dict(os.environ)
            env["INPUT_RELEASE_ID"] = ""
            env["GITHUB_EVENT_NAME"] = "workflow_dispatch"
            env["GITHUB_RUN_ID"] = "999"
            out_file = tmp / "github_output.txt"
            out_file.write_text("", encoding="utf-8")
            env["GITHUB_OUTPUT"] = str(out_file)
            proc = subprocess.run([sys.executable, "-c", _extract_prod_resolve_python()],
                                  cwd=tmp, env=env, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("bắt buộc phải truyền release_id", proc.stderr)

    def test_resolve_rejects_bad_images_missing_images_and_invalid_release_ids(self):
        # Missing each of the 4 images
        for missing in ("servicedesk-api", "servicedesk-worker", "servicedesk-database", "ai-service"):
            with self.subTest(missing=missing):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    digs = _valid_digests()
                    del digs[missing]
                    _write_lock(tmp, digs)
                    proc = _run_resolve(tmp)
                    self.assertNotEqual(proc.returncode, 0)

        # Bad image formats (including ghcrXio regression for double-escaped dot)
        bad_refs = (
            ("dot_regex_bypass", f"ghcrXio/supportflow-ai/servicedesk-api@{DIGEST_A}"),
            ("foreign_registry", f"docker.io/supportflow-ai/servicedesk-api@{DIGEST_A}"),
            ("wrong_repo", f"ghcr.io/supportflow-ai/other-api@{DIGEST_A}"),
            ("tag_instead_of_digest", "ghcr.io/supportflow-ai/servicedesk-api:latest"),
            ("short_digest", "ghcr.io/supportflow-ai/servicedesk-api@sha256:abcd"),
            ("uppercase_digest", f"ghcr.io/supportflow-ai/servicedesk-api@sha256:{'A' * 64}"),
        )
        for label, bad_ref in bad_refs:
            with self.subTest(bad_ref=label):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    imgs = _valid_images()
                    imgs["servicedesk-api"] = bad_ref
                    _write_release(tmp, "rc-test-1", imgs)
                    proc = _run_resolve(tmp, release_id="rc-test-1")
                    self.assertNotEqual(proc.returncode, 0)

        # Invalid release_id values (before manifest read)
        for rid in ("../etc", "a/b", "a\\b", ".hidden", "rc..1", "a" * 81, "rc with space", "nonexistent-rc"):
            with self.subTest(release_id=rid):
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    _write_lock(tmp, _valid_digests())
                    proc = _run_resolve(tmp, release_id=rid)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertNotIn("NameError", proc.stderr)

    def test_no_unescaped_backticks_in_double_quoted_echo_summary_lines(self):
        # Regression for production-backend-deploy.yml / ai-service-deploy.yml command substitution bug
        for rel in (
            ".github/workflows/production-deploy.yml",
            ".github/workflows/production-backend-deploy.yml",
            ".github/workflows/ai-service-deploy.yml",
        ):
            with self.subTest(file=rel):
                for lineno, line in enumerate((ROOT / rel).read_text(encoding="utf-8").splitlines(), 1):
                    if re.search(r'^\s*echo\s+"', line) and "`" in line:
                        unescaped = re.findall(r"(?<!\\)`", line)
                        self.assertEqual(unescaped, [], f"Unescaped backtick in {rel}:{lineno}: {line}")

    def test_backend_resolve_digest_captures_and_redacts_errors(self):
        src = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8")
        self.assertIn('2>"$INSPECT_ERR"', src)
        self.assertIn("GHCR denied read access", src)
        self.assertIn("GHCR tag not found", src)
        self.assertIn("[REDACTED_TOKEN]", src)
        self.assertIn("^[[:space:]]*Digest:[[:space:]]+sha256:[0-9a-f]{64}[[:space:]]*$", src)


if __name__ == "__main__":
    unittest.main()
