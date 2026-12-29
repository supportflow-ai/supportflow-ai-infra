from pathlib import Path
import os
import runpy
import sys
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
        self.assertIn("completed_backend_ci_run", staging)
        self.assertIn("require_latest_backend_ci_run", staging)
        self.assertIn("completed_infra_ci_run", staging)
        self.assertIn("require_latest_infra_ci_run", staging)
        self.assertIn("actions: read", staging)
        self.assertLess(
            staging.index("Wait for successful Infra CI on exact Staging SHA"),
            staging.index("Wait for successful Backend CI on exact Staging SHA"),
        )
        self.assertEqual(staging.count("scripts/check_backend_staging_ref.py"), 3)
        self.assertEqual(staging.count("scripts/check_infra_staging_ref.py"), 2)
        self.assertLess(
            staging.index("Recheck current Infra Staging source before OIDC"),
            staging.index("Configure AWS credentials with OIDC"),
        )
        self.assertLess(
            staging.index("Recheck current Infra Staging source immediately before SSM"),
            staging.index("Deploy Backend through verified SSM transaction"),
        )
        self.assertLess(
            staging.index("Recheck current Backend Staging source before OIDC"),
            staging.index("Configure AWS credentials with OIDC"),
        )
        self.assertLess(
            staging.index("Recheck Backend Staging source immediately before SSM"),
            staging.index("Deploy Backend through verified SSM transaction"),
        )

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
        self.assertIn('workflow', command)
        self.assertIn('ARCHIVE="$WORK/payload.tar.gz"', command)
        self.assertIn('aws s3api get-object', command)
        self.assertIn(
            'DEPLOY_ENV=staging RELEASE_ARCHIVE="$ARCHIVE" '
            'RELEASE_APPROVAL="$WORK/approval.json" '
            'bash "$WORK/verified/scripts/deploy_release_ec2.sh"',
            command,
        )
        payload = command.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        compile(payload, "<generated-backend-ssm-bootstrap>", "exec")
        self.assertIn('if not current.is_file():', payload)
        self.assertLess(
            payload.index('if not current.is_file():'),
            payload.index('temp = approval_path.with_suffix(".tmp")'),
        )
        deploy_script = (ROOT / "scripts/deploy_release_ec2.sh").read_text()
        self.assertIn('"${RELEASE_ARCHIVE:?}"', deploy_script)

    def test_backend_ack_checks_active_ai_runtime_and_web_health(self):
        ack = (ROOT / "scripts/ack_backend_release.py").read_text()
        self.assertIn("supportflow-staging-ai-runtime", ack)
        self.assertIn("supportflow-production-ai-runtime", ack)
        self.assertIn("supportflow-staging-ai-network", ack)
        self.assertIn("supportflow-production-ai-network", ack)
        self.assertIn("urllib.request.urlopen", ack)
        self.assertIn("deliver(job, proof)", ack)



if __name__ == "__main__":
    unittest.main()
