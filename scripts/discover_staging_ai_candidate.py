"""Discover the immutable AI bundle from the successful Staging Release Candidate run."""
import hashlib
import io
import json
import os
import time
import urllib.parse
import urllib.request
import zipfile


REPO = "supportflow-ai/supportflow-ai-infra"


def api(path, raw=False):
    request = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + os.environ["GH_TOKEN"],
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "supportflow-staging-ai-candidate-discovery",
        },
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        data = response.read()
    return data if raw else json.loads(data)


def discover():
    sha = os.environ["EXPECTED_INFRA_SHA"]
    if len(sha) != 40 or any(char not in "0123456789abcdef" for char in sha):
        raise ValueError("Invalid expected Infra SHA")
    query = urllib.parse.urlencode({
        "branch": "staging", "event": "push", "head_sha": sha, "per_page": 20,
    })
    deadline = time.monotonic() + 1800
    selected = None
    while time.monotonic() < deadline:
        result = api(f"actions/workflows/staging-release.yml/runs?{query}")
        runs = [item for item in result.get("workflow_runs", [])
                if item.get("path") == ".github/workflows/staging-release.yml" and
                item.get("head_branch") == "staging" and item.get("head_sha") == sha and
                item.get("event") == "push"]
        if runs:
            selected = runs[0]
            if selected["status"] == "completed":
                break
        time.sleep(10)
    if not selected or selected.get("status") != "completed":
        raise TimeoutError("Staging Release Candidate did not complete for this Infra SHA")
    if selected.get("conclusion") != "success":
        raise RuntimeError("Staging Release Candidate failed: " + str(selected.get("conclusion")))

    release_id = f"stg-{selected['id']}-{selected['run_attempt']}"
    artifacts = api(f"actions/runs/{selected['id']}/artifacts")
    matches = [item for item in artifacts.get("artifacts", [])
               if item.get("name") == f"staging-release-{release_id}" and not item.get("expired")]
    if len(matches) != 1:
        raise ValueError("Expected exactly one unexpired Staging release artifact")
    artifact_meta = matches[0]
    archive = api(f"actions/artifacts/{artifact_meta['id']}/zip", raw=True)
    artifact_hash = hashlib.sha256(archive).hexdigest()
    if artifact_meta.get("digest") != "sha256:" + artifact_hash:
        raise ValueError("Staging release artifact ZIP digest mismatch")
    with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
        names = {item.filename for item in zipped.infolist() if not item.is_dir()}
        required = {"release.json", "staging-ai-runtime.tar.gz"}
        if not required <= names:
            raise ValueError("Staging AI runtime bundle is missing from release artifact")
        release = json.loads(zipped.read("release.json"))
        bundle = zipped.read("staging-ai-runtime.tar.gz")
    if release.get("releaseId") != release_id:
        raise ValueError("Release manifest ID mismatch")
    bundle_hash = hashlib.sha256(bundle).hexdigest()
    pin = {
        "repo": REPO,
        "ref": "refs/heads/staging",
        "sha": sha,
        "run_id": int(selected["id"]),
        "attempt": int(selected["run_attempt"]),
        "release_id": release_id,
        "artifact": {"id": int(artifact_meta["id"]), "hash": artifact_hash},
        "bundles": {"staging-ai-runtime": bundle_hash},
    }
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("candidate=" + json.dumps(pin, separators=(",", ":")), file=output)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write("## Discovered Staging AI candidate\n\n")
        summary.write("```json\n" + json.dumps(pin, indent=2) + "\n```\n")
    return pin


if __name__ == "__main__":
    try:
        discover()
    except Exception as error:
        raise SystemExit(f"Staging AI candidate discovery failed: {type(error).__name__}: {error}") from None
