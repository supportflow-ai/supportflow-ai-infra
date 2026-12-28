#!/usr/bin/env python3
"""Create and invoke a guarded, metadata-only Backend Staging baseline adoption."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time

from release_bundle import package, sha
from release_transport import transfer

IMAGE_KEYS = {
    "API_IMAGE": "servicedesk-api",
    "WORKER_IMAGE": "servicedesk-worker",
    "DATABASE_IMAGE": "servicedesk-database",
}
IMAGE_PATTERN = re.compile(
    r"ghcr\\.io/supportflow-ai/(servicedesk-api|servicedesk-worker|servicedesk-database)@sha256:[a-f0-9]{64}"
)


def parse_images_env(text):
    values = {}
    allowed = set(IMAGE_KEYS) | {"WEB_IMAGE"}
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
        if key == "WEB_IMAGE" and value and not re.fullmatch(
            r"ghcr\\.io/supportflow-ai/servicedesk-web@sha256:[a-f0-9]{64}", value
        ):
            raise ValueError("Legacy Web image reference is malformed")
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
    response = json.loads(aws(
        "ssm", "send-command", "--region", region, "--instance-ids", instance,
        "--document-name", "AWS-RunShellScript", "--comment", comment,
        "--parameters", json.dumps({"commands": [command]}),
        "--query", "Command.CommandId", "--output", "text",
    ))
    command_id = response if isinstance(response, str) else ""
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


def preflight_command():
    base = "/opt/supportflow-ai-infra"
    state = base + "/.deploy-state/staging"
    lines = [
        "set -euo pipefail",
        f"STATE={shlex.quote(state)}",
        'test -f "$STATE/current-images.env" || { echo "Missing Backend current-images.env" >&2; exit 1; }',
        'test ! -e "$STATE/current.json" || { echo "Backend current.json already exists" >&2; exit 1; }',
        'test ! -e "$STATE/pending.json" || { echo "Backend pending.json exists" >&2; exit 1; }',
    ]
    for project in ("production", "production-ai-runtime", "staging-ai-runtime"):
        lines.append(
            f'test ! -e {shlex.quote(base + "/.deploy-state/" + project + "/pending.json")} '
            '|| { echo "Another EC2 release is pending" >&2; exit 1; }'
        )
    lines.extend([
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
