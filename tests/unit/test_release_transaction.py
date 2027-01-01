"""Diễn tập giao dịch trên filesystem tạm, thay Docker/NGINX bằng doubles."""
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import release_host as h
from scripts.release_decision import deliver


class TransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state = self.base/'.deploy-state/staging'
        self.state.mkdir(parents=True)
        self.current = self.state/'current.json'
        self.release_id = 'stg-be-' + 'b'*12 + '-3-a2'
        self.ai_state = self.base/'.deploy-state/staging-ai-runtime/current.json'
        self.ai_state.parent.mkdir(parents=True)
        self.ai_pointer = dict(id='ai-baseline',sha256='f'*64,ai='ghcr.io/supportflow-ai/ai-service@sha256:'+'e'*64)
        self.ai_state.write_text(h.json.dumps(self.ai_pointer))
        (self.base/'deploy').mkdir()
        (self.base/'deploy/.env.staging').write_bytes(b'CONFIG=B')
        prior_dir = self.state/'releases'/'A'/('a'*64)
        prior_dir.mkdir(parents=True)
        (prior_dir/'protected.env').write_bytes(b'CONFIG=A')
        self.prior = dict(id='A',sha256='a'*64,config_sha256=h.b.sha(b'CONFIG=A'),web={'id':'old'})
        self.current.write_text(h.json.dumps(self.prior))
        manifest = dict(releaseId=self.release_id,sources={'ai-it-service-desk':'d'*40,'ai-it-service-desk-web':'c'*40},
                        images={key:f'ghcr.io/supportflow-ai/{key}@sha256:'+'b'*64 for key in h.b.IMAGES})
        data = h.b.package(manifest,'staging','b'*40)
        self.archive = self.base/'payload'
        self.archive.write_bytes(data)
        self.approval = dict(project='staging',baseline=self.prior,schema_compatible=True,
                             sha256=h.b.sha(data),infra_sha='b'*40,release_id=self.release_id,
                             config_sha256=h.b.sha(b'CONFIG=B'),nginx_sha256='d'*64,
                             repo='supportflow-ai/supportflow-ai-infra',workflow='staging-backend-deploy.yml',
                             run_id=3,run_attempt=2,previous_web=self.prior['web'],
                             web=dict(id='new',sha='c'*40,state='READY'))
        self.old = Mock(manifest=dict(releaseId='A'))
        self.old.env.read_bytes.return_value = b'CONFIG=A'
        self.new = Mock(manifest=manifest)
        for v in (self.old,self.new):
            v.config = dict(
                networks={'ai-runtime': {'name':'supportflow-staging-ai-network'}},
                volumes={},
                services={
                    'postgres':{},'clamav':{},
                    'api-1': {'environment': {'Ai__BearerToken': 'synthetic-staging-token'}},
                },
            )
            v.healthy.return_value = True
        self.gateway = Mock()
        self.commands = Mock()
        self.commands.return_value = 'true'
        self.commands.side_effect = lambda *args: (
            datetime.now(timezone.utc).isoformat() if args[-1].endswith('worker-1') else
            'bridge' if '{{.Driver}}' in args else 'true')
        self.resolve_ingress = Mock(return_value=({}, {'API_1_IPV4': '192.0.2.3'}))
        for name,value in [('BASE',self.base),('Version',Mock(side_effect=[self.old,self.new])),
                           ('Gateway',Mock(return_value=self.gateway)),('production_ai',Mock(return_value='ghcr.io/supportflow-ai/ai-service@sha256:'+'e'*64)),
                           ('staging_ai',Mock(return_value='ghcr.io/supportflow-ai/ai-service@sha256:'+'e'*64)),
                           ('resolve_staging_ingress_env',self.resolve_ingress),
                           ('Commands',Mock(return_value=self.commands))]:
            ctx = patch.object(h,name,value)
            ctx.start()
            self.addCleanup(ctx.stop)

    def execute(self,ack=True):
        def probe(check,end):
            if getattr(check,'__name__','')=='is_file':
                if not ack:
                    raise TimeoutError()
                ready = next((self.state/'runs').glob('*/ready.json'))
                record = h.read(ready)
                deliver(ready.parent,dict(ready=record,web=record['web'],ai=record['ai'],smoke='success'))
            if not check():
                raise TimeoutError()
        with patch.object(h,'wait',probe):
            h.deploy('staging',self.archive,self.approval)

    def test_only_ack_commits(self):
        self.execute()
        self.assertEqual(h.read(self.current)['id'],self.release_id)
        self.assertEqual(h.read(self.ai_state),self.ai_pointer)
        self.assertFalse((self.state/'pending.json').exists())
        self.new.migrate.assert_called_once()
        self.assertEqual([c.args[-1] for c in self.new.compose.call_args_list],
                         ['pull','api-1','api-2','worker'])
        self.assertFalse(any('postgres' in c.args or 'down' in c.args or 'volume' in c.args
                             for c in self.new.compose.call_args_list))
        ready = next((self.state/'runs').glob('*/ready.json'))
        self.assertEqual(h.read(ready)['id'],self.release_id)
        self.assertEqual(h.read(ready)['owner'][-2:], [3,2])
        self.old.compose.assert_not_called()

    def test_lost_ack_restores_once_and_blocks_retry(self):
        with self.assertRaises(TimeoutError):
            self.execute(False)
        self.assertEqual(h.read(self.current),self.prior)
        self.assertEqual(h.read(self.ai_state),self.ai_pointer)
        self.assertEqual([c.args[-1] for c in self.old.compose.call_args_list],
                         ['worker','api-2','api-1'])
        self.old.migrate.assert_not_called()
        with self.assertRaises(ValueError):
            self.execute()
        self.new.migrate.assert_called_once()

    def test_existing_release_directory_is_never_overwritten(self):
        directory = self.state/'releases'/self.release_id
        directory.mkdir(parents=True)
        sentinel = directory/'preserve-me'
        sentinel.write_text('old release')
        with self.assertRaisesRegex(ValueError, 'Release ID đã tồn tại khi nâng cấp'):
            self.execute()
        self.assertEqual(sentinel.read_text(), 'old release')
        self.assertEqual(h.read(self.current), self.prior)
        self.new.compose.assert_not_called()
        self.assertFalse((self.state/'pending.json').exists())

    def test_migration_failure_preserves_pending_evidence_and_blocks_retry(self):
        self.new.migrate.side_effect = RuntimeError('synthetic migration failure')
        with self.assertRaisesRegex(RuntimeError, 'synthetic migration failure'):
            self.execute()

        pending = self.state/'pending.json'
        self.assertEqual(h.read(pending)['phase'], 'preparing')
        self.assertEqual(h.read(self.current), self.prior)
        self.assertEqual(h.read(self.ai_state), self.ai_pointer)
        self.assertEqual(self.new.compose.call_args_list[0].args[-1], 'pull')
        self.assertEqual(len(self.new.compose.call_args_list), 1)
        self.old.compose.assert_not_called()
        self.new.migrate.assert_called_once()

        with self.assertRaisesRegex(ValueError, 'explicit reconciliation'):
            self.execute()
        self.assertTrue(pending.is_file())
        self.new.migrate.assert_called_once()

    def test_drain_failure_does_not_recreate(self):
        self.gateway.route.side_effect = [ValueError('drain'),None]
        with self.assertRaises(ValueError):
            self.execute()
        self.new.compose.assert_called_once_with('pull')
        self.old.compose.assert_not_called()

    def test_first_unhealthy_replica_keeps_second(self):
        self.new.healthy.return_value = False
        with self.assertRaises(TimeoutError):
            self.execute()
        self.old.compose.assert_called_once_with('up','-d','--no-deps','--force-recreate','api-1')
        self.assertEqual([c.args[-1] for c in self.new.compose.call_args_list],['pull','api-1'])

    def test_drift_before_pull(self):
        self.new.config['services']['postgres']['image']='changed'
        with self.assertRaises(ValueError):
            self.execute()
        self.new.compose.assert_not_called()
        self.new.migrate.assert_not_called()

    def test_concurrent_candidate(self):
        self.current.write_text(h.json.dumps(dict(self.prior,id='C')))
        with self.assertRaises(ValueError):
            self.execute()
        self.new.compose.assert_not_called()

    def test_rollback_failure_keeps_previous_pointer(self):
        self.new.healthy.return_value = False
        self.old.compose.side_effect = ValueError('failure')
        with self.assertRaisesRegex(RuntimeError,'CRITICAL'):
            self.execute()
        self.assertEqual(h.read(self.current),self.prior)
        self.assertTrue((self.state/'pending.json').is_file())
