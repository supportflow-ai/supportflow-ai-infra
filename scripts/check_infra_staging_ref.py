"""Verify that Infra Staging head and newest CI remain exact before SSM."""

import json
import os
import re
import urllib.error
import urllib.request

from backend_release_gate import require_staging_branch_head, wait_for_latest_infra_ci_run


REPOSITORY = "supportflow-ai/supportflow-ai-infra"
BRANCH_URL = f"https://api.github.com/repos/{REPOSITORY}/branches/staging"
RUNS_URL = (
    f"https://api.github.com/repos/{REPOSITORY}/actions/workflows/ci.yml/runs"
    "?branch=staging&event=push&per_page=100"
)


def request_json(url, tokens):
    permission_errors = []
    for token in tokens:
        if not token:
            continue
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
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                permission_errors.append(error.code)
                continue
            raise SystemExit(f"GitHub API request failed with HTTP {error.code}") from None
        except urllib.error.URLError:
            raise SystemExit("GitHub API request failed") from None
    if permission_errors:
        raise SystemExit("No configured read token can verify Infra Staging CI")
    raise SystemExit("A read token is required to verify Infra Staging CI")


def main():
    infra_sha = os.environ.get("INFRA_SHA", "")
    tokens = (
        os.environ.get("INFRA_REPO_TOKEN", ""),
        os.environ.get("SOURCE_REPO_READ_TOKEN", ""),
    )
    if not re.fullmatch(r"[a-f0-9]{40}", infra_sha):
        raise SystemExit("INFRA_SHA must be a full lowercase commit SHA")
    if not any(tokens):
        raise SystemExit("A read token is required")

    def current_branch_sha():
        return request_json(BRANCH_URL, tokens).get("commit", {}).get("sha")

    try:
        require_staging_branch_head(infra_sha, current_branch_sha())

        def fetch_runs():
            return request_json(RUNS_URL, tokens).get("workflow_runs", [])

        selected = wait_for_latest_infra_ci_run(fetch_runs, infra_sha)
        require_staging_branch_head(infra_sha, current_branch_sha())
    except (TimeoutError, ValueError) as error:
        raise SystemExit(str(error)) from None

    print(
        "Infra Staging head and newest CI run match "
        f"{infra_sha[:12]} (run {selected['id']} attempt {selected['run_attempt']})."
    )


if __name__ == "__main__":
    main()
