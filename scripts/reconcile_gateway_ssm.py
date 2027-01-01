#!/usr/bin/env python3
"""Invoke the exact Infra commit's Gateway reconciler on EC2 through SSM."""
import json
import os
import shlex
import subprocess
import time


def aws(*args):
    result = subprocess.run(["aws", *args], capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("AWS CLI failed: " + result.stderr.strip()[-1200:])
    return result.stdout.strip()


def main():
    env = os.environ
    required = ("EC2_INSTANCE_ID", "AWS_REGION", "INFRA_SHA")
    if any(not env.get(key) for key in required):
        raise SystemExit("Missing Gateway SSM input")
    sha = env["INFRA_SHA"]
    if len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha):
        raise SystemExit("Invalid Infra SHA")
    q = shlex.quote
    host = f"""set -euo pipefail
BASE=/opt/supportflow-ai-infra
SHA={q(sha)}
git -C "$BASE" fetch --no-tags origin "$SHA"
TMP="$(mktemp /tmp/supportflow-gateway-reconcile.XXXXXX.py)"
trap 'rm -f "$TMP"' EXIT
git -C "$BASE" show "$SHA:scripts/reconcile_gateway.py" > "$TMP"
python3 -m py_compile "$TMP"
python3 -E -s "$TMP"
"""
    response = json.loads(aws(
        "ssm", "send-command", "--region", env["AWS_REGION"],
        "--instance-ids", env["EC2_INSTANCE_ID"],
        "--document-name", "AWS-RunShellScript",
        "--comment", "SupportFlow guarded shared Gateway reconciliation",
        "--timeout-seconds", "240",
        "--parameters", json.dumps({"commands": ["bash -lc " + q(host)]}),
        "--query", "Command.CommandId", "--output", "json",
    ))
    command_id = response if isinstance(response, str) else response.get("CommandId")
    if not command_id:
        raise RuntimeError("SSM did not return a command ID")
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            value = json.loads(aws(
                "ssm", "get-command-invocation", "--region", env["AWS_REGION"],
                "--command-id", command_id, "--instance-id", env["EC2_INSTANCE_ID"],
                "--output", "json",
            ))
        except RuntimeError as error:
            if "InvocationDoesNotExist" in str(error):
                time.sleep(3)
                continue
            raise
        status = value.get("Status")
        if status == "Success":
            print(value.get("StandardOutputContent", ""))
            return
        if status in ("Failed", "TimedOut", "Cancelled", "Cancelling"):
            detail = (value.get("StandardErrorContent") or value.get("StandardOutputContent") or "")[-2000:]
            raise RuntimeError(f"Gateway SSM {status}: {detail}")
        time.sleep(4)
    raise TimeoutError("Gateway SSM invocation timed out: " + command_id)


if __name__ == "__main__":
    main()
