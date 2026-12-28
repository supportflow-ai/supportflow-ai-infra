"""Verify that the exact Infra Staging workflow SHA is still the branch head."""
import json
import os
import urllib.request

from backend_release_gate import require_staging_branch_head


def main():
    infra_sha = os.environ.get("INFRA_SHA", "")
    token = os.environ.get("INFRA_REPO_TOKEN", "")
    if not token:
        raise SystemExit("INFRA_REPO_TOKEN is required")
    request = urllib.request.Request(
        "https://api.github.com/repos/supportflow-ai/supportflow-ai-infra/branches/staging",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        branch_sha = json.load(response).get("commit", {}).get("sha")
    try:
        require_staging_branch_head(infra_sha, branch_sha)
    except ValueError as error:
        raise SystemExit(str(error))
    print("Infra Staging branch head matches the validated workflow SHA.")


if __name__ == "__main__":
    main()
