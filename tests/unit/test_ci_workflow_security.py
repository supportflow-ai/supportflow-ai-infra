from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CIWorkflowSecurityTests(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

    def test_disposable_smoke_receives_r2_ci_credentials(self):
        smoke = self.workflow.split("  smoke:\n", 1)[1].split("\n  r2-live-smoke:", 1)[0]
        env = smoke.split("    env:\n", 1)[1].split("\n    steps:", 1)[0]

        for setting in (
            "R2_ENDPOINT: ${{ secrets.R2_ENDPOINT }}",
            "R2_ACCESS_KEY_ID: ${{ secrets.R2_ACCESS_KEY_ID }}",
            "R2_SECRET_ACCESS_KEY: ${{ secrets.R2_SECRET_ACCESS_KEY }}",
            "R2_BUCKET: ${{ vars.R2_CI_BUCKET }}",
        ):
            with self.subTest(setting=setting):
                self.assertIn(setting, env)

    def test_disposable_otp_key_is_masked_before_export(self):
        start = self.workflow.index("- name: Generate disposable CI credentials and env file")
        step = self.workflow[start:].split("\n      - name:", 1)[0]

        self.assertIn("::add-mask::", step)
        self.assertLess(step.index("::add-mask::"), step.index("GITHUB_ENV"))


if __name__ == "__main__":
    unittest.main()


class InfraCiGateTests(unittest.TestCase):
    def test_production_backend_dispatch_waits_for_exact_main_ci_sha(self):
        flow = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf8")
        step = flow.split("- name: Wait for successful Backend CI on exact Production SHA", 1)[1].split(
            "\n      - name:", 1
        )[0]
        self.assertIn("branch=main", step)
        self.assertIn("event=push", step)
        self.assertIn("head_sha={sha}", step)
        self.assertIn('r.get("head_branch") == "main"', step)
        self.assertIn('r.get("head_sha") == sha', step)
        self.assertIn('completed[0].get("conclusion") != "success"', step)


class StagingReleaseWorkflowTests(unittest.TestCase):
    def test_legacy_integrated_workflows_are_disabled(self):
        staging = (ROOT / ".github/workflows/staging-release.yml").read_text(encoding="utf-8")
        production = (ROOT / ".github/workflows/production-deploy.yml").read_text(encoding="utf-8")
        self.assertIn("Disabled", staging)
        self.assertIn("Disabled", production)
        self.assertIn("exit 1", staging)
        self.assertIn("exit 1", production)
        self.assertIn("staging-backend-deploy.yml", staging)
        self.assertIn("staging-ai-runtime-deploy.yml", staging)
        self.assertIn("production-backend-deploy.yml", production)
        self.assertIn("production-ai-runtime-deploy.yml", production)
