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

        self.assertIn("openssl rand -base64 32", step)
        self.assertIn("demo_password", step)
        self.assertIn("::add-mask::", step)
        self.assertLess(step.index("::add-mask::"), step.index("GITHUB_ENV"))


if __name__ == "__main__":
    unittest.main()
