"""Wait for the newest exact Staging push CI run without accepting an older success."""

import json
import os
import urllib.error
import urllib.request

from backend_release_gate import (
    wait_for_latest_backend_ci_run,
    wait_for_latest_infra_ci_run,
)


REPOSITORIES = {
    "supportflow-ai/ai-it-service-desk": wait_for_latest_backend_ci_run,
    "supportflow-ai/supportflow-ai-infra": wait_for_latest_infra_ci_run,
}


def main():
    repo = os.environ.get("CI_REPOSITORY", "")
    source_sha = os.environ.get("CI_SOURCE_SHA", "")
    token = os.environ.get("CI_TOKEN", "")
    wait_for_latest = REPOSITORIES.get(repo)
    if wait_for_latest is None:
        raise SystemExit("Unsupported Staging CI repository")
    if not token:
        raise SystemExit("CI_TOKEN is required")

    url = (
        f"https://api.github.com/repos/{repo}/actions/workflows/ci.yml/runs"
        "?branch=staging&event=push&per_page=100"
    )

    def fetch_runs():
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + token,
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response).get("workflow_runs", [])
        except urllib.error.HTTPError as error:
            raise SystemExit(f"GitHub workflow-runs API returned HTTP {error.code}") from None

    try:
        selected = wait_for_latest(fetch_runs, source_sha)
    except (TimeoutError, ValueError) as error:
        raise SystemExit(str(error)) from None
    print(
        f"Latest Staging CI passed for {repo}@{source_sha}: "
        f"run {selected['id']} attempt {selected['run_attempt']}"
    )


if __name__ == "__main__":
    main()
