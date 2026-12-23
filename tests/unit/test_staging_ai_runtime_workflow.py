from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class StagingAiRuntimeWorkflowTests(unittest.TestCase):
    def test_deploy_is_staging_only_and_uses_hosted_runner_plus_ssm(self):
        workflow = (ROOT / ".github/workflows/staging-ai-runtime-deploy.yml").read_text(encoding="utf-8")
        self.assertIn("branches: [staging]", workflow)
        self.assertIn("STAGING_AI_DEPLOY_ENABLED", workflow)
        self.assertIn("github.ref == 'refs/heads/staging'", workflow)
        self.assertIn("inputs.confirm_staging_ai == 'DEPLOY-STAGING-AI'", workflow)
        self.assertIn("environment: staging", workflow)
        self.assertIn("runs-on: ubuntu-24.04", workflow)
        self.assertNotIn("supportflow-isolated", workflow)
        self.assertNotIn("environment: production", workflow)
        self.assertIn("actions/github-script@v7", workflow)
        self.assertIn("github.rest.actions.listWorkflowRuns", workflow)
        self.assertIn("github.rest.actions.downloadArtifact", workflow)
        self.assertIn("actions: read", workflow)
        self.assertIn("Downloaded Staging release artifact SHA-256 mismatch", workflow)
        self.assertIn("scripts/verify_staging_ai_candidate.py", workflow)
        verifier = (ROOT / "scripts/verify_staging_ai_candidate.py").read_text(encoding="utf-8")
        self.assertIn("staging-release-artifact.zip", verifier)
        self.assertNotIn('os.environ["GH_TOKEN"]', verifier)
        self.assertIn("SOURCE_REPO_READ_TOKEN", verifier)
        self.assertIn("scripts/release_transport.py publish", workflow)
        self.assertIn("scripts/deploy_staging_ai_runtime_ssm.py", workflow)
        self.assertNotIn("production-deploy.yml", workflow)

    def test_ssm_commands_are_explicitly_wrapped_in_bash(self):
        script = (ROOT / "scripts/deploy_staging_ai_runtime_ssm.py").read_text(encoding="utf-8")
        self.assertIn('return "bash -c " + shlex.quote(script)', script)
        self.assertIn("bash_login_command(host_start_command())", script)
        self.assertIn("bash_login_command(host_ack_command())", script)

    def test_ssm_failure_receipt_is_prompt_and_does_not_emit_raw_commands_or_logs(self):
        script = (ROOT / "scripts/deploy_staging_ai_runtime_ssm.py").read_text(encoding="utf-8")
        self.assertIn('stage=host_start\\\\n" "$status" "$LINENO" > "$WORK/failed"', script)
        self.assertIn("printf 'status=%s stage=deploy_ai_runtime_ec2\\\\n' \"$status\" > \"$WORK/failed\"", script)
        self.assertIn("echo 'Staging AI deploy_ai_runtime_ec2 failed; detailed log retained on host.' >&2", script)
        self.assertIn('cat "$FAILED" >&2', script)
        self.assertNotIn("$BASH_COMMAND", script)
        self.assertNotIn('tail -n 100 "$WORK/deploy.log"', script)

    def test_ssm_orchestrator_scopes_only_staging_ai_runtime(self):
        script = (ROOT / "scripts/deploy_staging_ai_runtime_ssm.py").read_text(encoding="utf-8")
        self.assertIn("staging-ai-runtime", script)
        self.assertIn("staging-ai-runtime-deploy.yml", script)
        self.assertIn("supportflow-staging-ai-network", (ROOT / "deploy/compose.ai-staging-ec2.yml").read_text())
        self.assertNotIn("production", script.lower())


if __name__ == "__main__":
    unittest.main()
