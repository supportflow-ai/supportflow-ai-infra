"""Diễn tập A/B dùng Docker Desktop local, mạng internal riêng và dữ liệu tmpfs."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts import release_host as host
from scripts.release_gateway import APIS

IMAGES = {
    'A':'python@sha256:bc21b0346f531d55bcf3759f1f03df668fa0f0ba6bb1f5fa50f395f9dd680ea7',
    'B':'python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016',
    'db':'postgres@sha256:69bacad2d537e24ac7f3e54cf875c3f0c2e8a985a40db3f63d27ab777748cd67',
    'gateway':'nginx@sha256:839a46320b970364a4b36235bc6460ebd59ef390e04aee23c55ade270301fc5c',
}


def command(*args,extra=None):
    proc=subprocess.run(args,env={**host.environment(),**(extra or {})},capture_output=True,
                        text=True,encoding='utf8',errors='replace',timeout=90)
    if proc.returncode:
        raise RuntimeError((args[:3],proc.stderr[-500:]))
    return proc.stdout


def build(project,folder,subnet):
    network=project+'-ingress'
    services={
        'db':dict(image=IMAGES['db'],environment={'POSTGRES_HOST_AUTH_METHOD':'trust'},
                  tmpfs=['/var/lib/postgresql/data'],healthcheck=dict(
                      test=['CMD','pg_isready','-U','postgres'],interval='1s',retries=30)),
        'gateway':dict(image=IMAGES['gateway'],volumes=[
            f'{folder.as_posix()}/default.conf:/etc/nginx/conf.d/default.conf:ro']),
    }
    for name in (*host.SERVICES,'client'):
        action='api' if name in APIS else 'traffic' if name=='client' else 'worker'
        spec=services[name]=dict(image=IMAGES['A'] if name=='client' else '$'+'{API_IMAGE}',
            command=['python','-B','/lab/ab_service.py',action],
            environment=dict(PYTHONPATH='/lab/lib',NODE=name,SETTING='$'+'{SETTING}',FAULT='$'+'{FAULT}'),
            volumes=[f'{folder.as_posix()}:/lab:ro'])
        if name in APIS:
            spec['networks']={'proxy-ingress':dict(ipv4_address=subnet+str(2+int(name[-1])))}
            spec['healthcheck']=dict(test=['CMD','python','-c',
                "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=1)"],
                interval='1s',timeout='2s',retries=5)
    for spec in services.values():
        spec.setdefault('networks',{'proxy-ingress':{}})
        spec['pull_policy']='never'
    return dict(services=services,networks={'proxy-ingress':dict(name=network,internal=True,
                ipam=dict(config=[dict(subnet=subnet+'0/28',ip_range=subnet+'8/29')]))})


class Fixture(host.Version):
    def __init__(self,folder,project,letter,fault):
        self.project=project
        self.run=command
        self.file=folder/'compose.json'
        self.env=folder/(letter+fault+'.env')
        self.env.write_text(f'API_IMAGE={IMAGES[letter]}\nSETTING={letter}\nFAULT={fault}\n')
        self.config=json.loads(self.compose('config','--format','json'))
        self.fault=fault
        self.changes=[]
        host.require(all(self.image(s)==IMAGES[letter] for s in host.SERVICES),'Sai nội suy')

    def compose(self,*args):
        if args[0]=='up' and '--force-recreate' in args:
            self.changes.append(args[-1])
        return command('docker','compose','-p',self.project,'-f',str(self.file),
                       '--env-file',str(self.env),*args)

    def healthy(self,svc):
        ok=super().healthy(svc)
        if svc==self.fault and not ok:
            state=json.loads(command('docker','inspect',self.project+'-'+svc+'-1'))[0]['State']
            if svc=='worker' or state['Health']['Status']=='unhealthy':
                raise Injected(svc)
        return ok


class Injected(Exception):
    pass


class Pool:
    def __init__(self,project,subnet):
        self.name=project+'-gateway-1'
        self.ips={name:subnet+str(i) for i,name in enumerate(APIS,3)}

    def render(self,live):
        return ''.join(f'server {self.ips[n]}:8080;\n' for n in live)

    def route(self,live):
        script="""set -eu
old=$(cat /proc/1/task/1/children)
printf '%s' "$1" > /tmp/new
mv /tmp/new /tmp/pool
nginx -t
nginx -s reload
for i in $(seq 1 150); do
  drained=1
  for pid in $old; do if [ -d "/proc/$pid" ]; then drained=0; fi; done
  if [ "$drained" = 1 ]; then curl -fsS http://127.0.0.1:8080/health; exit 0; fi
  sleep .2
done
exit 1"""
        reply=command('docker','exec',self.name,'sh','-c',script,'pool',self.render(live))
        host.require(reply.split()[0] in live,'Sai tuyến sau reload')


def rehearse(folder,daemon):
    host.require(command('docker','context','show').strip()=='desktop-linux' and
                 command('docker','info','--format','{{.ID}}').strip()==daemon,'Sai daemon')
    project='p0lab'+secrets.token_hex(5)
    subnet='172.30.'+str(10+secrets.randbelow(230))+'.'
    pool=Pool(project,subnet)
    print('LAB',project,subnet+'0/28',flush=True)
    folder.mkdir()
    (folder/'ab_service.py').write_bytes(Path(__file__).with_name('ab_service.py').read_bytes())
    import shutil
    shutil.copytree(folder.parent/'lib',folder/'lib')
    conf="""log_format trace '$http_x_request_id $request_method $upstream_addr $status';
upstream lab { include /tmp/pool; }
server { listen 8080; access_log /dev/stdout trace;
location / { proxy_pass http://lab; proxy_next_upstream off; } }
"""
    (folder/'default.conf').write_text(conf,newline='\n')
    config=build(project,folder,subnet)
    config['services']['gateway']['command']=['sh','-ec',
        "printf '%s' '"+pool.render(APIS)+"' >/tmp/pool; exec nginx -g 'daemon off;'"]
    (folder/'compose.json').write_text(json.dumps(config))
    os.environ['API_IMAGE']=IMAGES['B']
    old=Fixture(folder,project,'A','none')
    try:
        old.compose('up','-d','--wait','db')
        network=json.loads(command('docker','network','inspect',project+'-ingress'))[0]
        host.require(network['Internal'] and network['Labels']['com.docker.compose.project']==project,'Mạng sai')
        old.compose('run','--rm','--no-deps','client','python','-B','/lab/ab_service.py','setup')
        old.compose('up','-d','--wait',*host.SERVICES,'gateway')
        old.compose('up','-d','client')
        client=project+'-client-1'
        for fault in (*host.SERVICES,'ack','none'):
            new=Fixture(folder,project,'B',fault)
            old.changes.clear()
            change,_=host.rolling_change(command,project,old,new,host.SERVICES,pool,False)
            def verify(version):
                host.require(all(version.healthy(s) for s in host.SERVICES),'Sai runtime')
                host.require(command('docker','inspect','-f','{{.State.Status}}',client).strip()=='running',
                             'Mất lưu lượng')
            def finish():
                verify(new)
                if fault=='ack':
                    raise Injected('ack')
            verify(old)
            print('BEGIN',fault,flush=True)
            try:
                host.roll(old,new,host.SERVICES,change,finish,lambda:verify(old))
            except Injected as exc:
                host.require(str(exc)==fault and fault!='none','Sai lỗi')
                verify(old)
            else:
                host.require(fault=='none','B vượt cổng lỗi')
            expected=list(host.SERVICES)
            if fault in expected:
                expected=expected[:expected.index(fault)+1]
            host.require(new.changes==expected and old.changes==([] if fault=='none' else expected[::-1]),
                         'Sai thứ tự')
            print('PASS',fault,new.changes,old.changes,'current', 'B' if fault=='none' else 'A',flush=True)
        command('docker','exec',client,'touch','/tmp/finish')
        host.require(command('docker','wait',client).strip()=='0','Sai dữ liệu')
        lines=command('docker','logs',client).splitlines()
        upstream=command('docker','logs',pool.name).splitlines()
        (folder/'traffic.log').write_text('\n'.join(lines))
        (folder/'upstream.log').write_text('\n'.join(upstream))
        expected=[]
        for line in lines[:-1]:
            rid,method,node,version=line.split()
            expected.append(f'{rid} {method} {pool.ips[node]}:8080 200')
        actual=[line for line in upstream if line.split() and line.split()[0].isdigit()]
        host.require(lines[-1].startswith('OK ') and actual==expected,'Sai log gateway')
        print(lines[-1],'HTTP/POST',flush=True)
    finally:
        old.compose('down','--timeout','3')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('daemon')
    opts=parser.parse_args()
    rehearse(opts.folder.resolve(),opts.daemon)
