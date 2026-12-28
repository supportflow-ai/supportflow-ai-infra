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
            "\\n      - name:", 1
        )[0]
        self.assertIn("branch=main", step)
        self.assertIn("event=push", step)
        self.assertIn("head_sha={sha}", step)
        self.assertIn('r.get("head_branch") == "main"', step)
        self.assertIn('r.get("head_sha") == sha', step)
        self.assertIn('r.get("conclusion") != "success"', step)


class StagingReleaseWorkflowTests(unittest.TestCase):
    def test_build_job_step_ids_are_unique(self):
        import re

        flow = (ROOT / ".github/workflows/staging-release.yml").read_text(encoding="utf-8")
        build_job = flow.split("  build-publish-release:\n", 1)[1].split(
            "\n\n  isolated-smoke:", 1
        )[0]
        step_ids = re.findall(r"^        id: ([A-Za-z0-9_-]+)\s*$", build_job, re.MULTILINE)

        self.assertEqual(len(step_ids), len(set(step_ids)), "GitHub Actions step IDs must be unique within a job")
