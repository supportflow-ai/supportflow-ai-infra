from pathlib import Path
import os
import runpy
from unittest import mock
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class StagingAiRuntimeWorkflowTests(unittest.TestCase):
    def test_deploy_is_staging_only_and_uses_hosted_runner_plus_ssm(self):
        workflow = (ROOT / ".github/workflows/staging-ai-runtime-deploy.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("STAGING_AI_DEPLOY_ENABLED", workflow)
        self.assertIn("github.ref == 'refs/heads/staging'", workflow)
        self.assertIn("staging-ai-candidate.yml", workflow)
        self.assertIn("inputs.confirm_staging_ai == 'DEPLOY-STAGING-AI'", workflow)
        self.assertIn("environment: staging", workflow)
        self.assertIn("runs-on: ubuntu-24.04", workflow)
        self.assertNotIn("supportflow-isolated", workflow)
        self.assertNotIn("environment: production", workflow)
        self.assertIn("actions/github-script@v7", workflow)
        self.assertIn("github.rest.actions.listWorkflowRuns", workflow)
        self.assertIn("github.rest.actions.downloadArtifact", workflow)
        self.assertIn("actions: read", workflow)
        self.assertIn("Downloaded Staging AI candidate artifact SHA-256 mismatch", workflow)
        self.assertIn("scripts/verify_staging_ai_candidate.py", workflow)
        verifier = (ROOT / "scripts/verify_staging_ai_candidate.py").read_text(encoding="utf-8")
        self.assertIn("staging-release-artifact.zip", verifier)
        self.assertNotIn('os.environ["GH_TOKEN"]', verifier)
        self.assertIn("SOURCE_REPO_READ_TOKEN", verifier)
        self.assertIn("scripts/release_transport.py publish", workflow)
        self.assertIn("scripts/deploy_staging_ai_runtime_ssm.py", workflow)
        self.assertNotIn("production-deploy.yml", workflow)
        candidate = (ROOT / ".github/workflows/staging-ai-candidate.yml").read_text()
        self.assertIn("Download and verify immutable AI digest artifact from exact CI run", candidate)
        self.assertIn("scripts/verify_ai_digest_artifact.py", candidate)
        self.assertIn("ghcr-ai-service-", candidate)
        self.assertIn("ai-service.json", candidate)
        self.assertIn("actions: read", candidate)
        self.assertNotIn("packages: read", candidate)
        self.assertNotIn("docker/login-action", candidate)
        self.assertNotIn("docker buildx imagetools inspect", candidate)
        verifier = (ROOT / "scripts/verify_staging_ai_candidate.py").read_text()
        self.assertNotIn("imagetools inspect", verifier)


    def test_host_start_command_preserves_shell_parameter_expansion(self):
        script_path = ROOT / "scripts/deploy_staging_ai_runtime_ssm.py"
        env = {
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "1",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "stg-12345-1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(str(script_path), run_name="staging_ai_ssm_test")
            command = module["host_start_command"]()
        self.assertIn('trap \'rm -rf "${AWS_TMP:-}"\' EXIT', command)
        self.assertIn('AWS_TMP="$(mktemp -d)"', command)
        self.assertNotIn("${{AWS_TMP:-}}", command)

    def test_ssm_commands_are_explicitly_wrapped_in_bash(self):
        script = (ROOT / "scripts/deploy_staging_ai_runtime_ssm.py").read_text(encoding="utf-8")
        self.assertIn('return "bash -c " + shlex.quote(script)', script)
        self.assertIn("bash_login_command(host_start_command())", script)
        self.assertIn("bash_login_command(host_ack_command())", script)
        self.assertIn("STAGE=aws_cli_bootstrap", script)
        self.assertIn("awscli.amazonaws.com/awscli-exe-linux-$AWS_ARCH.zip", script)
        self.assertIn("bootstrap_staging_ai_runtime_env.py", script)
        self.assertIn('str(base / "deploy" / ".env.staging")', script)

    def test_ssm_failure_receipt_is_prompt_and_uses_redacted_diagnostics(self):
        script_path = ROOT / "scripts/deploy_staging_ai_runtime_ssm.py"
        script = script_path.read_text(encoding="utf-8")
        self.assertIn('printf "status=%s line=%s stage=%s', script)
        self.assertIn('"$LINENO" "$STAGE" > "$WORK/failed"', script)
        self.assertIn("stage=deploy_ai_runtime_ec2", script)
        self.assertIn("embedded_redactor_python()", script)
        self.assertIn("echo 'Staging AI deploy_ai_runtime_ec2 failed; detailed log retained on host.' >&2", script)
        self.assertIn('sed -n \'1,45p\' "$FAILED" >&2', script)
        self.assertIn("reason=unsupported_arch", script)
        self.assertNotIn("$BASH_COMMAND", script)
        self.assertNotIn('tail -n 100 "$WORK/deploy.log"', script)
        env = {
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "1",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "stg-12345-1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(str(script_path), run_name="staging_ai_ssm_diag_test")
            command = module["host_start_command"]()
        diag_payload = command.split("<<'DIAG_PY'\n", 1)[1].split("\nDIAG_PY\n", 1)[0]
        compile(diag_payload, "<generated-staging-redactor>", "exec")
        self.assertNotIn("production", diag_payload.lower())


    def test_env_bootstrap_copies_backend_token_without_logging_it(self):
        helper = ROOT / "scripts/bootstrap_staging_ai_runtime_env.py"
        token = "staging-secret-" + "x" * 48
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.staging"
            destination = Path(directory) / ".env.staging-ai-runtime"
            source.write_text(
                f"AI_S2S_BEARER_TOKEN={token}\n", encoding="utf-8"
            )
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "stg-12345-1"],
                capture_output=True, text=True, check=True,
            )
            content = destination.read_text(encoding="utf-8")
            self.assertIn(f"AI_STAGING_S2S_TOKEN={token}", content)
            self.assertIn("AI_STAGING_CLASSIFIER_PROVIDER=ml", content)
            self.assertIn("AI_EMBEDDING_CACHE_REVISION=stg-12345-1", content)
            self.assertEqual(os.stat(destination).st_mode & 0o777, 0o600)
            self.assertNotIn(token, result.stdout + result.stderr)

    def test_env_bootstrap_rejects_missing_or_invalid_backend_token(self):
        helper = ROOT / "scripts/bootstrap_staging_ai_runtime_env.py"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.staging"
            destination = Path(directory) / ".env.staging-ai-runtime"
            source.write_text("AI_S2S_BEARER_TOKEN=short\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "stg-12345-1"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())

    def test_ssm_orchestrator_scopes_only_staging_ai_runtime(self):
        script = (ROOT / "scripts/deploy_staging_ai_runtime_ssm.py").read_text(encoding="utf-8")
        self.assertIn("staging-ai-runtime", script)
        self.assertIn("staging-ai-runtime-deploy.yml", script)
        self.assertIn("supportflow-staging-ai-network", (ROOT / "deploy/compose.ai-staging-ec2.yml").read_text())
        self.assertNotIn("production", script.lower())


    def test_host_start_command_embeds_valid_python_string_literals(self):
        script_path = ROOT / "scripts/deploy_staging_ai_runtime_ssm.py"
        env = {
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "1",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "stg-12345-1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(str(script_path), run_name="staging_ai_ssm_literal_test")
            command = module["host_start_command"]()
        self.assertIn('digest = "b' + 'b' * 63 + '"', command)
        self.assertIn('meta["infra_sha"] != "a' + 'a' * 39 + '"', command)
        self.assertIn('base = Path("/opt/supportflow-ai-infra")', command)
        self.assertIn('"release_id": "stg-12345-1"', command)
        python_payload = command.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        compile(python_payload, "<generated-ssm-bootstrap>", "exec")


if __name__ == "__main__":
    unittest.main()
