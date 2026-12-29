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
        self.independent_prod_wf = (ROOT / ".github/workflows/production-backend-deploy.yml").read_text(encoding="utf-8")

    def test_deploy_script_bash_syntax(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not available in PATH")
        result = subprocess.run([bash, "-n", "scripts/deploy_release_ec2.sh"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deploy_script_enforces_immutable_digests_and_no_trace(self):
        bundle = (ROOT / "scripts/release_bundle.py").read_text(encoding="utf8")
        self.assertIn("@sha256:[a-f0-9]{64}", bundle)
        self.assertIn("release_host.py", self.script)
        self.assertIn("RELEASE_APPROVAL", self.script)
        self.assertNotIn("set -x", self.script)
        host = (ROOT / "scripts/release_host.py").read_text(encoding="utf8")
        self.assertNotIn("previous-images.env", host)
        self.assertIn("ROLLBACK SUCCEEDED", host)

    def test_deploy_script_runs_production_gates(self):
        from scripts.release_host import Version
        from unittest.mock import Mock
        version = Mock(target="production", root=ROOT)
        Version.migrate(version)
        self.assertEqual([c.args for c in version.compose.call_args_list], [
            ("run","--rm","--no-deps","migration","migrate"),
            ("run","--rm","--no-deps","seed-roles"),
            ("run","--rm","--no-deps","migration","check-production")])
        self.assertEqual(version.run.call_args.args[1],str(ROOT/"scripts/check_admin_count.sh"))

    def test_workflows_enforce_least_privilege_and_production_approval(self):
        self.assertIn("permissions: {}", self.staging_wf)
        self.assertIn("permissions: {}", self.independent_prod_wf)
        self.assertIn("environment: production", self.independent_prod_wf)
        self.assertIn("role-session-name: SupportFlowProductionBackendDeploy", self.independent_prod_wf)
        production_ai = (ROOT / ".github/workflows/production-ai-runtime-deploy.yml").read_text(encoding="utf-8")
        staging_ai = (ROOT / ".github/workflows/staging-ai-runtime-deploy.yml").read_text(encoding="utf-8")
        self.assertIn("environment: production", production_ai)
        self.assertIn("environment: staging", staging_ai)
        self.assertNotIn("production-deploy.yml", self.independent_prod_wf)


if __name__ == "__main__":
    unittest.main()
