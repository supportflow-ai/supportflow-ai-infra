"""Verify a Staging-only AI runtime candidate without Production fixtures or isolated Docker."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request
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


def gh_api(repo, path, token, raw=False):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "supportflow-staging-ai-deploy",
        },
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        data = response.read()
    return data if raw else json.loads(data)


def verify(pin):
    token = os.environ["GH_TOKEN"]
    source_token = os.environ["SOURCE_REPO_READ_TOKEN"]
    require(pin["repo"] == REPO and pin["ref"] == "refs/heads/staging", "Candidate repository/ref")
    require(re.fullmatch(r"[0-9a-f]{40}", pin["sha"]), "Infra SHA")
    require(pin["sha"] == os.environ["EXPECTED_INFRA_SHA"], "Candidate must match the dispatched Staging commit")
    require(type(pin["run_id"]) is int and pin["run_id"] > 0 and
            type(pin["attempt"]) is int and pin["attempt"] > 0, "Workflow identity")
    release_id = f"stg-{pin['run_id']}-{pin['attempt']}"
    require(pin["release_id"] == release_id, "Release ID")
    artifact = pin["artifact"]
    require(type(artifact["id"]) is int and artifact["id"] > 0 and
            re.fullmatch(r"[0-9a-f]{64}", artifact["hash"]), "Artifact pin")
    bundle_hash = pin["bundles"]["staging-ai-runtime"]
    require(re.fullmatch(r"[0-9a-f]{64}", bundle_hash), "Staging AI bundle hash")

    run = gh_api(REPO, f"actions/runs/{pin['run_id']}", token)
    require(run["repository"]["full_name"] == REPO and
            run["path"] == ".github/workflows/staging-release.yml" and
            run["event"] == "push" and run["head_branch"] == "staging" and
            run["head_sha"] == pin["sha"] and run["run_attempt"] == pin["attempt"] and
            run["status"] == "completed" and run["conclusion"] == "success", "Staging release run")

    meta = gh_api(REPO, f"actions/artifacts/{artifact['id']}", token)
    require(meta["name"] == f"staging-release-{release_id}" and not meta["expired"] and
            meta["workflow_run"]["id"] == pin["run_id"] and
            meta["digest"] == "sha256:" + artifact["hash"], "Release artifact metadata")
    archive = gh_api(REPO, f"actions/artifacts/{artifact['id']}/zip", token, raw=True)
    require(hashlib.sha256(archive).hexdigest() == artifact["hash"], "Release artifact ZIP hash")
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        files = {item.filename: zipped.read(item) for item in zipped.infolist() if not item.is_dir()}
    require({"release.json", "sources.lock.json", "staging-ai-runtime.tar.gz"} <= files.keys(),
            "Release artifact missing Staging AI files")

    release = json.loads(files["release.json"])
    lock = json.loads(files["sources.lock.json"])
    require(release["releaseId"] == release_id and
            lock["aiService"] == release["sources"]["ai-service"] and
            re.fullmatch(r"[0-9a-f]{40}", release["sources"]["ai-service"]), "AI source lock")
    image = release["images"]["ai-service"]
    require(re.fullmatch(r"ghcr\.io/supportflow-ai/ai-service@sha256:[0-9a-f]{64}", image),
            "AI image digest")
    ai_sha = release["sources"]["ai-service"]

    ai_runs = gh_api(AI_REPO,
        f"actions/workflows/ci.yml/runs?branch=staging&event=push&head_sha={ai_sha}",
        source_token)
    require(any(item.get("path") == ".github/workflows/ci.yml" and
                item.get("head_branch") == "staging" and item.get("event") == "push" and
                item.get("head_sha") == ai_sha and item.get("status") == "completed" and
                item.get("conclusion") == "success"
                for item in ai_runs.get("workflow_runs", [])), "AI Service CI did not pass for locked SHA")

    bundle = files["staging-ai-runtime.tar.gz"]
    require(hashlib.sha256(bundle).hexdigest() == bundle_hash, "Staging AI runtime bundle hash")
    bundle_meta = release_bundle.verify(bundle, bundle_hash, "staging-ai-runtime")
    require(bundle_meta["infra_sha"] == pin["sha"] and
            bundle_meta["hashes"]["release.json"] == hashlib.sha256(
                json.dumps(release, sort_keys=True).encode()).hexdigest(),
            "Staging AI bundle provenance")
    Path("staging-ai-runtime.tar.gz").write_bytes(bundle)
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
        print("## Staging AI Runtime candidate verified", file=out)
        print(f"- Release: {release_id}", file=out)
        print(f"- Infra SHA: {pin['sha']}", file=out)
        print(f"- AI SHA: {ai_sha}", file=out)
        print(f"- Image: `{image}`", file=out)
        print(f"- Bundle SHA-256: {bundle_hash}", file=out)
        print("- Scope: Staging AI Runtime only; no Production fixtures or resources.", file=out)
    return output


if __name__ == "__main__":
    candidate = json.loads(os.environ["CANDIDATE"])
    try:
        verify(candidate)
    except Exception as error:
        raise SystemExit(f"Staging AI candidate verification failed: {type(error).__name__}: {error}") from None
