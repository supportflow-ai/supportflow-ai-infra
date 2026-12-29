#!/usr/bin/env python3
"""Create and invoke a guarded, metadata-only Backend Staging baseline adoption."""
import inspect
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

from release_bundle import package, sha
import release_gateway
from release_transport import transfer

IMAGE_KEYS = {
    "API_IMAGE": "servicedesk-api",
    "WORKER_IMAGE": "servicedesk-worker",
    "DATABASE_IMAGE": "servicedesk-database",
}
IMAGE_PATTERN = re.compile(
    r"ghcr\.io/supportflow-ai/(servicedesk-api|servicedesk-worker|servicedesk-database)@sha256:[a-f0-9]{64}"
)


def parse_images_env(text):
    values = {}
    allowed = set(IMAGE_KEYS) | {"WEB_IMAGE", "AI_IMAGE"}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("Invalid current-images.env line")
        key, value = line.split("=", 1)
        if key not in allowed or key in values:
            raise ValueError("Unknown or duplicate key in current-images.env")
        if key in IMAGE_KEYS and not IMAGE_PATTERN.fullmatch(value):
            raise ValueError("Backend image is not pinned by an immutable GHCR digest")
        # WEB_IMAGE is intentionally ignored: a container image is not proof of
        # the independently deployed Vercel deployment identity.
        values[key] = value
    if not set(IMAGE_KEYS).issubset(values):
        raise ValueError("Legacy Backend image inventory is incomplete")
    return {IMAGE_KEYS[key]: values[key] for key in IMAGE_KEYS}


def aws(*args):
    result = subprocess.run(
        ["aws", *args], capture_output=True, text=True, check=False, timeout=120
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "")[-1800:]
        raise RuntimeError("AWS CLI operation failed: " + detail)
    return result.stdout.strip()


def send_and_wait(instance, region, comment, command, timeout=900):
    command_id = aws(
        "ssm", "send-command", "--region", region, "--instance-ids", instance,
        "--document-name", "AWS-RunShellScript", "--comment", comment,
        "--parameters", json.dumps({"commands": [command]}),
        "--query", "Command.CommandId", "--output", "text",
    )
    if not command_id or command_id == "None":
        raise RuntimeError("SSM did not return a CommandId")
    deadline = time.monotonic() + timeout
    last_status = None
    while time.monotonic() < deadline:
        try:
            result = json.loads(aws(
                "ssm", "get-command-invocation", "--region", region,
                "--command-id", command_id, "--instance-id", instance, "--output", "json",
            ))
        except RuntimeError as error:
            if "InvocationDoesNotExist" in str(error):
                time.sleep(3)
                continue
            raise
        last_status = result.get("Status")
        if last_status == "Success":
            return result.get("StandardOutputContent", "")
        if last_status in ("Failed", "TimedOut", "Cancelled", "Cancelling"):
            detail = (result.get("StandardErrorContent") or
                      result.get("StandardOutputContent") or "")[-3000:]
            raise RuntimeError(f"SSM command {last_status}: {detail}")
        time.sleep(4)
    raise TimeoutError(f"Timed out waiting for SSM command {command_id}; last={last_status}")


REQUIRED_COMPOSE_ENV_KEYS = (
    "AI_S2S_BEARER_TOKEN",
    "ALLOWED_ORIGIN",
    "API_1_IPV4",
    "API_2_IPV4",
    "APP_DATABASE_CONNECTION_STRING",
    "CLAMAV_CONFIG_PATH",
    "JWT_SECRET_KEY",
    "MIGRATOR_DATABASE_CONNECTION_STRING",
    "OTP_KEY",
    "POSTGRES_PASSWORD",
    "R2_ACCESS_KEY_ID",
    "R2_BUCKET",
    "R2_ENDPOINT",
    "R2_SECRET_ACCESS_KEY",
    "REVERSE_PROXY_GATEWAY_IPV4",
    "SMTP_FROM_ADDRESS",
    "SMTP_HOST",
)
STAGING_REQUIRED_ENV_KEYS = (
    "AI_ENABLED",
    "KNOWLEDGE_INDEX_ENABLED",
    "ASPNETCORE_ENVIRONMENT",
    "DOTNET_ENVIRONMENT",
)


EPHEMERAL_INGRESS_KEYS = (
    "REVERSE_PROXY_GATEWAY_IPV4",
    "API_1_IPV4",
    "API_2_IPV4",
)


def preflight_command():
    base = "/opt/supportflow-ai-infra"
    state = base + "/.deploy-state/staging"
    env_file = base + "/deploy/.env.staging"
    required_json = json.dumps(list(REQUIRED_COMPOSE_ENV_KEYS))
    staging_json = json.dumps(list(STAGING_REQUIRED_ENV_KEYS))
    ingress_json = json.dumps(list(EPHEMERAL_INGRESS_KEYS))
    lines = [
        "set -euo pipefail",
        f"STATE={shlex.quote(state)}",
        f"ENV_FILE={shlex.quote(env_file)}",
        'test -f "$STATE/current-images.env" || { echo "Missing Backend current-images.env" >&2; exit 1; }',
        'test ! -e "$STATE/current.json" || { echo "Backend current.json already exists" >&2; exit 1; }',
        'test ! -e "$STATE/pending.json" || { echo "Backend pending.json exists" >&2; exit 1; }',
        'test -f "$ENV_FILE" && test ! -L "$ENV_FILE" || { echo "Missing or unsafe deploy/.env.staging" >&2; exit 1; }',
    ]
    for project in ("production", "production-ai-runtime", "staging-ai-runtime"):
        lines.append(
            f'test ! -e {shlex.quote(base + "/.deploy-state/" + project + "/pending.json")} '
            '|| { echo "Another EC2 release is pending" >&2; exit 1; }'
        )
    lines.extend([
        "python3 -E -s - \"$ENV_FILE\" <<'PY'",
        "import ipaddress, json, os, re, stat, subprocess, sys",
        "from pathlib import Path",
        "def require(ok, message):",
        "    if not ok: raise ValueError(message)",
        inspect.getsource(release_gateway._strip_nginx_comments).rstrip(),
        inspect.getsource(release_gateway._iter_nginx_blocks).rstrip(),
        inspect.getsource(release_gateway._iter_direct_statements_and_blocks).rstrip(),
        inspect.getsource(release_gateway._is_staging_server_name_token).rstrip(),
        inspect.getsource(release_gateway._is_http_only_listen).rstrip(),
        inspect.getsource(release_gateway._validate_staging_nginx_config).rstrip(),
        f"REQUIRED = {required_json}",
        f"STAGING = {staging_json}",
        f"INGRESS_KEYS = {ingress_json}",
        "POOL_FILE = Path('/var/lib/supportflow/pools/staging.inc')",
        "READY_FILE = Path('/var/lib/supportflow/availability/staging.ready')",
        "env_path = Path(sys.argv[1])",
        "fd = os.open(env_path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))",
        "with os.fdopen(fd, 'rb', closefd=True) as stream:",
        "    meta = os.fstat(stream.fileno())",
        "    if not stat.S_ISREG(meta.st_mode) or meta.st_size > 65536:",
        "        print('Unsafe or oversized deploy/.env.staging', file=sys.stderr); raise SystemExit(1)",
        "    raw = stream.read(65537)",
        "if len(raw) > 65536:",
        "    print('Oversized deploy/.env.staging', file=sys.stderr); raise SystemExit(1)",
        "values, dupes, bad = {}, set(), 0",
        "for line in raw.decode('utf-8', 'replace').splitlines():",
        "    s = line.strip()",
        "    if not s or s.startswith('#'): continue",
        "    if '=' not in s: bad += 1; continue",
        "    k, v = s.split('=', 1)",
        "    k = k.strip()",
        "    if not re.fullmatch(r'[A-Z][A-Z0-9_]*', k): bad += 1; continue",
        "    if k in values: dupes.add(k)",
        "    v = v.strip()",
        "    if len(v) >= 2 and v[0] == v[-1] and v[0] in (\"'\", '\"'): v = v[1:-1]",
        "    values[k] = v",
        "missing_stg = sorted(k for k in STAGING if k not in values)",
        "empty_stg = sorted(k for k in STAGING if k in values and not values[k])",
        "missing_non_ingress = sorted(k for k in REQUIRED if k not in INGRESS_KEYS and k not in values)",
        "empty_non_ingress = sorted(k for k in REQUIRED if k not in INGRESS_KEYS and k in values and not values[k])",
        "net = json.loads(subprocess.check_output(['docker', 'network', 'inspect', 'supportflow-staging-ingress'], text=True))[0]",
        "ipam = net.get('IPAM', {}).get('Config') or []",
        "if len(ipam) != 1:",
        "    print('Ambiguous supportflow-staging-ingress IPAM config', file=sys.stderr); raise SystemExit(1)",
        "subnet = ipaddress.ip_network(ipam[0]['Subnet'])",
        "if subnet.version != 4 or subnet.prefixlen != 28 or ipam[0].get('IPRange') != str(list(subnet.subnets())[1]):",
        "    print('Unexpected supportflow-staging-ingress subnet/IPRange', file=sys.stderr); raise SystemExit(1)",
        "expected = {",
        "    'REVERSE_PROXY_GATEWAY_IPV4': (str(subnet[2]), 'supportflow-gateway-gateway-1', None, None),",
        "    'API_1_IPV4': (str(subnet[3]), 'supportflow-staging-api-1-1', 'supportflow-staging', 'api-1'),",
        "    'API_2_IPV4': (str(subnet[4]), 'supportflow-staging-api-2-1', 'supportflow-staging', 'api-2'),",
        "}",
        "owners = {}",
        "for entry in (net.get('Containers') or {}).values():",
        "    addr = (entry.get('IPv4Address') or '').split('/', 1)[0]",
        "    name = entry.get('Name')",
        "    if addr and name:",
        "        if addr in owners and owners[addr] != name:",
        "            print('Conflicting supportflow-staging-ingress IP ownership', file=sys.stderr); raise SystemExit(1)",
        "        owners[addr] = name",
        "pool_ips = None",
        "if POOL_FILE.exists() and not POOL_FILE.is_symlink():",
        "    pfd = os.open(POOL_FILE, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))",
        "    with os.fdopen(pfd, 'rb', closefd=True) as pstream:",
        "        praw = pstream.read(16385)",
        "    if len(praw) <= 16384:",
        "        parsed, valid = [], True",
        "        for pline in praw.decode('utf-8', 'replace').splitlines():",
        "            ps = pline.strip()",
        "            if not ps: continue",
        "            pm = re.fullmatch(r'server\\s+([0-9]+(?:\\.[0-9]+){3}):8080;', ps)",
        "            if not pm: valid = False; break",
        "            try: ipaddress.IPv4Address(pm.group(1))",
        "            except ValueError: valid = False; break",
        "            parsed.append(pm.group(1))",
        "        if valid: pool_ips = parsed",
        "pool_ok = pool_ips == [expected['API_1_IPV4'][0], expected['API_2_IPV4'][0]]",
        "ready_flag_ok = False",
        "try:",
        "    rmeta = os.lstat(READY_FILE)",
        "    ready_flag_ok = stat.S_ISREG(rmeta.st_mode)",
        "except OSError:",
        "    ready_flag_ok = False",
        "gateway_mounts_ok = False",
        "gateway_nginx_ok = False",
        "gateway_routes_ok = False",
        "gw_insp = subprocess.run(['docker', 'inspect', 'supportflow-gateway-gateway-1'], capture_output=True, text=True, check=False)",
        "if gw_insp.returncode == 0:",
        "    try:",
        "        gw_list = json.loads(gw_insp.stdout)",
        "        if isinstance(gw_list, list) and len(gw_list) == 1:",
        "            gw = gw_list[0]",
        "            gw_running = ((gw.get('State') or {}).get('Status')) == 'running'",
        "            gw_mounts = gw.get('Mounts') or []",
        "            mounts_ok = gw_running",
        "            for mdest, msrc in (('/etc/nginx/pools', '/var/lib/supportflow/pools'), ('/etc/nginx/availability', '/var/lib/supportflow/availability')):",
        "                mm = [m for m in gw_mounts if m.get('Destination') == mdest]",
        "                if not (len(mm) == 1 and mm[0].get('Source') == msrc and mm[0].get('RW') is False):",
        "                    mounts_ok = False",
        "            gateway_mounts_ok = mounts_ok",
        "            if gateway_mounts_ok:",
        "                nt = subprocess.run(['docker', 'exec', 'supportflow-gateway-gateway-1', 'nginx', '-t'], capture_output=True, text=True, check=False)",
        "                if nt.returncode == 0:",
        "                    nd = subprocess.run(['docker', 'exec', 'supportflow-gateway-gateway-1', 'nginx', '-T'], capture_output=True, text=True, check=False)",
        "                    if nd.returncode == 0:",
        "                        gateway_nginx_ok = True",
        "                        try:",
        "                            _validate_staging_nginx_config(nd.stdout)",
        "                            gateway_routes_ok = True",
        "                        except ValueError:",
        "                            gateway_routes_ok = False",
        "    except (json.JSONDecodeError, IndexError, TypeError, AttributeError):",
        "        gateway_mounts_ok = False",
        "gateway_contract_ok = ready_flag_ok and pool_ok and gateway_mounts_ok and gateway_nginx_ok and gateway_routes_ok",
        "mismatches, ephemeral, unverified = [], [], []",
        "for key, (ip, cname, proj, svc) in expected.items():",
        "    verified = (owners.get(ip) == cname) and (key == 'REVERSE_PROXY_GATEWAY_IPV4' or pool_ok)",
        "    if verified:",
        "        insp = subprocess.run(['docker', 'inspect', cname], capture_output=True, text=True, check=False)",
        "        if insp.returncode != 0:",
        "            verified = False",
        "        else:",
        "            cdata = json.loads(insp.stdout)[0]",
        "            labels = ((cdata.get('Config') or {}).get('Labels')) or {}",
        "            attached = ((cdata.get('NetworkSettings') or {}).get('Networks') or {}).get('supportflow-staging-ingress')",
        "            if not attached or attached.get('IPAddress') != ip: verified = False",
        "            if proj is not None and (labels.get('com.docker.compose.project') != proj or labels.get('com.docker.compose.service') != svc):",
        "                verified = False",
        "    configured = values.get(key)",
        "    if configured:",
        "        if not verified or configured != ip: mismatches.append(key)",
        "    elif verified:",
        "        ephemeral.append(key)",
        "    else:",
        "        unverified.append(key)",
        "report = {",
        "    'missing_required_keys': sorted(set(missing_non_ingress) | set(unverified)),",
        "    'empty_required_keys': empty_non_ingress,",
        "    'missing_staging_keys': missing_stg,",
        "    'empty_staging_keys': empty_stg,",
        "    'duplicate_keys': sorted(dupes),",
        "    'malformed_line_count': bad,",
        "    'ephemeral_ingress_keys': sorted(ephemeral),",
        "    'unverified_ingress_keys': sorted(unverified),",
        "    'ingress_mismatches': sorted(mismatches),",
        "    'pool_matches_expected': pool_ok,",
        "    'ready_flag_present': ready_flag_ok,",
        "    'gateway_mounts_ok': gateway_mounts_ok,",
        "    'gateway_nginx_ok': gateway_nginx_ok,",
        "    'gateway_routes_ok': gateway_routes_ok,",
        "    'gateway_contract_ok': gateway_contract_ok,",
        "}",
        "print('__ENV_PREFLIGHT__' + json.dumps(report, sort_keys=True))",
        "if missing_non_ingress or empty_non_ingress or missing_stg or empty_stg or dupes or bad or mismatches or unverified or not gateway_contract_ok:",
        "    print('Backend deploy/.env.staging preflight failed: ' + json.dumps(report, sort_keys=True), file=sys.stderr); raise SystemExit(1)",
        "PY",
        "printf '%s\\n' '__CURRENT_IMAGES_BEGIN__'",
        'cat "$STATE/current-images.env"',
        "printf '%s\\n' '__CURRENT_IMAGES_END__'",
    ])
    return "\n".join(lines)


def deployment_command(args, digest):
    q = shlex.quote
    base = "/opt/supportflow-ai-infra"
    run_key = f"{args['RUN_ID']}-{args['RUN_ATTEMPT']}"
    work = f"{base}/.deploy-state/staging/incoming/baseline-adoption-{run_key}"
    key = f"releases/staging/{args['INFRA_SHA']}/{digest}.tar.gz"
    return f"""set -euo pipefail
umask 077
BASE={q(base)}
WORK={q(work)}
ARCHIVE="$WORK/payload.tar.gz"
if [ -e "$WORK" ]; then echo 'Baseline adoption work directory already exists' >&2; exit 1; fi
mkdir -m 700 -p "$WORK"
aws s3api get-object --region {q(args['AWS_REGION'])} --bucket {q(args['RELEASE_BUCKET'])} --expected-bucket-owner {q(args['RELEASE_ACCOUNT_ID'])} --key {q(key)} "$ARCHIVE" >/dev/null
printf '%s  %s\\n' {q(digest)} "$ARCHIVE" | sha256sum -c -
mkdir -m 700 "$WORK/bootstrap"
tar -xzf "$ARCHIVE" -C "$WORK/bootstrap"
python3 "$WORK/bootstrap/scripts/adopt_backend_baseline.py" \\
  --archive "$ARCHIVE" \\
  --infra-sha {q(args['INFRA_SHA'])} \\
  --release-id {q(args['RELEASE_ID'])} \\
  --run-id {q(args['RUN_ID'])} \\
  --run-attempt {q(args['RUN_ATTEMPT'])} \\
  --web-state {q(args['WEB_STATE'])} \\
  --web-id {q(args['WEB_DEPLOYMENT_ID'])} \\
  --web-sha {q(args['WEB_SOURCE_SHA'])}
"""


def main():
    env = os.environ
    required = (
        "AWS_REGION", "EC2_INSTANCE_ID", "RELEASE_BUCKET", "RELEASE_ACCOUNT_ID",
        "INFRA_SHA", "RUN_ID", "RUN_ATTEMPT", "WEB_STATE",
        "WEB_DEPLOYMENT_ID", "WEB_SOURCE_SHA",
    )
    missing = [key for key in required if not env.get(key)]
    if missing:
        raise SystemExit("Missing required environment: " + ", ".join(missing))
    if not re.fullmatch(r"[a-f0-9]{40}", env["INFRA_SHA"]):
        raise SystemExit("INFRA_SHA must be a full commit SHA")
    if not re.fullmatch(r"[0-9]+", env["RUN_ID"]) or not re.fullmatch(r"[0-9]+", env["RUN_ATTEMPT"]):
        raise SystemExit("Invalid GitHub Actions run identity")

    args = dict(env)
    args["RELEASE_ID"] = f"baseline-stg-{env['RUN_ID']}-{env['RUN_ATTEMPT']}"
    output = send_and_wait(
        env["EC2_INSTANCE_ID"], env["AWS_REGION"],
        "Read-only Backend Staging baseline preflight", preflight_command(),
    )
    begin, end = "__CURRENT_IMAGES_BEGIN__", "__CURRENT_IMAGES_END__"
    if begin not in output or end not in output:
        raise RuntimeError("SSM preflight did not return the expected image inventory markers")
    raw_images = output.split(begin, 1)[1].split(end, 1)[0].strip()
    images = parse_images_env(raw_images)
    manifest = {"releaseId": args["RELEASE_ID"], "images": images}
    archive_data = package(manifest, "staging", env["INFRA_SHA"])
    digest = sha(archive_data)

    with tempfile.TemporaryDirectory(prefix="supportflow-baseline-") as temporary:
        archive = Path(temporary) / "staging-baseline.tar.gz"
        archive.write_bytes(archive_data)
        transfer("put-object", "staging", env["INFRA_SHA"], digest, archive)

    result = send_and_wait(
        env["EC2_INSTANCE_ID"], env["AWS_REGION"],
        "Adopt verified Backend Staging baseline metadata",
        deployment_command(args, digest),
    )
    print(result.strip())


if __name__ == "__main__":
    main()
