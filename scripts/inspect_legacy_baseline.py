"""Read-only inventory of legacy Compose releases before any baseline adoption.

This command never writes deployment state, changes containers, or edits gateway routes.
It collects enough live evidence to design a separately approved adoption operation.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

DIGEST_REF = re.compile(
    r"^ghcr\\.io/supportflow-ai/[a-z0-9-]+@sha256:[0-9a-f]{64}$"
)
PROJECTS = {
    "staging": {
        "compose_project": "supportflow-staging",
        "services": {
            "supportflow-staging-api-1-1": ("api-1", "API_IMAGE"),
            "supportflow-staging-api-2-1": ("api-2", "API_IMAGE"),
            "supportflow-staging-worker-1": ("worker", "WORKER_IMAGE"),
            "supportflow-staging-postgres-1": ("postgres", "DATABASE_IMAGE"),
            "supportflow-staging-clamav-1": ("clamav", None),
        },
    },
    "ai-runtime": {
        "compose_project": "supportflow-ai-runtime",
        "services": {
            "supportflow-ai-runtime-ai-service-1": ("ai-service", "AI_IMAGE"),
        },
    },
}


def parse_images(path):
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("Invalid images.env line")
        key, value = line.split("=", 1)
        if key in values or not value or not DIGEST_REF.fullmatch(value):
            raise ValueError("Duplicate key or invalid immutable image reference")
        values[key] = value
    required = {
        "API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "WEB_IMAGE", "AI_IMAGE"
    }
    if set(values) != required:
        raise ValueError("images.env must contain exactly the five release image keys")
    return values


def docker_json(args, runner):
    result = runner(["docker", *args], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def inspect(project, state_root, runner=subprocess.run):
    if project not in PROJECTS:
        raise ValueError("Unsupported project")
    state = Path(state_root) / project
    current_images = state / "current-images.env"
    if not current_images.is_file():
        raise ValueError("Missing legacy current-images.env")
    images = parse_images(current_images)
    spec = PROJECTS[project]
    containers = []
    errors = []

    for name, (service, image_key) in spec["services"].items():
        try:
            item = docker_json(["inspect", name], runner)[0]
            labels = item.get("Config", {}).get("Labels") or {}
            if labels.get("com.docker.compose.project") != spec["compose_project"]:
                raise ValueError("Compose project label mismatch")
            if labels.get("com.docker.compose.service") != service:
                raise ValueError("Compose service label mismatch")
            config_files = labels.get("com.docker.compose.project.config_files", "")
            working_dir = labels.get("com.docker.compose.project.working_dir", "")
            if not config_files or not working_dir:
                raise ValueError("Missing Compose source labels")

            expected_image = images[image_key] if image_key else None
            actual_image = item.get("Config", {}).get("Image")
            if expected_image and actual_image != expected_image:
                raise ValueError("Container image differs from current-images.env")
            if expected_image:
                image_info = docker_json(
                    ["image", "inspect", expected_image], runner
                )[0]
                if item.get("Image") != image_info.get("Id"):
                    raise ValueError("Container image ID differs from immutable image")
                repo_digests = image_info.get("RepoDigests") or []
                if expected_image not in repo_digests:
                    raise ValueError("Local image RepoDigests do not prove the pinned digest")

            containers.append({
                "name": name,
                "service": service,
                "status": item.get("State", {}).get("Status"),
                "health": item.get("State", {}).get("Health", {}).get("Status"),
                "image": actual_image,
                "image_id": item.get("Image"),
                "config_files": config_files,
                "working_dir": working_dir,
                "started_at": item.get("State", {}).get("StartedAt"),
            })
        except (IndexError, KeyError, OSError, subprocess.SubprocessError,
                ValueError, json.JSONDecodeError) as exc:
            errors.append({"container": name, "error": str(exc)})

    releases_dir = state / "releases"
    releases = []
    if releases_dir.is_dir():
        for release in sorted(p for p in releases_dir.iterdir() if p.is_dir()):
            releases.append({
                "id": release.name,
                "files": sorted(p.name for p in release.iterdir() if p.is_file()),
                "directories": sorted(p.name for p in release.iterdir() if p.is_dir()),
            })

    pointer = state / "current.json"
    pending = state / "pending.json"
    adoption_ready = (
        not errors
        and len(containers) == len(spec["services"])
        and all(c["status"] == "running" for c in containers)
        and pointer.is_file()
        and not pending.exists()
    )
    return {
        "schema": "supportflow.legacy-baseline-inventory.v1",
        "project": project,
        "compose_project": spec["compose_project"],
        "current_images_sha256": __import__("hashlib").sha256(
            current_images.read_bytes()
        ).hexdigest(),
        "current_pointer_present": pointer.is_file(),
        "pending_present": pending.exists(),
        "containers": containers,
        "container_errors": errors,
        "legacy_releases": releases,
        "adoption_ready": adoption_ready,
        "mutation_performed": False,
        "next_step": (
            "Review live Compose/config/database evidence and prepare a separately "
            "approved immutable baseline bundle; this inventory does not authorize adoption."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", choices=sorted(PROJECTS), required=True)
    parser.add_argument(
        "--state-root", type=Path, default=Path("/opt/supportflow-ai-infra/.deploy-state")
    )
    args = parser.parse_args()
    print(json.dumps(inspect(args.project, args.state_root), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
