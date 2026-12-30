import unittest

from tools.retry_hosted_runner import allocation_failure, eligible_run, retry_if_eligible


class HostedRunnerRetryTests(unittest.TestCase):
    def setUp(self):
        self.run = {"name": "Tests", "event": "push", "head_branch": "main", "status": "completed",
                    "conclusion": "failure", "run_attempt": 1, "head_repository": {"full_name": "owner/repo"}}
        self.job = {"id": 123, "check_run_url": "https://api.github.com/repos/owner/repo/check-runs/456",
                    "conclusion": "cancelled", "runner_name": "", "steps": []}
        self.annotation = {"annotation_level": "failure",
                           "message": "The job was not acquired by Runner of type hosted even after multiple attempts"}

    def test_only_first_main_push_can_be_retried(self):
        self.assertTrue(eligible_run(self.run, "owner/repo"))
        for field, value in (("event", "pull_request"), ("head_branch", "feature"), ("name", "Other"),
                             ("status", "in_progress"), ("conclusion", "cancelled"), ("run_attempt", 2),
                             ("head_repository", {"full_name": "fork/repo"})):
            with self.subTest(field=field):
                self.assertFalse(eligible_run({**self.run, field: value}, "owner/repo"))

    def test_only_unassigned_jobs_with_exact_failure_are_eligible(self):
        self.assertTrue(allocation_failure(self.job, [self.annotation]))
        for job, annotations in (({**self.job, "runner_name": "runner"}, [self.annotation]),
                                 ({**self.job, "steps": [{"name": "test"}]}, [self.annotation]),
                                 ({**self.job, "conclusion": "failure"}, [self.annotation]),
                                 (self.job, []), (self.job, [{**self.annotation, "message": "Test failed"}])):
            self.assertFalse(allocation_failure(job, annotations))

    def test_retry_requires_all_failures_to_be_allocation_failures(self):
        calls = []

        def api(path, *, paginate=False, post=False):
            calls.append((path, post))
            if post:
                return None
            if path.endswith("/actions/runs/42"):
                return self.run
            if "/jobs?" in path:
                return [{"jobs": [{"conclusion": "success"}, self.job]}]
            if "/annotations?" in path:
                return [[self.annotation]]
            self.fail(path)

        self.assertTrue(retry_if_eligible("owner/repo", "42", api))
        self.assertEqual([path for path, post in calls if post],
                         ["repos/owner/repo/actions/runs/42/rerun-failed-jobs"])
        self.assertIn(("repos/owner/repo/check-runs/456/annotations?per_page=100", False), calls)
        self.job["runner_name"] = "runner"
        calls.clear()
        self.assertFalse(retry_if_eligible("owner/repo", "42", api))
        self.assertFalse(any(post for _, post in calls))

    def test_rejects_check_urls_outside_the_repository(self):
        for url in (None, "https://api.github.com/repos/other/repo/check-runs/456",
                    "https://example.com/repos/owner/repo/check-runs/456"):
            self.job["check_run_url"] = url

            def api(path, **kwargs):
                self.assertFalse(kwargs.get("post"))
                return [{"jobs": [self.job]}] if "/jobs?" in path else self.run

            self.assertFalse(retry_if_eligible("owner/repo", "42", api))

    def test_rechecks_attempt_before_posting(self):
        reads = 0

        def api(path, *, paginate=False, post=False):
            nonlocal reads
            self.assertFalse(post)
            if path.endswith("/actions/runs/42"):
                reads += 1
                return {**self.run, "run_attempt": reads}
            if "/jobs?" in path:
                return [{"jobs": [self.job]}]
            return [[self.annotation]]

        self.assertFalse(retry_if_eligible("owner/repo", "42", api))

    def test_rejects_invalid_identifiers(self):
        for repo, run_id in (("owner/repo;command", "42"), ("owner/repo", "../42")):
            with self.assertRaises(ValueError):
                retry_if_eligible(repo, run_id, lambda *_: self.fail("unexpected API call"))
