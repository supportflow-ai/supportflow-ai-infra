import os
from pathlib import Path
import tempfile
import unittest

from scripts.reconcile_gateway import ensure_state_directory


class GatewayStateDirectoryTests(unittest.TestCase):
    def test_creates_all_parent_directories_with_traversal_permissions_under_restrictive_umask(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "supportflow"
            previous = os.umask(0o077)
            try:
                ensure_state_directory(root / "pools", root)
                ensure_state_directory(root / "availability", root)
            finally:
                os.umask(previous)

            for path in (root, root / "pools", root / "availability"):
                with self.subTest(path=path):
                    self.assertTrue(path.is_dir())
                    self.assertFalse(path.is_symlink())
                    self.assertEqual(path.stat().st_mode & 0o777, 0o755)

    def test_repairs_permissions_on_existing_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "supportflow"
            pools = root / "pools"
            pools.mkdir(parents=True, mode=0o700)
            root.chmod(0o700)
            pools.chmod(0o700)

            ensure_state_directory(pools, root)

            self.assertEqual(root.stat().st_mode & 0o777, 0o755)
            self.assertEqual(pools.stat().st_mode & 0o777, 0o755)

    @unittest.skipUnless(hasattr(os, "symlink"), "symlinks are unavailable")
    def test_rejects_symlink_state_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target"
            target.mkdir()
            link = root / "link"
            link.symlink_to(target, target_is_directory=True)

            with self.assertRaisesRegex(RuntimeError, "Unsafe Gateway state directory"):
                ensure_state_directory(link, link)


if __name__ == "__main__":
    unittest.main()
