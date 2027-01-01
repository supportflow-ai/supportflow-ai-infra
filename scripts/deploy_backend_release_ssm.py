#!/usr/bin/env python3
"""Deploy Backend-only immutable bundles through SSM without touching AI or Web."""
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time


def aws(*args):
    result = subprocess.run(["aws", *args], capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("AWS CLI operation failed: " + result.stderr.strip()[-1200:])
    return result.stdout.strip()


def bash_login_command(script):
    return "bash -c " + shlex.quote(script)


def send(instance, region, comment, commands, timeout):
    command_id = aws(
        "ssm", "send-command", "--region", region, "--instance-ids", instance,
        "--document-name", "AWS-RunShellScript", "--comment", comment,
        "--timeout-seconds", str(timeout), "--parameters", json.dumps({"commands": commands}),
        "--query", "Command.CommandId", "--output", "text",
    )
    if not command_id or command_id == "None":
        raise RuntimeError("SSM did not return a CommandId")
    return command_id


def wait(instance, region, command_id, timeout):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            value = json.loads(aws(
                "ssm", "get-command-invocation", "--region", region,
                "--command-id", command_id, "--instance-id", instance, "--output", "json",
            ))
            last = value
        except RuntimeError as error:
            if "InvocationDoesNotExist" not in str(error):
                raise
            time.sleep(3)
            continue
        status = value.get("Status")
        if status == "Success":
            return value
        if status in ("Failed", "TimedOut", "Cancelled", "Cancelling"):
            detail = (value.get("StandardErrorContent") or value.get("StandardOutputContent") or "")[-1600:]
            raise RuntimeError(f"SSM command {status}: {detail}")
        time.sleep(4)
    raise TimeoutError(f"Timed out waiting for SSM command {command_id}; last={last and last.get('Status')}")


def host_start_command():
    env = os.environ
    q = shlex.quote
    py = json.dumps
    target = env["DEPLOY_ENV"]
    base = "/opt/supportflow-ai-infra"
    run_key = f"{env['RUN_ID']}-{env['RUN_ATTEMPT']}"
    work = f"{base}/.deploy-state/{target}/incoming/{run_key}"
    key = f"releases/{target}/{env['INFRA_SHA']}/{env['BUNDLE_SHA']}.tar.gz"
    workflow = target + "-backend-deploy.yml"
    return f"""set -euo pipefail
umask 077
BASE={q(base)}
WORK={q(work)}
ARCHIVE="$WORK/payload.tar.gz"
mkdir -p "$(dirname "$WORK")"
if [ -e "$WORK" ]; then echo 'Incoming release directory already exists' >&2; exit 1; fi
mkdir -m 700 "$WORK"
mkdir -m 700 "$WORK/bootstrap"
STAGE=host_start
trap 'status=$?; printf "status=%s line=%s stage=%s\\n" "$status" "$LINENO" "$STAGE" > "$WORK/failed"; exit "$status"' ERR
STAGE=aws_cli_bootstrap
if ! command -v aws >/dev/null 2>&1; then
  command -v curl >/dev/null 2>&1
  command -v unzip >/dev/null 2>&1
  case "$(uname -m)" in
    x86_64) AWS_ARCH=x86_64 ;;
    aarch64|arm64) AWS_ARCH=aarch64 ;;
    *) echo 'Unsupported EC2 architecture for AWS CLI v2' >&2; exit 1 ;;
  esac
  AWS_TMP="$(mktemp -d)"
  trap 'rm -rf "${{AWS_TMP:-}}"' EXIT
  curl --fail --silent --show-error --location "https://awscli.amazonaws.com/awscli-exe-linux-$AWS_ARCH.zip" -o "$AWS_TMP/awscliv2.zip"
  unzip -q "$AWS_TMP/awscliv2.zip" -d "$AWS_TMP"
  "$AWS_TMP/aws/install"
  rm -rf "$AWS_TMP"
fi
aws --version >/dev/null
STAGE=release_download
aws s3api get-object --region {q(env['AWS_REGION'])} --bucket {q(env['RELEASE_BUCKET'])} --expected-bucket-owner {q(env['RELEASE_ACCOUNT_ID'])} --key {q(key)} "$ARCHIVE" >/dev/null
printf '%s  %s\\n' {q(env['BUNDLE_SHA'])} "$ARCHIVE" | sha256sum -c -
tar -xzf "$ARCHIVE" -C "$WORK/bootstrap"
STAGE=release_verify
PYTHONPATH="$WORK/bootstrap/scripts" python3 - "$ARCHIVE" "$WORK/verified" "$WORK/approval.json" <<'PY'
import hashlib, json, os, stat, sys
from pathlib import Path
import release_bundle
archive, verified, approval_path = map(Path, sys.argv[1:])
digest = {py(env['BUNDLE_SHA'])}
target = {py(target)}
meta = release_bundle.verify(archive.read_bytes(), digest, target, verified)
if meta["infra_sha"] != {py(env['INFRA_SHA'])}:
    raise SystemExit("Infra SHA mismatch")
(verified / "payload.tar.gz").write_bytes(archive.read_bytes())
base = Path({py(base)})
state = base / ".deploy-state" / target

current = state / "current.json"
if current.exists():
    baseline = json.loads(current.read_bytes())
    web = baseline.get("web")
    first_install = False
else:
    # First Production installation has no previous Backend/Web release to preserve.
    # release_host.py independently verifies the target is empty before creating resources.
    baseline = None
    web = None
    first_install = True
env_file = base / "deploy" / (".env." + target)
if not env_file.is_file():
    raise SystemExit("Backend environment file is missing")
from release_host import _read_env_file_values, validate_allowed_origin
env_values = _read_env_file_values([env_file])
validate_allowed_origin(env_values.get("ALLOWED_ORIGIN", ""))
approval = {{
    "project": target,
    "baseline": baseline,
    "first_install": first_install,
    "schema_compatible": True,
    "sha256": digest,
    "infra_sha": meta["infra_sha"],
    "release_id": {py(env['RELEASE_ID'])},
    "config_sha256": hashlib.sha256(env_file.read_bytes()).hexdigest(),
    "nginx_sha256": hashlib.sha256((verified / "nginx" / "nginx.conf").read_bytes()).hexdigest(),
    "repo": "supportflow-ai/supportflow-ai-infra",
    "workflow": {py(workflow)},
    "run_id": {int(env['RUN_ID'])},
    "run_attempt": {int(env['RUN_ATTEMPT'])},
    "previous_web": baseline.get("web") if baseline else None,
    "web": web,
}}
temp = approval_path.with_suffix(".tmp")
temp.write_text(json.dumps(approval, sort_keys=True))
temp.chmod(0o600)
os.replace(temp, approval_path)
PY
touch "$WORK/started"
if [ {q(target)} = staging ]; then
  AI_CONTAINER=supportflow-staging-ai-runtime-ai-service-1
  AI_NETWORK=supportflow-staging-ai-network
else
  AI_CONTAINER=supportflow-production-ai-runtime-ai-service-1
  AI_NETWORK=supportflow-production-ai-network
fi
STAGE=ai_ready
AI_READY=0
for attempt in $(seq 1 120); do
  if docker inspect "$AI_CONTAINER" | python3 -c 'import json,sys; c=json.load(sys.stdin)[0]; ok=c["State"].get("Health") and c["State"]["Health"].get("Status")=="healthy" and len(c["NetworkSettings"]["Networks"])==1 and sys.argv[1] in c["NetworkSettings"]["Networks"] and not c["HostConfig"].get("PortBindings"); raise SystemExit(0 if ok else 1)' "$AI_NETWORK"; then
    AI_READY=1
    break
  fi
  sleep 5
done
if [ "$AI_READY" != 1 ]; then
  printf 'status=1 stage=ai_ready\\n' > "$WORK/failed.tmp"
  mv "$WORK/failed.tmp" "$WORK/failed"
  echo 'Independent AI runtime did not become healthy on its environment-only network' >&2
  exit 1
fi
STAGE=deploy_release
DEPLOY_ENV={q(target)} RELEASE_ARCHIVE="$ARCHIVE" RELEASE_APPROVAL="$WORK/approval.json" bash "$WORK/verified/scripts/deploy_release_ec2.sh" > "$WORK/deploy.log" 2>&1 || {{
  status=$?
  printf 'status=%s stage=deploy_release_ec2\\n' "$status" > "$WORK/failed"
  echo 'Backend deploy_release_ec2 failed; detailed log retained on host.' >&2
  exit "$status"
}}
"""


def host_ack_command():
    env = os.environ
    q = shlex.quote
    target = env["DEPLOY_ENV"]
    base = "/opt/supportflow-ai-infra"
    state = f"{base}/.deploy-state/{target}"
    work = f"{state}/incoming/{env['RUN_ID']}-{env['RUN_ATTEMPT']}"
    owner = ["supportflow-ai/supportflow-ai-infra", target + "-backend-deploy.yml",
             target, int(env["RUN_ID"]), int(env["RUN_ATTEMPT"])]
    job_hash = hashlib.sha256(json.dumps(owner).encode()).hexdigest()
    ready = f"{state}/runs/{job_hash}/ready.json"
    ack = f"{base}/.deploy-state/{target}/releases/{env['RELEASE_ID']}/{env['BUNDLE_SHA']}/scripts/ack_backend_release.py"
    failed = work + "/failed"
    return f"""set -euo pipefail
READY={q(ready)}
FAILED={q(failed)}
for attempt in $(seq 1 850); do
  if [ -f "$FAILED" ]; then cat "$FAILED" >&2; exit 1; fi
  if [ -f "$READY" ]; then break; fi
  sleep 2
done
test -f "$READY"
python3 {q(ack)} --project {q(target)} --release-id {q(env['RELEASE_ID'])} --bundle-sha256 {q(env['BUNDLE_SHA'])} --run-id {int(env['RUN_ID'])} --run-attempt {int(env['RUN_ATTEMPT'])} --health-url {q(env['HEALTH_URL'])}
"""


def main():
    env = os.environ
    required = ("DEPLOY_ENV", "EC2_INSTANCE_ID", "AWS_REGION", "RELEASE_BUCKET",
                "RELEASE_ACCOUNT_ID", "INFRA_SHA", "RELEASE_ID", "BUNDLE_SHA",
                "RUN_ID", "RUN_ATTEMPT", "HEALTH_URL")
    if any(not env.get(key) for key in required):
        raise SystemExit("Missing Backend SSM deployment input")
    if env["DEPLOY_ENV"] not in ("staging", "production"):
        raise SystemExit("Unsupported Backend deployment environment")
    instance, region = env["EC2_INSTANCE_ID"], env["AWS_REGION"]
    deploy_id = send(instance, region, "SupportFlow " + env["DEPLOY_ENV"] + " Backend release",
                     [bash_login_command(host_start_command())], 1800)
    ack_error = None
    ack_id = None
    try:
        ack_id = send(instance, region, "SupportFlow " + env["DEPLOY_ENV"] + " Backend smoke and ACK",
                      [bash_login_command(host_ack_command())], 1800)
        ack_result = wait(instance, region, ack_id, 1790)
        if ack_result.get("StandardOutputContent"):
            print(ack_result["StandardOutputContent"])
    except Exception as error:
        ack_error = error
    deploy_error = None
    try:
        wait(instance, region, deploy_id, 1790)
    except Exception as error:
        deploy_error = error
    if ack_error:
        raise SystemExit(f"Backend smoke/ACK failed; deploy result: {deploy_error or 'pending'}; {ack_error}")
    if deploy_error:
        raise SystemExit(f"Backend deployment failed: {deploy_error}")
    print(f"Backend deployment committed. SSM deploy={deploy_id}, ACK={ack_id}")


if __name__ == "__main__":
    main()
