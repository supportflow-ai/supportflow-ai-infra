import hashlib
import json
import unittest
from scripts.release_assets import verify, deletable


class AssetTests(unittest.TestCase):
    def test_retention(self):
        record = dict(build='B',last_unreferenced_at=100)
        self.assertFalse(deletable(record,{'B'},999999))
        self.assertFalse(deletable(record,set(),86499))
        self.assertTrue(deletable(record,set(),86500))
        self.assertFalse(deletable({'build':'A'},set(),999999))

    def test_assets(self):
        cdn = 'https://cdn.test'
        preview = 'https://preview.test'
        web = 'https://app.test'
        data = {'index.html':b'html','lazy.js':b'js'}
        files = {'output/static/'+k:v for k,v in data.items()}
        files['manifest.json'] = json.dumps({k:hashlib.sha256(v).hexdigest() for k,v in files.items()}).encode()
        files['provenance.json'] = json.dumps(dict(base=cdn+'/abc-2-1/',sha='abc',run_id=2,attempt=1,
            manifest_sha256=hashlib.sha256(files['manifest.json']).hexdigest())).encode()
        def reader(url,origin):
            js = url.endswith('.js')
            return {'content-type':mime if js else 'text/html','access-control-allow-origin':cors},body if js else b'html'
        mime,cors,body = 'application/javascript',web,b'js'
        self.assertEqual(verify(files,cdn,preview,web,reader),2)
        for mime,cors,body in [('text/html',web,b'js'),('application/javascript','*',b'js'),
                               ('application/javascript',web,b'wrong')]:
            with self.assertRaises(ValueError):
                verify(files,cdn,preview,web,reader)
