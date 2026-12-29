from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]


class DeployReleaseEc2Tests(unittest.TestCase):
    def setUp(self):
        self.script_path = ROOT / "scripts/deploy_release_ec2.sh"
        self.script = self.script_path.read_text(encoding="utf-8")
        self.staging_wf = (ROOT / ".github/workflows/staging-release.yml").read_text(encoding="utf-8")
        self.prod_wf = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8")

    def test_deploy_script_bash_syntax(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not available in PATH")
        result = subprocess.run([bash, "-n", "scripts/deploy_release_ec2.sh"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deploy_script_enforces_immutable_digests_and_no_trace(self):
        self.assertIn("@sha256:[a-f0-9]{64}", self.script)
        self.assertNotIn("set -x", self.script)
        self.assertIn("previous-images.env", self.script)
        self.assertIn("ROLLBACK SUCCEEDED", self.script)

    def test_deploy_script_runs_production_gates(self):
        self.assertIn("migration check-production", self.script)
        self.assertIn("scripts/check_admin_count.sh", self.script)

    def test_workflows_enforce_least_privilege_and_production_approval(self):
        self.assertIn("permissions: {}", self.staging_wf)
        self.assertIn("permissions: {}", self.prod_wf)
        self.assertIn("environment: production", self.prod_wf)
        self.assertIn("DEPLOY-PRODUCTION", self.prod_wf)


if __name__ == "__main__":
    unittest.main()
