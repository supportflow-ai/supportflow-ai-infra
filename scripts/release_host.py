"""Bộ điều phối Linux. Chỉ nhận gói và biên bản đã được kiểm duyệt bên ngoài."""
from contextlib import ExitStack
from datetime import datetime
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tarfile
import time
import urllib.parse

if __package__:
    from . import release_bundle as b
    from .release_gateway import (
        APIS,
        Gateway,
        STAGING_INGRESS_KEYS,
        atomic,
        resolve_staging_ingress_env,
    )
else:
    import release_bundle as b
    from release_gateway import (
        APIS,
        Gateway,
        STAGING_INGRESS_KEYS,
        atomic,
        resolve_staging_ingress_env,
    )

require = b.require
SERVICES = (*APIS, 'worker')
FOUNDATION = ('postgres', 'clamav')
AI = 'production-ai-runtime'
STAGING_AI = 'staging-ai-runtime'
BASE = Path('/opt/supportflow-ai-infra')

# Exact migration history shipped by the approved Production Backend schema.
# Keep synchronized with the Backend migration assembly for future releases.
PRODUCTION_SCHEMA_MIGRATIONS = (
    '20260918143000_AddTicketTable',
    '20261009120000_AddTicketIdempotency',
    '20261014230000_AddRequesterCreatedAtIdIndex',
    '20261015153303_RestoreIdentitySchema',
    '20261018000100_FixTicketNumberWidth',
    '20261030055303_AddTicketAssignmentPriorityAndCollaboration',
    '20261103090000_AddAttachmentUploadGrant',
    '20261103090001_LinkAttachmentUploadGrant',
    '20261104100000_AddKnowledgeArticles',
    '20261106100000_AddIdentityManagementAndDepartments',
    '20261107090000_AddOtpFailedAttempts',
    '20261107160000_AddRefreshTokenFamily',
    '20261108010000_DefaultRefreshTokenFamilyForLegacyWriters',
    '20261108120000_AddSupportTeams',
    '20261108130000_BackfillLegacyTicketsToManualTriage',
    '20261116180130_AddTicketSlaSupport',
    '20261128074418_AddDurableAiTriage',
    '20261128075838_PreserveAiOutcomeAndDecisionRevision',
    '20261128112618_AddDurablePasswordResetJobs',
    '20261128152942_AddAttachmentConfirmationLease',
    '20261218000549_ConversationReceipts',
    '20261219080424_AddKnowledgeRagVectorIndex',
    '20261221203459_AddIdentityUserProfiles',
)


def environment():
    return {k:os.environ[k] for k in ('PATH','HOME','DOCKER_CONFIG','SYSTEMROOT','USERPROFILE','APPDATA','PROGRAMFILES','PROGRAMDATA','LOCALAPPDATA','TEMP','TMP') if k in os.environ}


def wait(probe, end):
    while time.monotonic() < end:
        if probe():
            return
        time.sleep(max(0,min(2,end-time.monotonic())))
    raise TimeoutError('Hết thời gian kiểm tra')


def roll(previous, candidate, services, change, finish, recover):
    touched = []
    try:
        for svc in services:
            touched.append(svc)
            change(candidate,svc)
        finish()
    except Exception:
        try:
            if previous:
                for svc in reversed(touched):
                    change(previous,svc)
            recover()
        except Exception as exc:
            raise RuntimeError('CRITICAL: ROLLBACK FAILED') from exc
        print('ROLLBACK SUCCEEDED' if previous else 'Cài mới lỗi, chưa có bản A', file=sys.stderr)
        raise


def _parse_compose_required_vars(compose_paths):
    required_nonempty = set()
    required_set = set()
    for path in compose_paths:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            cleaned = re.sub(r"\$\$", "", line)
            for name, colon in re.findall(r"\$\{([A-Z][A-Z0-9_]*)(:)?\?", cleaned):
                if colon:
                    required_nonempty.add(name)
                else:
                    required_set.add(name)
    return required_nonempty, required_set


def _read_env_file_values(env_paths):
    values = {}
    for path in env_paths:
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            if "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                continue
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            values[key] = val
    return values


def _missing_required_from_inputs(args, extra=None):
    compose_paths = []
    env_paths = []
    idx = 0
    while idx < len(args):
        token = str(args[idx])
        if token in ("-f", "--file") and idx + 1 < len(args):
            compose_paths.append(args[idx + 1])
            idx += 2
        elif token.startswith("--file="):
            compose_paths.append(token.split("=", 1)[1])
            idx += 1
        elif token == "--env-file" and idx + 1 < len(args):
            env_paths.append(args[idx + 1])
            idx += 2
        elif token.startswith("--env-file="):
            env_paths.append(token.split("=", 1)[1])
            idx += 1
        else:
            idx += 1
    if not compose_paths:
        return set()
    required_nonempty, required_set = _parse_compose_required_vars(compose_paths)
    if not required_nonempty and not required_set:
        return set()
    resolved = {**_read_env_file_values(env_paths), **environment(), **(extra or {})}
    missing = {k for k in required_nonempty if not resolved.get(k)}
    missing |= {k for k in required_set if k not in resolved}
    return missing


def _compose_config_failure(error, args=(), extra=None):
    stderr = error.stderr or b""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", "replace")
    missing = set(re.findall(
        r"required variable ([A-Z][A-Z0-9_]*) is missing a value", stderr, re.IGNORECASE
    ))
    if missing:
        # Older Docker Compose releases (v2.x) abort at the first missing variable;
        # inspect explicit -f/--env-file inputs for key names only so every missing or
        # empty required variable is reported without exposing any values.
        missing |= _missing_required_from_inputs(args, extra)
    ordered = sorted(missing)
    if len(ordered) == 1:
        summary = f"required variable {ordered[0]} is unset or empty"
    elif ordered:
        summary = f"required variables {', '.join(ordered)} are unset or empty"
    elif re.search(r"invalid interpolation format", stderr, re.IGNORECASE):
        summary = "invalid Compose interpolation"
    elif re.search(r"no such file or directory|cannot open .*file", stderr, re.IGNORECASE):
        summary = "Compose input file is unavailable"
    else:
        summary = "Compose rejected the configuration; stderr withheld"
    fingerprint = hashlib.sha256(stderr.encode("utf-8", "replace")).hexdigest()[:12]
    return f"Compose config failed (exit {error.returncode}; stderr sha256 {fingerprint}): {summary}"


class Commands:
    def __init__(self):
        self.end = time.monotonic()+600

    def __call__(self,*args,extra=None,input_data=None):
        left = self.end-time.monotonic()
        if left <= 0:
            raise TimeoutError()
        child_env = {**environment(), **(extra or {})}
        try:
            result = subprocess.run(
                args, env=child_env, input=input_data,
                capture_output=True, timeout=left, check=True,
            )
        except subprocess.CalledProcessError as error:
            # Preserve actionable diagnostics while never writing known credentials.
            sensitive_names = re.compile(
                r"(SECRET|TOKEN|PASSWORD|PRIVATE|CREDENTIAL|AUTH|JWT|CONNECTION|API_KEY|ACCESS_KEY)",
                re.IGNORECASE,
            )
            secret_values = {
                str(value) for key, value in child_env.items()
                if sensitive_names.search(str(key)) and value
            }
            secret_values.update(
                str(value) for value in (extra or {}).values()
                if isinstance(value, str) and value
            )

            def redact(value):
                if isinstance(value, bytes):
                    value = value.decode("utf-8", "replace")
                else:
                    value = str(value)
                for secret in sorted(secret_values, key=len, reverse=True):
                    value = value.replace(secret, "[REDACTED]")
                return value

            print(
                f"COMMAND FAILED (exit {error.returncode}): {redact(args)!r}",
                file=sys.stderr,
            )
            for label, output in (("STDERR", error.stderr), ("STDOUT", error.stdout)):
                if output:
                    print(f"--- {label} ---\\n{redact(output)[-12000:]}",
                          file=sys.stderr)
            if args[:2] == ("docker", "compose") and "config" in args:
                raise RuntimeError(_compose_config_failure(error, args, extra)) from None
            raise
        return result.stdout.decode()


def _manifest_from_archive(data):
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        manifest = archive.extractfile('release.json')
        require(manifest is not None, 'Thiếu release manifest')
        return json.loads(manifest.read())


def require_new_backend_source(target, previous, candidate):
    if target != 'staging':
        return
    source = candidate.get('sources', {}).get('ai-it-service-desk')
    require(isinstance(source, str) and re.fullmatch('[a-f0-9]{40}', source),
            'Backend release is missing its exact source SHA')
    if not previous:
        return
    previous_source = previous.get('sources', {}).get('ai-it-service-desk')
    if source == previous_source:
        require(previous.get('images') == candidate.get('images'),
                'Backend source SHA resolved to different immutable images')
        raise ValueError('Backend source SHA is already active; duplicate Staging dispatch refused')


def verify_storage(config, svc, container):
    spec = config['services'][svc]
    actual = container['NetworkSettings']['Networks']
    require(set(actual) == {config['networks'][n]['name'] for n in spec['networks']},
            'Sai mạng dịch vụ nền')
    mounts = {m['Destination']:m for m in container['Mounts']}
    for vol in spec.get('volumes',[]):
        m = mounts[vol['target']]
        source = vol['source']
        require(m['Type']==vol['type'] and m['RW']==(not vol.get('read_only',False)) and
                (m['Name']==config['volumes'][source]['name'] if m['Type']=='volume'
                 else m['Source']==source), 'Sai mount dịch vụ nền')



def validate_first_install_foundation(version, run):
    """Adopt only the exact, healthy Compose foundation declared by this release."""
    project = version.project
    config = version.config
    expected_containers = {f'{project}-{svc}-1' for svc in FOUNDATION}
    container_ids = run('docker', 'ps', '-aq', '--filter',
                        'label=com.docker.compose.project=' + project).split()
    containers = []
    for container_id in container_ids:
        inspected = json.loads(run('docker', 'inspect', container_id))
        require(len(inspected) == 1, 'Cannot uniquely inspect foundation container')
        containers.append(inspected[0])
    actual_names = {item.get('Name', '').lstrip('/') for item in containers}
    require(actual_names == expected_containers,
            'Unexpected containers exist in the first-install Compose project')
    by_name = {item.get('Name', '').lstrip('/'): item for item in containers}
    for svc in FOUNDATION:
        container = by_name[f'{project}-{svc}-1']
        labels = container.get('Config', {}).get('Labels') or {}
        require(labels.get('com.docker.compose.project') == project
                and labels.get('com.docker.compose.service') == svc
                and container.get('Config', {}).get('Image') == config['services'][svc]['image']
                and container.get('Image') == run(
                    'docker', 'image', 'inspect', '-f', '{{.Id}}', config['services'][svc]['image']
                ).strip()
                and container.get('State', {}).get('Status') == 'running'
                and container.get('State', {}).get('Health', {}).get('Status') == 'healthy',
                'Existing foundation container identity or health does not match the release')
        verify_storage(config, svc, container)

    expected_networks = {
        spec['name']: logical for logical, spec in config.get('networks', {}).items()
        if not spec.get('external', False)
    }
    network_ids = run('docker', 'network', 'ls', '-q', '--filter',
                      'label=com.docker.compose.project=' + project).split()
    actual_networks = set()
    for network_id in network_ids:
        inspected = json.loads(run('docker', 'network', 'inspect', network_id))
        require(len(inspected) == 1, 'Cannot uniquely inspect foundation network')
        network = inspected[0]
        name = network.get('Name')
        labels = network.get('Labels') or {}
        logical = expected_networks.get(name)
        require(logical is not None
                and labels.get('com.docker.compose.project') == project
                and labels.get('com.docker.compose.network') == logical
                and network.get('Driver') == 'bridge'
                and network.get('Internal', False) == bool(config['networks'][logical].get('internal', False)),
                'Existing foundation network identity does not match the release')
        actual_networks.add(name)
    require(actual_networks == set(expected_networks),
            'Foundation network inventory is incomplete or contains unexpected resources')

    # Only volumes mounted by the already-running foundation services are
    # part of first-install adoption. API/Worker-only volumes are created later.
    foundation_volume_sources = {
        mount['source']
        for svc in FOUNDATION
        for mount in config['services'][svc].get('volumes', [])
        if mount.get('type') == 'volume'
    }
    expected_volumes = {
        config['volumes'][logical]['name']: logical
        for logical in foundation_volume_sources
        if logical in config.get('volumes', {})
        and not config['volumes'][logical].get('external', False)
    }
    volume_names = run('docker', 'volume', 'ls', '-q', '--filter',
                       'label=com.docker.compose.project=' + project).split()
    actual_volumes = set()
    for name in volume_names:
        inspected = json.loads(run('docker', 'volume', 'inspect', name))
        require(len(inspected) == 1, 'Cannot uniquely inspect foundation volume')
        volume = inspected[0]
        labels = volume.get('Labels') or {}
        logical = expected_volumes.get(volume.get('Name'))
        require(logical is not None
                and labels.get('com.docker.compose.project') == project
                and labels.get('com.docker.compose.volume') == logical
                and volume.get('Driver') == 'local',
                'Existing foundation volume identity does not match the release')
        actual_volumes.add(volume['Name'])
    require(actual_volumes == set(expected_volumes),
            'Foundation volume inventory is incomplete or contains unexpected resources')


def validate_allowed_origin(origin):
    """Validate an absolute HTTP/HTTPS origin with no path, query, fragment, wildcard, userinfo, or whitespace."""
    if not isinstance(origin, str) or not origin:
        raise ValueError("ALLOWED_ORIGIN must be a non-empty HTTP/HTTPS origin")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in origin):
        raise ValueError("ALLOWED_ORIGIN must not contain whitespace or control characters")
    if "," in origin or "*" in origin or "?" in origin or "#" in origin:
        raise ValueError("ALLOWED_ORIGIN must be a single origin without wildcards, query, or fragment")
    parsed = urllib.parse.urlsplit(origin)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("ALLOWED_ORIGIN scheme must be http or https")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError("ALLOWED_ORIGIN must not include userinfo")
    if parsed.path != "" or parsed.query != "" or parsed.fragment != "":
        raise ValueError("ALLOWED_ORIGIN must not include a path, trailing slash, query, or fragment")
    if not parsed.hostname or parsed.netloc.endswith(":"):
        raise ValueError("ALLOWED_ORIGIN must include a valid host")
    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("ALLOWED_ORIGIN has an invalid port") from error
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("ALLOWED_ORIGIN port is out of range")
    return origin


class Version:
    def __init__(self, root, target, digest, run, ai_network=None, extra_env=None, validate_ai_contract=True):
        self.root, self.target, self.run = root,target,run
        self.project = 'supportflow-'+target
        self.extra_env = dict(extra_env or {})
        if self.extra_env:
            require(
                target == 'staging' and set(self.extra_env) <= set(STAGING_INGRESS_KEYS),
                'Chi cho phep truyen tam bien ingress da xac minh cho staging',
            )
        self.ai_network = ai_network or (
            'supportflow-staging-ai-network' if target == 'staging' else
            'supportflow-production-ai-network' if target == 'production' else None
        )
        self.env = root/'protected.env'
        meta = b.verify((root/'payload.tar.gz').read_bytes(),digest,target,allow_legacy_images=True)
        for name in [*meta['hashes'],'bundle.json']:
            require((root/name).is_file() and not (root/name).is_symlink(), 'Thiếu tệp gói')
            expected = meta['hashes'].get(name) or b.sha(json.dumps(meta,sort_keys=True).encode())
            require(b.sha((root/name).read_bytes())==expected, 'Gói lưu trữ đã đổi')
        require(b.sha(self.env.read_bytes()) == (root/'env.sha').read_text(), 'Cấu hình đã đổi')
        self.manifest = json.loads((root/'release.json').read_bytes())
        self.file = root/b.compose(target)
        self.config = json.loads(self.compose('config','--format','json'))
        require(self.config.get('name')==self.project, 'Compose project name does not match the release environment')
        if target in ('staging','production'):
            require(self.config['networks']['ai-runtime']['name']==self.ai_network,
                    'Backend AI network does not match the release-scoped environment')
        if target == AI:
            require(self.config['networks']['production-ai']['name']=='supportflow-production-ai-network',
                    'Production AI Compose network mismatch')
        if target == STAGING_AI:
            require(self.config['networks']['staging-ai']['name']=='supportflow-staging-ai-network',
                    'Staging AI Compose network mismatch')
        mapping = {'ai-service':'ai-service'} if target in (AI, STAGING_AI) else {
            'api-1':'servicedesk-api','api-2':'servicedesk-api','worker':'servicedesk-worker',
            'migration':'servicedesk-database','seed-roles':'servicedesk-database'}
        refs = set(self.compose('config','--images').splitlines())
        for service,key in mapping.items():
            ref = self.manifest['images'][key]
            require(self.image(service)==ref and ref in refs,'Sai nội suy image')
        if target == AI and validate_ai_contract:
            service = self.config['services']['ai-service']
            env = service['environment']
            require(env['SUPPORTFLOW_AI_ENVIRONMENT']=='production' and
                    env['SUPPORTFLOW_AI_AUTH_ENABLED']=='true' and
                    env['SUPPORTFLOW_AI_CLASSIFIER_PROVIDER']=='rule' and
                    env['SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER']=='rule' and
                    env['SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER']=='ml' and
                    env['SUPPORTFLOW_AI_EMBEDDING_PROVIDER']=='local-e5' and
                    len(env.get('SUPPORTFLOW_AI_SERVICE_TOKEN','')) >= 32 and
                    len(env.get('SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN','')) >= 32 and
                    env['SUPPORTFLOW_AI_SERVICE_TOKEN'] != env['SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN'] and
                    not service.get('ports') and
                    not any('DATABASE' in key or 'POSTGRES' in key for key in env),
                    'Sai cấu hình hoặc ranh giới AI Production Rule/ML/E5 độc lập')
        if target == STAGING_AI:
            service = self.config['services']['ai-service']
            env = service['environment']
            require(env['SUPPORTFLOW_AI_ENVIRONMENT']=='staging' and
                    env['SUPPORTFLOW_AI_AUTH_ENABLED']=='true' and
                    env['SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER']=='ml' and
                    env['SUPPORTFLOW_AI_EMBEDDING_PROVIDER']=='local-e5' and
                    'SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN' not in env and
                    not service.get('ports') and
                    not any('DATABASE' in key or 'POSTGRES' in key for key in env),
                    'Sai cấu hình hoặc ranh giới AI Staging độc lập')
        if target == 'staging':
            for service in ('api-1','api-2','worker'):
                env = self.config['services'][service]['environment']
                require(env['Ai__Enabled']=='true' and env['KnowledgeIndex__Enabled']=='true' and
                        env['Ai__Endpoint']=='http://ai-service:8000' and
                        env['KnowledgeIndex__Endpoint']=='http://ai-service:8000' and
                        env['Ai__BearerToken']==env['KnowledgeIndex__BearerToken'],
                        'Staging Backend chưa bật đủ AI/Knowledge Index hoặc sai token')
            for api in APIS:
                validate_allowed_origin(self.config['services'][api]['environment'].get('AllowedOrigins__0', ''))
        if target == 'production':
            for service in ('api-1','api-2','worker'):
                env = self.config['services'][service]['environment']
                require(env['Ai__Enabled']=='true' and env['KnowledgeIndex__Enabled']=='true' and
                        env['Ai__Endpoint']=='http://ai-service:8000' and
                        env['KnowledgeIndex__Endpoint']=='http://ai-service:8000' and
                        env['Ai__BearerToken']==env['KnowledgeIndex__BearerToken'],
                        'Production Backend must use its independent Production AI runtime and token')
            for api in APIS:
                validate_allowed_origin(self.config['services'][api]['environment'].get('AllowedOrigins__0', ''))

    def compose(self,*args,extra=None,input_data=None):
        extra = {'DEPLOY_ENV': self.target, **(extra or {})}
        if self.ai_network:
            extra['AI_RUNTIME_NETWORK_NAME'] = self.ai_network
        extra.update(getattr(self, 'extra_env', {}))
        return self.run('docker','compose','--project-name',self.project,
                        '--project-directory',str(BASE/'deploy'),
                        '--env-file',str(self.env),'--env-file',str(self.root/'images.env'),
                        '-f',str(self.file),*args,extra=extra,input_data=input_data)

    def image(self,svc):
        return self.config['services'][svc]['image']

    def smoke_production_ai(self):
        require(self.target == AI, 'Smoke chỉ áp dụng cho AI Production')
        container = json.loads(self.run('docker','inspect','supportflow-production-ai-runtime-ai-service-1'))[0]
        network = container['NetworkSettings']['Networks'].get('supportflow-production-ai-network')
        require(network and network.get('IPAddress'), 'Không tìm thấy IP AI Production trên network riêng')
        env = dict(item.split('=',1) for item in container['Config']['Env'] if '=' in item)
        token = env.get('SUPPORTFLOW_AI_SERVICE_TOKEN','')
        profile_token = env.get('SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN','')
        require(len(token) >= 32 and len(profile_token) >= 32 and token != profile_token,
                'Thiếu hoặc trùng Production caller/profile token')
        self.run('python3',str(self.root/'scripts/smoke_production_ai_runtime.py'),
                 extra={'PRODUCTION_AI_BASE_URL':'http://'+network['IPAddress']+':8000',
                        'AI_PRODUCTION_S2S_TOKEN':token,
                        'AI_PRODUCTION_PROFILE_TOKEN':profile_token})

    def smoke_staging_ai(self):
        require(self.target == STAGING_AI, 'Smoke chỉ áp dụng cho AI Staging')
        container = json.loads(self.run('docker','inspect','supportflow-staging-ai-runtime-ai-service-1'))[0]
        network = container['NetworkSettings']['Networks'].get('supportflow-staging-ai-network')
        require(network and network.get('IPAddress'), 'Không tìm thấy IP AI Staging trên network riêng')
        env = dict(item.split('=',1) for item in container['Config']['Env'] if '=' in item)
        token = env.get('SUPPORTFLOW_AI_SERVICE_TOKEN','')
        require(len(token) >= 32, 'Thiếu Staging S2S token')
        self.run('python3',str(self.root/'scripts/smoke_staging_ai_runtime.py'),
                 extra={'STAGING_AI_BASE_URL':'http://'+network['IPAddress']+':8000',
                        'AI_STAGING_S2S_TOKEN':token})

    def healthy(self,svc,*,allow_registration_drift=False):
        name = f'{self.project}-{svc}-1'
        c = json.loads(self.run('docker','inspect',name))[0]
        image = self.image(svc)
        labels = c['Config']['Labels']
        require(c['Config']['Image']==image and
                c['Image']==self.run('docker','image','inspect','-f','{{.Id}}',image).strip() and
                labels['com.docker.compose.project']==self.project and
                labels['com.docker.compose.service']==svc,'Sai định danh container')
        actual = dict(s.split('=',1) for s in c['Config']['Env'] if '=' in s)
        expected = self.config['services'][svc].get('environment',{})
        if allow_registration_drift:
            registration_key = 'Auth__Registration__Enabled'
            require(self.target == 'production' and svc in APIS and
                    expected.get(registration_key) in ('true', 'false') and
                    actual.get(registration_key) in ('true', 'false'),
                    'Registration config drift is allowed only for Production API baseline reconciliation')
            expected = {key: value for key, value in expected.items() if key != registration_key}
        require(all(actual.get(k)==v for k,v in expected.items()), 'Sai cấu hình container')
        if svc in FOUNDATION:
            verify_storage(self.config,svc,c)
        if self.target in (AI, STAGING_AI) and svc == 'ai-service':
            verify_storage(self.config,svc,c)
            require(not c['HostConfig'].get('PortBindings'),
                    'AI runtime không được publish port ra host')
        if svc in APIS:
            ip = self.config['services'][svc]['networks']['proxy-ingress']['ipv4_address']
            require(c['NetworkSettings']['Networks'][self.project+'-ingress']['IPAddress']==ip,'Sai IP')
        if self.target in ('staging','production') and svc in (*APIS, 'worker'):
            ai_network = self.config['networks']['ai-runtime']['name']
            require(ai_network in c['NetworkSettings']['Networks'],
                    'Backend không tham gia đúng AI network')
        if c['State']['Status'] != 'running':
            return False
        if svc == 'worker':
            started = datetime.fromisoformat(c['State']['StartedAt'].replace('Z','+00:00')).timestamp()
            since = max(started, time.time()-420)
            logs = self.run('docker','logs','--since',str(since),c['Id'])
            return bool(re.search(r'SLA sweep (Success|NoWork):',logs))
        return c['State']['Health']['Status']=='healthy'

    def provision_vector_extension(self):
        # Use the PostgreSQL bootstrap role, never the restricted migrator/application roles.
        # This idempotent step must precede the EF migration that uses pgvector.
        postgres = self.config['services']['postgres']['environment']
        user = postgres.get('POSTGRES_USER')
        database = postgres.get('POSTGRES_DB')
        require(isinstance(user, str) and user and isinstance(database, str) and database,
                'Thiếu PostgreSQL bootstrap identity')
        self.compose('exec','-T','postgres','psql','-U',user,'-d',database,
                     '-v','ON_ERROR_STOP=1','-c','CREATE EXTENSION IF NOT EXISTS vector;')

    def provision_required_extensions(self):
        # Provision both vector (#22) and unaccent (#24) using the existing bootstrap role
        # so restricted servicedesk_migrator never needs database-level CREATE privilege.
        postgres = self.config['services']['postgres']['environment']
        user = postgres.get('POSTGRES_USER')
        database = postgres.get('POSTGRES_DB')
        require(isinstance(user, str) and user and isinstance(database, str) and database,
                'Thiếu PostgreSQL bootstrap identity')
        for extension in ('vector', 'unaccent'):
            self.compose('exec','-T','postgres','psql','-U',user,'-d',database,
                         '-v','ON_ERROR_STOP=1','-c',
                         f'CREATE EXTENSION IF NOT EXISTS {extension} WITH SCHEMA public;')

    @staticmethod
    def _connection_value(connection_string, key):
        pattern = re.compile(
            r"""(?:^|;)\s*""" + re.escape(key) +
            r"""\s*=\s*(?:"((?:[^"]|"")*)"|'((?:[^']|'')*)'|([^;]*))""",
            re.IGNORECASE,
        )
        match = pattern.search(connection_string or '')
        require(match is not None, f'Missing {key} in database connection string')
        value = next((part for part in match.groups() if part is not None), '').strip()
        return value.replace('""', '"').replace("''", "'")

    def _database_credentials(self):
        env = self.config['services']['migration']['environment']
        migrator = env.get('Database__ConnectionString', '')
        app = self.config['services']['api-1']['environment'].get('Database__ConnectionString', '')
        return (
            self._connection_value(migrator, 'Password'),
            self._connection_value(app, 'Password'),
        )

    def _psql(self, user, database, sql, password=None):
        args = ['exec', '-T']
        extra = None
        if password is not None:
            args += ['-e', 'PGPASSWORD', 'postgres']
            extra = {'PGPASSWORD': password}
        else:
            args += ['postgres']
        args += ['psql', '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1', '-U', user, '-d', database, '-f', '-']
        return self.compose(*args, extra=extra, input_data=sql.encode())

    def provision_postgres_roles(self):
        postgres = self.config['services']['postgres']['environment']
        admin = postgres.get('POSTGRES_USER')
        database = postgres.get('POSTGRES_DB')
        require(admin == 'servicedesk' and isinstance(database, str) and database,
                'Unexpected PostgreSQL bootstrap identity')
        migrator_password, app_password = self._database_credentials()
        require(migrator_password and app_password and migrator_password != app_password,
                'Migration/runtime database credentials are missing or not isolated')
        sql_path = self.root/'scripts/sql/provision_postgres_roles.sql'
        sql = sql_path.read_text(encoding='utf-8')
        def psql_literal(value):
            return "'" + value.replace("'", "''") + "'"
        preamble = (
            '\\set migrator_password ' + psql_literal(migrator_password) + '\n' +
            '\\set app_password ' + psql_literal(app_password) + '\n'
        )
        self._psql(admin, database, preamble + sql)

    def _verify_postgres_roles(self, user, password, database, script):
        sql = (self.root/'scripts/sql'/script).read_text(encoding='utf-8')
        self._psql(user, database, sql, password=password)

    def _bootstrap_admin_if_missing(self, database):
        query = """
        SELECT COUNT(DISTINCT u."Id")
        FROM public."AspNetUsers" u
        JOIN public."AspNetUserRoles" ur ON ur."UserId" = u."Id"
        JOIN public."AspNetRoles" r ON r."Id" = ur."RoleId"
        WHERE r."NormalizedName" = 'ADMIN';
        """
        count = int(self._psql(
            self.config['services']['postgres']['environment']['POSTGRES_USER'],
            database, query,
        ).strip())
        require(count in (0, 1), f'Expected zero or one Production Admin account; found {count}')
        if count == 1:
            return
        secret_arn = 'arn:aws:secretsmanager:ap-southeast-2:934526323495:secret:supportflow/production/bootstrap-admin-c0U3Hz'
        raw = self.run(
            'aws', 'secretsmanager', 'get-secret-value',
            '--region', 'ap-southeast-2', '--secret-id', secret_arn,
            '--query', 'SecretString', '--output', 'text',
        )
        secret = json.loads(raw)
        email, password = secret.get('email'), secret.get('password')
        require(isinstance(email, str) and email.strip() and
                isinstance(password, str) and len(password) >= 16,
                'Production Bootstrap Admin secret is incomplete')
        self.compose(
            'run', '--rm', '--no-deps',
            '-e', 'BootstrapAdmin__Email',
            '-e', 'BootstrapAdmin__Password',
            'migration', 'bootstrap-admin',
            extra={'BootstrapAdmin__Email': email, 'BootstrapAdmin__Password': password},
        )
        # Do not retain the secret in the release object or in host files.
        del secret, raw, email, password

    def migrate(self):
        postgres = self.config['services']['postgres']['environment']
        database = postgres.get('POSTGRES_DB')
        migrator_password, app_password = self._database_credentials()
        if self.target == 'production':
            self.provision_postgres_roles()
            self._verify_postgres_roles(
                'servicedesk_migrator', migrator_password, database,
                'verify_postgres_roles.sql',
            )
        self.compose('run','--rm','--no-deps','migration','migrate')
        if self.target == 'production':
            self._verify_postgres_roles(
                'servicedesk_migrator', migrator_password, database,
                'lockdown_post_migrate.sql',
            )
            self._verify_postgres_roles(
                'servicedesk_migrator', migrator_password, database,
                'verify_postgres_roles.sql',
            )
        self.compose('run','--rm','--no-deps','seed-roles')
        if self.target == 'production':
            self._bootstrap_admin_if_missing(database)
            self._verify_postgres_roles(
                'servicedesk_app', app_password, database,
                'verify_app_runtime_boundaries.sql',
            )
            self.compose('run','--rm','--no-deps','migration','check-production')
            self.run('bash',str(self.root/'scripts/check_admin_count.sh'),extra={
                'DEPLOY_ENV':self.target,'COMPOSE_PROJECT_NAME':self.project,
                'COMPOSE_ENV_FILE':str(self.env),'RELEASE_IMAGES_ENV_FILE':str(self.root/'images.env'),
                'RELEASE_COMPOSE_FILE':str(self.file)})


def compare_foundation(old,new):
    old_networks = dict(old.config['networks'])
    new_networks = dict(new.config['networks'])
    if new.target in ('staging','production'):
        old_ai = old_networks.pop('ai-runtime')
        new_ai = new_networks.pop('ai-runtime')
        expected_ai_network = f"supportflow-{new.target}-ai-network"
        require(old_ai['name'] in ('supportflow-ai-network', expected_ai_network) and
                new_ai['name']==expected_ai_network and
                old_ai.get('external') is True and new_ai.get('external') is True,
                'Backend AI network transition is not environment-isolated')
    else:
        require(old_networks==new_networks,'Mạng đã đổi')
    old_volumes = dict(old.config['volumes'])
    new_volumes = dict(new.config['volumes'])
    if new.target in ('staging','production') and 'dataprotection-keys' in new_volumes:
        dp_vol = new_volumes['dataprotection-keys']
        expected_dp_name = f"supportflow-{new.target}-dataprotection-keys"
        if 'dataprotection-keys' not in old_volumes:
            require(dp_vol.get('name') == expected_dp_name and not dp_vol.get('external'),
                    'Data Protection volume transition is not environment-isolated')
            new_volumes.pop('dataprotection-keys')
    require(old_networks==new_networks and old_volumes==new_volumes,
            'Mạng nền hoặc volume đã đổi')
    for svc in FOUNDATION:
        require(old.config['services'][svc]==new.config['services'][svc] and old.healthy(svc),
                'Dịch vụ nền cần bảo trì')


DATAPROTECTION_KEYS_PATH = '/var/lib/servicedesk/dataprotection-keys'
DOCKER_VOLUMES_BASE = Path('/var/lib/docker/volumes')
APP_UID = 1654


def _open_dir_chain_nofollow(path):
    """Open an absolute directory component-by-component from '/' with O_NOFOLLOW."""
    for attr in ('O_NOFOLLOW', 'O_DIRECTORY'):
        require(hasattr(os, attr), f'Platform lacks os.{attr} required for safe directory traversal')
    raw = str(path)
    require(path.is_absolute() and '\x00' not in raw
            and '.' not in raw.split('/') and '..' not in raw.split('/'),
            'Data Protection volume path must be absolute without traversal segments')
    parts = [part for part in path.parts if part != '/']
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    dir_fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            next_fd = os.open(part, flags, dir_fd=dir_fd)
            os.close(dir_fd)
            dir_fd = next_fd
        require(stat.S_ISDIR(os.fstat(dir_fd).st_mode),
                'Data Protection volume mountpoint is not a directory')
        return dir_fd
    except OSError as error:
        os.close(dir_fd)
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError('Data Protection volume path contains a symlink or non-directory component') from error
        raise
    except BaseException:
        os.close(dir_fd)
        raise


def _assert_no_symlink_from_root(path):
    """Reject any symlink component from '/' through the target path."""
    raw = str(path)
    require(path.is_absolute() and '\x00' not in raw
            and '.' not in raw.split('/') and '..' not in raw.split('/'),
            'Data Protection volume path must be absolute without traversal segments')
    current = Path('/')
    for part in (p for p in path.parts if p != '/'):
        current = current / part
        st = os.lstat(current)
        require(not stat.S_ISLNK(st.st_mode), 'Data Protection volume path contains a symlink')


def ensure_dataprotection_volume_owner(target, run, *, volumes_base=None):
    """Ensure the shared named Data Protection volume is writable by non-root UID 1654."""
    vol_name = f'supportflow-{target}-dataprotection-keys'
    project = f'supportflow-{target}'
    if volumes_base is None:
        base_path = DOCKER_VOLUMES_BASE
        require(str(base_path) == '/var/lib/docker/volumes',
                'Default Data Protection volumes base must be /var/lib/docker/volumes')
    else:
        base_path = Path(volumes_base)
    try:
        raw = run('docker', 'volume', 'inspect', vol_name)
    except subprocess.CalledProcessError:
        run('docker', 'volume', 'create',
            '--label', f'com.docker.compose.project={project}',
            '--label', 'com.docker.compose.volume=dataprotection-keys',
            vol_name)
        raw = run('docker', 'volume', 'inspect', vol_name)
    payload = json.loads(raw)
    require(isinstance(payload, list) and len(payload) == 1 and isinstance(payload[0], dict),
            'Unexpected docker volume inspect response')
    info = payload[0]
    require(info.get('Name') == vol_name, 'Data Protection volume name mismatch')
    require(info.get('Driver') == 'local', 'Data Protection volume driver must be local')
    options = info.get('Options')
    require(options is None or options == {}, 'Data Protection volume must not define custom driver options')
    labels = info.get('Labels')
    require(isinstance(labels, dict)
            and labels.get('com.docker.compose.project') == project
            and labels.get('com.docker.compose.volume') == 'dataprotection-keys',
            'Data Protection volume Compose labels mismatch')

    raw_mp = info.get('Mountpoint')
    require(isinstance(raw_mp, str) and raw_mp and '\x00' not in raw_mp,
            'Data Protection volume mountpoint is invalid')
    mountpoint = Path(raw_mp)
    require(mountpoint.is_absolute()
            and '.' not in raw_mp.split('/')
            and '..' not in raw_mp.split('/'),
            'Data Protection volume mountpoint must not contain traversal segments')

    _assert_no_symlink_from_root(base_path)
    try:
        rel_parts = mountpoint.relative_to(base_path).parts
    except ValueError as error:
        raise ValueError('Data Protection volume mountpoint is outside the Docker volumes directory') from error
    require(rel_parts == (vol_name, '_data'),
            'Data Protection volume mountpoint must match the volume _data directory')
    _assert_no_symlink_from_root(mountpoint)

    base_real = base_path.resolve(strict=True)
    resolved = mountpoint.resolve(strict=True)
    expected = base_real / vol_name / '_data'
    try:
        resolved.relative_to(base_real)
    except ValueError as error:
        raise ValueError('Resolved Data Protection volume path escapes volumes directory') from error
    require(resolved == expected, 'Data Protection volume mountpoint must match the volume _data directory')

    for attr in ('O_NOFOLLOW', 'O_DIRECTORY', 'fchown', 'fchmod'):
        require(hasattr(os, attr), f'Platform lacks os.{attr} required for safe volume ownership setup')
    fd = _open_dir_chain_nofollow(mountpoint)
    try:
        require(stat.S_ISDIR(os.fstat(fd).st_mode), 'Data Protection volume mountpoint is not a directory')
        os.fchown(fd, APP_UID, APP_UID)
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)


def read(path):
    return json.loads(path.read_bytes())


def staging_ai(run, manifest=None, expected_token=None):
    name = 'supportflow-staging-ai-runtime-ai-service-1'
    c = json.loads(run('docker','inspect',name))[0]
    ref = (manifest or {}).get('images',{}).get('ai-service', c['Config']['Image'])
    env = dict(s.split('=',1) for s in c['Config']['Env'] if '=' in s)
    networks = c['NetworkSettings']['Networks']
    model_mounts = [mount for mount in c['Mounts'] if mount['Destination']=='/opt/models']
    require(len(model_mounts)==1 and model_mounts[0]['Type']=='volume' and
            model_mounts[0]['RW'] is False and
            model_mounts[0]['Name'].startswith('supportflow-staging-ai-embedding-cache-'),
            'Sai embedding cache mount Staging')
    require(c['Config']['Image']==ref and c['Image']==run('docker','image','inspect','-f','{{.Id}}',ref).strip()
            and c['State']['Health']['Status']=='healthy'
            and env.get('SUPPORTFLOW_AI_ENVIRONMENT')=='staging'
            and env.get('SUPPORTFLOW_AI_AUTH_ENABLED')=='true'
            and env.get('SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER')=='ml'
            and env.get('SUPPORTFLOW_AI_EMBEDDING_PROVIDER')=='local-e5'
            and 'SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN' not in env
            and not any('DATABASE' in key or 'POSTGRES' in key for key in env)
            and not c['HostConfig'].get('PortBindings')
            and (expected_token is None or env.get('SUPPORTFLOW_AI_SERVICE_TOKEN')==expected_token)
            and c['Config']['Labels'].get('com.docker.compose.project')=='supportflow-staging-ai-runtime'
            and c['Config']['Labels'].get('com.docker.compose.service')=='ai-service'
            and set(networks)=={'supportflow-staging-ai-network'}, 'Sai AI Runtime Staging độc lập')
    return ref


def production_ai(run, manifest=None, expected_token=None):
    name = 'supportflow-production-ai-runtime-ai-service-1'
    c = json.loads(run('docker','inspect',name))[0]
    ref = (manifest or {}).get('images',{}).get('ai-service', c['Config']['Image'])
    env = dict(s.split('=',1) for s in c['Config']['Env'] if '=' in s)
    model_mounts = [mount for mount in c['Mounts'] if mount['Destination']=='/opt/models']
    require(len(model_mounts)==1 and model_mounts[0]['Type']=='volume' and
            model_mounts[0]['RW'] is False and
            model_mounts[0]['Name'].startswith('supportflow-production-ai-embedding-cache-'),
            'Sai embedding cache mount Production')
    require(c['Config']['Image']==ref and c['Image']==run('docker','image','inspect','-f','{{.Id}}',ref).strip()
            and c['State']['Health']['Status']=='healthy'
            and env.get('SUPPORTFLOW_AI_ENVIRONMENT')=='production'
            and env.get('SUPPORTFLOW_AI_AUTH_ENABLED')=='true'
            and env.get('SUPPORTFLOW_AI_CLASSIFIER_PROVIDER')=='rule'
            and env.get('SUPPORTFLOW_AI_PRODUCTION_CLASSIFIER_PROVIDER')=='rule'
            and env.get('SUPPORTFLOW_AI_STAGING_CLASSIFIER_PROVIDER')=='ml'
            and env.get('SUPPORTFLOW_AI_EMBEDDING_PROVIDER')=='local-e5'
            and not any('DATABASE' in key or 'POSTGRES' in key for key in env)
            and len(env.get('SUPPORTFLOW_AI_SERVICE_TOKEN','')) >= 32
            and len(env.get('SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN','')) >= 32
            and env.get('SUPPORTFLOW_AI_SERVICE_TOKEN') != env.get('SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN')
            and (expected_token is None or env.get('SUPPORTFLOW_AI_SERVICE_TOKEN')==expected_token)
            and not c['HostConfig'].get('PortBindings')
            and c['Config']['Labels'].get('com.docker.compose.project')=='supportflow-production-ai-runtime'
            and set(c['NetworkSettings']['Networks'])=={'supportflow-production-ai-network'},
            'Sai AI Runtime Production độc lập')
    return ref


def stop_first_install(run,new,gateway):
    run.end = time.monotonic()+900
    try:
        gateway.ready.unlink(missing_ok=True)
    finally:
        try:
            new.compose('stop','worker','api-1','api-2')
        finally:
            gateway.route(())


def rolling_change(run,project,previous,new,services,gateway,ai):
    """Trả về thao tác thay một dịch vụ và tập dịch vụ đã bắt đầu thay."""
    active = dict.fromkeys(services,previous)
    direction = [new]
    replaced = set()
    run.end = time.monotonic()+(600 if ai else 900)

    def change(version,svc):
        if version is previous and svc not in replaced:
            return
        if direction[0] is not version:
            direction[0] = version
            run.end = time.monotonic()+(600 if ai else 900)
        limit = run.end
        if svc in APIS:
            run.end = min(limit,time.monotonic()+120)
        try:
            if svc in APIS and previous:
                other = next(n for n in APIS if n!=svc)
                require(active[other].healthy(other),'Replica còn lại chưa sẵn sàng')
                gateway.route((other,))
                require(active[other].healthy(other),'Replica còn lại mất health')
            replaced.add(svc)
            version.compose('up','-d','--no-deps','--force-recreate',svc)
            if svc=='worker':
                started = run('docker','inspect','-f','{{.State.StartedAt}}',project+'-worker-1').strip()
                age = time.time()-datetime.fromisoformat(started.replace('Z','+00:00')).timestamp()
                run.end = min(limit,time.monotonic()+420-max(age,0))
            wait(lambda:version.healthy(svc),run.end)
            active[svc] = version
            if svc in APIS and previous:
                gateway.route(APIS)
        finally:
            run.end = limit

    return change,replaced



def verify_reusable_release(root, data, digest, target, env):
    """Accept only a complete, byte-identical orphan of this exact candidate."""
    require(root.is_dir() and not root.is_symlink(), 'Sai thư mục release cũ')
    meta = b.verify(data, digest, target)
    expected = set(meta['hashes']) | {
        'bundle.json', 'payload.tar.gz', 'protected.env', 'env.sha'
    }
    actual = set()
    for path in root.rglob('*'):
        require(not path.is_symlink(), 'Release cũ chứa symlink')
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
        else:
            require(path.is_dir(), 'Release cũ chứa filesystem entry không hợp lệ')
    require(actual == expected, 'Release cũ không đầy đủ hoặc có tệp ngoài Candidate')
    require((root/'payload.tar.gz').read_bytes() == data, 'Payload release cũ không khớp Candidate')
    for name, expected_hash in meta['hashes'].items():
        require(b.sha((root/name).read_bytes()) == expected_hash, 'Release cũ đã thay đổi')
    expected_bundle_hash = b.sha(json.dumps(meta,sort_keys=True).encode())
    require(b.sha((root/'bundle.json').read_bytes()) == expected_bundle_hash,
            'Bundle metadata release cũ đã thay đổi')
    config_hash = b.sha(env)
    require((root/'protected.env').read_bytes() == env and
            (root/'env.sha').read_text(encoding='ascii') == config_hash,
            'Cấu hình release cũ không khớp cấu hình đã duyệt')
    return meta




def first_install_release_layout_is_safe(releases, candidate_directory, candidate_root):
    """Allow unrelated orphan release directories without modifying or adopting them.

    The caller separately proves that no current pointer or Docker resources exist.
    A directory for this exact candidate may be reused only when it contains exactly
    the candidate digest directory; verify_reusable_release validates its contents.
    """
    existing = list(releases.iterdir())
    if any(not path.is_dir() or path.is_symlink() for path in existing):
        return False
    if not candidate_directory.exists():
        return True
    return (
        candidate_directory.is_dir()
        and not candidate_directory.is_symlink()
        and list(candidate_directory.iterdir()) == [candidate_root]
        and candidate_root.is_dir()
        and not candidate_root.is_symlink()
    )



def recover_abandoned_first_install_pending(target, state, run,
                                            gateway_ready=Path('/var/lib/supportflow/availability/production.ready')):
    """Clear only a provably pre-mutation first-install journal; preserve its result evidence."""
    pending = state/'pending.json'
    current = state/'current.json'
    if not pending.exists():
        return False
    require(target == 'production' and not current.exists(),
            'Pending release requires explicit reconciliation; refusing automatic recovery')
    record = read(pending)
    owner = record.get('owner')
    require(
        isinstance(owner, list) and len(owner) == 5
        and owner[0] == 'supportflow-ai/supportflow-ai-infra'
        and owner[1] == 'production-backend-deploy.yml'
        and owner[2] == 'production'
        and type(owner[3]) is int and owner[3] > 0
        and type(owner[4]) is int and owner[4] > 0
        and record.get('phase') == 'preparing'
        and record.get('baseline') is None
        and record.get('before') is None
        and record.get('after') is None,
        'Pending release is not a recoverable pre-mutation Production first install',
    )
    names = set(run('docker', 'ps', '-a', '--format', '{{.Names}}').splitlines())
    forbidden = {
        'supportflow-production-api-1-1',
        'supportflow-production-api-2-1',
        'supportflow-production-worker-1',
    }
    require(not (names & forbidden), 'Production Backend containers exist; manual reconciliation required')
    for name in ('supportflow-production-postgres-1', 'supportflow-production-clamav-1'):
        container = json.loads(run('docker', 'inspect', name))
        require(len(container) == 1 and
                container[0].get('State', {}).get('Status') == 'running' and
                container[0].get('State', {}).get('Health', {}).get('Status') == 'healthy',
                'Production foundation is not healthy; manual reconciliation required')
    postgres = json.loads(run('docker', 'inspect', 'supportflow-production-postgres-1'))[0]
    env = dict(item.split('=', 1) for item in postgres.get('Config', {}).get('Env', []) if '=' in item)
    user, database = env.get('POSTGRES_USER'), env.get('POSTGRES_DB')
    require(user == 'servicedesk' and database == 'servicedesk',
            'Unexpected Production PostgreSQL identity; manual reconciliation required')
    query = (
        "SELECT CASE "
        "WHEN to_regclass('public.\"__EFMigrationsHistory\"') IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','S')) "
        "THEN 'empty' "
        "WHEN to_regclass('public.\"__EFMigrationsHistory\"') IS NOT NULL "
        "THEN COALESCE((SELECT string_agg(\"MigrationId\", E'\\n' ORDER BY \"MigrationId\") "
        "FROM public.\"__EFMigrationsHistory\"), '') "
        "ELSE 'unknown' END;"
    )
    db_state = run(
        'docker', 'exec', 'supportflow-production-postgres-1',
        'psql', '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1',
        '-U', user, '-d', database, '-c', query,
    ).strip()
    expected_migrations = '\n'.join(PRODUCTION_SCHEMA_MIGRATIONS)
    empty_database = db_state == 'empty'
    known_schema = db_state == expected_migrations
    require(
        empty_database or known_schema,
        'Production database migration history does not match the approved schema; manual reconciliation required',
    )
    require(not gateway_ready.exists(), 'Production Gateway is marked ready; manual reconciliation required')
    job = state/'runs'/b.sha(json.dumps(owner).encode())
    require(job.is_dir() and not (job/'result.json').exists(),
            'Pending release evidence directory is missing or already finalized')
    result = dict(
        record,
        phase='restored' if empty_database else 'reconciled',
        action='verified-no-backend-mutation' if empty_database
        else 'verified-known-schema-no-backend-activation',
    )
    atomic(job/'result.json', json.dumps(result).encode())
    pending.unlink()
    return True



def recover_abandoned_backend_upgrade_pending(target, state, run):
    """Reconcile only a failed pre-activation Production Backend upgrade.

    The candidate migration may have run, so recovery is allowed only when
    PostgreSQL still has the exact approved baseline migration history and
    every Backend service is still the exact healthy baseline release.
    """
    pending = state/'pending.json'
    current = state/'current.json'
    if not pending.exists():
        return False

    require(target == 'production' and current.is_file(),
            'Pending release requires explicit reconciliation; refusing automatic recovery')
    record = read(pending)
    owner = record.get('owner')
    require(
        isinstance(owner, list) and len(owner) == 5
        and owner[0] == 'supportflow-ai/supportflow-ai-infra'
        and owner[1] == 'production-backend-deploy.yml'
        and owner[2] == 'production'
        and type(owner[3]) is int and owner[3] > 0
        and type(owner[4]) is int and owner[4] > 0
        and record.get('phase') == 'preparing'
        and record.get('before') is None
        and record.get('after') is None,
        'Pending release is not a recoverable pre-activation Production Backend upgrade',
    )

    baseline = record.get('baseline')
    pointer = read(current)
    require(isinstance(baseline, dict) and pointer == baseline,
            'Production Backend pointer changed during pending release')

    baseline_root = state/'releases'/baseline['id']/baseline['sha256']
    previous = Version(
        baseline_root, target, baseline['sha256'], run,
        baseline.get('ai_network') or 'supportflow-production-ai-network',
        validate_ai_contract=False,
    )
    require(
        baseline.get('config_sha256') == b.sha(previous.env.read_bytes())
        and previous.manifest.get('releaseId') == baseline['id']
        and all(previous.healthy(
            service, allow_registration_drift=(service in APIS)
        ) for service in SERVICES),
        'Production Backend baseline runtime is not fully healthy; manual reconciliation required',
    )

    postgres = json.loads(run('docker', 'inspect', 'supportflow-production-postgres-1'))[0]
    env = dict(
        item.split('=', 1)
        for item in postgres.get('Config', {}).get('Env', [])
        if '=' in item
    )
    user, database = env.get('POSTGRES_USER'), env.get('POSTGRES_DB')
    require(user == 'servicedesk' and database == 'servicedesk',
            'Unexpected Production PostgreSQL identity; manual reconciliation required')
    query = (
        "SELECT CASE "
        "WHEN to_regclass('public.\"__EFMigrationsHistory\"') IS NOT NULL "
        "THEN COALESCE((SELECT string_agg(\"MigrationId\", E'\\n' ORDER BY \"MigrationId\") "
        "FROM public.\"__EFMigrationsHistory\"), '') "
        "ELSE 'unknown' END;"
    )
    db_state = run(
        'docker', 'exec', 'supportflow-production-postgres-1',
        'psql', '-X', '-A', '-t', '-v', 'ON_ERROR_STOP=1',
        '-U', user, '-d', database, '-c', query,
    ).strip()
    require(
        db_state == '\n'.join(PRODUCTION_SCHEMA_MIGRATIONS),
        'Production database migration history differs from the approved baseline; manual reconciliation required',
    )

    job = state/'runs'/b.sha(json.dumps(owner).encode())
    require(job.is_dir() and not (job/'result.json').exists(),
            'Pending release evidence directory is missing or already finalized')
    result = dict(
        record,
        phase='restored',
        action='verified-baseline-runtime-and-schema-no-backend-activation',
    )
    atomic(job/'result.json', json.dumps(result).encode())
    require(pending.exists() and read(pending) == record,
            'Pending state changed during Production Backend reconciliation')
    pending.unlink()
    return True


def deploy(target, archive, approval):
    require(target in b.PROJECTS and approval['project']==target,'Sai project')
    run = Commands()
    state = BASE/'.deploy-state'/target
    current, pending = state/'current.json', state/'pending.json'
    if pending.exists():
        if target == 'production' and current.exists():
            recover_abandoned_backend_upgrade_pending(target, state, run)
        else:
            recover_abandoned_first_install_pending(target, state, run)
    require(not any((BASE/'.deploy-state'/p/'pending.json').exists() for p in b.PROJECTS if p!=target),
            'Cần đối soát project dùng chung')
    require(not pending.exists(),'Cần đối soát lượt trước')
    prior = read(current) if current.exists() else None
    require(prior == approval['baseline'] and approval['schema_compatible'] is True,
            'Thiếu căn cứ tương thích hoặc sai baseline')
    digest = approval['sha256']
    data = archive.read_bytes()
    meta = b.verify(data,digest,target)
    require(meta['infra_sha']==approval['infra_sha'],'Sai SHA Infra')
    rid = approval['release_id']
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}',rid),'Sai ID')
    releases = state/'releases'
    releases.mkdir(parents=True,exist_ok=True)
    project = 'supportflow-'+target
    # A release ID is immutable during upgrades. Only a first install may
    # reuse an existing directory, and only after the exact-artifact checks below.
    if prior is not None and (releases/rid).exists():
        raise ValueError('Release ID đã tồn tại khi nâng cấp')
    ai = target in (AI, STAGING_AI)
    services = ('ai-service',) if ai else SERVICES
    previous = None
    verified_staging_ingress = None
    if prior:
        require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}',prior['id']) and
                re.fullmatch('[0-9a-f]{64}',prior['sha256']), 'Sai tham chiếu A')
        previous_extra = None
        if target == 'staging':
            previous_extra, verified_staging_ingress = resolve_staging_ingress_env(
                (releases/prior['id']/prior['sha256']/'protected.env').read_bytes(),
                run,
                allow_missing_api_containers=False,
            )
        previous = Version(releases/prior['id']/prior['sha256'],target,prior['sha256'],run,
                           prior.get('ai_network') or 'supportflow-ai-network',
                           extra_env=previous_extra, validate_ai_contract=False)
        require(prior['config_sha256']==b.sha(previous.env.read_bytes()) and
                previous.manifest['releaseId']==prior['id'] and
                all(previous.healthy(
                    s, allow_registration_drift=(target == 'production' and s in APIS)
                ) for s in services),'Stack chưa đồng nhất')
    else:
        candidate_directory = releases/rid
        candidate_root = candidate_directory/digest
        layout_safe = first_install_release_layout_is_safe(
            releases, candidate_directory, candidate_root
        )
        require(prior is None and not current.exists() and approval['first_install'] is True and
                not (state/'current-images.env').exists() and layout_safe,
                'Thiếu bản A')
    candidate_manifest = _manifest_from_archive(data)
    require_new_backend_source(target, previous.manifest if previous else None, candidate_manifest)
    expected_workflows = {
        'staging': ('staging-backend-deploy.yml',),
        'production': ('production-backend-deploy.yml',),
        AI: ('production-ai-runtime-deploy.yml',),
        STAGING_AI: ('staging-ai-runtime-deploy.yml',),
    }
    require(approval['repo']=='supportflow-ai/supportflow-ai-infra' and
            approval['workflow'] in expected_workflows[target] and
            all(type(approval[k]) is int and approval[k]>0 for k in ('run_id','run_attempt')),
            'Sai định danh lượt triển khai')
    identity = [approval[k] for k in ('repo','workflow','project','run_id','run_attempt')]
    job = state/'runs'/b.sha(json.dumps(identity).encode())
    job.mkdir(parents=True)
    directory = releases/rid
    if directory.exists():
        require(directory.is_dir() and not directory.is_symlink(), 'Sai thư mục release')
    else:
        directory.mkdir()
    root = directory/digest
    env = (BASE/'deploy'/('.env.'+target)).read_bytes()
    require(b.sha(env)==approval['config_sha256'],'Sai phiên bản cấu hình ngoài Git')
    if root.exists():
        verify_reusable_release(root,data,digest,target,env)
    else:
        b.verify(data,digest,target,root)
        (root/'payload.tar.gz').write_bytes(data)
        atomic(root/'protected.env',env)
        atomic(root/'env.sha',b.sha(env).encode())
    new_extra = None
    if target == 'staging':
        new_extra, verified_staging_ingress = resolve_staging_ingress_env(
            env,
            run,
            allow_missing_api_containers=bool(previous),
            verified_cache=verified_staging_ingress,
            has_baseline=bool(previous),
        )
    new = Version(root,target,digest,run,
                  'supportflow-staging-ai-network' if target == 'staging' else
                  'supportflow-production-ai-network' if target == 'production' else None,
                  extra_env=new_extra)
    require(new.manifest['releaseId']==rid,'Sai release ID')
    if not previous and not ai:
        validate_first_install_foundation(new, run)
    if target == 'staging':
        require(new.config['networks']['ai-runtime']['name']=='supportflow-staging-ai-network',
                'Backend Staging chưa chuyển sang AI network riêng')
    if target == 'production':
        require(new.config['networks']['ai-runtime']['name']=='supportflow-production-ai-network',
                'Production AI network không được thay đổi')
    if target == STAGING_AI:
        require(new.config['networks']['staging-ai']['name']=='supportflow-staging-ai-network',
                'AI Runtime Staging dùng sai network')
    ai_network = 'supportflow-staging-ai-network' if target in ('staging', STAGING_AI) else 'supportflow-production-ai-network'
    if target in (AI, STAGING_AI):
        try:
            run('docker','network','inspect',ai_network)
        except subprocess.CalledProcessError:
            run('docker','network','create','--driver','bridge','--internal',ai_network)
    require(run('docker','network','inspect','-f','{{.Internal}}',ai_network).strip()=='true' and
            run('docker','network','inspect','-f','{{.Driver}}',ai_network).strip()=='bridge',
            'AI network phải là internal bridge network')
    gateway = None
    if not ai:
        if target == 'staging':
            active_ai_image = staging_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])
        else:
            active_ai_image = production_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])
        if previous:
            compare_foundation(previous,new)
        gateway = Gateway(target,run)
        gateway.check(root,new.config,bool(previous),approval['nginx_sha256'])
    new.compose('pull')
    if not ai:
        dp_path = new.config['services']['api-1']['environment'].get('DataProtection__KeysPath', '')
        if dp_path:
            require(dp_path == DATAPROTECTION_KEYS_PATH,
                    'DataProtection__KeysPath must match the shared dataprotection-keys mount')
            ensure_dataprotection_volume_owner(target, run)
        if target == 'staging':
            active_ai_image = staging_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])
        else:
            active_ai_image = production_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])
    record = dict(id=rid,sha256=digest,config_sha256=approval['config_sha256'],owner=identity,
                   ai=new.manifest['images']['ai-service'] if ai else active_ai_image,
                   ai_network=new.config['networks']['ai-runtime']['name'] if not ai else None)
    web = None if ai else approval['web']
    if not ai:
        require(approval['previous_web']==(prior['web'] if prior else None),'Sai Web nền')
        web_source = new.manifest.get('sources',{}).get('ai-it-service-desk-web')
        if web_source:
            require(web and web['state']=='READY' and web['id'] and web['sha']==web_source,
                    'Sai Web ứng viên')
        else:
            require(web==(prior.get('web') if prior else None),
                    'Backend-only release must preserve Web metadata without deploying Web')
    journal = dict(record,before=approval.get('previous_web'),after=web,
                   baseline=prior,deadline=time.time()+2700)

    def phase(status):
        journal['phase'] = status
        atomic(pending,json.dumps(journal).encode())

    phase('preparing')
    if not ai:
        if not previous:
            new.compose('up','-d','--wait','postgres','clamav')
        new.provision_required_extensions()
        new.migrate()
    change,replaced = rolling_change(run,project,previous,new,services,gateway,ai)
    def finish():
        if target == AI:
            new.smoke_production_ai()
        if target == STAGING_AI:
            new.smoke_staging_ai()
        if gateway and not previous:
            gateway.route(APIS)
            atomic(gateway.ready,b'ready\n',0o644)
        if gateway:
            gateway.probe(APIS)
        timeout = min(360 if target in (AI, STAGING_AI) else 120,run.end-time.monotonic())
        decision = dict(record,nonce=secrets.token_hex(32),deadline=time.time()+timeout,
                        web=web,ai=record['ai'])
        phase('ready')
        atomic(job/'ready.json',json.dumps(decision).encode())
        ack = job/'ack.json'
        wait(ack.is_file,min(run.end,time.monotonic()+timeout))
        require(read(ack)==dict(decision,result='success'),'Sai ACK')
        require(all(new.healthy(s) for s in services),'Lỗi sau smoke')
        if gateway:
            if target == 'staging':
                require(staging_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])==record['ai'],
                        'AI Staging runtime changed during Backend release')
            else:
                require(production_ai(run,None,new.config['services']['api-1']['environment']['Ai__BearerToken'])==record['ai'],
                        'AI Production runtime changed during Backend release')
            gateway.probe(APIS)
        atomic(current,json.dumps(dict(record,web=web,ai=decision['ai'])).encode())

    def recover():
        if previous:
            if not replaced:
                run.end = time.monotonic()+120
            require(all(previous.healthy(s) for s in services),'Không phục hồi được A')
            # A historical Production AI baseline may predate the two-token
            # Rule/ML contract. Its Compose healthcheck already verifies its
            # own /health/ready and /health/embedding endpoints; do not run the
            # candidate-only two-token smoke against that legacy baseline.
            if target == STAGING_AI:
                previous.smoke_staging_ai()
            if gateway:
                gateway.route(APIS)
                gateway.probe(APIS)
        elif gateway:
            stop_first_install(run,new,gateway)
        else:
            run.end = time.monotonic()+600
            new.compose('stop','ai-service')
        phase('restored')

    def change_with_phase(version, svc):
        # Persist the rolling phase inside roll()'s recovery boundary and before
        # the first candidate mutation. If the journal write fails, roll() still
        # invokes recovery and records the verified restored state.
        if version is new and journal['phase'] == 'preparing':
            phase('rolling')
        change(version, svc)

    roll(previous,new,services,change_with_phase,finish,recover)
    # current đã được đổi nguyên tử. Lỗi ghi biên bản sau commit không được rollback.
    phase('committed')
    atomic(job/'result.json',pending.read_bytes())
    pending.unlink()



def reconcile_abandoned_production_ai_pending(run_id, attempt):
    """Clear only the exact known rolling journal after proving unchanged baseline health."""
    state = BASE/'.deploy-state'/AI
    pending_path, current_path = state/'pending.json', state/'current.json'
    require(pending_path.is_file() and current_path.is_file(),
            'Pending/current release journal is missing')
    pending, current = read(pending_path), read(current_path)
    owner = ['supportflow-ai/supportflow-ai-infra',
             'production-ai-runtime-deploy.yml', 'production-ai-runtime',
             run_id, attempt]
    require(pending.get('owner') == owner, 'Pending journal owner mismatch')
    require(pending.get('phase') == 'rolling', 'Pending journal phase mismatch')
    require(pending.get('baseline') == current, 'Pending baseline differs from current release')
    require(pending.get('before') is None and pending.get('after') is None,
            'Pending journal contains mutation evidence; manual investigation required')
    require(pending.get('ai') == current.get('ai'), 'Pending image differs from current baseline')

    release_root = state/'releases'/current['id']/current['sha256']
    commands = Commands()
    baseline = Version(release_root, AI, current['sha256'], commands,
                       current.get('ai_network'), validate_ai_contract=False)
    require(baseline.manifest.get('releaseId') == current['id'],
            'Baseline manifest identity mismatch')
    require(baseline.image('ai-service') == current['ai'],
            'Baseline manifest image mismatch')
    require(baseline.healthy('ai-service'),
            'Running AI container does not match the healthy baseline')

    job = state/'runs'/b.sha(json.dumps(owner).encode())
    require(job.is_dir(), 'Run evidence directory missing')
    result_path = job/'result.json'
    result = dict(pending, phase='reconciled',
                  action='verified-unchanged-legacy-baseline-health')
    if result_path.exists():
        require(read(result_path) == result,
                'Existing reconciliation evidence does not match this exact journal')
    else:
        atomic(result_path, json.dumps(result).encode())
    pending_path.unlink()
    print('Production AI journal reconciled; legacy baseline unchanged and healthy')



def main():
    import fcntl
    os.umask(0o077)
    if len(sys.argv) == 4 and sys.argv[1] == '--reconcile-production-ai-pending':
        require(sys.argv[2].isdigit() and sys.argv[3].isdigit(), 'Sai workflow run/attempt')
        with ExitStack() as locks:
            for name in ('supportflow-release','supportflow-production-ai-runtime'):
                handle = locks.enter_context(open('/var/lock/'+name+'.lock','a'))
                deadline = time.monotonic() + 900
                while True:
                    try:
                        fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Deployment lock wait exceeded 15 minutes')
                        time.sleep(1)
        reconcile_abandoned_production_ai_pending(int(sys.argv[2]), int(sys.argv[3]))
        return
    target, archive, approval = sys.argv[1:]
    require(target in b.PROJECTS,'Sai project')
    with ExitStack() as locks:
        for name in ('supportflow-release','supportflow-'+target):
            handle = locks.enter_context(open('/var/lock/'+name+'.lock','a'))
            deadline = time.monotonic() + 900
            while True:
                try:
                    fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Deployment lock wait exceeded 15 minutes')
                    time.sleep(1)
        deploy(target,Path(archive),read(Path(approval)))


if __name__=='__main__':
    try:
        main()
    except Exception as error:
        print(str(error) if type(error) in (ValueError,RuntimeError) else type(error).__name__,
              file=sys.stderr)
        sys.exit(1)
