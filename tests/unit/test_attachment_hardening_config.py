import unittest
import test_release_manifest as manifests


class AttachmentHardeningComposeTests(unittest.TestCase):
    def test_production_apis_share_otp_key_and_receive_smtp_configuration(self):
        checker = manifests.ReleaseComposeTests()
        expected = {'Host': 'smtp.test.invalid', 'Port': '2525', 'EnableSsl': 'false',
                    'UserName': 'synthetic-user', 'Password': 'synthetic-password',
                    'FromAddress': 'otp@test.invalid', 'FromName': 'Test support'}
        for stack in ('system', 'release'):
            config = checker.config(
                'staging', f'deploy/compose.{stack}.yml', OTP_KEY='synthetic-otp-key',
                SMTP_HOST=expected['Host'], SMTP_PORT=expected['Port'],
                SMTP_ENABLE_SSL=expected['EnableSsl'], SMTP_USERNAME=expected['UserName'],
                SMTP_PASSWORD=expected['Password'], SMTP_FROM_ADDRESS=expected['FromAddress'],
                SMTP_FROM_NAME=expected['FromName'])
            for service in ('api-1', 'api-2'):
                with self.subTest(stack=stack, service=service):
                    env = config['services'][service]['environment']
                    self.assertEqual(env['Otp__Key'], 'synthetic-otp-key')
                    self.assertEqual(env['Jwt__ExpiryMinutes'], '60')
                    for key, value in expected.items():
                        self.assertEqual(env.get(f'Email__Smtp__{key}'), value)

    def test_each_backend_receives_candidate_storage_scanner_and_disabled_retention(self):
        checker = manifests.ReleaseComposeTests()
        profiles = [(['compose.yaml', 'compose.local.yaml'], manifests.TEST_ENV_FILE, 'private-scanner'),
                    (['deploy/compose.system.yml'], 'deploy/example.env', 'private-scanner'),
                    # The immutable release stack uses its dedicated private ClamAV service.
                    (['deploy/compose.release.yml'], 'deploy/example.env', 'clamav')]
        for files, sample, expected_scanner_host in profiles:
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
                    self.assertEqual(env['Attachments__MalwareScanning__Host'], expected_scanner_host)
                    self.assertEqual(env['Attachments__MalwareScanning__Port'], '3310')
                    self.assertEqual(env['Attachments__OrphanRetentionHours'], '')
