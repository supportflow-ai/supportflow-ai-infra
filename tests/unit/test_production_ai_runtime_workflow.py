from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ProductionAiRuntimeWorkflowTests(unittest.TestCase):
    def test_production_workflow_is_main_only_approval_gated_and_uses_ssm(self):
        workflow = (ROOT / ".github/workflows/production-ai-runtime-deploy.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("github.ref == 'refs/heads/main'", workflow)
        self.assertIn("confirm_production_ai == 'DEPLOY-PRODUCTION-AI'", workflow)
        self.assertIn("environment: production", workflow)
        self.assertIn("production-ai-candidate.yml", workflow)
        self.assertIn("verify_production_ai_candidate.py", workflow)
        self.assertIn("deploy_production_ai_runtime_ssm.py", workflow)
        self.assertIn("id-token: write", workflow)
        self.assertIn("actions: read", workflow)
        self.assertNotIn("environment: staging", workflow)
        candidate = (ROOT / ".github/workflows/production-ai-candidate.yml").read_text()
        self.assertIn("Download and verify immutable AI digest artifact from exact CI run", candidate)
        self.assertIn("ghcr-ai-service-", candidate)
        self.assertIn("ai-service.json", candidate)
        self.assertNotIn("docker buildx imagetools inspect", candidate)
        verifier = (ROOT / "scripts/verify_production_ai_candidate.py").read_text()
        self.assertNotIn("imagetools inspect", verifier)
        self.assertNotIn("staging-ai-runtime", workflow)
        legacy = (ROOT / ".github/workflows/ai-service-deploy.yml").read_text()
        self.assertIn("Legacy Shared AI Deployment (Disabled)", legacy)
        self.assertIn("exit 1", legacy)

    def test_production_compose_exposes_isolated_rule_ml_and_embedding(self):
        compose = (ROOT / "deploy/compose.ai-ec2.yml").read_text()
        self.assertIn("name: supportflow-production-ai-runtime", compose)
        self.assertIn("supportflow-production-ai-network", compose)
        self.assertIn("SUPPORTFLOW_AI_SERVICE_TOKEN: ${AI_ML_EVALUATION_TOKEN", compose)
        self.assertIn("SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN: ${AI_PRODUCTION_S2S_TOKEN", compose)
        self.assertIn("SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER: ml", compose)
        self.assertIn("SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER: rule", compose)
        self.assertNotIn("AI_STAGING_S2S_TOKEN", compose)
        self.assertNotIn("ports:", compose)
        self.assertIn("read_only: true", compose)
        self.assertIn("supportflow-production-ai-embedding-cache-", compose)

    def test_backend_compose_selects_environment_specific_ai_network(self):
        compose = (ROOT / "deploy/compose.release.yml").read_text()
        self.assertIn("supportflow-${DEPLOY_ENV}-ai-network", compose)
        env = (ROOT / "deploy/example.env").read_text()
        self.assertIn("AI_RUNTIME_NETWORK_NAME=supportflow-staging-ai-network", env)

    def test_production_token_bootstrap_is_atomic_and_never_prints_secret(self):
        helper = ROOT / "scripts/bootstrap_production_ai_runtime_env.py"
        token = "production-secret-" + "x" * 48
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.production"
            destination = Path(directory) / ".env.production-ai-runtime"
            source.write_text(f"AI_S2S_BEARER_TOKEN={token}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "prd-12345-1"],
                capture_output=True, text=True, check=True,
            )
            content = destination.read_text(encoding="utf-8")
            self.assertIn(f"AI_PRODUCTION_S2S_TOKEN={token}", content)
            self.assertIn("AI_PRODUCTION_CLASSIFIER_PROVIDER=rule", content)
            self.assertIn("AI_STAGING_CLASSIFIER_PROVIDER=ml", content)
            self.assertIn("AI_ML_EVALUATION_TOKEN=", content)
            self.assertIn("AI_EMBEDDING_CACHE_REVISION=prd-12345-1", content)
            self.assertEqual(os.stat(destination).st_mode & 0o777, 0o600)
            self.assertNotIn(token, result.stdout + result.stderr)

    def test_production_bootstrap_rejects_invalid_token(self):
        helper = ROOT / "scripts/bootstrap_production_ai_runtime_env.py"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.production"
            destination = Path(directory) / ".env.production-ai-runtime"
            source.write_text("AI_S2S_BEARER_TOKEN=short\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "prd-12345-1"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())

    def test_production_ssm_target_and_ack_are_environment_scoped(self):
        deploy = (ROOT / "scripts/deploy_production_ai_runtime_ssm.py").read_text()
        ack = (ROOT / "scripts/ack_production_ai_runtime.py").read_text()
        self.assertIn('".env.production"', deploy)
        self.assertIn('".env.production-ai-runtime"', deploy)
        self.assertIn("AI_ML_EVALUATION_TOKEN", deploy)
        self.assertIn("AI_STAGING_CLASSIFIER_PROVIDER", deploy)
        self.assertIn("DEPLOY_TARGET=production-ai-runtime", deploy)
        self.assertIn("production-ai-runtime-deploy.yml", deploy)
        self.assertIn("supportflow-production-ai-network", ack)
        self.assertNotIn("staging-ai-runtime", deploy + ack)

    def test_production_candidate_is_pinned_to_main_ci_and_immutable_digest(self):
        workflow = (ROOT / ".github/workflows/production-ai-candidate.yml").read_text()
        verifier = (ROOT / "scripts/verify_production_ai_candidate.py").read_text()
        self.assertIn("refs/heads/main", workflow)
        self.assertIn("branch=main", workflow)
        self.assertIn("branch=main", verifier)
        self.assertIn("production-ai-runtime", verifier)
        self.assertIn("sha256:[0-9a-f]{64}", verifier)
        self.assertIn("EXPECTED_INFRA_SHA", verifier)


    def test_production_smoke_covers_rule_ml_and_local_e5(self):
        smoke = (ROOT / "scripts/smoke_production_ai_runtime.py").read_text()
        self.assertIn(
            'assert ready == {"status": "ready", "classifiers": ["ml", "rule"]}, ready',
            smoke,
        )
        self.assertIn("classifier production/rule: PASS", smoke)
        self.assertIn("classifier evaluation/ml: PASS", smoke)
        self.assertIn('for profile in ("rule", "ml")', smoke)
        self.assertIn("embedding local-e5", smoke)

    def test_production_ssm_generated_host_bootstrap_python_is_valid(self):
        import runpy
        from unittest import mock
        script_path = ROOT / "scripts/deploy_production_ai_runtime_ssm.py"
        env = {
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "1",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "prd-12345-1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(str(script_path), run_name="production_ai_ssm_test")
            command = module["host_start_command"]()
            ack_command = module["host_ack_command"]()
        self.assertIn("DEPLOY_TARGET=production-ai-runtime", command)
        self.assertIn('str(base / "deploy" / ".env.production")', command)
        payload = command.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        compile(payload, "<generated-production-ssm-bootstrap>", "exec")
        diag_payload = command.split("<<'DIAG_PY'\n", 1)[1].split("\nDIAG_PY\n", 1)[0]
        compile(diag_payload, "<generated-production-redactor>", "exec")
        self.assertIn("reason=unsupported_arch", command)
        self.assertIn('sed -n \'1,45p\' "$WORK/failed" >&2', command)
        self.assertIn('sed -n \'1,45p\' "$FAILED" >&2', ack_command)


if __name__ == "__main__":
    unittest.main()
