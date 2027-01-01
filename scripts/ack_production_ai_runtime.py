#!/usr/bin/env python3
"""Independent Production AI smoke and ACK writer, invoked only through SSM."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


BASE = Path("/opt/supportflow-ai-infra")
PROJECT = "production-ai-runtime"
WORKFLOW = "production-ai-runtime-deploy.yml"
REPO = "supportflow-ai/supportflow-ai-infra"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--bundle-sha256", required=True)
    parser.add_argument("--run-id", required=True, type=int)
    parser.add_argument("--run-attempt", required=True, type=int)
    args = parser.parse_args()
    if len(args.bundle_sha256) != 64 or any(c not in "0123456789abcdef" for c in args.bundle_sha256):
        raise SystemExit("Invalid bundle digest")

    owner = [REPO, WORKFLOW, PROJECT, args.run_id, args.run_attempt]
    state = BASE / ".deploy-state" / PROJECT
    job = state / "runs" / sha(json.dumps(owner).encode())
    root = state / "releases" / args.release_id / args.bundle_sha256
    ready_path = job / "ready.json"
    result_path = job / "result.json"
    deadline = time.monotonic() + 1700
    while time.monotonic() < deadline:
        if ready_path.is_file():
            break
        if result_path.is_file():
            raise SystemExit("Deployment completed without an ACK window")
        time.sleep(2)
    else:
        raise SystemExit("Timed out waiting for Production AI ready receipt")

    ready = json.loads(ready_path.read_bytes())
    if ready.get("owner") != owner or ready.get("ai") is None:
        raise SystemExit("Production AI ready receipt identity mismatch")

    name = "supportflow-production-ai-runtime-ai-service-1"
    container = json.loads(subprocess.check_output(["docker", "inspect", name], text=True))[0]
    if container["Config"]["Image"] != ready["ai"]:
        raise SystemExit("Production AI container digest differs from ready receipt")
    network = container["NetworkSettings"]["Networks"].get("supportflow-production-ai-network")
    if not network or not network.get("IPAddress"):
        raise SystemExit("Production AI container is not on the dedicated network")
    env = dict(item.split("=", 1) for item in container["Config"]["Env"] if "=" in item)
    evaluation_token = env.get("SUPPORTFLOW_AI_SERVICE_TOKEN", "")
    production_token = env.get("SUPPORTFLOW_AI_ADDITIONAL_SERVICE_TOKEN", "")
    if len(evaluation_token) < 32 or len(production_token) < 32 or evaluation_token == production_token:
        raise SystemExit("Production AI Rule/ML caller tokens are not configured correctly")

    smoke = root / "scripts" / "smoke_production_ai_runtime.py"
    subprocess.run(
        [sys.executable, str(smoke)],
        env={**os.environ, "PRODUCTION_AI_BASE_URL": "http://" + network["IPAddress"] + ":8000",
             "AI_PRODUCTION_S2S_TOKEN": production_token,
             "AI_ML_EVALUATION_TOKEN": evaluation_token},
        check=True, timeout=240,
    )

    sys.path.insert(0, str(root / "scripts"))
    from release_decision import deliver
    deliver(job, {"ready": ready, "smoke": "success", "ai": ready["ai"]})
    print(f"Production AI image={container['Config']['Image']} image_id={container['Image']} network=supportflow-production-ai-network")
    print("Production AI independent smoke and ACK: SUCCESS")


if __name__ == "__main__":
    main()
