#!/usr/bin/env python3
"""Adopt the verified live Backend Staging baseline without changing runtime services."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
import time

if __package__:
    from . import release_bundle as bundle
    from . import release_host as host
    from .release_gateway import atomic, resolve_staging_ingress_env, verify_staging_gateway_contract
else:
    import release_bundle as bundle
    import release_host as host
    from release_gateway import atomic, resolve_staging_ingress_env, verify_staging_gateway_contract

TARGET = "staging"
IMAGE_KEYS = {
    "API_IMAGE": "servicedesk-api",
    "WORKER_IMAGE": "servicedesk-worker",
    "DATABASE_IMAGE": "servicedesk-database",
}
IMAGE_PATTERN = re.compile(
    r"ghcr\.io/supportflow-ai/(servicedesk-api|servicedesk-worker|servicedesk-database)@sha256:[a-f0-9]{64}"
)


def parse_backend_images(text):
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
            raise ValueError("Unknown or duplicate image key in current-images.env")
        if key in IMAGE_KEYS and not IMAGE_PATTERN.fullmatch(value):
            raise ValueError("Backend image is not pinned by an immutable GHCR digest")
        # WEB_IMAGE is intentionally ignored: a container image is not proof of
        # the independently deployed Vercel deployment identity.
        values[key] = value
    if not set(IMAGE_KEYS).issubset(values):
        raise ValueError("Legacy Backend image inventory is incomplete")
    return {IMAGE_KEYS[key]: values[key] for key in IMAGE_KEYS}


def verify_image_repo_digests(run, images):
    # API and Worker are the live application images. The database image is a
    # one-shot migrator tool and is not a long-running container in this stack.
    for name in ("servicedesk-api", "servicedesk-worker"):
        image = images[name]
        observed = json.loads(run("docker", "image", "inspect", image))[0]
        if image not in (observed.get("RepoDigests") or []):
            raise ValueError("Live Backend RepoDigests do not prove the pinned image digest")


def verify_ai_pointer(base):
    state = base / ".deploy-state" / "staging-ai-runtime"
    pointer = json.loads((state / "current.json").read_bytes())
    release_id = pointer.get("id")
    digest = pointer.get("sha256")
    image = pointer.get("ai")
    if not isinstance(release_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", release_id):
        raise ValueError("AI Runtime current pointer has an invalid release ID")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("AI Runtime current pointer has an invalid release digest")
    if not isinstance(image, str) or not re.fullmatch(
        r"ghcr\.io/supportflow-ai/ai-service@sha256:[a-f0-9]{64}", image
    ):
        raise ValueError("AI Runtime current pointer has an invalid image pin")
    manifest_path = state / "releases" / release_id / digest / "release.json"
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get("releaseId") != release_id or manifest.get("images", {}).get("ai-service") != image:
        raise ValueError("AI Runtime pointer does not match its immutable release manifest")
    return image


def adopt(args):
    base = host.BASE
    state = base / ".deploy-state" / TARGET
    current = state / "current.json"
    if current.exists() or current.is_symlink():
        raise ValueError("Backend current.json already exists; refusing to overwrite an adopted or managed baseline")
    if (state / "pending.json").exists() or (state / "pending.json").is_symlink():
        raise ValueError("Backend pending.json exists; reconcile the in-flight release first")
    for project in bundle.PROJECTS:
        pending = base / ".deploy-state" / project / "pending.json"
        if pending.exists() or pending.is_symlink():
            raise ValueError("A release is pending in a shared EC2 project; reconcile before adoption")

    images_file = state / "current-images.env"
    if not images_file.is_file() or images_file.is_symlink():
        raise ValueError("Legacy Backend current-images.env is missing or unsafe")
    images = parse_backend_images(images_file.read_text(encoding="utf-8"))
    ai_pointer_image = verify_ai_pointer(base)

    if args.web_state != "READY":
        raise ValueError("Vercel Staging deployment must be READY")
    if not re.fullmatch(r"dpl_[A-Za-z0-9]+", args.web_id):
        raise ValueError("Invalid Vercel deployment ID")
    if not re.fullmatch(r"[a-f0-9]{40}", args.web_sha):
        raise ValueError("Invalid Vercel source commit SHA")
    if not re.fullmatch(r"[a-f0-9]{40}", args.infra_sha):
        raise ValueError("Invalid Infra commit SHA")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args.release_id):
        raise ValueError("Invalid baseline release ID")
    if args.run_id <= 0 or args.run_attempt <= 0:
        raise ValueError("Invalid workflow run identity")

    archive = args.archive.read_bytes()
    digest = bundle.sha(archive)
    meta = bundle.verify(archive, digest, TARGET)
    if meta.get("infra_sha") != args.infra_sha:
        raise ValueError("Baseline bundle does not match the trusted Infra SHA")

    env_file = base / "deploy" / ".env.staging"
    if not env_file.is_file() or env_file.is_symlink():
        raise ValueError("Backend protected environment file is missing or unsafe")
    protected_env = env_file.read_bytes()
    config_digest = bundle.sha(protected_env)

    # Fail fast BEFORE creating any release directory or writing any state.
    run = host.Commands()
    run.end = time.monotonic() + 900
    ingress_overrides, expected_map = resolve_staging_ingress_env(
        protected_env,
        run,
        allow_missing_api_containers=False,
        has_baseline=True,
    )
    verify_staging_gateway_contract(
        run,
        (expected_map["API_1_IPV4"], expected_map["API_2_IPV4"]),
    )

    state.mkdir(parents=True, exist_ok=True)
    releases = state / "releases"
    releases.mkdir(parents=True, exist_ok=True)
    release_parent = releases / args.release_id
    final_root = release_parent / digest
    if final_root.exists():
        raise ValueError("Baseline release directory already exists; refusing to overwrite")
    release_parent.mkdir(mode=0o700, parents=True, exist_ok=True)

    web = {"state": args.web_state, "id": args.web_id, "sha": args.web_sha}
    identity = [
        "supportflow-ai/supportflow-ai-infra",
        "staging-backend-baseline-adoption.yml",
        TARGET,
        args.run_id,
        args.run_attempt,
    ]

    with tempfile.TemporaryDirectory(prefix=".baseline-adoption-", dir=state) as temporary:
        root = Path(temporary) / "verified"
        bundle.verify(archive, digest, TARGET, root)
        (root / "payload.tar.gz").write_bytes(archive)
        (root / "protected.env").write_bytes(protected_env)
        (root / "env.sha").write_text(config_digest, encoding="ascii")

        baseline = host.Version(
            root, TARGET, digest, run, "supportflow-staging-ai-network",
            extra_env=ingress_overrides,
        )
        if baseline.manifest.get("releaseId") != args.release_id:
            raise ValueError("Baseline manifest release ID mismatch")
        if baseline.manifest.get("images") != images:
            raise ValueError("Baseline manifest does not match legacy Backend image inventory")
        if baseline.config["networks"]["ai-runtime"]["name"] != "supportflow-staging-ai-network":
            raise ValueError("Backend Staging is not configured for the isolated AI network")

        for service in (*host.FOUNDATION, *host.SERVICES):
            if not baseline.healthy(service):
                raise ValueError(f"Live Backend service failed baseline verification: {service}")
        verify_image_repo_digests(run, images)

        expected_token = baseline.config["services"]["api-1"]["environment"]["Ai__BearerToken"]
        live_ai_image = host.staging_ai(run, None, expected_token)
        if live_ai_image != ai_pointer_image:
            raise ValueError("AI Runtime live image differs from its independent current pointer")

        record = {
            "id": args.release_id,
            "sha256": digest,
            "config_sha256": config_digest,
            "owner": identity,
            "ai": live_ai_image,
            "ai_network": baseline.config["networks"]["ai-runtime"]["name"],
            "web": web,
            "adopted_from": "verified-live-backend-runtime",
        }

        # Re-verify gateway contract under lock immediately before committing state.
        verify_staging_gateway_contract(
            run,
            (expected_map["API_1_IPV4"], expected_map["API_2_IPV4"]),
        )
        os.replace(root, final_root)
        atomic(current, json.dumps(record, sort_keys=True).encode("utf-8"))

    print(json.dumps({
        "project": TARGET,
        "release_id": args.release_id,
        "bundle_sha256": digest,
        "backend_live_verified": True,
        "web_metadata_verified_input": web,
        "ai_pointer_and_live_runtime_verified": True,
        "runtime_mutated": False,
        "database_mutated": False,
        "ai_runtime_mutated": False,
        "web_deployment_mutated": False,
        "current_pointer_written": True,
    }, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--infra-sha", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--run-id", type=int, required=True)
    parser.add_argument("--run-attempt", type=int, required=True)
    parser.add_argument("--web-state", default="READY")
    parser.add_argument("--web-id", required=True)
    parser.add_argument("--web-sha", required=True)
    args = parser.parse_args()
    with ExitStack() as locks:
        for name in ("supportflow-release", "supportflow-staging"):
            handle = locks.enter_context(open("/var/lock/" + name + ".lock", "a"))
            deadline = time.monotonic() + 900
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Deployment lock wait exceeded 15 minutes")
                    time.sleep(1)
        adopt(args)


if __name__ == "__main__":
    main()
