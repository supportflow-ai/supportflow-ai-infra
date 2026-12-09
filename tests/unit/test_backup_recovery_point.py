import io
import hashlib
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
        payload = b"hello world!"
        digest = hashlib.sha256(payload).hexdigest()
        client.head_object.return_value = {
            "ContentLength": len(payload),
            "Metadata": {"sha256": digest},
        }
        client.get_object.return_value = {"Body": io.BytesIO(payload)}
        verify_uploaded_object(client, "backup-bucket", "path/object", len(payload), digest)

    def test_rejects_s3_size_mismatch(self):
        client = Mock()
        payload = b"hello world!"
        digest = hashlib.sha256(payload).hexdigest()
        client.head_object.return_value = {"ContentLength": len(payload) - 1, "Metadata": {"sha256": digest}}
        with self.assertRaises(RuntimeError):
            verify_uploaded_object(client, "backup-bucket", "path/object", len(payload), digest)

    def test_rejects_s3_checksum_metadata_mismatch(self):
        client = Mock()
        payload = b"hello world!"
        digest = hashlib.sha256(payload).hexdigest()
        client.head_object.return_value = {"ContentLength": len(payload), "Metadata": {"sha256": "b" * 64}}
        with self.assertRaises(RuntimeError):
            verify_uploaded_object(client, "backup-bucket", "path/object", len(payload), digest)

    def test_rejects_s3_readback_content_mismatch(self):
        client = Mock()
        expected = b"hello world!"
        different = b"hello world?"
        digest = hashlib.sha256(expected).hexdigest()
        client.head_object.return_value = {"ContentLength": len(expected), "Metadata": {"sha256": digest}}
        client.get_object.return_value = {"Body": io.BytesIO(different)}
        with self.assertRaises(RuntimeError):
            verify_uploaded_object(client, "backup-bucket", "path/object", len(expected), digest)


if __name__ == "__main__":
    unittest.main()
