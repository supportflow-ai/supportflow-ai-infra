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

    def test_production_compose_has_isolated_rule_ml_profiles_and_private_resources(self):
        compose = (ROOT / "deploy/compose.ai-ec2.yml").read_text()
        self.assertIn("name: supportflow-production-ai-runtime", compose)
        self.assertIn("supportflow-production-ai-network", compose)
        self.assertIn("SUPPORTFLOW_AI_CLASSIFIER_PROVIDER: ${AI_PRODUCTION_CLASSIFIER_PROVIDER:-rule}", compose)
        self.assertIn("AI_PRODUCTION_S2S_TOKEN", compose)
        self.assertIn("AI_PRODUCTION_PROFILE_TOKEN", compose)
        self.assertIn("SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN", compose)
        self.assertIn("SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER", compose)
        self.assertIn("AI_PRODUCTION_PROFILE_CLASSIFIER_PROVIDER", compose)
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
            staging_source = Path(directory) / ".env.staging"
            destination = Path(directory) / ".env.production-ai-runtime"
            source.write_text(f"AI_S2S_BEARER_TOKEN={token}\n", encoding="utf-8")
            staging_source.write_text(f"AI_S2S_BEARER_TOKEN={'staging-secret-' + 'y' * 48}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "prd-12345-1", str(staging_source)],
                capture_output=True, text=True, check=True,
            )
            content = destination.read_text(encoding="utf-8")
            self.assertIn(f"AI_PRODUCTION_S2S_TOKEN={token}", content)
            self.assertIn("AI_PRODUCTION_CLASSIFIER_PROVIDER=rule", content)
            self.assertIn("AI_PRODUCTION_PROFILE_CLASSIFIER_PROVIDER=ml", content)
            self.assertIn("AI_PRODUCTION_PROFILE_TOKEN=", content)
            profile_token = next(line.split("=", 1)[1] for line in content.splitlines()
                                 if line.startswith("AI_PRODUCTION_PROFILE_TOKEN="))
            self.assertGreaterEqual(len(profile_token), 32)
            self.assertNotEqual(profile_token, token)
            self.assertIn("AI_EMBEDDING_CACHE_REVISION=prd-12345-1", content)
            self.assertEqual(os.stat(destination).st_mode & 0o777, 0o600)
            self.assertNotIn(token, result.stdout + result.stderr)

    def test_production_bootstrap_rejects_invalid_token(self):
        helper = ROOT / "scripts/bootstrap_production_ai_runtime_env.py"
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / ".env.production"
            staging_source = Path(directory) / ".env.staging"
            destination = Path(directory) / ".env.production-ai-runtime"
            source.write_text("AI_S2S_BEARER_TOKEN=short\n", encoding="utf-8")
            staging_source.write_text(f"AI_S2S_BEARER_TOKEN={'staging-secret-' + 'y' * 48}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(source), str(destination), "prd-12345-1", str(staging_source)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())

    def test_production_bootstrap_rejects_shared_staging_token(self):
        helper = ROOT / "scripts/bootstrap_production_ai_runtime_env.py"
        token = "shared-token-" + "x" * 48
        with tempfile.TemporaryDirectory() as directory:
            production = Path(directory) / ".env.production"
            staging = Path(directory) / ".env.staging"
            destination = Path(directory) / ".env.production-ai-runtime"
            production.write_text(f"AI_S2S_BEARER_TOKEN={token}\n", encoding="utf-8")
            staging.write_text(f"AI_S2S_BEARER_TOKEN={token}\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(helper), str(production), str(destination), "prd-12345-1", str(staging)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must be different", result.stderr)
            self.assertFalse(destination.exists())

    def test_production_ssm_target_and_ack_are_environment_scoped(self):
        deploy = (ROOT / "scripts/deploy_production_ai_runtime_ssm.py").read_text()
        ack = (ROOT / "scripts/ack_production_ai_runtime.py").read_text()
        self.assertIn('".env.production"', deploy)
        self.assertIn('".env.staging"', deploy)
        self.assertIn('".env.production-ai-runtime"', deploy)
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


    def test_production_smoke_matches_rule_ml_e5_runtime_contract(self):
        smoke = (ROOT / "scripts/smoke_production_ai_runtime.py").read_text()
        self.assertIn('assert ready.get("status") == "ready", ready', smoke)
        self.assertIn('{"rule", "ml"}.issubset(set(classifiers))', smoke)
        self.assertIn('ready.get("classifier") == "rule"', smoke)
        self.assertIn('for profile in ("rule", "ml"):', smoke)
        self.assertIn('token=TOKEN, profile=profile', smoke)
        self.assertIn('token=TOKEN)', smoke)
        self.assertIn('token=PROFILE_TOKEN)', smoke)
        self.assertIn('token=PROFILE_TOKEN, profile="ml"', smoke)
        self.assertIn('PROFILE_TOKEN = os.environ["AI_PRODUCTION_PROFILE_TOKEN"]', smoke)
        self.assertIn('embedding local-e5', smoke)
        self.assertIn('expected_status=403', smoke)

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


    def test_previous_production_ai_release_accepts_legacy_runtime_contract(self):
        host = (ROOT / "scripts/release_host.py").read_text()
        constructor = host.split("class Version:", 1)[1].split("\n\ndef compare_foundation", 1)[0]
        self.assertIn("validate_ai_contract=True", constructor)
        self.assertIn("if target == AI and validate_ai_contract:", constructor)
        deploy = host.split("def deploy(", 1)[1]
        self.assertIn("extra_env=previous_extra, validate_ai_contract=False)", deploy)
        self.assertIn("new = Version(root,target,digest,run,", deploy)
        self.assertNotIn("validate_ai_contract=False", deploy.split("new = Version(root,target,digest,run,", 1)[1].split("\n", 5)[0])


    def test_production_ai_rollback_does_not_apply_new_two_token_smoke_to_legacy_baseline(self):
        host = (ROOT / "scripts/release_host.py").read_text()
        recover = host.split("def recover():", 1)[1].split("def change_with_phase", 1)[0]
        self.assertIn("all(previous.healthy(s) for s in services)", recover)
        self.assertNotIn("previous.smoke_production_ai()", recover)
        self.assertIn("previous.smoke_staging_ai()", recover)

    def test_abandoned_production_ai_reconciliation_is_exact_and_health_gated(self):
        host = (ROOT / "scripts/release_host.py").read_text()
        self.assertIn("def reconcile_abandoned_production_ai_pending(run_id, attempt):", host)
        self.assertIn("pending.get('owner') == owner", host)
        self.assertIn("pending.get('baseline') == current", host)
        self.assertIn("pending.get('phase') == 'rolling'", host)
        self.assertIn("pending.get('before') is None and pending.get('after') is None", host)
        self.assertIn("baseline.healthy('ai-service')", host)
        self.assertIn("--reconcile-production-ai-pending", host)
        self.assertIn("pending_path.unlink()", host)



if __name__ == "__main__":
    unittest.main()
