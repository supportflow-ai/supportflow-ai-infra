from unittest import TestCase
from unittest.mock import patch
from scripts.verify_candidate import TARGETS, verify_matrix


class MatrixTests(TestCase):
    def test_both_directions_and_isolation(self):
        row = dict(trace='id',login=True,refresh_cross_replica=True,ticket_created=True,
                   revision_updated=True,stale_revision_status=409,audit_count=1,gateway_errors=0)
        assets = dict(unloaded=True,draft_preserved=True,js_verified=True,trace='asset')
        baseline = dict(web_sha='A',deployment_id='A',images={'api':'A','ai-service':'old'},ai_enabled=True,schema='v1',gateway='g',sha256='a'*64)
        pin = dict(baseline=dict.fromkeys(TARGETS,baseline),gateway='g')
        release = dict(images={'api':'B','ai-service':'new'},migration='v2')
        web = dict(sha='B',staging='s',production='p')
        probes = {v:dict(digest=d,trace="auth",wrong=401,missing=401,authorized=200)
                  for v,d in (("A","old"),("B","new"))}
        runtime = {target:dict(images=release['images'],web_sha='B',deployment_id='d',artifact=web[target],
                               classifier='rule',embedding='local-e5',ai_enabled=True,ai_probes=probes,r2_live=True,
                               scanner_pong=True,eicar_blocked=True,bucket_id_hash=str(i)*64,
                               gateway='g',schema='v2',decisions=dict.fromkeys(['Accept','Reject','Override'],'success'),
                               matrix=dict.fromkeys(['AA','AB','BA','BB','mixed'],row),
                               lazy=dict.fromkeys(['AB','BA'],assets)) for i,target in enumerate(TARGETS)}
        evidence = dict(baseline=pin['baseline'],runtime=runtime)
        with self.assertRaisesRegex(ValueError, 'comment replay'):
            verify_matrix(evidence,pin,release,web)
        original = '60e738a1-2678-489c-8844-e1c3a0bdb997'
        duplicate = '40f12920-d49e-458c-9dc1-f7aacd205256'
        for target in TARGETS:
            runtime[target]['comment_replay'] = dict(
                ids=[original]*3, comment_count=1, receipt_count=1,
                receipt_comment_id=original, trace=target+'-trace')
        verify_matrix(evidence,pin,release,web)
        for target in TARGETS:
            replay = runtime[target]['comment_replay']
            for changes in (dict(ids=[original, duplicate, original]), dict(ids=[original]*2),
                            dict(comment_count=2), dict(receipt_count=0), dict(receipt_count=True),
                            dict(receipt_comment_id=duplicate), dict(trace=''), dict(ids=['']*3)):
                with self.subTest(target=target, changes=changes), patch.dict(replay, changes), self.assertRaisesRegex(ValueError, 'comment replay'):
                    verify_matrix(evidence,pin,release,web)
        for obj, changes in [(probes["A"],dict(authorized=401)),(probes["B"],dict(wrong=200)),
                             (row,dict(audit_count=2)),(row,dict(stale_revision_status=200)),
                             (assets,dict(draft_preserved=False)),(runtime['production'],dict(bucket_id_hash='0'*64)),
                             (runtime['staging'],dict(eicar_blocked=False)),(evidence,dict(baseline={}))]:
            with patch.dict(obj, changes), self.assertRaises(ValueError):
                verify_matrix(evidence,pin,release,web)
        del runtime['production']['matrix']['BA']
        with self.assertRaises(KeyError):
            verify_matrix(evidence,pin,release,web)
