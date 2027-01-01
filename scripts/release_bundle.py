"""Gói triển khai không chứa env. Bootstrap phải được tin cậy độc lập với gói."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ('production', 'staging', 'production-ai-runtime', 'staging-ai-runtime')
IMAGES = {'servicedesk-api':'API_IMAGE', 'servicedesk-worker':'WORKER_IMAGE',
          'servicedesk-database':'DATABASE_IMAGE', 'servicedesk-web':'WEB_IMAGE',
          'ai-service':'AI_IMAGE'}
STATIC = ('nginx/nginx.conf', 'nginx/conf.d/default.conf',
          'nginx/rate-limit/api/limits.conf', 'nginx/rate-limit/http/limits.conf',
          'nginx/rate-limit/server/rejection.conf')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def compose(project):
    require(project in PROJECTS, 'Sai project')
    if project == 'production-ai-runtime':
        return 'deploy/compose.ai-ec2.yml'
    if project == 'staging-ai-runtime':
        return 'deploy/compose.ai-staging-ec2.yml'
    return 'deploy/compose.release.yml'


def paths(project):
    common = [compose(project), 'scripts/release_host.py', 'scripts/release_bundle.py',
              'scripts/release_gateway.py','scripts/release_decision.py']
    if project == 'staging-ai-runtime':
        return common + ['scripts/deploy_ai_runtime_ec2.sh', 'scripts/smoke_staging_ai_runtime.py',
                        'scripts/ack_staging_ai_runtime.py',
                        'scripts/bootstrap_staging_ai_runtime_env.py']
    if project == 'production-ai-runtime':
        return common + ['scripts/deploy_ai_runtime_ec2.sh', 'scripts/smoke_production_ai_runtime.py',
                         'scripts/ack_production_ai_runtime.py',
                         'scripts/bootstrap_production_ai_runtime_env.py']
    backend = common + ['scripts/deploy_release_ec2.sh', 'scripts/ack_backend_release.py',
                        'scripts/check_admin_count.sh', 'deploy/compose.gateway.yml', *STATIC,
                        'scripts/sql/provision_postgres_roles.sql',
                        'scripts/sql/lockdown_post_migrate.sql',
                        'scripts/sql/verify_postgres_roles.sql',
                        'scripts/sql/verify_app_runtime_boundaries.sql']
    if project == 'staging':
        backend.append('scripts/adopt_backend_baseline.py')
    return backend


def images(manifest, project):
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}', manifest['releaseId']), 'Sai release')
    supplied = set(manifest['images'])
    if project in ('production-ai-runtime', 'staging-ai-runtime'):
        require('ai-service' in supplied and supplied <= set(IMAGES), 'AI candidate chỉ nhận AI image đã ghim')
        selected = ('ai-service',)
    else:
        required = {'servicedesk-api', 'servicedesk-worker', 'servicedesk-database'}
        require(required <= supplied and supplied <= set(IMAGES),
                'Backend candidate cần đúng ba image Backend; Web/AI là dependency đã triển khai riêng')
        selected = tuple(name for name in IMAGES if name in supplied)
    lines = []
    for name in selected:
        key = IMAGES[name]
        ref = manifest['images'][name]
        require(re.fullmatch(r'ghcr\.io/supportflow-ai/' + name + r'@sha256:[a-f0-9]{64}', ref),
                'Digest không hợp lệ')
        lines.append(f'{key}={ref}\n')
    return ''.join(lines).encode()


def _legacy_full_images(manifest):
    """Render the pre-AI-isolation five-image format for historical releases only."""
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}', manifest['releaseId']), 'Sai release')
    require(set(manifest['images']) == set(IMAGES), 'Cần đủ năm image')
    lines = []
    for name, key in IMAGES.items():
        ref = manifest['images'][name]
        require(re.fullmatch(r'ghcr\.io/supportflow-ai/' + name + r'@sha256:[a-f0-9]{64}', ref),
                'Digest không hợp lệ')
        lines.append(f'{key}={ref}\n')
    return ''.join(lines).encode()


def archive(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as out:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            out.addfile(info, io.BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


def package(manifest, project, commit):
    files = {name:(ROOT/name).read_bytes() for name in paths(project)}
    files['release.json'] = json.dumps(manifest, sort_keys=True).encode()
    files['images.env'] = images(manifest, project)
    meta = dict(project=project, infra_sha=commit, hashes={k:sha(v) for k,v in files.items()})
    files['bundle.json'] = json.dumps(meta, sort_keys=True).encode()
    return archive(files)


def verify(data, digest, project, dest=None, allow_legacy_images=False):
    require(sha(data) == digest, 'Sai hash gói')
    expected = set(paths(project)) | {'release.json', 'images.env', 'bundle.json'}
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as src:
        for m in src:
            require(m.isreg() and m.name in expected and m.name not in files and
                    0 < m.size <= 2**20 and not m.linkname, 'Tệp không hợp lệ')
            files[m.name] = src.extractfile(m).read()
    require(set(files) == expected, 'Thiếu tệp')
    meta = json.loads(files['bundle.json'])
    require(meta['project'] == project and re.fullmatch('[a-f0-9]{40}', meta['infra_sha']), 'Sai nguồn')
    require(meta['hashes'] == {k:sha(v) for k,v in files.items() if k!='bundle.json'}, 'Sai checksum')
    manifest = json.loads(files['release.json'])
    image_match = files['images.env'] == images(manifest, project)
    if not image_match and allow_legacy_images and project in ('production-ai-runtime', 'staging-ai-runtime'):
        image_match = files['images.env'] == _legacy_full_images(manifest)
    require(image_match, 'Sai image')
    if dest:
        dest.mkdir(mode=0o700)
        for name, payload in files.items():
            (dest/name).parent.mkdir(parents=True, exist_ok=True)
            (dest/name).write_bytes(payload)
    return meta


if __name__ == '__main__':
    action, source, project, output = sys.argv[1:]
    if action == 'pack':
        commit = subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT, text=True).strip()
        subprocess.run(['git','diff','--exit-code','--quiet','HEAD','--',*paths(project)], cwd=ROOT, check=True)
        subprocess.run(['git','ls-files','--error-unmatch',*paths(project)], cwd=ROOT,
                       stdout=subprocess.DEVNULL, check=True)
        blob = package(json.loads(Path(source).read_bytes()), project, commit)
        verify(blob, sha(blob), project)
        with Path(output).open('xb') as f:
            f.write(blob)
        print(sha(blob))
    else:
        raise SystemExit('pack release.json project output.tar.gz')
