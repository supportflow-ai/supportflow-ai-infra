from pathlib import Path
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import release_bundle


class BackendReleaseWorkflowTests(unittest.TestCase):
    def test_staging_and_production_backend_workflows_use_independent_ssm_release(self):
        staging = (ROOT / ".github/workflows/staging-backend-deploy.yml").read_text()
        production = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text()
        self.assertIn("refs/heads/staging", staging)
        self.assertIn("environment: staging", staging)
        self.assertIn("release_bundle.py pack release.json staging", staging)
        self.assertIn("deploy_backend_release_ssm.py", staging)
        self.assertIn("release_transport.py publish staging", staging)
        self.assertIn("refs/heads/main", production)
        self.assertIn("environment: production", production)
        self.assertIn("release_bundle.py pack release.json production", production)
        self.assertIn("deploy_backend_release_ssm.py", production)
        self.assertIn("release_transport.py publish production", production)
        self.assertNotIn("RELEASE_ARCHIVE: null", staging + production)

    def test_backend_bundle_only_contains_backend_images(self):
        manifest = {
            "releaseId": "be-test-1",
            "sources": {"ai-it-service-desk": "a" * 40},
            "images": {
                "servicedesk-api": "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "a" * 64,
                "servicedesk-worker": "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "b" * 64,
                "servicedesk-database": "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "c" * 64,
            },
        }
        data = release_bundle.package(manifest, "staging", "d" * 40)
        with __import__("tarfile").open(fileobj=__import__("io").BytesIO(data)) as archive:
            images = archive.extractfile("images.env").read().decode()
        self.assertIn("API_IMAGE=", images)
        self.assertIn("WORKER_IMAGE=", images)
        self.assertIn("DATABASE_IMAGE=", images)
        self.assertNotIn("AI_IMAGE=", images)
        self.assertNotIn("WEB_IMAGE=", images)

    def test_backend_ssm_generated_host_payload_is_valid_and_preserves_web_baseline(self):
        env = {
            "DEPLOY_ENV": "staging",
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "1",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "stg-be-123456789abc-12345",
            "HEALTH_URL": "https://api-staging.example.invalid/health",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(str(ROOT / "scripts/deploy_backend_release_ssm.py"),
                                    run_name="backend_release_ssm_test")
            command = module["host_start_command"]()
        self.assertIn('current.json', command)
        self.assertIn('previous_web', command)
        self.assertIn('ensure_ai_runtime_network.py', command)
        self.assertIn('workflow', command)
        payload = command.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        compile(payload, "<generated-backend-ssm-bootstrap>", "exec")

    def test_backend_ack_checks_active_ai_runtime_and_web_health(self):
        ack = (ROOT / "scripts/ack_backend_release.py").read_text()
        self.assertIn("supportflow-staging-ai-runtime", ack)
        self.assertIn("supportflow-production-ai-runtime", ack)
        self.assertIn("supportflow-staging-ai-network", ack)
        self.assertIn("supportflow-production-ai-network", ack)
        self.assertIn("urllib.request.urlopen", ack)
        self.assertIn("deliver(job, proof)", ack)

    def test_environment_network_bootstrap_changes_only_target_network(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env.production"
            env_file.write_text("JWT_SECRET=do-not-print\\nAI_RUNTIME_NETWORK_NAME=supportflow-ai-network\\nDB_PASSWORD=keep-me\\n")
            env_file.chmod(0o600)
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ensure_ai_runtime_network.py"), str(env_file), "production"],
                capture_output=True, text=True, check=True,
            )
            content = env_file.read_text()
            self.assertEqual(content.count("AI_RUNTIME_NETWORK_NAME="), 1)
            self.assertIn("AI_RUNTIME_NETWORK_NAME=supportflow-production-ai-network", content)
            self.assertIn("JWT_SECRET=do-not-print", content)
            self.assertIn("DB_PASSWORD=keep-me", content)
            self.assertEqual(env_file.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("do-not-print", result.stdout)


if __name__ == "__main__":
    unittest.main()
