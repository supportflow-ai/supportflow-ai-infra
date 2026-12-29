#!/usr/bin/env python3
"""Independent Backend release smoke and ACK writer, invoked only through SSM."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

from release_decision import deliver

BASE = Path("/opt/supportflow-ai-infra")
REPO = "supportflow-ai/supportflow-ai-infra"


def run(*args):
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError("Backend ACK preflight command failed")
    return result.stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", choices=("staging", "production"), required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--bundle-sha256", required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--run-attempt", type=int, required=True)
    parser.add_argument("--health-url", required=True)
    args = parser.parse_args()

    workflow = args.project + "-backend-deploy.yml"
    owner = [REPO, workflow, args.project, args.run_id, args.run_attempt]
    job_hash = hashlib.sha256(json.dumps(owner).encode()).hexdigest()
    state = BASE / ".deploy-state" / args.project
    job = state / "runs" / job_hash
    ready_path = job / "ready.json"

    deadline = time.monotonic() + 1700
    while time.monotonic() < deadline and not ready_path.is_file():
        time.sleep(2)
    if not ready_path.is_file():
        raise SystemExit("Backend release did not produce a ready receipt")

    ready = json.loads(ready_path.read_bytes())
    if ready.get("id") != args.release_id or ready.get("sha256") != args.bundle_sha256:
        raise SystemExit("Backend ready receipt does not match this workflow run")

    container = None
    ai_container = None
    ai_network = None
    if args.project == "staging" or ready.get("ai") is not None:
        ai_project = "supportflow-staging-ai-runtime" if args.project == "staging" else "supportflow-production-ai-runtime"
        ai_network = "supportflow-staging-ai-network" if args.project == "staging" else "supportflow-production-ai-network"
        ai_container = ai_project + "-ai-service-1"
        container = json.loads(run("docker", "inspect", ai_container))[0]
        if (container["Config"]["Image"] != ready["ai"]
                or container["State"]["Health"]["Status"] != "healthy"
                or set(container["NetworkSettings"]["Networks"]) != {ai_network}
                or container["HostConfig"].get("PortBindings")):
            raise SystemExit("Independent AI runtime is not healthy or its immutable image/network changed")

    request = urllib.request.Request(args.health_url, headers={"Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise SystemExit(f"Backend health endpoint returned HTTP {response.status}")

    proof = {"ready": ready, "web": ready["web"], "ai": ready["ai"], "smoke": "success"}
    project = "supportflow-" + args.project
    backend_ids = run("docker", "ps", "-q", "--filter", "label=com.docker.compose.project=" + project).split()
    print("Runtime image evidence:")
    for container_id in backend_ids:
        item = json.loads(run("docker", "inspect", container_id))[0]
        name = item["Name"].lstrip("/")
        health = item["State"].get("Health", {}).get("Status", item["State"].get("Status"))
        print(f"{name}: image={item['Config']['Image']} image_id={item['Image']} state={item['State']['Status']} health={health}")
    if container is not None:
        print(f"{ai_container}: image={container['Config']['Image']} image_id={container['Image']} network={ai_network}")
    deliver(job, proof)
    print("Backend health and active Web metadata verified; AI runtime checked when enabled; ACK written.")


if __name__ == "__main__":
    main()
