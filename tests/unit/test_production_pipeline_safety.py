import pathlib
import unittest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


class ProductionPipelineSafetyTests(unittest.TestCase):
    def load_workflow(self, path):
        return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))

    def test_legacy_combined_production_workflow_is_removed(self):
        self.assertFalse((ROOT / ".github/workflows/production-deploy.yml").exists())

    def test_backend_production_is_independent_and_approval_gated(self):
        backend = self.load_workflow(".github/workflows/production-backend-deploy.yml")
        self.assertEqual(list(backend[True]), ["workflow_dispatch"])
        deploy = backend["jobs"]["deploy-backend-production"]
        self.assertEqual(deploy["environment"], "production")
        self.assertIn("production", deploy["name"].lower())
        self.assertIn("confirm_production", backend[True]["workflow_dispatch"]["inputs"])
        self.assertIn("inputs.confirm_production == 'DEPLOY-PRODUCTION'", deploy["if"])
        source = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8")
        self.assertIn("scripts/deploy_backend_release_ssm.py", source)
        self.assertNotIn("AI_IMAGE", deploy.get("env", {}))

    def test_ai_staging_and_production_have_independent_workflows_and_projects(self):
        staging = self.load_workflow(".github/workflows/staging-ai-runtime-deploy.yml")
        production = self.load_workflow(".github/workflows/production-ai-runtime-deploy.yml")
        self.assertEqual(list(staging[True]), ["workflow_dispatch"])
        self.assertEqual(list(production[True]), ["workflow_dispatch"])

        staging_job = staging["jobs"]["deploy-staging-ai-runtime"]
        production_job = production["jobs"]["deploy-production-ai-runtime"]
        self.assertEqual(staging_job["environment"], "staging")
        self.assertEqual(production_job["environment"], "production")
        self.assertIn("DEPLOY-STAGING-AI", staging_job["if"])
        self.assertIn("DEPLOY-PRODUCTION-AI", production_job["if"])

        staging_compose = self.load_compose("deploy/compose.ai-staging-ec2.yml")
        production_compose = self.load_compose("deploy/compose.ai-ec2.yml")
        self.assertEqual(staging_compose["networks"]["staging-ai"]["name"], "supportflow-staging-ai-network")
        self.assertEqual(production_compose["networks"]["production-ai"]["name"], "supportflow-production-ai-network")
        self.assertEqual(staging_compose["name"], "supportflow-staging-ai-runtime")
        self.assertEqual(production_compose["name"], "supportflow-production-ai-runtime")

    def load_compose(self, path):
        import subprocess
        env = dict(__import__("os").environ)
        env.update({
            "AI_IMAGE": "ghcr.io/supportflow-ai/ai-service@sha256:" + "a" * 64,
            "AI_STAGING_S2S_TOKEN": "staging-token-aaaaaaaaaaaaaaaaaaaaaaaa",
            "AI_PRODUCTION_S2S_TOKEN": "production-token-bbbbbbbbbbbbbbbbbbbbbbbb",
            "AI_EMBEDDING_CACHE_REVISION": "test-model-cache-v1",
            "CLAMAV_CONFIG_PATH": "/candidate/config/clamav/clamd.conf",
        })
        result = subprocess.run(
            ["docker", "compose", "--env-file", "deploy/ai-staging-runtime.env.example" if "staging" in path else "deploy/.env.production-ai-runtime.example",
             "-f", path, "config", "--format", "json"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        import json
        return json.loads(result.stdout)

    def test_backend_runtime_joins_only_environment_matching_ai_network(self):
        import subprocess, json, os
        env = dict(os.environ)
        env.update({
            "DEPLOY_ENV": "staging",
            "AI_RUNTIME_NETWORK_NAME": "supportflow-staging-ai-network",
            "API_IMAGE": "ghcr.io/supportflow-ai/servicedesk-api@sha256:" + "a" * 64,
            "WORKER_IMAGE": "ghcr.io/supportflow-ai/servicedesk-worker@sha256:" + "b" * 64,
            "DATABASE_IMAGE": "ghcr.io/supportflow-ai/servicedesk-database@sha256:" + "c" * 64,
        })
        result = subprocess.run(
            ["docker", "compose", "--env-file", "deploy/example.env", "-f", "deploy/compose.release.yml", "config", "--format", "json"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        config = json.loads(result.stdout)
        self.assertEqual(config["networks"]["ai-runtime"]["name"], "supportflow-staging-ai-network")
        self.assertNotIn("ai-service", config["services"])
        for name in ("api-1", "api-2", "worker"):
            self.assertIn("ai-runtime", config["services"][name]["networks"])


if __name__ == "__main__":
    unittest.main()
