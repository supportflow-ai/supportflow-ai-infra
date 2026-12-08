from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class R2BackupScriptTests(unittest.TestCase):
    def setUp(self):
        self.backup = (ROOT / "scripts/backup_postgres_r2.sh").read_text(encoding="utf-8")
        self.restore = (ROOT / "scripts/restore_postgres_r2_disposable.sh").read_text(encoding="utf-8")

    def test_backup_requires_tls_dedicated_bucket_and_client_side_encryption(self):
        for setting in (
            "POSTGRES_CONTAINER",
            "POSTGRES_USER",
            "POSTGRES_DB",
            "R2_ENDPOINT",
            "R2_BACKUP_BUCKET",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AGE_RECIPIENT",
        ):
            with self.subTest(setting=setting):
                self.assertIn('"' + '$' + '{' + setting + ':?', self.backup)
        self.assertIn('[[ "$R2_ENDPOINT" == https://* ]]', self.backup)
        self.assertIn('age --recipient "$AGE_RECIPIENT"', self.backup)
        self.assertIn("pg_restore --list", self.backup)

    def test_backup_uploads_and_verifies_archive_before_publishing_manifest(self):
        archive_upload = self.backup.index('aws s3 cp "$ENCRYPTED_FILE"')
        remote_download = self.backup.index("get-object")
        remote_checksum = self.backup.index("REMOTE_SHA256")
        manifest_upload = self.backup.index('aws s3 cp "$MANIFEST_FILE"')
        self.assertLess(archive_upload, remote_download)
        self.assertLess(remote_download, remote_checksum)
        self.assertLess(remote_checksum, manifest_upload)
        self.assertIn('cmp --silent "$MANIFEST_FILE" "$REMOTE_MANIFEST"', self.backup)

    def test_backup_does_not_delete_remote_objects_or_prune_local_backup_sets(self):
        self.assertNotIn("delete-object", self.backup)
        self.assertNotIn("s3 rm", self.backup)
        self.assertIn("trap cleanup EXIT", self.backup)

    def test_restore_requires_explicit_disposable_target_and_checks_empty_database(self):
        self.assertIn("RESTORE_TARGET_CONFIRMATION:-}", self.restore)
        self.assertIn('== "DISPOSABLE_TARGET_ONLY"', self.restore)
        self.assertIn("^(restore|disposable)_", self.restore)
        self.assertIn("RESTORE_DOCKER_CONTEXT", self.restore)
        self.assertIn("USER_TABLE_COUNT", self.restore)
        self.assertIn('[[ "$USER_TABLE_COUNT" == "0" ]]', self.restore)

    def test_restore_verifies_both_hashes_before_any_database_write(self):
        plain_check = self.restore.index("ACTUAL_PLAIN_SHA")
        empty_check = self.restore.index("USER_TABLE_COUNT")
        restore_call = self.restore.index('pg_restore -U "$RESTORE_POSTGRES_USER" -d "$RESTORE_POSTGRES_DB"')
        self.assertLess(plain_check, empty_check)
        self.assertLess(empty_check, restore_call)
        self.assertIn("--single-transaction --exit-on-error --no-owner --no-privileges", self.restore)

    def test_restore_never_starts_or_stops_application_services(self):
        self.assertNotIn("docker compose", self.restore)
        self.assertNotIn("down -v", self.restore)
        self.assertNotIn("docker rm", self.restore)


if __name__ == "__main__":
    unittest.main()
