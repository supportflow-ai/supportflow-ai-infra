#!/usr/bin/env python3
"""Safely reconcile Production AI release journals on the Production EC2 host."""
import json
import re
import sys
import time
from pathlib import Path

if __package__:
    from .release_bundle import require
    from .release_decision import reconcile_host
    from .release_host import AI, BASE, Commands, Version
else:
    from release_bundle import require
    from release_decision import reconcile_host
    from release_host import AI, BASE, Commands, Version


STATE_ROOT = BASE / ".deploy-state"
LOCK_ROOT = Path("/var/lock")
PROJECT_NAME = "supportflow-production-ai-runtime"
NETWORK_NAME = "supportflow-production-ai-network"


def _commands():
    run = Commands()
    run.end = time.monotonic() + 600
    return run


def _no_running_runtime():
    run = _commands()
    running = run(
        "docker", "ps", "-q", "--filter",
        "label=com.docker.compose.project=" + PROJECT_NAME,
    ).strip()
    internal = run(
        "docker", "network", "inspect", "-f", "{{.Internal}}", NETWORK_NAME
    ).strip()
    driver = run(
        "docker", "network", "inspect", "-f", "{{.Driver}}", NETWORK_NAME
    ).strip()
    return not running and internal == "true" and driver == "bridge"


def _load_version(pointer):
    release_id = pointer.get("id", "")
    digest = pointer.get("sha256", "")
    require(
        isinstance(release_id, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}", release_id)
        and isinstance(digest, str)
        and re.fullmatch(r"[0-9a-f]{64}", digest),
        "Sai Production AI release pointer",
    )
    root = STATE_ROOT / AI / "releases" / release_id / digest
    return Version(root, AI, digest, _commands())


def verify_runtime(project, pointer):
    require(project == AI, "Reconciliation chỉ áp dụng cho Production AI")
    if pointer is None:
        return _no_running_runtime()

    version = _load_version(pointer)
    require(
        pointer.get("config_sha256") == __import__(
            "hashlib"
        ).sha256(version.env.read_bytes()).hexdigest()
        and pointer.get("ai") == version.manifest["images"]["ai-service"],
        "Production AI pointer không khớp release artifact",
    )
    return all(version.healthy(service) for service in ("ai-service",))


def smoke_runtime(project, pointer):
    require(project == AI, "Smoke chỉ áp dụng cho Production AI")
    if pointer is None:
        return _no_running_runtime()
    version = _load_version(pointer)
    version.smoke_production_ai()
    return True


def _unused_alias(*_args):
    raise RuntimeError("Production AI reconciliation must not access Web aliases")


def _unused_compare_exchange(*_args):
    raise RuntimeError("Production AI reconciliation must not change Web aliases")


def reconcile(root=STATE_ROOT, locks=LOCK_ROOT):
    pending = Path(root) / AI / "pending.json"
    if not pending.is_file():
        return "no-pending"

    record = json.loads(pending.read_bytes())
    owner = record.get("owner")
    require(
        isinstance(owner, list) and len(owner) == 5 and owner[2] == AI,
        "Sai Production AI pending owner",
    )
    return reconcile_host(
        Path(root),
        owner,
        verify_runtime,
        _unused_alias,
        _unused_compare_exchange,
        smoke_runtime,
        Path(locks),
    )


def main():
    if sys.argv[1:] != ["--production-ai-only"]:
        raise SystemExit("Chỉ chạy với --production-ai-only")
    action = reconcile()
    print("production-ai-runtime", action)


if __name__ == "__main__":
    main()
