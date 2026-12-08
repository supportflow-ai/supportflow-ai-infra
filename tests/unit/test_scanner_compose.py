import os
import subprocess
import unittest
import test_release_manifest as manifests


class ScannerComposeTests(unittest.TestCase):
    def test_overlay_is_private_persistent_and_wired_for_both_stacks(self):
        checker = manifests.ReleaseComposeTests()
        for stack in ('system', 'release'):
            with self.subTest(stack=stack):
                config = checker.config(
                    'staging', f'deploy/compose.{stack}.yml', 'deploy/compose.scanner.yml',
                    COMPOSE_PROFILES='scanner', CLAMAV_CONFIG_PATH='/candidate/config/clamav/clamd.conf')
                scanner = config['services']['clamav']
                self.assertEqual(scanner['profiles'], ['scanner'])
                self.assertEqual(scanner['image'], 'clamav/clamav@sha256:64e30c0bf976198024deb3dc6d5cfe2485fb969c0f73549ba0fdb364b9469614')
                self.assertNotIn('ports', scanner)
                self.assertNotIn('container_name', scanner)
                mounts = {item['target']: item for item in scanner['volumes']}
                self.assertEqual(mounts['/var/lib/clamav']['type'], 'volume')
                self.assertEqual(mounts['/var/lib/clamav']['source'], 'clamav-signatures')
                mount = mounts['/etc/clamav/clamd.conf']
                self.assertEqual(mount['source'], '/candidate/config/clamav/clamd.conf')
                self.assertTrue(mount['read_only'])
                self.assertFalse(mount['bind']['create_host_path'])
                probe = scanner['healthcheck']['test'][1]
                self.assertIn('127.0.0.1 3310', probe)
                self.assertIn('PONG', probe)
                self.assertNotIn('localhost', probe)
                self.assertTrue(config['networks']['scanner-network']['internal'])
                self.assertEqual(set(scanner['networks']), {'scanner-network', 'scanner-updates'})
                for name in ('api-1', 'api-2', 'worker'):
                    service = config['services'][name]
                    self.assertIn('scanner-network', service['networks'])
                    self.assertIn('supportflow-network', service['networks'])
                    self.assertEqual(service['environment']['Attachments__MalwareScanning__Host'], 'clamav')
                    self.assertEqual(service['environment']['Attachments__MalwareScanning__Port'], '3310')
                    self.assertEqual(service['environment']['Attachments__OrphanRetentionHours'], '')
                self.assertNotIn('scanner-network', config['services']['postgres']['networks'])
                if stack == 'system':
                    self.assertNotIn('scanner-network', config['services']['ai-service']['networks'])
                    for name in ('gateway', 'web'):
                        self.assertNotIn('scanner-network', config['services'][name]['networks'])
                else:
                    self.assertNotIn('ai-service', config['services'])
                    self.assertNotIn('gateway', config['services'])
                    self.assertNotIn('web', config['services'])

    def test_overlay_rejects_missing_candidate_config_path(self):
        for stack in ('system', 'release'):
            with self.subTest(stack=stack):
                env = dict(os.environ, CLAMAV_CONFIG_PATH='', DEPLOY_ENV='staging')
                for image, (variable, _) in manifests.release.IMAGES.items():
                    env[variable] = 'ghcr.io/supportflow-ai/' + image + '@sha256:' + 'b' * 64
                result = subprocess.run(
                    ['docker', 'compose', '--env-file', 'deploy/example.env',
                     '-f', f'deploy/compose.{stack}.yml', '-f', 'deploy/compose.scanner.yml',
                     '--profile', 'scanner', 'config', '--quiet'],
                    cwd=manifests.ROOT, env=env, capture_output=True, text=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('CLAMAV_CONFIG_PATH', result.stderr)


if __name__ == '__main__':
    unittest.main()
