import unittest

from scripts.backend_release_gate import (
    backend_ci_runs_for_sha,
    completed_backend_ci_run,
    completed_infra_ci_run,
    infra_ci_runs_for_sha,
    require_latest_backend_ci_run,
    require_latest_infra_ci_run,
    require_backend_release_attempt,
    require_staging_branch_head,
    wait_for_latest_backend_ci_run,
)


def run(
    sha,
    *,
    event="push",
    branch="staging",
    status="completed",
    conclusion="success",
    created_at="2026-12-29T00:00:00Z",
    run_id=123,
    attempt=1,
):
    return {
        "path": ".github/workflows/ci.yml",
        "head_branch": branch,
        "event": event,
        "head_sha": sha,
        "status": status,
        "conclusion": conclusion,
        "created_at": created_at,
        "id": run_id,
        "run_attempt": attempt,
    }


class BackendReleaseGateTests(unittest.TestCase):
    def test_missing_or_pending_exact_ci_does_not_authorize_deployment(self):
        source_sha = "a" * 40
        self.assertEqual(backend_ci_runs_for_sha([], source_sha), [])
        self.assertIsNone(completed_backend_ci_run([], source_sha))
        pending = run(source_sha, status="in_progress", conclusion=None)
        self.assertEqual(backend_ci_runs_for_sha([pending], source_sha), [pending])
        self.assertIsNone(completed_backend_ci_run([pending], source_sha))

    def test_failed_or_skipped_latest_exact_ci_is_rejected(self):
        source_sha = "a" * 40
        for conclusion in ("failure", "skipped", "cancelled", None):
            with self.subTest(conclusion=conclusion):
                with self.assertRaisesRegex(ValueError, "Backend CI failed"):
                    completed_backend_ci_run(
                        [run(source_sha, conclusion=conclusion)], source_sha
                    )

    def test_only_exact_successful_staging_push_ci_is_accepted(self):
        source_sha = "a" * 40
        accepted = run(source_sha)
        self.assertEqual(completed_backend_ci_run([accepted], source_sha), accepted)
        self.assertEqual(
            completed_backend_ci_run(
                [
                    accepted,
                    run(source_sha, event="pull_request"),
                    run(source_sha, branch="dev"),
                ],
                source_sha,
            ),
            accepted,
        )

    def test_latest_selection_uses_created_at_then_run_id_before_status(self):
        source_sha = "a" * 40
        old_success = run(source_sha, run_id=100, created_at="2026-12-29T00:00:00Z")
        new_pending = run(
            source_sha, run_id=101, status="in_progress", conclusion=None,
            created_at="2026-12-29T00:00:00Z",
        )
        for ordered in ([old_success, new_pending], [new_pending, old_success]):
            with self.subTest(first_id=ordered[0]["id"]):
                self.assertIsNone(completed_backend_ci_run(ordered, source_sha))
                with self.assertRaisesRegex(ValueError, "latest Backend Staging CI run"):
                    require_latest_backend_ci_run(ordered, source_sha)

        new_success = dict(new_pending, status="completed", conclusion="success")
        for ordered in ([old_success, new_success], [new_success, old_success]):
            self.assertEqual(require_latest_backend_ci_run(ordered, source_sha), new_success)

    def test_latest_rerun_attempt_wins_for_same_run_id_and_timestamp(self):
        source_sha = "a" * 40
        old_attempt = run(source_sha, run_id=100, attempt=1)
        rerun_pending = run(
            source_sha, run_id=100, attempt=2, status="in_progress", conclusion=None
        )
        for ordered in ([old_attempt, rerun_pending], [rerun_pending, old_attempt]):
            self.assertIsNone(completed_backend_ci_run(ordered, source_sha))
        rerun_success = dict(rerun_pending, status="completed", conclusion="success")
        self.assertEqual(
            completed_backend_ci_run([old_attempt, rerun_success], source_sha),
            rerun_success,
        )

    def test_latest_pending_run_never_falls_back_to_an_older_success(self):
        source_sha = "a" * 40
        old_success = run(source_sha, run_id=10, created_at="2026-12-29T00:00:00Z")
        new_pending = run(
            source_sha, run_id=11, created_at="2026-12-29T00:01:00Z",
            status="queued", conclusion=None,
        )
        for ordered in ([old_success, new_pending], [new_pending, old_success]):
            self.assertIsNone(completed_backend_ci_run(ordered, source_sha))

    def test_wait_rechecks_a_run_that_arrives_after_an_older_success(self):
        source_sha = "a" * 40
        old_success = run(source_sha, run_id=10)
        new_pending = run(
            source_sha, run_id=11, status="in_progress", conclusion=None,
            created_at="2026-12-29T00:01:00Z",
        )
        new_success = dict(new_pending, status="completed", conclusion="success")
        snapshots = iter([
            [old_success],
            [old_success, new_pending],
            [old_success, new_pending],
            [old_success, new_success],
            [old_success, new_success],
        ])
        sleeps = []
        selected = wait_for_latest_backend_ci_run(
            lambda: next(snapshots),
            source_sha,
            max_attempts=3,
            interval_seconds=10,
            sleep_fn=sleeps.append,
        )
        self.assertEqual(selected, new_success)
        self.assertEqual(sleeps, [10, 10])

    def test_wait_accepts_equivalent_utc_timestamp_formats_across_snapshots(self):
        source_sha = "a" * 40
        first = run(source_sha, created_at="2026-12-29T00:00:00Z")
        confirmation = dict(first, created_at="2026-12-29T00:00:00+00:00")
        snapshots = iter([[first], [confirmation]])
        self.assertEqual(
            wait_for_latest_backend_ci_run(
                lambda: next(snapshots), source_sha, max_attempts=1
            ),
            confirmation,
        )

    def test_ci_wait_timeout_is_a_total_budget(self):
        source_sha = "a" * 40
        pending = run(source_sha, status="in_progress", conclusion=None)
        now = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        with self.assertRaises(TimeoutError):
            wait_for_latest_backend_ci_run(
                lambda: [pending],
                source_sha,
                timeout_seconds=25,
                interval_seconds=10,
                sleep_fn=sleep,
                monotonic_fn=lambda: now[0],
            )
        self.assertEqual(sleeps, [10, 10, 5])
        self.assertEqual(now[0], 25)

    def test_partial_rerun_is_rejected_and_full_rerun_attempt_is_consistent(self):
        source_sha = "a" * 40
        attempt_one = f"stg-be-{source_sha[:12]}-12345-a1"
        attempt_two = f"stg-be-{source_sha[:12]}-12345-a2"
        with self.assertRaisesRegex(ValueError, "Re-run all jobs"):
            require_backend_release_attempt(attempt_one, source_sha, 12345, 2)
        self.assertEqual(
            require_backend_release_attempt(attempt_two, source_sha, 12345, 2),
            attempt_two,
        )

    def test_wait_times_out_for_latest_pending_run_and_fails_missing_registration(self):
        source_sha = "a" * 40
        pending = run(source_sha, status="in_progress", conclusion=None)
        with self.assertRaises(TimeoutError):
            wait_for_latest_backend_ci_run(
                lambda: [pending], source_sha, max_attempts=2, sleep_fn=lambda _: None
            )
        with self.assertRaisesRegex(ValueError, "No Backend Staging push CI run registered"):
            wait_for_latest_backend_ci_run(
                lambda: [], source_sha, max_attempts=3, sleep_fn=lambda _: None
            )

    def test_latest_staging_sha_failure_is_fail_closed(self):
        source_sha = "a" * 40
        newer_sha = "b" * 40
        newer = run(newer_sha, run_id=124, created_at="2026-12-29T00:01:00Z")
        with self.assertRaisesRegex(ValueError, "Stale Backend Staging dispatch"):
            require_latest_backend_ci_run([run(source_sha), newer], source_sha)
        with self.assertRaisesRegex(ValueError, "Stale Backend Staging dispatch"):
            completed_backend_ci_run([run(source_sha), newer], source_sha)

    def test_ambiguous_duplicate_latest_record_and_missing_order_fields_fail_closed(self):
        source_sha = "a" * 40
        first = run(source_sha, run_id=100)
        conflicting = dict(first, status="in_progress", conclusion=None)
        with self.assertRaisesRegex(ValueError, "Ambiguous latest"):
            completed_backend_ci_run([first, conflicting], source_sha)
        missing_attempt = dict(first)
        missing_attempt.pop("run_attempt")
        with self.assertRaisesRegex(ValueError, "run_attempt"):
            completed_backend_ci_run([missing_attempt], source_sha)

    def test_infra_ci_uses_the_same_stable_latest_run_gate(self):
        infra_sha = "c" * 40
        pending = run(infra_sha, status="in_progress", conclusion=None, run_id=200)
        self.assertEqual(infra_ci_runs_for_sha([pending], infra_sha), [pending])
        self.assertIsNone(completed_infra_ci_run([pending], infra_sha))
        self.assertIsNone(
            completed_infra_ci_run(
                [run(infra_sha, event="workflow_dispatch")], infra_sha
            )
        )
        passed = run(infra_sha, run_id=201)
        self.assertEqual(completed_infra_ci_run([passed], infra_sha), passed)
        self.assertEqual(require_latest_infra_ci_run([passed], infra_sha), passed)
        with self.assertRaisesRegex(ValueError, "latest Infra Staging CI run"):
            require_latest_infra_ci_run([pending], infra_sha)
        for conclusion in ("failure", "skipped", "cancelled"):
            with self.subTest(conclusion=conclusion), self.assertRaisesRegex(
                ValueError, "Infra CI failed"
            ):
                completed_infra_ci_run(
                    [run(infra_sha, run_id=202, conclusion=conclusion)], infra_sha
                )

    def test_staging_branch_head_rejects_stale_dispatch(self):
        source_sha = "a" * 40
        with self.assertRaisesRegex(ValueError, "branch head is"):
            require_staging_branch_head(source_sha, "b" * 40)
        self.assertEqual(require_staging_branch_head(source_sha, source_sha), source_sha)


if __name__ == "__main__":
    unittest.main()
