import unittest
import test_release_manifest as manifests


class AttachmentHardeningComposeTests(unittest.TestCase):
    def test_each_backend_receives_candidate_storage_scanner_and_disabled_retention(self):
        checker = manifests.ReleaseComposeTests()
        profiles = [(['compose.yaml', 'compose.local.yaml'], '.env.local.example'),
                    (['deploy/compose.system.yml'], 'deploy/example.env'),
                    (['deploy/compose.release.yml'], 'deploy/example.env')]
        for files, sample in profiles:
            config = checker.config('staging', *files, env_file=sample,
                                    R2_ENDPOINT='https://storage.test.invalid', R2_BUCKET='private-test',
                                    R2_ACCESS_KEY_ID='synthetic-id', R2_SECRET_ACCESS_KEY='synthetic-secret',
                                    ATTACHMENT_SCANNER_HOST='private-scanner', ATTACHMENT_ORPHAN_RETENTION_HOURS='')
            for service in ['api-1', 'api-2', 'worker']:
                with self.subTest(profile=files[0], service=service):
                    env = config['services'][service]['environment']
                    self.assertEqual(env['R2__Endpoint'], 'https://storage.test.invalid')
                    self.assertEqual(env['R2__Bucket'], 'private-test')
                    self.assertEqual(env['R2__UploadExpirySeconds'], '900')
                    self.assertEqual(env['R2__DownloadExpirySeconds'], '300')
                    self.assertEqual(env['Attachments__MalwareScanning__Host'], 'private-scanner')
                    self.assertEqual(env['Attachments__MalwareScanning__Port'], '3310')
                    self.assertEqual(env['Attachments__OrphanRetentionHours'], '')
