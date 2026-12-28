import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from scripts.release_bundle import sha
from scripts.release_decision import reconcile_host
from scripts.reconcile_pending import scan


@unittest.skipUnless(os.name=='posix','Khóa host cần Linux')
class HostReconcileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.owner = ['supportflow-ai/supportflow-ai-infra','staging-release.yml','staging',5,2]
        self.state = self.root/'staging'
        self.job = self.state/'runs'/sha(json.dumps(self.owner).encode())
        self.job.mkdir(parents=True)
        self.pending = self.state/'pending.json'
        self.current = self.state/'current.json'
        self.current.write_text('{"id":"A"}')
        self.record = dict(owner=self.owner,before='web-A',after='web-B',baseline={'id':'A'},
                           phase='restored',id='B',sha256='digest',config_sha256='config')
        self.observed = dict(owner=self.owner,web='web-B',version=1)
        self.alias = Mock(side_effect=lambda project:dict(self.observed))
        self.runtime = Mock(return_value=True)
        self.smoke = Mock(return_value=True)
        self.swap = Mock(side_effect=self.update)
        self.save()

    def save(self):
        self.pending.write_text(json.dumps(self.record))

    def update(self,project,old,new):
        if old!=self.observed:
            return False
        self.observed.update(web=new,version=old['version']+1)
        return True

    def execute(self):
        return reconcile_host(self.root,self.owner,self.runtime,self.alias,self.swap,self.smoke,self.root)

    def test_cancel_after_switch_is_idempotent(self):
        self.assertEqual(self.execute(),'restore')
        self.assertEqual(self.execute(),'already-restored')
        self.assertEqual(self.observed['web'],'web-A')
        self.swap.assert_called_once()

    def test_schedule_scans_only_pending_project(self):
        def invoke(action,project,*args):
            self.assertEqual(project,'staging')
            return {'verify-host':self.runtime,'read-alias':self.alias,
                    'compare-exchange':self.swap,'smoke':self.smoke}[action](project,*args)
        scan(self.root,invoke,self.root)
        scan(self.root,invoke,self.root)
        self.swap.assert_called_once()
        self.assertEqual(self.observed['web'],'web-A')

    def test_first_install_removes_alias(self):
        self.current.unlink()
        self.record.update(baseline=None,before=None)
        self.save()
        self.assertEqual(self.execute(),'remove')
        self.smoke.assert_called_with('staging',None)

    def test_lost_reply_after_commit_does_not_revert(self):
        self.record.update(phase='ready')
        self.save()
        self.current.write_text(json.dumps(dict(self.record,web='web-B')))
        self.assertEqual(self.execute(),'verify')
        self.assertEqual(self.execute(),'already-committed')
        self.swap.assert_not_called()

    def test_outside_change_before_write_blocks(self):
        self.alias.side_effect=[self.observed,dict(self.observed,version=2)]
        with self.assertRaises(ValueError):
            self.execute()
        self.swap.assert_not_called()
        self.assertTrue(self.pending.exists())

    def test_smoke_failure_blocks_and_replay_does_not_write_again(self):
        self.smoke.return_value=False
        with self.assertRaises(ValueError):
            self.execute()
        self.assertTrue(self.pending.exists())
        self.smoke.return_value=True
        self.assertEqual(self.execute(),'verify')
        self.swap.assert_called_once()

    def test_unconfirmed_rollback_or_owner_mismatch_blocks(self):
        for change in (dict(phase='rolling'),dict(owner=['other'])):
            self.pending.write_text(json.dumps(self.record|change))
            with self.assertRaises(ValueError):
                self.execute()
            self.assertTrue(self.pending.exists())
            self.swap.assert_not_called()

    def test_backend_release_reconciles_without_touching_web_alias(self):
        owner = ['supportflow-ai/supportflow-ai-infra','staging-backend-deploy.yml',
                 'staging',11,1]
        state = self.root/'staging'
        job = state/'runs'/sha(json.dumps(owner).encode())
        job.mkdir(parents=True)
        pending = state/'pending.json'
        current = state/'current.json'
        current.write_text(json.dumps(dict(id='A',sha256='a'*64,config_sha256='b'*64,owner=['old'])))
        baseline = json.loads(current.read_text())
        record = dict(owner=owner,before=None,after=None,baseline=baseline,phase='restored',
                      id='B',sha256='c'*64,config_sha256='d'*64,ai='ai-digest')
        pending.write_text(json.dumps(record))
        runtime = Mock(return_value=True)
        alias = Mock(side_effect=AssertionError('Backend-only release must not inspect Vercel alias'))
        result = reconcile_host(self.root,owner,runtime,alias,Mock(),Mock(),self.root)
        self.assertEqual(result,'verify')
        self.assertFalse(pending.exists())
        runtime.assert_called_once_with('staging',baseline)
        alias.assert_not_called()

    def test_staging_ai_runtime_reconciles_without_touching_web_alias(self):
        owner = ['supportflow-ai/supportflow-ai-infra','staging-ai-runtime-deploy.yml',
                 'staging-ai-runtime',9,1]
        state = self.root/'staging-ai-runtime'
        job = state/'runs'/sha(json.dumps(owner).encode())
        job.mkdir(parents=True)
        pending = state/'pending.json'
        current = state/'current.json'
        ai = 'ghcr.io/supportflow-ai/ai-service@sha256:' + 'a' * 64
        record = dict(owner=owner,before=None,after=None,baseline=None,phase='restored',
                      id='stg-ai-1',sha256='b'*64,config_sha256='c'*64,ai=ai)
        pending.write_text(json.dumps(record))
        runtime, smoke = Mock(return_value=True), Mock(return_value=True)
        alias, swap = Mock(side_effect=AssertionError('AI runtime must not change Web alias')), Mock()
        result = reconcile_host(self.root,owner,runtime,alias,swap,smoke,self.root)
        self.assertEqual(result,'verify')
        self.assertFalse(pending.exists())
        saved = json.loads((job/'result.json').read_text())
        self.assertEqual(saved['phase'],'restored')
        runtime.assert_called_once_with('staging-ai-runtime',None)
        smoke.assert_called_once_with('staging-ai-runtime',None)
        alias.assert_not_called()
        swap.assert_not_called()

    def test_locked_host_waits(self):
        import fcntl
        with (self.root/'supportflow-release.lock').open('a') as handle:
            fcntl.flock(handle,fcntl.LOCK_EX)
            self.assertEqual(self.execute(),'wait')
        self.alias.assert_not_called()
