#!/usr/bin/env python3
"""Reconcile the shared NGINX Gateway without deploying Backend or AI services."""
import fcntl
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

ROOT = Path("/var/lib/supportflow")
BASE = Path("/opt/supportflow-ai-infra")
GATEWAY = "supportflow-gateway-gateway-1"
STAGING_APIS = {
    "supportflow-staging-api-1-1": "172.29.241.9",
    "supportflow-staging-api-2-1": "172.29.241.10",
}
PRODUCTION_POOL = b"server 127.0.0.1:1;\n"


def run(*args, timeout=120):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError("Command failed: " + " ".join(args[:3]))
    return result.stdout.strip()


def atomic(path, data, mode=0o644):
    path = Path(path)
    tmp = path.with_name("." + secrets.token_hex(12))
    with tmp.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    tmp.chmod(mode)
    os.replace(tmp, path)


def inspect_container(name):
    value = json.loads(run("docker", "inspect", name))
    if len(value) != 1:
        raise RuntimeError("Ambiguous container: " + name)
    return value[0]


def ensure_state_directory(path, state_root=ROOT):
    """Create and chmod every Gateway state directory from its root downward."""
    path = Path(path)
    state_root = Path(state_root)
    try:
        relative = path.relative_to(state_root)
    except ValueError as error:
        raise RuntimeError("Gateway state directory is outside its root") from error

    directories = [state_root]
    current = state_root
    for part in relative.parts:
        current = current / part
        directories.append(current)

    # Create and repair each level individually. mkdir(parents=True) would
    # create intermediate parents under umask 077 and leave them at 0700.
    for directory in directories:
        if directory.is_symlink():
            raise RuntimeError("Unsafe Gateway state directory: " + str(directory))
        directory.mkdir(mode=0o755, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise RuntimeError("Unsafe Gateway state directory: " + str(directory))
        directory.chmod(0o755)


def verify_networks():
    for network, expected_gateway, expected_apis in (
        ("supportflow-staging-ingress", "172.29.241.2", STAGING_APIS),
        ("supportflow-production-ingress", "172.29.240.2", {}),
    ):
        items = json.loads(run("docker", "network", "inspect", network))
        if len(items) != 1:
            raise RuntimeError("Missing or ambiguous ingress network: " + network)
        net = items[0]
        ipam = (net.get("IPAM") or {}).get("Config") or []
        if len(ipam) != 1:
            raise RuntimeError("Invalid ingress IPAM: " + network)
        containers = net.get("Containers") or {}
        owners = {v.get("IPv4Address", "").split("/", 1)[0]: v.get("Name")
                  for v in containers.values()}
        if owners.get(expected_gateway) != GATEWAY:
            raise RuntimeError("Gateway ingress address ownership mismatch: " + network)
        for name, ip in expected_apis.items():
            if owners.get(ip) != name:
                raise RuntimeError("Staging API ingress ownership mismatch: " + name)
            container = inspect_container(name)
            state = container.get("State") or {}
            health = (state.get("Health") or {}).get("Status")
            if state.get("Status") != "running" or health != "healthy":
                raise RuntimeError("Staging API is not healthy: " + name)
            if container.get("NetworkSettings", {}).get("Networks", {}).get(network, {}).get("IPAddress") != ip:
                raise RuntimeError("Staging API address mismatch: " + name)
        if network == "supportflow-production-ingress":
            unexpected = [v.get("Name") for v in containers.values()
                          if v.get("Name") != GATEWAY]
            if unexpected:
                raise RuntimeError("Production ingress has unexpected containers")


def main():
    if os.geteuid() != 0:
        raise SystemExit("Gateway reconcile must run as root")
    os.umask(0o077)
    lock_paths = ("/var/lock/supportflow-release.lock", "/var/lock/supportflow-staging.lock")
    handles = []
    try:
        for lock_path in lock_paths:
            handle = open(lock_path, "a", encoding="utf-8")
            handles.append(handle)
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("A Backend release currently holds a shared deployment lock")
        if (BASE / ".deploy-state/production/current.json").exists():
            raise RuntimeError("Production Backend baseline exists; refusing to overwrite its Gateway route")
        verify_networks()
        for path in (ROOT, ROOT / "pools", ROOT / "availability"):
            ensure_state_directory(path)
        tls = Path("/etc/supportflow/tls")
        for name, mode in (("fullchain.pem", 0o644), ("privkey.pem", 0o600)):
            item = tls / name
            if item.is_symlink() or not item.is_file() or (item.stat().st_mode & 0o777) != mode:
                raise RuntimeError("TLS file missing or has unsafe permissions: " + name)

        staging_pool = ROOT / "pools/staging.inc"
        production_pool = ROOT / "pools/production.inc"
        staging_ready = ROOT / "availability/staging.ready"
        production_ready = ROOT / "availability/production.ready"
        staging_data = b"server 172.29.241.9:8080;\nserver 172.29.241.10:8080;\n"
        atomic(staging_pool, staging_data)
        atomic(production_pool, PRODUCTION_POOL)
        atomic(staging_ready, b"gateway-reconciled\n")
        if production_ready.exists() or production_ready.is_symlink():
            production_ready.unlink()

        compose = [
            "docker", "compose", "--project-name", "supportflow-gateway",
            "--project-directory", str(BASE / "deploy"),
            "--env-file", str(BASE / "deploy/gateway.env.example"),
            "-f", str(BASE / "deploy/compose.gateway.yml"),
        ]
        run(*compose, "config", "--quiet")
        image = run(*compose, "config", "--images").splitlines()
        if len(image) != 1:
            raise RuntimeError("Gateway Compose must resolve exactly one image")
        run("docker", "image", "inspect", image[0])

        # Validate the new NGINX config with the same pinned image and host mounts
        # before replacing the running shared Gateway container.
        run(
            "docker", "run", "--rm", "--network", "none",
            "-v", f"{ROOT / 'pools'}:/etc/nginx/pools:ro",
            "-v", f"{ROOT / 'availability'}:/etc/nginx/availability:ro",
            "-v", f"{BASE / 'nginx/nginx.conf'}:/etc/nginx/nginx.conf:ro",
            "-v", f"{BASE / 'nginx/conf.d'}:/etc/nginx/conf.d:ro",
            "-v", f"{BASE / 'nginx/rate-limit'}:/etc/nginx/rate-limit:ro",
            "-v", f"{tls}:/etc/nginx/tls:ro",
            image[0], "nginx", "-t",
        )
        run(*compose, "up", "-d", "--no-deps", "--force-recreate", "gateway", timeout=180)

        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            current = inspect_container(GATEWAY)
            state = current.get("State") or {}
            health = (state.get("Health") or {}).get("Status")
            if state.get("Status") == "running" and health == "healthy":
                break
            time.sleep(2)
        else:
            raise RuntimeError("Gateway did not become healthy after recreation")

        for host, expected in (
            ("api-staging.vonguyenanhkiet.id.vn", "200"),
            ("api.vonguyenanhkiet.id.vn", "503"),
        ):
            token = secrets.token_hex(16)
            actual = run(
                "curl", "--noproxy", "*", "--max-time", "8", "-sS", "-o", "/dev/null",
                "-w", "%{http_code}", "-H", "X-Release-Probe: " + token,
                "--resolve", f"{host}:443:127.0.0.1",
                f"https://{host}/health/ready",
            )
            if actual != expected:
                raise RuntimeError(f"Gateway smoke failed for {host}: expected {expected}, got {actual}")
            if host.startswith("api-staging."):
                logs = run("docker", "logs", "--since", "10s", GATEWAY)
                if not any(f"upstream={ip}:8080 probe={token} " in logs for ip in STAGING_APIS.values()):
                    raise RuntimeError("Staging probe did not confirm an API upstream")
        print("GATEWAY_RECONCILE=SUCCESS")
        print("STAGING_HTTPS=200")
        print("PRODUCTION_HTTPS=503_FAIL_CLOSED")
        print("BACKEND_AI_WEB_MUTATED=false")
    finally:
        for handle in reversed(handles):
            handle.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
