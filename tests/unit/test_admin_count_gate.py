from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class AdminCountGateTests(unittest.TestCase):
    def test_gate_checks_distinct_admin_accounts_using_normalized_identity_role(self):
        script = (ROOT / "scripts/check_admin_count.sh").read_text(encoding="utf-8")
        self.assertIn("COUNT(DISTINCT u.", script)
        self.assertIn('"AspNetUsers"', script)
        self.assertIn('"AspNetUserRoles"', script)
        self.assertIn('"AspNetRoles"', script)
        self.assertIn('"NormalizedName"', script)
        self.assertIn("chr(65)", script)
        self.assertIn('!= "1"', script)
        self.assertIn("exit 1", script)

    def test_gate_requires_explicit_environment_and_approved_release_files(self):
        script = (ROOT / "scripts/check_admin_count.sh").read_text(encoding="utf-8")
        self.assertIn("COMPOSE_ENV_FILE:", script)
        self.assertIn("RELEASE_IMAGES_ENV_FILE:", script)
        self.assertIn("deploy/compose.release.yml", script)
        self.assertIn("exec -T postgres", script)


if __name__ == "__main__":
    unittest.main()
