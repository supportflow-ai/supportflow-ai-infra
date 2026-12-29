"""Verify that an exact Backend source SHA is still the Staging branch head."""
import json
import os
import urllib.request

from backend_release_gate import require_staging_branch_head


def main():
    source_sha = os.environ.get("SOURCE_SHA", "")
    token = os.environ.get("SOURCE_REPO_READ_TOKEN", "")
    if not token:
        raise SystemExit("SOURCE_REPO_READ_TOKEN is required")
    request = urllib.request.Request(
        "https://api.github.com/repos/supportflow-ai/ai-it-service-desk/branches/staging",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + token,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        branch_sha = json.load(response).get("commit", {}).get("sha")
    try:
        require_staging_branch_head(source_sha, branch_sha)
    except ValueError as error:
        raise SystemExit(str(error))
    print("Backend Staging branch head matches the validated source SHA.")


if __name__ == "__main__":
    main()
