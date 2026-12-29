"""Điều phối NGINX trên host dưới khóa chung."""
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

if __package__:
    from .release_bundle import STATIC, sha, require
else:
    from release_bundle import STATIC, sha, require

ROOT = Path('/var/lib/supportflow')
GATEWAY = 'supportflow-gateway-gateway-1'
APIS = ('api-1', 'api-2')
STAGING_INGRESS_NETWORK = 'supportflow-staging-ingress'
STAGING_POOL_FILE = ROOT / 'pools' / 'staging.inc'
STAGING_INGRESS_TARGETS = (
    ('REVERSE_PROXY_GATEWAY_IPV4', 0, GATEWAY, None, None),
    ('API_1_IPV4', 1, 'supportflow-staging-api-1-1', 'supportflow-staging', 'api-1'),
    ('API_2_IPV4', 2, 'supportflow-staging-api-2-1', 'supportflow-staging', 'api-2'),
)
STAGING_INGRESS_KEYS = tuple(item[0] for item in STAGING_INGRESS_TARGETS)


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


def parse_env_assignments(text):
    values = {}
    duplicates = set()
    malformed = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if '=' not in line:
            malformed += 1
            continue
        key, value = line.split('=', 1)
        key = key.strip()
        if not re.fullmatch(r'[A-Z][A-Z0-9_]*', key):
            malformed += 1
            continue
        if key in values:
            duplicates.add(key)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values, sorted(duplicates), malformed


def _read_bounded_regular_file(path, max_bytes=16384):
    target = Path(path)
    if target.is_symlink():
        raise ValueError('Unsafe symlinked staging ingress source file')
    fd = os.open(target, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb', closefd=True) as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError('Staging ingress source file exceeds size limit')
    return raw


def parse_pool_servers(raw_bytes):
    ips = []
    for raw in raw_bytes.decode('utf-8', 'replace').splitlines():
        line = raw.strip()
        if not line:
            continue
        match = re.fullmatch(r'server\s+([0-9]+(?:\.[0-9]+){3}):8080;', line)
        if not match:
            return None
        try:
            ipaddress.IPv4Address(match.group(1))
        except ValueError:
            return None
        ips.append(match.group(1))
    return ips


def resolve_staging_ingress_env(
    env_bytes,
    run,
    *,
    pool_path=None,
    allow_missing_api_containers=False,
    verified_cache=None,
    has_baseline=True,
):
    """Resolve missing Staging ingress IPv4 Compose vars ephemerally from verified live sources.

    Never mutates env files or networks, never guesses IPs, never overwrites conflicting values,
    and never emits IPs, CIDRs, or secret values in error messages.
    """
    values, duplicates, malformed = parse_env_assignments(env_bytes.decode('utf-8', 'replace'))
    require(not duplicates and not malformed, 'Staging env file has duplicate or malformed entries')
    missing = [key for key in STAGING_INGRESS_KEYS if not values.get(key)]
    if not has_baseline:
        require(
            not missing,
            'Missing staging ingress keys without live baseline: ' + ', '.join(sorted(missing)),
        )
        return {}, {}

    try:
        raw_net = run('docker', 'network', 'inspect', STAGING_INGRESS_NETWORK)
        nets = json.loads(raw_net)
    except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
        raise ValueError('Unable to inspect staging ingress network') from None
    require(isinstance(nets, list) and len(nets) == 1, 'Ambiguous staging ingress network metadata')
    ipam = (nets[0].get('IPAM') or {}).get('Config') or []
    require(len(ipam) == 1, 'Ambiguous staging ingress IPAM configuration')
    expected_list = addresses(ipam[0])
    expected_map = {
        key: expected_list[offset]
        for key, offset, _, _, _ in STAGING_INGRESS_TARGETS
    }
    expected_api_ips = (expected_list[1], expected_list[2])

    owners = {}
    for entry in (nets[0].get('Containers') or {}).values():
        addr = (entry.get('IPv4Address') or '').split('/', 1)[0]
        name = entry.get('Name')
        if addr and name:
            if addr in owners and owners[addr] != name:
                raise ValueError('Staging ingress network has conflicting IP ownership')
            owners[addr] = name

    pool_target = Path(pool_path) if pool_path is not None else STAGING_POOL_FILE
    pool_ips = None
    try:
        pool_ips = parse_pool_servers(_read_bounded_regular_file(pool_target))
    except FileNotFoundError:
        pool_ips = None
    except OSError:
        raise ValueError('Unable to read staging pool file') from None

    if allow_missing_api_containers:
        require(
            pool_ips is not None and len(pool_ips) >= 1 and set(pool_ips) <= set(expected_api_ips),
            'Staging pool file does not match verified ingress endpoints',
        )
    else:
        require(
            pool_ips == list(expected_api_ips),
            'Staging pool file does not match verified ingress endpoints',
        )

    cache = verified_cache or {}
    for key, _, container_name, project_label, service_label in STAGING_INGRESS_TARGETS:
        expected_ip = expected_map[key]
        owner = owners.get(expected_ip)
        if owner is not None and owner != container_name:
            raise ValueError(f'Staging ingress IP ownership conflict for {key}')

        try:
            inspected_raw = run('docker', 'inspect', container_name)
            inspected_list = json.loads(inspected_raw)
        except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
            inspected_list = None

        if not inspected_list:
            if key != 'REVERSE_PROXY_GATEWAY_IPV4' and allow_missing_api_containers:
                trusted_from_cache = cache.get(key) == expected_ip
                trusted_from_pool = pool_ips is not None and expected_ip in pool_ips
                require(
                    trusted_from_cache or trusted_from_pool,
                    f'Missing verified source for {key}',
                )
                continue
            raise ValueError(f'Missing verified live container for {key}')

        require(len(inspected_list) == 1, f'Ambiguous container metadata for {key}')
        container = inspected_list[0]
        labels = ((container.get('Config') or {}).get('Labels')) or {}
        if project_label is not None:
            require(
                labels.get('com.docker.compose.project') == project_label
                and labels.get('com.docker.compose.service') == service_label,
                f'Staging container identity mismatch for {key}',
            )
        actual_name = (container.get('Name') or '').lstrip('/')
        if actual_name:
            require(actual_name == container_name, f'Staging container name mismatch for {key}')

        attached = ((container.get('NetworkSettings') or {}).get('Networks') or {}).get(
            STAGING_INGRESS_NETWORK
        )
        if attached is None or not attached.get('IPAddress'):
            if key != 'REVERSE_PROXY_GATEWAY_IPV4' and allow_missing_api_containers:
                trusted_from_cache = cache.get(key) == expected_ip
                trusted_from_pool = pool_ips is not None and expected_ip in pool_ips
                require(
                    trusted_from_cache or trusted_from_pool,
                    f'Missing verified network attachment for {key}',
                )
                continue
            raise ValueError(f'Container missing verified ingress attachment for {key}')
        require(
            attached.get('IPAddress') == expected_ip and owner == container_name,
            f'Staging ingress address mismatch for {key}',
        )

    conflicts = []
    overrides = {}
    for key in STAGING_INGRESS_KEYS:
        configured = values.get(key)
        if configured:
            if configured != expected_map[key]:
                conflicts.append(key)
        else:
            overrides[key] = expected_map[key]
    require(
        not conflicts,
        'Staging ingress configuration conflict for ' + ', '.join(sorted(conflicts)),
    )
    return overrides, expected_map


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
