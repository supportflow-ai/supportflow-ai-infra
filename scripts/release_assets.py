"""Đọc artifact đã xác minh. Đối chiếu CDN không theo redirect hoặc gửi token."""
import gzip
import hashlib
import http.client
import json
import re
from urllib.parse import urlsplit, quote


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fetch(url, origin):
    parsed = urlsplit(url)
    require(parsed.scheme=='https' and parsed.hostname==parsed.netloc and not parsed.query
            and not parsed.fragment, 'URL không hợp lệ')
    client = http.client.HTTPSConnection(parsed.netloc, timeout=15)
    try:
        client.request('GET',parsed.path,headers={'Origin':origin,'Accept-Encoding':'gzip, identity'})
        res = client.getresponse()
        require(res.status==200,'Không đọc được tài nguyên')
        headers = {k.lower():v for k,v in res.getheaders()}
        encoding = headers.get('content-encoding','identity')
        require(encoding in ('gzip','identity'),'Sai mã hóa')
        data = res.read()
        return headers,gzip.decompress(data) if encoding=='gzip' else data
    finally:
        client.close()


def verify(files, expected_cdn, preview, web_origin, reader=fetch):
    meta = json.loads(files['provenance.json'])
    for url in (expected_cdn,preview,web_origin):
        require(re.fullmatch(r'https://(?:[a-z0-9-]+\.)+[a-z]{2,}',url),'Sai origin')
    base = f"{expected_cdn}/{meta['sha']}-{meta['run_id']}-{meta['attempt']}/"
    require(meta['base']==base and hashlib.sha256(files['manifest.json']).hexdigest()==meta['manifest_sha256'],
            'Sai build')
    manifest = json.loads(files['manifest.json'])
    require('output/static/index.html' in manifest,'Thiếu HTML')
    for key, digest in manifest.items():
        require(hashlib.sha256(files[key]).hexdigest()==digest,'Sai artifact')
        if key=='output/config.json':
            continue
        name = key.removeprefix('output/static/')
        require(name!=key and all(p not in ('','.','..') for p in name.split('/')),'Sai đường dẫn')
        expected = {'.html':{'text/html'},'.js':{'text/javascript','application/javascript'},
                    '.css':{'text/css'},'.woff2':{'font/woff2'},'.woff':{'font/woff'},
                    '.svg':{'image/svg+xml'},'.png':{'image/png'},'.txt':{'text/plain'}}
        urls = [base+quote(name)]
        if name=='index.html':
            urls.append(preview+'/')
        for url in urls:
            headers, body = reader(url,web_origin)
            mime = headers.get('content-type','').split(';')[0].lower()
            suffix = '.'+name.rsplit('.',1)[-1]
            require(mime in expected.get(suffix,set()),'Sai MIME')
            require(hashlib.sha256(body).hexdigest()==digest,'Sai byte')
            if url.startswith(base):
                require(headers.get('access-control-allow-origin')==web_origin,'Sai CORS')
    return len(manifest)


def deletable(record, referenced, now):
    left = record.get('last_unreferenced_at')
    return (record['build'] not in referenced and type(left) in (int,float)
            and left>0 and now>=left+86400)
