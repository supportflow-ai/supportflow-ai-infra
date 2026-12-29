import unittest

from scripts.backend_release_gate import (
    backend_ci_runs_for_sha,
    completed_backend_ci_run,
    completed_infra_ci_run,
    infra_ci_runs_for_sha,
    require_latest_backend_ci_run,
    require_latest_infra_ci_run,
    require_staging_branch_head,
)


def run(sha, *, event="push", branch="staging", status="completed", conclusion="success", created_at="2026-12-29T00:00:00Z"):
    return {
        "path": ".github/workflows/ci.yml",
        "head_branch": branch,
        "event": event,
        "head_sha": sha,
        "status": status,
        "conclusion": conclusion,
        "created_at": created_at,
        "id": 123,
    }


class BackendReleaseGateTests(unittest.TestCase):
    def test_missing_or_pending_exact_ci_does_not_authorize_deployment(self):
        source_sha = "a" * 40
        self.assertEqual(backend_ci_runs_for_sha([], source_sha), [])
        self.assertIsNone(completed_backend_ci_run([], source_sha))
        pending = run(source_sha, status="in_progress", conclusion=None)
        self.assertEqual(backend_ci_runs_for_sha([pending], source_sha), [pending])
        self.assertIsNone(completed_backend_ci_run([pending], source_sha))

    def test_failed_or_skipped_exact_ci_is_rejected(self):
        source_sha = "a" * 40
        for conclusion in ("failure", "skipped"):
            with self.subTest(conclusion=conclusion):
                with self.assertRaisesRegex(ValueError, "Backend CI failed"):
                    completed_backend_ci_run(
                        [run(source_sha, conclusion=conclusion)], source_sha
                    )

    def test_only_exact_successful_staging_push_ci_is_accepted(self):
        source_sha = "a" * 40
        accepted = run(source_sha)
        self.assertEqual(completed_backend_ci_run([accepted], source_sha), accepted)
        self.assertIsNone(
            completed_backend_ci_run(
                [
                    run(source_sha, event="pull_request"),
                    run(source_sha, branch="dev"),
                    run("b" * 40),
                ],
                source_sha,
            )
        )

    def test_infra_ci_requires_exact_staging_push_and_success(self):
        infra_sha = "c" * 40
        pending = run(infra_sha, status="in_progress", conclusion=None)
        self.assertEqual(infra_ci_runs_for_sha([pending], infra_sha), [pending])
        self.assertIsNone(completed_infra_ci_run([pending], infra_sha))
        self.assertIsNone(
            completed_infra_ci_run(
                [run(infra_sha, event="workflow_dispatch")], infra_sha
            )
        )
        for conclusion in ("failure", "skipped"):
            with self.subTest(conclusion=conclusion):
                with self.assertRaisesRegex(ValueError, "Infra CI failed"):
                    completed_infra_ci_run(
                        [run(infra_sha, conclusion=conclusion)], infra_sha
                    )
        passed = run(infra_sha)
        self.assertEqual(completed_infra_ci_run([passed], infra_sha), passed)
        self.assertEqual(require_latest_infra_ci_run([passed], infra_sha), passed)
        with self.assertRaisesRegex(ValueError, "latest Infra Staging CI run"):
            require_latest_infra_ci_run(
                [run(infra_sha, status="in_progress", conclusion=None)], infra_sha
            )

    def test_staging_branch_head_rejects_stale_dispatch(self):
        source_sha = "a" * 40
        with self.assertRaisesRegex(ValueError, "branch head is"):
            require_staging_branch_head(source_sha, "b" * 40)
        self.assertEqual(require_staging_branch_head(source_sha, source_sha), source_sha)

    def test_newer_staging_sha_rejects_stale_dispatch(self):
        source_sha = "a" * 40
        newer_sha = "b" * 40
        with self.assertRaisesRegex(ValueError, "Stale Backend Staging dispatch"):
            require_latest_backend_ci_run(
                [
                    run(source_sha, created_at="2026-12-29T00:00:00Z"),
                    run(newer_sha, created_at="2026-12-29T00:01:00Z"),
                ],
                source_sha,
            )

    def test_latest_incomplete_or_failed_staging_ci_is_rejected(self):
        source_sha = "a" * 40
        for status, conclusion in (("in_progress", None), ("completed", "failure"), ("completed", "skipped")):
            with self.subTest(status=status, conclusion=conclusion):
                with self.assertRaisesRegex(ValueError, "latest Backend Staging CI run"):
                    require_latest_backend_ci_run(
                        [run(source_sha, status=status, conclusion=conclusion)],
                        source_sha,
                    )


if __name__ == "__main__":
    unittest.main()
