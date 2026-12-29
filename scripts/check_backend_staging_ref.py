"""Verify that Backend Staging head and newest CI remain exact before SSM."""

import json
import os
import re
import urllib.error
import urllib.request

from backend_release_gate import require_staging_branch_head, wait_for_latest_backend_ci_run


REPOSITORY = "supportflow-ai/ai-it-service-desk"
BRANCH_URL = f"https://api.github.com/repos/{REPOSITORY}/branches/staging"
RUNS_URL = (
    f"https://api.github.com/repos/{REPOSITORY}/actions/workflows/ci.yml/runs"
    "?branch=staging&event=push&per_page=100"
)


def request_json(url, token):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise SystemExit(f"GitHub API request failed with HTTP {error.code}") from None
    except urllib.error.URLError:
        raise SystemExit("GitHub API request failed") from None


def main():
    source_sha = os.environ.get("SOURCE_SHA", "")
    token = os.environ.get("SOURCE_REPO_READ_TOKEN", "")
    if not re.fullmatch(r"[a-f0-9]{40}", source_sha):
        raise SystemExit("SOURCE_SHA must be a full lowercase commit SHA")
    if not token:
        raise SystemExit("SOURCE_REPO_READ_TOKEN is required")
    try:
        timeout_seconds = int(os.environ.get("CI_WAIT_TIMEOUT_SECONDS", "60"))
    except ValueError:
        raise SystemExit("CI_WAIT_TIMEOUT_SECONDS must be a positive integer") from None
    if timeout_seconds <= 0:
        raise SystemExit("CI_WAIT_TIMEOUT_SECONDS must be a positive integer")

    def current_branch_sha():
        return request_json(BRANCH_URL, token).get("commit", {}).get("sha")

    try:
        require_staging_branch_head(source_sha, current_branch_sha())

        def fetch_runs():
            payload = request_json(RUNS_URL, token)
            runs = payload.get("workflow_runs") if isinstance(payload, dict) else None
            if not isinstance(runs, list):
                raise SystemExit("GitHub workflow-runs API returned an invalid payload")
            return runs

        selected = wait_for_latest_backend_ci_run(
            fetch_runs, source_sha, timeout_seconds=timeout_seconds
        )
        require_staging_branch_head(source_sha, current_branch_sha())
    except (TimeoutError, ValueError) as error:
        raise SystemExit(str(error)) from None

    print(
        "Backend Staging head and newest CI run match "
        f"{source_sha[:12]} (run {selected['id']} attempt {selected['run_attempt']})."
    )


if __name__ == "__main__":
    main()
