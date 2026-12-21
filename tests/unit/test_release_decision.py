import json
from pathlib import Path
import tempfile
import unittest
from scripts.release_decision import deliver, reconcile


class DecisionTests(unittest.TestCase):
    def test_cancel_or_lost_ack(self):
        record = dict(owner='run-2',before='A',after='B',changed_by='run-2',deadline=20)
        def decision(host,alias):
            return reconcile(record,'run-2',host,alias,10)
        self.assertEqual(decision('running','B'),'wait')
        self.assertEqual(decision('restored','B'),'restore')
        self.assertEqual(decision('restored','A'),'verify')
        self.assertEqual(decision('committed','B'),'verify')
        for host,alias in [('restored','C'),('committed','A'),('unknown','B')]:
            with self.assertRaises(ValueError):
                decision(host,alias)
        record['before']=None
        self.assertEqual(decision('restored','B'),'remove')
        record['changed_by']='other'
        with self.assertRaises(ValueError):
            decision('restored','B')

    def test_decision_bound_to_runtime_nonce_and_deadline(self):
        with tempfile.TemporaryDirectory() as d:
            job = Path(d)
            ready = dict(nonce="n",owner=['repo','workflow','staging',2,1],deadline=5,
                         ai='ai-B',web=dict(id='B',sha='sha',state='READY'))
            (job/'ready.json').write_text(json.dumps(ready))
            proof = dict(ready=ready,web=ready['web'],ai='ai-B',smoke='success')
            for change in [dict(web=dict(id='A')),dict(ai='ai-A'),dict(smoke='failed'),
                           dict(ready=dict(ready,nonce='old'))]:
                with self.assertRaises(ValueError):
                    deliver(job,proof|change,1)
            with self.assertRaises(ValueError):
                deliver(job,proof,5)
            self.assertFalse((job/'ack.json').exists())
            deliver(job,proof,1)
            with self.assertRaises(FileExistsError):
                deliver(job,proof,1)
