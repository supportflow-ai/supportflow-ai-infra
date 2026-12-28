"""Verify a Production-only AI runtime candidate without Production fixtures or isolated Docker."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request
import urllib.error
import zipfile
import io

if __package__:
    from . import release_bundle
else:
    import release_bundle


REPO = "supportflow-ai/supportflow-ai-infra"
AI_REPO = "supportflow-ai/ai-service"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def gh_api(repo, path, token):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "supportflow-production-ai-deploy",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"GitHub API request for {repo}/{path} failed ({error.code}): {detail}"
        ) from error


def verify(pin):
    source_token = os.environ["SOURCE_REPO_READ_TOKEN"]
    require(pin["repo"] == REPO and pin["ref"] == "refs/heads/main", "Candidate repository/ref")
    require(re.fullmatch(r"[0-9a-f]{40}", pin["sha"]), "Infra SHA")
    require(pin["sha"] == os.environ["EXPECTED_INFRA_SHA"], "Candidate must match the dispatched Production commit")
    require(type(pin["run_id"]) is int and pin["run_id"] > 0 and
            type(pin["attempt"]) is int and pin["attempt"] > 0, "Workflow identity")
    release_id = f"prd-{pin['run_id']}-{pin['attempt']}"
    require(pin["release_id"] == release_id, "Release ID")
    artifact = pin["artifact"]
    require(type(artifact["id"]) is int and artifact["id"] > 0 and
            re.fullmatch(r"[0-9a-f]{64}", artifact["hash"]), "Artifact pin")
    archive_path = Path("production-release-artifact.zip")
    require(archive_path.is_file(), "Authenticated GitHub Actions step did not download the release artifact")
    archive = archive_path.read_bytes()
    require(hashlib.sha256(archive).hexdigest() == artifact["hash"], "Release artifact ZIP hash")
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        files = {item.filename: zipped.read(item) for item in zipped.infolist() if not item.is_dir()}
    require({"release.json", "sources.lock.json", "production-ai-runtime.tar.gz"} <= files.keys(),
            "Release artifact missing Production AI files")
    bundle = files["production-ai-runtime.tar.gz"]
    bundle_hash = hashlib.sha256(bundle).hexdigest()
    if "bundles" in pin:
        require(pin["bundles"].get("production-ai-runtime") == bundle_hash,
                "Production AI bundle hash does not match supplied candidate")

    release = json.loads(files["release.json"])
    lock = json.loads(files["sources.lock.json"])
    require(release["releaseId"] == release_id and
            lock["aiService"] == release["sources"]["ai-service"] and
            re.fullmatch(r"[0-9a-f]{40}", release["sources"]["ai-service"]), "AI source lock")
    image = release["images"]["ai-service"]
    require(re.fullmatch(r"ghcr\.io/supportflow-ai/ai-service@sha256:[0-9a-f]{64}", image),
            "AI image digest")
    require(lock.get("digests", {}).get("ai-service") == image.rsplit("@", 1)[1],
            "AI image digest does not match sources.lock.json")
    ai_sha = release["sources"]["ai-service"]

    ai_ci_path = f"actions/workflows/ci.yml/runs?branch=main&event=push&head_sha={ai_sha}"
    ai_ci_passed = False
    for attempt in range(1, 181):
        ai_runs = gh_api(AI_REPO, ai_ci_path, source_token)
        matching = [
            item for item in ai_runs.get("workflow_runs", [])
            if item.get("path") == ".github/workflows/ci.yml"
            and item.get("head_branch") == "main"
            and item.get("event") == "push"
            and item.get("head_sha") == ai_sha
        ]
        completed = [item for item in matching if item.get("status") == "completed"]
        if completed:
            require(completed[0].get("conclusion") == "success",
                    f"AI Service CI failed for locked SHA: {completed[0].get('conclusion')}")
            ai_ci_passed = True
            break
        print(f"Waiting for AI Service CI to finish for {ai_sha} ({attempt}/180)")
        time.sleep(10)
    require(ai_ci_passed, "Timed out waiting for AI Service CI for locked SHA")

    bundle_meta = release_bundle.verify(bundle, bundle_hash, "production-ai-runtime")
    require(bundle_meta["infra_sha"] == pin["sha"] and
            bundle_meta["hashes"]["release.json"] == hashlib.sha256(
                json.dumps(release, sort_keys=True).encode()).hexdigest(),
            "Production AI bundle provenance")
    Path("production-ai-runtime.tar.gz").write_bytes(bundle)
    subprocess.run(["docker", "buildx", "imagetools", "inspect", image],
                   check=True, stdout=subprocess.DEVNULL)
    output = {
        "release_id": release_id,
        "infra_sha": pin["sha"],
        "ai_sha": ai_sha,
        "ai_image": image,
        "bundle_sha256": bundle_hash,
    }
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        for key, value in output.items():
            print(f"{key}={value}", file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
        print("## Production AI Runtime candidate verified", file=out)
        print(f"- Release: {release_id}", file=out)
        print(f"- Infra SHA: {pin['sha']}", file=out)
        print(f"- AI SHA: {ai_sha}", file=out)
        print(f"- Image: `{image}`", file=out)
        print(f"- Bundle SHA-256: {bundle_hash}", file=out)
        print("- Scope: Production AI Runtime only; no Production fixtures or resources.", file=out)
    return output


if __name__ == "__main__":
    candidate = json.loads(os.environ["CANDIDATE"])
    try:
        verify(candidate)
    except Exception as error:
        raise SystemExit(f"Production AI candidate verification failed: {type(error).__name__}: {error}") from None
