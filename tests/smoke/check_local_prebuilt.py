"""Kiểm HTTPS thật bằng CA và máy chủ loopback dùng một lần, không gọi DNS ngoài."""
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import socket
import ssl
import sys
import threading
from unittest.mock import patch
from urllib.parse import urlsplit

from scripts import release_assets as assets


def check(folder,cert,key):
    files = {p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    meta = json.loads(files['provenance.json'])
    url = urlsplit(meta['base'])
    origin = 'https://'+meta['target']+'.test'
    preview = 'https://preview.test'
    if url.hostname!='assets.'+meta['target']+'.test':
        raise ValueError('Chỉ chạy fixture .test')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_GET(self):
            if self.headers['Host']=='preview.test' and self.path=='/':
                name = 'index.html'
            elif self.headers['Host']==url.hostname and self.path.startswith(url.path):
                name = self.path[len(url.path):]
            else:
                return self.send_error(404)
            body = files.get('output/static/'+name)
            if body is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type',mimetypes.guess_type(name)[0])
            self.send_header('Access-Control-Allow-Origin',origin)
            self.end_headers()
            self.wfile.write(body)

    mimetypes.add_type('font/woff','.woff')
    mimetypes.add_type('font/woff2','.woff2')
    mimetypes.add_type('image/svg+xml','.svg')
    mimetypes.add_type('application/javascript','.js')
    server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert,key)
    server.socket = tls.wrap_socket(server.socket,server_side=True)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    original = http.client.HTTPSConnection.__init__
    client_tls = ssl.create_default_context(cafile=cert)

    def loopback(self,host,**kwargs):
        if host not in ('preview.test',url.hostname):
            raise ValueError('Sai host')
        original(self,host,context=client_tls,**kwargs)
        self._create_connection = lambda address,*a,**kw: socket.create_connection(
            server.server_address,*a,**kw)

    try:
        with patch.object(http.client.HTTPSConnection,'__init__',loopback):
            count = assets.verify(files,'https://'+url.hostname,preview,origin)
            print(meta['target'],count,'HTTPS local OK')
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__=='__main__':
    for folder in sys.argv[3:]:
        check(Path(folder),sys.argv[1],sys.argv[2])
