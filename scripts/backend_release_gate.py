"""Fail-closed CI and freshness checks for Backend Staging releases."""

CI_PATH = ".github/workflows/ci.yml"
INFRA_CI_PATH = ".github/workflows/ci.yml"


def _staging_push_runs(runs, workflow_path=CI_PATH):
    return [
        run for run in runs
        if run.get("path") == workflow_path
        and run.get("head_branch") == "staging"
        and run.get("event") == "push"
    ]


def backend_ci_runs_for_sha(runs, source_sha):
    return [
        run for run in _staging_push_runs(runs, CI_PATH)
        if run.get("head_sha") == source_sha
    ]


def infra_ci_runs_for_sha(runs, source_sha):
    return [
        run for run in _staging_push_runs(runs, INFRA_CI_PATH)
        if run.get("head_sha") == source_sha
    ]


def _completed_ci_run(runs, source_sha, workflow_path, label):
    matching = [
        run for run in _staging_push_runs(runs, workflow_path)
        if run.get("head_sha") == source_sha and run.get("status") == "completed"
    ]
    if not matching:
        return None
    run = max(matching, key=lambda item: item.get("created_at", ""))
    if run.get("conclusion") != "success":
        raise ValueError(
            f"{label} CI failed for staging@{source_sha}: {run.get('conclusion') or 'unknown'}"
        )
    return run


def completed_backend_ci_run(runs, source_sha):
    return _completed_ci_run(runs, source_sha, CI_PATH, "Backend")


def completed_infra_ci_run(runs, source_sha):
    return _completed_ci_run(runs, source_sha, INFRA_CI_PATH, "Infra")


def require_staging_branch_head(source_sha, branch_sha):
    if branch_sha != source_sha:
        raise ValueError(
            f"Stale Backend Staging dispatch for {source_sha}; branch head is {branch_sha or 'unavailable'}"
        )
    return branch_sha


def _require_latest_ci_run(runs, source_sha, workflow_path, label):
    matching = _staging_push_runs(runs, workflow_path)
    if not matching:
        raise ValueError(f"No {label} Staging push CI run is available to establish freshness")
    latest = max(matching, key=lambda item: item.get("created_at", ""))
    if latest.get("head_sha") != source_sha:
        raise ValueError(
            f"Stale {label} Staging dispatch for {source_sha}; latest CI SHA is {latest.get('head_sha')}"
        )
    if latest.get("status") != "completed" or latest.get("conclusion") != "success":
        raise ValueError(f"The latest {label} Staging CI run is not completed successfully")
    return latest


def require_latest_backend_ci_run(runs, source_sha):
    return _require_latest_ci_run(runs, source_sha, CI_PATH, "Backend")


def require_latest_infra_ci_run(runs, source_sha):
    return _require_latest_ci_run(runs, source_sha, INFRA_CI_PATH, "Infra")
