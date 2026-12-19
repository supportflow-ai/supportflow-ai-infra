"""Điều phối NGINX trên host dưới khóa chung."""
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import time

if __package__:
    from .release_bundle import STATIC, sha, require
else:
    from release_bundle import STATIC, sha, require

ROOT = Path('/var/lib/supportflow')
GATEWAY = 'supportflow-gateway-gateway-1'
APIS = ('api-1', 'api-2')


def atomic(path, data, mode=0o600):
    tmp = path.with_name('.' + secrets.token_hex(16))
    with tmp.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.chmod(mode)
    os.replace(tmp, path)


def addresses(net):
    subnet = ipaddress.ip_network(net['Subnet'])
    require(subnet.version == 4 and subnet.prefixlen == 28 and
            net['IPRange'] == str(list(subnet.subnets())[1]), 'IPAM không phù hợp')
    return [str(subnet[i]) for i in (2, 3, 4)]


class Gateway:
    def __init__(self, target, run):
        self.run = run
        self.target = target
        self.pool = ROOT/'pools'/f'{target}.inc'
        self.ready = ROOT/'availability'/f'{target}.ready'
        self.host = ('api' if target == 'production' else 'api-staging') + '.vonguyenanhkiet.id.vn'
        self.network = f'supportflow-{target}-ingress'

    def nginx(self, *args):
        return self.run('docker', 'exec', GATEWAY, *args)

    def check(self, bundle, config, baseline, expected):
        container = json.loads(self.run('docker','inspect',GATEWAY))[0]
        image = re.search(r'image: (\S+)', (bundle/'deploy/compose.gateway.yml').read_text())[1]
        require(container['Config']['Image'] == image and container['Image'] ==
                self.run('docker','image','inspect','-f','{{.Id}}',image).strip(), 'Sai gateway')
        mounts = {m['Destination']:m['Source'] for m in container['Mounts'] if not m['RW']}
        for name in ('pools','availability'):
            require(mounts.get('/etc/nginx/'+name) == str(ROOT/name), 'Sai mount gateway')
        for name in STATIC:
            dest = '/etc/'+name
            require(any(dest == m or dest.startswith(m+'/') for m in mounts), 'Thiếu mount')
            require(self.nginx('sha256sum',dest).split()[0] == sha((bundle/name).read_bytes()),
                    'Sai checksum NGINX')
        net = json.loads(self.run('docker','network','inspect',self.network))[0]
        require(len(net['IPAM']['Config']) == 1, 'Sai subnet')
        gateway, *ips = addresses(net['IPAM']['Config'][0])
        self.ips = dict(zip(APIS,ips))
        owners = {v['IPv4Address'].split('/')[0]:v['Name'] for v in net['Containers'].values()}
        require(owners.get(gateway) == GATEWAY, 'Sai IP gateway')
        for name, ip in self.ips.items():
            svc = config['services'][name]
            require(svc['networks']['proxy-ingress']['ipv4_address'] == ip and
                    svc['environment']['ReverseProxy__KnownProxies__0'] == gateway and
                    owners.get(ip) == (f'supportflow-{self.target}-{name}-1' if baseline else None),
                    'Sai IP replica')
        live = APIS if baseline else ()
        require(self.ready.is_file() == baseline and self.pool.read_bytes() == self.render(live),
                'Cần bảo trì pool trước')
        self.expected = expected
        self.reload(live)
        if not baseline:
            self.probe(())

    def render(self, live):
        if not live:
            return b'server 127.0.0.1:1;\n'
        return ''.join(f'server {self.ips[n]}:8080;\n' for n in APIS if n in live).encode()

    def workers(self):
        output = self.run('docker','top',GATEWAY,'-eo','pid,args')
        return {s.split()[0] for s in output.splitlines() if 'nginx: worker process' in s}

    def reload(self, live):
        self.nginx('nginx','-t')
        config = self.nginx('nginx','-T')
        for target in ('production','staging'):
            pattern = rf'(# configuration file /etc/nginx/pools/{target}\.inc:\n)(?:server [0-9.]+:(?:8080|1);\n)+'
            config, count = re.subn(pattern, r'\1<POOL>\n', config)
            require(count == 1, 'Sai include')
        require(sha(config.encode()) == self.expected, 'Cấu hình hiệu lực khác bản đã duyệt')
        old = self.workers()
        require(old, 'Thiếu worker NGINX')
        self.nginx('nginx','-s','reload')
        end = time.monotonic()+45
        while time.monotonic() < end:
            current = self.workers()
            if current and not old.intersection(current):
                if self.ready.exists():
                    self.probe(live)
                return
            time.sleep(.5)
        raise ValueError('Không drain được gateway')

    def probe(self, live):
        token = secrets.token_hex(16)
        result = self.run('curl','--noproxy','*','--max-time','5','-sS','-o','/dev/null',
                          '-w','%{http_code}','-H','X-Release-Probe: '+token,'--resolve',
                          self.host+':443:127.0.0.1',f'https://{self.host}/health/ready')
        require(result == ('200' if live else '503'), 'Sai trạng thái gateway')
        if live:
            logs = self.run('docker','logs','--since','10s',GATEWAY)
            require(any(f'upstream={self.ips[n]}:8080 probe={token} ' in logs for n in live),
                    'Không xác minh được upstream')

    def route(self, live):
        old = self.pool.read_bytes()
        atomic(self.pool,self.render(live),0o644)
        try:
            self.reload(live)
        except Exception:
            atomic(self.pool,old,0o644)
            raise
