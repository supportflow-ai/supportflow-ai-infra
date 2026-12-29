"""Fail-closed CI and freshness checks for Backend Staging releases."""

from datetime import datetime, timezone
import re
import time


CI_PATH = ".github/workflows/ci.yml"
INFRA_CI_PATH = ".github/workflows/ci.yml"
PENDING_RUN_STATUSES = frozenset(("queued", "requested", "waiting", "pending", "in_progress"))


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


def _created_timestamp(run, label):
    created_at = run.get("created_at")
    if not isinstance(created_at, str) or not created_at:
        raise ValueError(f"{label} CI run is missing created_at")
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{label} CI run has invalid created_at") from error
    if created.tzinfo is None:
        raise ValueError(f"{label} CI run created_at must include a timezone")
    return created.astimezone(timezone.utc)


def _run_order_key(run, label):
    created = _created_timestamp(run, label)
    run_id = run.get("id")
    attempt = run.get("run_attempt")
    if type(run_id) is not int or run_id <= 0:
        raise ValueError(f"{label} CI run is missing a positive run ID")
    if type(attempt) is not int or attempt <= 0:
        raise ValueError(f"{label} CI run is missing a positive run_attempt")
    return created, run_id, attempt


def _latest_staging_ci_run(runs, workflow_path, label):
    matching = _staging_push_runs(runs, workflow_path)
    if not matching:
        return None

    keyed = [(_run_order_key(run, label), run) for run in matching]
    latest_key = max(key for key, _ in keyed)
    latest_records = [run for key, run in keyed if key == latest_key]
    snapshots = {
        (run.get("head_sha"), run.get("status"), run.get("conclusion"))
        for run in latest_records
    }
    if len(snapshots) != 1:
        raise ValueError(f"Ambiguous latest {label} CI run record")
    return latest_records[0]


def _completed_ci_run(runs, source_sha, workflow_path, label):
    latest = _latest_staging_ci_run(runs, workflow_path, label)
    if latest is None:
        return None
    if latest.get("head_sha") != source_sha:
        raise ValueError(
            f"Stale {label} Staging dispatch for {source_sha}; latest CI SHA is {latest.get('head_sha')}"
        )
    status = latest.get("status")
    if status in PENDING_RUN_STATUSES:
        return None
    if status != "completed":
        raise ValueError(f"Latest {label} Staging CI run has unsupported status {status or 'unknown'}")
    if latest.get("conclusion") != "success":
        raise ValueError(
            f"{label} CI failed for staging@{source_sha}: {latest.get('conclusion') or 'unknown'}"
        )
    return latest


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
    latest = _latest_staging_ci_run(runs, workflow_path, label)
    if latest is None:
        raise ValueError(f"No {label} Staging push CI run is available to establish freshness")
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


def require_backend_release_attempt(release_id, source_sha, run_id, run_attempt):
    if not isinstance(source_sha, str) or not re.fullmatch(r"[a-f0-9]{40}", source_sha):
        raise ValueError("Backend source SHA must be a full lowercase commit SHA")
    if (
        type(run_id) is not int
        or run_id <= 0
        or type(run_attempt) is not int
        or run_attempt <= 0
    ):
        raise ValueError("Workflow run ID and attempt must be positive integers")
    expected = f"stg-be-{source_sha[:12]}-{run_id}-a{run_attempt}"
    if release_id != expected:
        raise ValueError(
            "Partial rerun không an toàn vì bundle đã xác thực thuộc attempt khác; "
            "hãy chọn GitHub Actions ‘Re-run all jobs’ để dựng lại bundle và release ID."
        )
    return release_id


def _run_identity(run):
    return (
        _created_timestamp(run, "Staging"),
        run.get("id"),
        run.get("run_attempt"),
        run.get("head_sha"),
        run.get("status"),
        run.get("conclusion"),
    )


def wait_for_latest_ci_run(
    fetch_runs,
    source_sha,
    workflow_path,
    label,
    max_attempts=180,
    missing_run_limit=3,
    interval_seconds=10,
    sleep_fn=time.sleep,
    timeout_seconds=None,
    monotonic_fn=time.monotonic,
):
    if timeout_seconds is not None and (
        type(timeout_seconds) not in (int, float) or timeout_seconds <= 0
    ):
        raise ValueError("CI wait timeout must be a positive number of seconds")
    deadline = monotonic_fn() + timeout_seconds if timeout_seconds is not None else None
    missing_runs = 0
    for attempt in range(1, max_attempts + 1):
        if deadline is not None and monotonic_fn() >= deadline:
            break
        runs = fetch_runs()
        matching = _staging_push_runs(runs, workflow_path)
        if not matching:
            missing_runs += 1
            if missing_runs >= missing_run_limit:
                raise ValueError(f"No {label} Staging push CI run registered for the requested release")
        else:
            missing_runs = 0
            completed = _completed_ci_run(runs, source_sha, workflow_path, label)
            if completed is not None:
                if deadline is not None and monotonic_fn() >= deadline:
                    break
                confirmation = _completed_ci_run(
                    fetch_runs(), source_sha, workflow_path, label
                )
                if deadline is not None and monotonic_fn() > deadline:
                    break
                if confirmation is not None and _run_identity(confirmation) == _run_identity(completed):
                    return confirmation
        if attempt < max_attempts:
            delay = interval_seconds
            if deadline is not None:
                remaining = deadline - monotonic_fn()
                if remaining <= 0:
                    break
                delay = min(delay, remaining)
            sleep_fn(delay)
    raise TimeoutError(f"Timed out waiting for latest {label} Staging CI run for {source_sha}")


def wait_for_latest_backend_ci_run(fetch_runs, source_sha, **kwargs):
    return wait_for_latest_ci_run(fetch_runs, source_sha, CI_PATH, "Backend", **kwargs)


def wait_for_latest_infra_ci_run(fetch_runs, source_sha, **kwargs):
    return wait_for_latest_ci_run(fetch_runs, source_sha, INFRA_CI_PATH, "Infra", **kwargs)
