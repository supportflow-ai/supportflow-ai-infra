"""Fixture chỉ chạy trong mạng Compose thử. Không dùng credential ứng dụng."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
import time

from pg8000.native import Connection


def db():
    return Connection('postgres',host='db',database='postgres',timeout=5)


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_GET(self):
        if self.path=='/health' and os.environ['FAULT']==os.environ['NODE']:
            self.send_error(503)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write((os.environ['NODE']+' '+os.environ['SETTING']).encode())

    def do_POST(self):
        if self.path!='/request':
            self.send_error(404)
            return
        conn=db()
        try:
            conn.run('insert into events values (:id,:node,:setting)',
                     id=int(self.headers['X-Request-ID']),node=os.environ['NODE'],
                     setting=os.environ['SETTING'])
        finally:
            conn.close()
        self.do_GET()


def traffic():
    ids=[]
    i=0
    while not Path('/tmp/finish').exists():
        i+=1
        method='POST' if i%2 else 'GET'
        conn=http.client.HTTPConnection('gateway',8080,timeout=4)
        conn.request(method,'/request',headers={'X-Request-ID':str(i)})
        reply=conn.getresponse()
        result=reply.read().decode()
        conn.close()
        if reply.status!=200 or result not in {'api-1 A','api-2 A','api-1 B','api-2 B'}:
            raise RuntimeError((i,reply.status,result[:40]))
        node,setting=result.split()
        print(i,method,node,setting,flush=True)
        if method=='POST':
            ids.append([i,node,setting])
        time.sleep(.2)
    conn=db()
    try:
        actual=conn.run('select id,node,setting from events order by id')
        if actual!=ids or not ids:
            raise RuntimeError('DB không khớp ID, replica hoặc phiên bản')
        print('OK',i,len(ids),flush=True)
    finally:
        conn.close()


if __name__=='__main__':
    action=sys.argv[1]
    if action=='setup':
        conn=db()
        conn.run('create table events(id integer primary key,node text,setting text)')
        conn.close()
    elif action=='worker':
        print('SLA sweep Failure:' if os.environ['FAULT']=='worker' else 'SLA sweep NoWork:',flush=True)
        time.sleep(3600)
    elif action=='traffic':
        traffic()
    elif action=='api':
        time.sleep(3 if os.environ['SETTING']=='B' else 0)
        ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()
    else:
        raise ValueError(action)
