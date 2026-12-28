"""Read-only inventory of independent Backend and AI Runtime Compose releases.

The command never writes deployment state, changes containers, or edits gateway routes.
"""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

DIGEST_REF = re.compile(
    r"^ghcr[.]io/supportflow-ai/[a-z0-9-]+@sha256:[0-9a-f]{64}$"
)
IMAGE_KEYS = {
    "API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE", "WEB_IMAGE", "AI_IMAGE"
}
PROJECTS = {
    "staging": {
        "compose_project": "supportflow-staging",
        "required_images": {"API_IMAGE", "WORKER_IMAGE", "DATABASE_IMAGE"},
        "containers": {
            "supportflow-staging-api-1-1": ("api-1", "API_IMAGE"),
            "supportflow-staging-api-2-1": ("api-2", "API_IMAGE"),
            "supportflow-staging-worker-1": ("worker", "WORKER_IMAGE"),
            "supportflow-staging-postgres-1": ("postgres", None),
            "supportflow-staging-clamav-1": ("clamav", None),
        },
    },
    "staging-ai-runtime": {
        "compose_project": "supportflow-staging-ai-runtime",
        "required_images": {"AI_IMAGE"},
        "containers": {
            "supportflow-staging-ai-runtime-ai-service-1": ("ai-service", "AI_IMAGE"),
        },
    },
}


def parse_images(path, required):
    values = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError("Invalid images.env line")
        key, value = line.split("=", 1)
        if key not in IMAGE_KEYS or key in values or not DIGEST_REF.fullmatch(value):
            raise ValueError("Duplicate key or invalid immutable image reference")
        values[key] = value
    if not required.issubset(values):
        missing = ",".join(sorted(required - set(values)))
        raise ValueError("Missing project image keys: " + missing)
    return values


def docker_json(args, runner):
    result = runner(["docker", *args], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def inspect(project, state_root, runner=subprocess.run):
    if project not in PROJECTS:
        raise ValueError("Unsupported project")
    state = Path(state_root) / project
    spec = PROJECTS[project]
    images_path = state / "current-images.env"
    pointer = state / "current.json"
    errors = []
    images = {}
    current = None
    pointer_valid = False
    if pointer.is_file():
        try:
            current = json.loads(pointer.read_bytes())
            pointer_valid = isinstance(current, dict)
            if not pointer_valid:
                raise ValueError("Deployment pointer must be a JSON object")
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            errors.append({"scope": "current.json", "error": str(exc)})
            current = None

    inventory_source = None
    if project == "staging" and pointer_valid:
        # Managed Backend releases own the active image inventory. The legacy
        # current-images.env is intentionally not rewritten by release_host.
        release_id = current.get("id")
        digest = current.get("sha256")
        if not isinstance(release_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", release_id):
            errors.append({"scope": "Backend release manifest", "error": "Missing or invalid Backend release ID"})
        elif not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            errors.append({"scope": "Backend release manifest", "error": "Missing or invalid Backend release digest"})
        else:
            manifest_path = state / "releases" / release_id / digest / "release.json"
            try:
                manifest = json.loads(manifest_path.read_bytes())
                if manifest.get("releaseId") != release_id:
                    raise ValueError("Backend current pointer does not match immutable release ID")
                manifest_images = manifest.get("images", {})
                mapping = {
                    "API_IMAGE": "servicedesk-api",
                    "WORKER_IMAGE": "servicedesk-worker",
                    "DATABASE_IMAGE": "servicedesk-database",
                }
                for key, image_name in mapping.items():
                    image = manifest_images.get(image_name)
                    if not isinstance(image, str) or not DIGEST_REF.fullmatch(image):
                        raise ValueError("Backend release manifest is missing an immutable image pin")
                    images[key] = image
                inventory_source = "release-manifest"
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                errors.append({"scope": "Backend release manifest", "error": str(exc)})
    elif images_path.is_file():
        try:
            images = parse_images(images_path, spec["required_images"])
            inventory_source = "current-images.env"
        except (OSError, ValueError) as exc:
            errors.append({"scope": "current-images.env", "error": str(exc)})
    elif project == "staging-ai-runtime" and pointer_valid:
        # AI releases are self-contained: current.json pins the image and the
        # immutable release directory contains release.json/images.env.
        image = current.get("ai")
        release_id = current.get("id")
        digest = current.get("sha256")
        if not isinstance(image, str) or not DIGEST_REF.fullmatch(image):
            errors.append({"scope": "current.json", "error": "Missing or invalid AI image pin"})
        elif not isinstance(release_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", release_id):
            errors.append({"scope": "current.json", "error": "Missing or invalid AI release ID"})
        elif not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            errors.append({"scope": "current.json", "error": "Missing or invalid AI release digest"})
        else:
            manifest_path = state / "releases" / release_id / digest / "release.json"
            try:
                manifest = json.loads(manifest_path.read_bytes())
                if manifest.get("releaseId") != release_id or manifest.get("images", {}).get("ai-service") != image:
                    raise ValueError("AI current pointer does not match immutable release manifest")
                images["AI_IMAGE"] = image
                inventory_source = "release-manifest"
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                errors.append({"scope": "AI release manifest", "error": str(exc)})
    else:
        errors.append({"scope": "current-images.env", "error": "Missing project image inventory"})

    containers = []
    for name, (service, image_key) in spec["containers"].items():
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

            expected_image = images.get(image_key) if image_key else None
            actual_image = item.get("Config", {}).get("Image")
            image_verified = image_key is None
            image_source = "not-applicable" if image_key is None else None
            if image_key:
                observed_image = expected_image or actual_image
                if not observed_image or not DIGEST_REF.fullmatch(observed_image):
                    raise ValueError("No immutable digest-pinned image is available for verification")
                if expected_image and actual_image != expected_image:
                    raise ValueError("Container image differs from current-images.env")
                image_info = docker_json(["image", "inspect", observed_image], runner)[0]
                if item.get("Image") != image_info.get("Id"):
                    raise ValueError("Container image ID differs from immutable image")
                if observed_image not in (image_info.get("RepoDigests") or []):
                    raise ValueError("Local image RepoDigests do not prove the pinned digest")
                image_verified = True
                image_source = inventory_source if expected_image else "live-container-observation"


            containers.append({
                "name": name,
                "service": service,
                "status": item.get("State", {}).get("Status"),
                "health": item.get("State", {}).get("Health", {}).get("Status"),
                "image": actual_image,
                "image_verified": image_verified,
                "image_source": image_source,
                "config_files": config_files,
                "working_dir": working_dir,
                "started_at": item.get("State", {}).get("StartedAt"),
            })
        except (IndexError, KeyError, OSError, subprocess.SubprocessError,
                ValueError, json.JSONDecodeError) as exc:
            errors.append({"scope": "container", "container": name, "error": str(exc)})

    releases_dir = state / "releases"
    release_ids = (
        sorted(p.name for p in releases_dir.iterdir() if p.is_dir())
        if releases_dir.is_dir() else []
    )
    # Keep SSM output bounded: summarize history instead of dumping every release tree.
    release_ids_sample = release_ids[-10:]

    pending = state / "pending.json"
    web_metadata_present = bool(current.get("web")) if pointer_valid and project == "staging" else False

    runtime_observation_valid = (
        not any(error.get("scope") == "container" for error in errors)
        and len(containers) == len(spec["containers"])
        and all(c["status"] == "running" and c["image_verified"] for c in containers)
    )
    release_manifest_valid = not any(
        error.get("scope") in (
            "current-images.env", "Backend release manifest", "AI release manifest", "current.json"
        ) for error in errors
    ) and spec["required_images"].issubset(images)
    live_valid = runtime_observation_valid and release_manifest_valid

    adoption_blockers = []
    if not runtime_observation_valid:
        adoption_blockers.append("Live runtime observation is incomplete or invalid")
    if not release_manifest_valid:
        adoption_blockers.append("Project-specific current-images.env is missing or invalid")
    if pointer.is_file():
        adoption_blockers.append("current.json already exists; adoption is not applicable")
    if pending.exists():
        adoption_blockers.append("pending.json exists; reconcile the in-flight release first")
    # A WEB_IMAGE reference is not proof of the deployed Vercel state or deployment identity.
    if project == "staging":
        adoption_blockers.append(
            "Backend adoption requires independently verified Web/Vercel deployment metadata"
        )
    inventory_adoption_candidate = not adoption_blockers
    return {
        "schema": "supportflow.independent-runtime-inventory.v4",
        "project": project,
        "compose_project": spec["compose_project"],
        "state_directory": str(state),
        "current_images_sha256": hashlib.sha256(images_path.read_bytes()).hexdigest()
            if images_path.is_file() else None,
        "project_image_keys": sorted(spec["required_images"]),
        "project_images_present": sorted(spec["required_images"].intersection(images)),
        "image_inventory_source": inventory_source,
        "foreign_image_keys": sorted(set(images) - spec["required_images"]),
        "current_pointer_present": pointer.is_file(),
        "current_pointer_valid": pointer_valid,
        "web_metadata_present": web_metadata_present,
        "pending_present": pending.exists(),
        "containers": containers,
        "container_errors": errors,
        "legacy_release_count": len(release_ids),
        "legacy_release_ids_sample": release_ids_sample,
        "legacy_release_sample_truncated": len(release_ids) > len(release_ids_sample),
        "runtime_observation_valid": runtime_observation_valid,
        "release_manifest_valid": release_manifest_valid,
        "live_inventory_valid": live_valid,
        "adoption_blockers": adoption_blockers,
        "inventory_adoption_candidate": inventory_adoption_candidate,
        "adoption_authorized": False,
        "mutation_performed": False,
        "next_step": (
            "Review this project independently. Any baseline adoption requires a separate "
            "reviewed change and explicit approval; this inventory does not authorize adoption."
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
