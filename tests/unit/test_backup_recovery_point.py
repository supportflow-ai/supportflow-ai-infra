import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from scripts.backup_recovery_point import (
    sha256_file,
    sha256_stream,
    validate_recovery_id,
    verify_uploaded_object,
)


class BackupRecoveryPointTests(unittest.TestCase):
    def test_accepts_safe_recovery_id(self):
        self.assertEqual(validate_recovery_id("prod-20261209T010203Z"), "prod-20261209T010203Z")

    def test_rejects_path_traversal_and_short_ids(self):
        for value in ("../prod", "a", "prod/../../other", "bad id"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_recovery_id(value)

    def test_hashes_and_copies_stream(self):
        source = io.BytesIO(b"supportflow-backup")
        target = io.BytesIO()
        digest, size = sha256_stream(source, target)
        self.assertEqual(size, len(b"supportflow-backup"))
        self.assertEqual(target.getvalue(), b"supportflow-backup")
        self.assertEqual(len(digest), 64)

    def test_hashes_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "db.dump"
            path.write_bytes(b"postgres-dump")
            digest, size = sha256_file(path)
            self.assertEqual(size, len(b"postgres-dump"))
            self.assertEqual(len(digest), 64)

    def test_verifies_s3_size_and_sha_metadata(self):
        client = Mock()
        client.head_object.return_value = {
            "ContentLength": 12,
            "Metadata": {"sha256": "a" * 64},
        }
        verify_uploaded_object(client, "backup-bucket", "path/object", 12, "a" * 64)

    def test_rejects_s3_size_mismatch(self):
        client = Mock()
        client.head_object.return_value = {"ContentLength": 11, "Metadata": {"sha256": "a" * 64}}
        with self.assertRaises(RuntimeError):
            verify_uploaded_object(client, "backup-bucket", "path/object", 12, "a" * 64)

    def test_rejects_s3_checksum_metadata_mismatch(self):
        client = Mock()
        client.head_object.return_value = {"ContentLength": 12, "Metadata": {"sha256": "b" * 64}}
        with self.assertRaises(RuntimeError):
            verify_uploaded_object(client, "backup-bucket", "path/object", 12, "a" * 64)


if __name__ == "__main__":
    unittest.main()
