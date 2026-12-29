"""Chạy trong python:3.12-alpine dùng một lần, không gắn Docker socket."""
import fcntl
import json
import multiprocessing
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import release_host


def hold(path, ready, finish):
    with open(path,'a') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        ready.set()
        finish.wait(20)


class LockTests(unittest.TestCase):
    def test_competing_rollouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            approval = Path(tmp)/'approval.json'
            approval.write_text(json.dumps({}))
            for project in ('staging','production','ai-runtime'):
                for lock in ('release',project):
                    ready,finish = multiprocessing.Event(),multiprocessing.Event()
                    owner = multiprocessing.Process(target=hold,
                        args=('/var/lock/supportflow-'+lock+'.lock',ready,finish))
                    owner.start()
                    try:
                        self.assertTrue(ready.wait(5))
                        with patch.object(sys,'argv',['test',project,'bundle',str(approval)]), \
                             patch.object(release_host,'deploy') as deploy:
                            with self.assertRaises(BlockingIOError):
                                release_host.main()
                            deploy.assert_not_called()
                    finally:
                        finish.set()
                        owner.join(5)
                    self.assertEqual(owner.exitcode,0)


if __name__=='__main__':
    unittest.main()
