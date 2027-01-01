#!/usr/bin/env python3
"""Orchestrate a Production-only AI Runtime rollout through AWS SSM."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

if __package__:
    from . import ai_deploy_diagnostics
else:
    _scripts_dir = str(Path(__file__).resolve().parent)
    if _scripts_dir not in sys.path:
        sys.path.insert(0, _scripts_dir)
    import ai_deploy_diagnostics


def aws(*args):
    result = subprocess.run(["aws", *args], capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("AWS CLI operation failed: " + result.stderr.strip()[-1200:])
    return result.stdout.strip()


def bash_login_command(script):
    """Run deployment scripts with Bash; SSM RunShellScript defaults to /bin/sh."""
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
    base = "/opt/supportflow-ai-infra"
    run_key = f"{env['RUN_ID']}-{env['RUN_ATTEMPT']}"
    work = f"{base}/.deploy-state/production-ai-runtime/incoming/{run_key}"
    key = f"releases/production-ai-runtime/{env['INFRA_SHA']}/{env['BUNDLE_SHA']}.tar.gz"
    redactor_code = ai_deploy_diagnostics.embedded_redactor_python()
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
    *) printf 'status=1 stage=%s reason=unsupported_arch\\n' "$STAGE" > "$WORK/failed"; echo 'Unsupported EC2 architecture for AWS CLI v2' >&2; exit 1 ;;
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
import hashlib, json, os, stat, subprocess, sys
from pathlib import Path
import release_bundle
archive, verified, approval_path = map(Path, sys.argv[1:])
digest = {py(env['BUNDLE_SHA'])}
meta = release_bundle.verify(archive.read_bytes(), digest, "production-ai-runtime", verified)
if meta["infra_sha"] != {py(env['INFRA_SHA'])}:
    raise SystemExit("Infra SHA mismatch")
(verified / "payload.tar.gz").write_bytes(archive.read_bytes())
base = Path({py(base)})
state = base / ".deploy-state" / "production-ai-runtime"
current = state / "current.json"
env_file = base / "deploy" / ".env.production-ai-runtime"
subprocess.run([
    sys.executable, str(verified / "scripts" / "bootstrap_production_ai_runtime_env.py"),
    str(base / "deploy" / ".env.production"), str(env_file), {py(env['RELEASE_ID'])},
    str(base / "deploy" / ".env.staging")
], check=True)
mode = stat.S_IMODE(env_file.stat().st_mode)
if mode != 0o600:
    raise SystemExit("Production AI env file must have mode 600")
values = {{}}
for raw in env_file.read_text().splitlines():
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    name, value = line.split("=", 1)
    values[name.strip()] = value.strip().strip('"').strip("'")
token = values.get("AI_PRODUCTION_S2S_TOKEN", "")
profile_token = values.get("AI_PRODUCTION_PROFILE_TOKEN", "")
if (len(token) < 32 or len(profile_token) < 32 or token == profile_token
        or values.get("AI_PRODUCTION_CLASSIFIER_PROVIDER", "rule") != "rule"
        or values.get("AI_PRODUCTION_PROFILE_CLASSIFIER_PROVIDER", "ml") != "ml"
        or not values.get("AI_EMBEDDING_CACHE_REVISION")):
    raise SystemExit("Production AI runtime Rule/ML/E5 env preflight failed")
baseline = json.loads(current.read_bytes()) if current.is_file() else None
approval = {{
    "project": "production-ai-runtime",
    "baseline": baseline,
    "first_install": baseline is None,
    "schema_compatible": True,
    "sha256": digest,
    "infra_sha": meta["infra_sha"],
    "release_id": {py(env['RELEASE_ID'])},
    "config_sha256": hashlib.sha256(env_file.read_bytes()).hexdigest(),
    "repo": "supportflow-ai/supportflow-ai-infra",
    "workflow": "production-ai-runtime-deploy.yml",
    "run_id": {int(env['RUN_ID'])},
    "run_attempt": {int(env['RUN_ATTEMPT'])},
}}
temp = approval_path.with_suffix(".tmp")
temp.write_text(json.dumps(approval, sort_keys=True))
temp.chmod(0o600)
os.replace(temp, approval_path)
PY
touch "$WORK/started"
DEPLOY_TARGET=production-ai-runtime RELEASE_ARCHIVE="$ARCHIVE" RELEASE_APPROVAL="$WORK/approval.json" bash "$WORK/verified/scripts/deploy_ai_runtime_ec2.sh" > "$WORK/deploy.log" 2>&1 || {{
  status=$?
  {{
    printf 'status=%s stage=deploy_ai_runtime_ec2\\n' "$status"
    python3 - "$WORK/deploy.log" <<'DIAG_PY'
{redactor_code}
DIAG_PY
  }} > "$WORK/failed" || printf 'status=%s stage=deploy_ai_runtime_ec2\\n' "$status" > "$WORK/failed"
  echo 'Production AI deploy_ai_runtime_ec2 failed; detailed log retained on host.' >&2
  sed -n '1,45p' "$WORK/failed" >&2 || true
  exit "$status"
}}
"""


def host_ack_command():
    env = os.environ
    q = shlex.quote
    base = "/opt/supportflow-ai-infra"
    release_root = f"{base}/.deploy-state/production-ai-runtime/releases/{env['RELEASE_ID']}/{env['BUNDLE_SHA']}"
    ack = f"{release_root}/scripts/ack_production_ai_runtime.py"
    state = f"{base}/.deploy-state/production-ai-runtime"
    owner = ["supportflow-ai/supportflow-ai-infra", "production-ai-runtime-deploy.yml",
             "production-ai-runtime", int(env["RUN_ID"]), int(env["RUN_ATTEMPT"])]
    job_hash = hashlib.sha256(json.dumps(owner).encode()).hexdigest()
    ready = f"{state}/runs/{job_hash}/ready.json"
    work = f"{base}/.deploy-state/production-ai-runtime/incoming/{env['RUN_ID']}-{env['RUN_ATTEMPT']}"
    return f"""set -euo pipefail
ACK={q(ack)}
READY={q(ready)}
FAILED={q(work + '/failed')}
PENDING={q(state)}/pending.json
for attempt in $(seq 1 850); do
  if [ -f "$FAILED" ]; then
    echo 'Production AI deployment failed before ready; host diagnostic:' >&2
    sed -n '1,45p' "$FAILED" >&2
    exit 1
  fi
  if [ -f "$READY" ]; then break; fi
  if [ -f "$PENDING" ] && python3 -c 'import json,sys; raise SystemExit(0 if json.load(open(sys.argv[1])).get("phase")=="restored" else 1)' "$PENDING"; then
    echo 'Production AI deployment rolled back before ACK' >&2
    exit 1
  fi
  sleep 2
done
test -f "$READY"
test -f "$ACK"
python3 "$ACK" --release-id {q(env['RELEASE_ID'])} --bundle-sha256 {q(env['BUNDLE_SHA'])} --run-id {int(env['RUN_ID'])} --run-attempt {int(env['RUN_ATTEMPT'])}
"""


def main():
    env = os.environ
    required = ("EC2_INSTANCE_ID", "AWS_REGION", "RELEASE_BUCKET", "RELEASE_ACCOUNT_ID",
                "INFRA_SHA", "RELEASE_ID", "BUNDLE_SHA", "RUN_ID", "RUN_ATTEMPT")
    if any(not env.get(key) for key in required):
        raise SystemExit("Missing Production AI SSM deployment input")
    instance, region = env["EC2_INSTANCE_ID"], env["AWS_REGION"]
    deploy_id = send(instance, region, "SupportFlow Production AI Runtime release", [bash_login_command(host_start_command())], 1800)
    ack_id = None
    ack_error = None
    try:
        ack_id = send(instance, region, "SupportFlow Production AI independent smoke and ACK",
                      [bash_login_command(host_ack_command())], 900)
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
        raise SystemExit(f"Independent Production AI smoke/ACK failed; deploy result: {deploy_error or 'pending'}; {ack_error}")
    if deploy_error:
        raise SystemExit(f"Production AI deployment failed: {deploy_error}")
    print(f"Production AI Runtime deployment committed. SSM deploy={deploy_id}, ACK={ack_id}")


if __name__ == "__main__":
    main()
