import io
import os
from contextlib import redirect_stderr
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import release_bundle as bundle
from scripts import release_transport as transport


class ReleaseTransportTests(unittest.TestCase):
    def setUp(self):
        self.commit = 'a' * 40
        manifest = {'releaseId': 'transport-test', 'images': {
            name: f'ghcr.io/supportflow-ai/{name}@sha256:' + 'b' * 64
            for name in bundle.IMAGES
        }}
        self.payload = bundle.package(manifest, 'staging-ai-runtime', self.commit)
        self.digest = bundle.sha(self.payload)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local = Path(self.tmp.name) / 'bundle.tar.gz'
        self.local.write_bytes(self.payload)
        self.env = patch.dict(os.environ, {
            'RELEASE_BUCKET': 'release-bucket',
            'RELEASE_ACCOUNT_ID': '123456789012',
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_new_object_is_published(self):
        with patch.object(transport, '_aws') as aws:
            transport.transfer('put-object', 'staging-ai-runtime',
                               self.commit, self.digest, self.local)
        aws.assert_called_once()
        self.assertIn('--if-none-match', aws.call_args.args[0])

    def test_existing_identical_object_is_idempotent_success(self):
        def aws(args):
            if args[2] == 'put-object':
                raise subprocess.CalledProcessError(
                    1, args, stderr='An error occurred (PreconditionFailed)')
            Path(args[-1]).write_bytes(self.payload)

        with patch.object(transport, '_aws', side_effect=aws) as mocked:
            transport.transfer('put-object', 'staging-ai-runtime',
                               self.commit, self.digest, self.local)
        self.assertEqual(mocked.call_count, 2)

    def test_existing_corrupt_object_fails_closed(self):
        def aws(args):
            if args[2] == 'put-object':
                raise subprocess.CalledProcessError(
                    1, args, stderr='An error occurred (PreconditionFailed)')
            Path(args[-1]).write_bytes(b'not-the-release-bundle')

        with patch.object(transport, '_aws', side_effect=aws):
            with self.assertRaises(ValueError):
                transport.transfer('put-object', 'staging-ai-runtime',
                                   self.commit, self.digest, self.local)

    def test_aws_failure_writes_service_error_to_stderr(self):
        failure = subprocess.CalledProcessError(
            254, ['aws', 's3api', 'put-object'],
            stderr='An error occurred (AccessDenied) when calling PutObject')
        output = io.StringIO()
        with patch('scripts.release_transport.subprocess.run', side_effect=failure):
            with redirect_stderr(output):
                with self.assertRaises(subprocess.CalledProcessError):
                    transport._aws(['aws', 's3api', 'put-object'])
        self.assertIn('AccessDenied', output.getvalue())


if __name__ == '__main__':
    unittest.main()
