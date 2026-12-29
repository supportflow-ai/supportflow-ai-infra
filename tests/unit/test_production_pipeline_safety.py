import pathlib
import unittest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]


class ProductionPipelineSafetyTests(unittest.TestCase):
    def load_workflow(self, path):
        return yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))

    def test_legacy_combined_production_workflow_is_removed(self):
        self.assertFalse((ROOT / ".github/workflows/production-deploy.yml").exists())

    def test_backend_and_ai_production_workflows_are_independent_manual_dispatches(self):
        backend = self.load_workflow(".github/workflows/production-backend-deploy.yml")
        ai = self.load_workflow(".github/workflows/ai-service-deploy.yml")
        self.assertEqual(list(backend[True]), ["workflow_dispatch"])
        self.assertEqual(list(ai[True]), ["workflow_dispatch"])

        backend_deploy = backend["jobs"]["deploy-backend-production"]
        ai_deploy = ai["jobs"]["deploy-shared-ai"]
        self.assertIn("inputs.confirm_production == 'DEPLOY-PRODUCTION'", backend_deploy["if"])
        self.assertIn("inputs.confirm_ai_production == 'DEPLOY-PRODUCTION-AI'", ai_deploy["if"])
        self.assertIn("scripts/deploy_release_ec2.sh", "\n".join(s.get("run", "") for s in backend_deploy["steps"]))
        self.assertIn("scripts/deploy_ai_runtime_ec2.sh", "\n".join(s.get("run", "") for s in ai_deploy["steps"]))
        self.assertEqual(ai_deploy["env"]["AI_ENVIRONMENT"], "production")
        self.assertEqual(ai_deploy["env"]["AI_ENV_FILE"], "deploy/.env.ai-production")

    def test_staging_ai_workflow_targets_only_staging_ai(self):
        ai = self.load_workflow(".github/workflows/staging-ai-runtime-deploy.yml")
        self.assertEqual(list(ai[True]), ["workflow_dispatch"])
        deploy = ai["jobs"]["deploy-staging-ai"]
        self.assertIn("inputs.confirm_staging_ai == 'DEPLOY-STAGING-AI'", deploy["if"])
        self.assertEqual(deploy["env"]["AI_ENVIRONMENT"], "staging")
        self.assertEqual(deploy["env"]["AI_ENV_FILE"], "deploy/.env.ai-staging")
        self.assertIn('AI_ENVIRONMENT="staging"', "\n".join(s.get("run", "") for s in deploy["steps"]))

    def test_backend_digest_resolver_captures_and_redacts_errors(self):
        src = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8")
        self.assertIn('2>"$INSPECT_ERR"', src)
        self.assertIn("GHCR denied read access", src)
        self.assertIn("GHCR tag not found", src)
        self.assertIn("[REDACTED_TOKEN]", src)
        self.assertIn("^[[:space:]]*Digest:[[:space:]]+sha256:[0-9a-f]{64}[[:space:]]*$", src)


if __name__ == "__main__":
    unittest.main()
