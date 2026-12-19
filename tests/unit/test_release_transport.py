import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from scripts import release_transport as t


class TransportTests(unittest.TestCase):
    def test_download_fails_before_extract(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,RELEASE_ACCOUNT_ID='1',RELEASE_BUCKET='test'):
            root = Path(tmp)
            approval = dict(project='staging',sha256='a'*64,infra_sha='b'*40)
            for effect in [subprocess.CalledProcessError(1,['aws']),lambda args,**kw:Path(args[-1]).write_bytes(b'bad')]:
                with patch.object(t.subprocess,'run',side_effect=effect):
                    with self.assertRaises((ValueError,subprocess.CalledProcessError)):
                        t.prepare(approval,root)
                self.assertFalse((root/'verified').exists())

    def test_invalid_key(self):
        for project in ('../staging','staging/',''):
            with self.assertRaises(ValueError):
                t.location(project,'a'*40,'b'*64)
