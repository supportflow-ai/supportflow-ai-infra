import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "validate_branch_flow", ROOT / "scripts/validate_branch_flow.py"
)
branch_flow = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(branch_flow)


class BranchPromotionTests(unittest.TestCase):
    def test_working_branch_can_target_dev(self):
        for head in ("feature/ticket", "fix/infra-ci", "chore/update-docs"):
            with self.subTest(head=head):
                branch_flow.validate_promotion("dev", head)

    def test_protected_or_release_branch_cannot_target_dev(self):
        for head in ("dev", "staging", "main", "master", "release/v1"):
            with self.subTest(head=head), self.assertRaises(ValueError):
                branch_flow.validate_promotion("dev", head)

    def test_only_dev_can_promote_to_staging(self):
        branch_flow.validate_promotion("staging", "dev")
        for head in ("feature/ticket", "main", "fix/infra-ci"):
            with self.subTest(head=head), self.assertRaises(ValueError):
                branch_flow.validate_promotion("staging", head)

    def test_only_staging_can_promote_to_main(self):
        branch_flow.validate_promotion("main", "staging")
        for head in ("dev", "feature/ticket", "fix/infra-ci"):
            with self.subTest(head=head), self.assertRaises(ValueError):
                branch_flow.validate_promotion("main", head)

    def test_rejects_unknown_target_and_missing_branches(self):
        for base, head in (("", "feature/a"), ("dev", ""), ("production", "staging")):
            with self.subTest(base=base, head=head), self.assertRaises(ValueError):
                branch_flow.validate_promotion(base, head)


if __name__ == "__main__":
    unittest.main()
