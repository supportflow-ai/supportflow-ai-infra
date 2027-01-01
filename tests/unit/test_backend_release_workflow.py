from pathlib import Path
import io
import json
import os
import runpy
import sys
import tarfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import release_bundle


class BackendReleaseWorkflowTests(unittest.TestCase):
    def test_staging_workflow_waits_for_latest_ci_and_rechecks_before_ssm(self):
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
        self.assertIn("scripts/wait_staging_ci.py", staging)
        self.assertEqual(staging.count("scripts/wait_staging_ci.py"), 2)
        self.assertIn("actions: read", staging)
        deploy_job = staging.split("  deploy-backend-staging:", 1)[1]
        deploy_permissions = deploy_job.split("    permissions:\n", 1)[1].split("\n    env:", 1)[0]
        self.assertIn("actions: read", deploy_permissions)
        self.assertIn("contents: read", deploy_permissions)
        self.assertIn("id-token: write", deploy_permissions)
        self.assertIn('CI_WAIT_TIMEOUT_SECONDS: "480"', staging)
        self.assertIn('CI_WAIT_TIMEOUT_SECONDS: "30"', staging)
        self.assertIn("scripts/check_backend_release_attempt.py", staging)
        self.assertEqual(staging.count("scripts/check_backend_staging_ref.py"), 3)
        self.assertEqual(staging.count("scripts/check_infra_staging_ref.py"), 2)
        self.assertNotIn("SOURCE_REPO_READ_TOKEN", (ROOT / "scripts/check_infra_staging_ref.py").read_text())
        self.assertLess(
            staging.index("Recheck current Infra Staging source before OIDC"),
            staging.index("Configure AWS credentials with OIDC"),
        )
        self.assertLess(
            staging.index("Recheck current Backend Staging source before OIDC"),
            staging.index("Configure AWS credentials with OIDC"),
        )
        self.assertLess(
            staging.index("Reject unsafe partial rerun before requesting credentials"),
            staging.index("Configure AWS credentials with OIDC"),
        )
        self.assertLess(
            staging.index("Reject unsafe partial rerun before requesting credentials"),
            staging.index("Verify and publish immutable Backend bundle"),
        )
        self.assertLess(
            staging.index("Recheck Backend Staging source immediately before SSM"),
            staging.index("Deploy Backend through verified SSM transaction"),
        )
        self.assertLess(
            staging.index("Recheck current Infra Staging source immediately before SSM"),
            staging.index("Deploy Backend through verified SSM transaction"),
        )
        backend_ref_check = (ROOT / "scripts/check_backend_staging_ref.py").read_text()
        infra_ref_check = (ROOT / "scripts/check_infra_staging_ref.py").read_text()
        self.assertIn("wait_for_latest_backend_ci_run", backend_ref_check)
        self.assertIn("wait_for_latest_infra_ci_run", infra_ref_check)
        self.assertNotIn("SOURCE_REPO_READ_TOKEN", infra_ref_check)

    def test_backend_release_id_includes_run_attempt_across_bundle_and_receipt(self):
        staging = (ROOT / ".github/workflows/staging-backend-deploy.yml").read_text()
        self.assertIn(
            'RELEASE_ID="stg-be-${SOURCE_SHA:0:12}-${GITHUB_RUN_ID}-a${GITHUB_RUN_ATTEMPT}"',
            staging,
        )
        self.assertIn("RUN_ATTEMPT: ${{ github.run_attempt }}", staging)
        self.assertIn('"releaseId": os.environ["RELEASE_ID"]', staging)
        self.assertIn(
            "staging-backend-release-${{ steps.resolve.outputs.release_id }}", staging
        )
        self.assertIn("RELEASE_ID: ${{ needs.validate-backend.outputs.release_id }}", staging)

        images = {
            "servicedesk-api": "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "a" * 64,
            "servicedesk-worker": "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "b" * 64,
            "servicedesk-database": "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "c" * 64,
        }
        for release_id in (
            "stg-be-abcdef123456-12345",
            "stg-be-abcdef123456-12345-a2",
        ):
            manifest = {
                "releaseId": release_id,
                "sources": {"ai-it-service-desk": "d" * 40},
                "images": images,
            }
            data = release_bundle.package(manifest, "staging", "e" * 40)
            release_bundle.verify(data, release_bundle.sha(data), "staging")
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
                packaged = json.load(archive.extractfile("release.json"))
            self.assertEqual(packaged["releaseId"], release_id)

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
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            images = archive.extractfile("images.env").read().decode()
        self.assertIn("API_IMAGE=", images)
        self.assertIn("WORKER_IMAGE=", images)
        self.assertIn("DATABASE_IMAGE=", images)
        self.assertNotIn("AI_IMAGE=", images)
        self.assertNotIn("WEB_IMAGE=", images)

    def test_backend_ssm_ai_ready_timeout_writes_failure_for_ack_waiter(self):
        env = {
            "DEPLOY_ENV": "staging",
            "RUN_ID": "12345",
            "RUN_ATTEMPT": "2",
            "INFRA_SHA": "a" * 40,
            "BUNDLE_SHA": "b" * 64,
            "AWS_REGION": "ap-southeast-2",
            "RELEASE_BUCKET": "release-bucket",
            "RELEASE_ACCOUNT_ID": "123456789012",
            "RELEASE_ID": "stg-be-123456789abc-12345-a2",
            "HEALTH_URL": "https://api-staging.example.invalid/health",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            module = runpy.run_path(
                str(ROOT / "scripts/deploy_backend_release_ssm.py"),
                run_name="backend_release_ssm_test",
            )
            command = module["host_start_command"]()
            ack_command = module["host_ack_command"]()
        marker = "printf 'status=1 stage=ai_ready\\n' > \"$WORK/failed.tmp\""
        self.assertIn(marker, command)
        self.assertIn('mv "$WORK/failed.tmp" "$WORK/failed"', command)
        self.assertLess(
            command.index(marker),
            command.index('DEPLOY_ENV=staging RELEASE_ARCHIVE="$ARCHIVE"'),
        )
        self.assertIn('if [ -f "$FAILED" ]; then cat "$FAILED" >&2; exit 1; fi', ack_command)
        self.assertIn("--run-attempt 2", ack_command)
        payload = command.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        compile(payload, "<generated-backend-ssm-bootstrap>", "exec")
        self.assertIn('current.json', command)
        self.assertIn('previous_web', command)
        self.assertIn('workflow', command)
        self.assertIn('ARCHIVE="$WORK/payload.tar.gz"', command)
        self.assertIn('aws s3api get-object', command)
        self.assertIn('if current.exists():', payload)
        self.assertIn('validate_allowed_origin(env_values.get("ALLOWED_ORIGIN", ""))', payload)
        self.assertIn('first_install = False', payload)
        self.assertIn('first_install = True', payload)
        self.assertIn('"baseline": baseline', payload)
        self.assertIn('"first_install": first_install', payload)
        self.assertIn('"previous_web": baseline.get("web") if baseline else None', payload)
        self.assertNotIn('Backend-only deployment requires an existing release with verified Web metadata', payload)

    def test_backend_ack_checks_active_ai_runtime_and_web_health(self):
        ack = (ROOT / "scripts/ack_backend_release.py").read_text()
        self.assertIn("supportflow-staging-ai-runtime", ack)
        self.assertIn("supportflow-production-ai-runtime", ack)
        self.assertIn("supportflow-staging-ai-network", ack)
        self.assertIn("supportflow-production-ai-network", ack)
        self.assertIn("urllib.request.urlopen", ack)
        self.assertIn("deliver(job, proof)", ack)

    def test_backend_workflows_avoid_shell_backtick_execution_and_direct_vars_interpolation(self):
        for name in ("staging-backend-deploy.yml", "production-backend-deploy.yml"):
            with self.subTest(workflow=name):
                text = (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
                self.assertNotIn('echo "- Source: `', text)
                self.assertNotIn('echo "- Release: `', text)
                self.assertNotIn('echo "- API: `', text)
                self.assertNotIn('echo "- Worker: `', text)
                self.assertNotIn('echo "- Migrator: `', text)
                self.assertNotIn('test -n "${{ vars.', text)
                self.assertIn("scripts/verify_ai_digest_artifact.py", text)
                self.assertIn("actions/checkout@v4", text.split("  deploy-backend-", 1)[0])
                self.assertIn("IMAGE_REPO: supportflow-ai/ai-it-service-desk", text)
                self.assertIn("CI_RUN_ID: ${{ steps.backend-ci.outputs.run_id }}", text)
                self.assertNotIn("packages: read", text)
                self.assertNotIn("docker/login-action", text)
                self.assertNotIn("docker buildx imagetools inspect", text)
                self.assertIn("merge-multiple: true", text)


if __name__ == "__main__":
    unittest.main()
