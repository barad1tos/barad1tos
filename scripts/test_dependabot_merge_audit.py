from __future__ import annotations

import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from dependabot_merge_audit import AuditError, main, read_verdict

REPO = "barad1tos/barad1tos"
RUN = 123
ATTEMPT = 2
BASE = "a" * 40
HEAD = "b" * 40
PREFIX = "Dependabot verdict v2 "
WORKFLOW = ".github/workflows/dependabot-auto-merge.yml"
VERIFY_RUN = 456
VERIFY_ATTEMPT = 1
SOURCE = f"{VERIFY_RUN} {VERIFY_ATTEMPT}"


def verification_run() -> dict:
    return {
        "id": VERIFY_RUN,
        "run_attempt": VERIFY_ATTEMPT,
        "path": ".github/workflows/deploy-worker.yml",
        "event": "pull_request",
        "head_sha": HEAD,
        "repository": {"full_name": REPO},
        "head_repository": {"full_name": REPO},
        "status": "completed",
        "conclusion": "success",
    }


def response() -> tuple[dict, dict, dict]:
    workflow = {"id": 5}
    repository = {"full_name": REPO}
    run = {
        "id": RUN,
        "workflow_id": workflow["id"],
        "path": WORKFLOW,
        "event": "workflow_run",
        "head_branch": "main",
        "head_sha": BASE,
        "repository": repository,
        "head_repository": repository,
        "status": "completed",
        "conclusion": "success",
        "run_attempt": ATTEMPT,
    }
    verdict = {"name": f"{PREFIX}eligible-42 {HEAD} {BASE} {SOURCE}", "conclusion": "success"}
    jobs = {"total_count": 1, "jobs": [{"name": "merge", "conclusion": "success", "steps": [verdict]}]}
    return workflow, run, jobs


class DependabotMergeAuditTest(unittest.TestCase):
    def test_reads_the_single_verdict_from_the_trusted_run_attempt(self) -> None:
        with patch("dependabot_merge_audit.github_object", side_effect=(*response(), verification_run())) as api:
            verdict = read_verdict(REPO, RUN, HEAD, BASE)

        self.assertEqual(
            verdict,
            {
                "run_id": RUN,
                "run_attempt": ATTEMPT,
                "base_sha": BASE,
                "head_sha": HEAD,
                "decision": "eligible",
                "pull_request": 42,
                "verification_run_id": VERIFY_RUN,
                "verification_attempt": VERIFY_ATTEMPT,
            },
        )
        api.assert_any_call(REPO, f"actions/runs/{RUN}/attempts/{ATTEMPT}/jobs?per_page=100")

    def test_binds_reported_shas_to_successful_run_metadata(self) -> None:
        with patch("dependabot_merge_audit.github_object", side_effect=(*response(), verification_run())):
            verdict = read_verdict(REPO, RUN, base_sha=BASE)
        assert verdict is not None
        self.assertEqual((verdict["head_sha"], verdict["base_sha"]), (HEAD, BASE))

        workflow, run, jobs = response()
        jobs["jobs"][0]["steps"][0]["name"] = f"{PREFIX}hold {HEAD} {'c' * 40} {SOURCE}"
        with (
            patch("dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())),
            self.assertRaisesRegex(ValueError, "Verdict does not match"),
        ):
            read_verdict(REPO, RUN)

    def test_reports_hold_without_a_pull_number(self) -> None:
        workflow, run, jobs = response()
        jobs["jobs"][0]["steps"][0]["name"] = f"{PREFIX}hold {HEAD} {BASE} {SOURCE}"

        with patch("dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())):
            verdict = read_verdict(REPO, RUN, HEAD, BASE)

        assert verdict is not None
        self.assertEqual(verdict["decision"], "hold")
        self.assertNotIn("pull_request", verdict)

    def test_rejects_untrusted_runs_and_stale_bases(self) -> None:
        for field, value in (
            ("id", RUN + 1),
            ("workflow_id", 6),
            ("path", ".github/workflows/other.yml"),
            ("event", "pull_request"),
            ("head_branch", "feature"),
            ("head_sha", "c" * 40),
            ("repository", {"full_name": "example/fork"}),
            ("head_repository", {"full_name": "example/fork"}),
            ("run_attempt", None),
            ("run_attempt", True),
            ("run_attempt", 0),
        ):
            with self.subTest(field=field):
                workflow, run, jobs = response()
                run[field] = value
                with (
                    patch(
                        "dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())
                    ) as api,
                    self.assertRaisesRegex(ValueError, "not the trusted workflow"),
                ):
                    read_verdict(REPO, RUN, HEAD, BASE)
                self.assertEqual(api.call_count, 2)

    def test_rejects_missing_ambiguous_or_mismatched_verdicts(self) -> None:
        for steps in (
            [],
            [{"name": f"{PREFIX}hold {BASE} {HEAD} {SOURCE}", "conclusion": "success"}],
            [{"name": f"{PREFIX}hold {'c' * 40} {BASE} {SOURCE}", "conclusion": "success"}],
            [{"name": f"{PREFIX}hold {HEAD} {BASE} {SOURCE}", "conclusion": "skipped"}],
            [{"name": f"{PREFIX}hold {HEAD} {BASE} {SOURCE}", "conclusion": "success"}] * 2,
        ):
            with self.subTest(steps=steps):
                workflow, run, jobs = response()
                jobs["jobs"][0]["steps"] = steps
                with (
                    patch(
                        "dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())
                    ),
                    self.assertRaises(ValueError),
                ):
                    read_verdict(REPO, RUN, HEAD, BASE)

    def test_rejects_truncated_job_lists(self) -> None:
        workflow, run, jobs = response()
        jobs["total_count"] = 2
        with (
            patch("dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())),
            self.assertRaisesRegex(ValueError, "jobs are incomplete"),
        ):
            read_verdict(REPO, RUN, HEAD, BASE)

    def test_rejects_invalid_input_before_calling_github(self) -> None:
        with patch("dependabot_merge_audit.github_object") as api, self.assertRaises(ValueError):
            read_verdict(REPO, RUN, "short-sha", BASE)
        api.assert_not_called()

    def test_reports_pending_and_failed_runs_separately(self) -> None:
        for changes, reason, retryable in (
            ({"status": "in_progress"}, "run_pending", True),
            ({"conclusion": "cancelled"}, "run_unsuccessful", False),
        ):
            with self.subTest(reason=reason):
                workflow, run, jobs = response()
                run.update(changes)
                with (
                    patch(
                        "dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs, verification_run())
                    ) as api,
                    self.assertRaises(AuditError) as failure,
                ):
                    read_verdict(REPO, RUN, HEAD, BASE)
                self.assertEqual(api.call_count, 2)
                self.assertEqual((failure.exception.kind, failure.exception.retryable), (reason, retryable))

    def test_cli_reports_safe_error_and_recovery_details(self) -> None:
        for response_body, raw_error, code, kind, retryable in (
            ("", "private details (HTTP 429)", 1, "rate_limited", True),
            ("", "private details (HTTP 403)", 1, "github_read_failed", False),
            ("HTTP/2 403\nx-ratelimit-remaining: 0\n\n", "private details (HTTP 403)", 1, "rate_limited", True),
            ("HTTP/2 403\n\n", "secondary rate limit private details (HTTP 403)", 1, "rate_limited", True),
            ("", "private details context deadline exceeded", 1, "github_timeout", True),
            ("", "private details (HTTP 502)", 1, "github_unavailable", True),
            ("private details", "", 0, "invalid_metadata", False),
        ):
            with self.subTest(kind=kind):
                with (
                    patch.object(sys, "argv", ["audit", REPO, str(RUN)]),
                    patch(
                        "dependabot_merge_audit.subprocess.run",
                        return_value=subprocess.CompletedProcess([], code, stdout=response_body, stderr=raw_error),
                    ),
                    self.assertRaises(SystemExit) as failure,
                ):
                    main()

                report = json.loads(str(failure.exception))
                self.assertEqual(report["error"], kind)
                self.assertIs(report["retryable"], retryable)
                self.assertEqual(report["run_id"], RUN)
                self.assertIn("next_step", report)
                self.assertNotIn("private details", str(failure.exception))

    def test_does_not_substitute_a_later_attempt_of_the_same_run(self) -> None:
        workflow, run, jobs = response()
        run["run_attempt"] = ATTEMPT + 1
        with (
            patch("dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs)) as api,
            self.assertRaises(AuditError) as failure,
        ):
            read_verdict(REPO, RUN, HEAD, BASE, ATTEMPT)
        self.assertEqual(failure.exception.kind, "attempt_mismatch")
        api.assert_called_with(REPO, f"actions/runs/{RUN}/attempts/{ATTEMPT}")

    def test_requires_the_head_from_verify_worker_even_without_cli_head(self) -> None:
        for field, value in (
            ("head_sha", "c" * 40),
            ("run_attempt", VERIFY_ATTEMPT + 1),
            ("conclusion", "failure"),
        ):
            with self.subTest(field=field):
                verification = verification_run()
                verification[field] = value
                with (
                    patch("dependabot_merge_audit.github_object", side_effect=(*response(), verification)) as api,
                    self.assertRaises(AuditError) as failure,
                ):
                    read_verdict(REPO, RUN, base_sha=BASE)
                self.assertEqual(failure.exception.kind, "untrusted_verification")
                api.assert_called_with(REPO, f"actions/runs/{VERIFY_RUN}/attempts/{VERIFY_ATTEMPT}")

    def test_rejects_missing_duplicate_or_failed_merge_jobs(self) -> None:
        for count, conclusion in ((0, "success"), (2, "success"), (1, "failure")):
            with self.subTest(count=count, conclusion=conclusion):
                workflow, run, jobs = response()
                jobs["total_count"] = count
                jobs["jobs"][0]["conclusion"] = conclusion
                jobs["jobs"] *= count
                with (
                    patch("dependabot_merge_audit.github_object", side_effect=(workflow, run, jobs)),
                    self.assertRaises(AuditError) as failure,
                ):
                    read_verdict(REPO, RUN, HEAD, BASE)
                self.assertEqual(failure.exception.kind, "missing_merge_job")

    def test_distinguishes_no_runs_from_broken_run_metadata(self) -> None:
        with patch(
            "dependabot_merge_audit.github_object", side_effect=({"id": 5}, {"total_count": 0, "workflow_runs": []})
        ):
            self.assertIsNone(read_verdict(REPO, None))
        for malformed in (
            {"total_count": 1, "workflow_runs": [{}]},
            {"total_count": 1, "workflow_runs": []},
        ):
            with self.subTest(malformed=malformed):
                with (
                    patch("dependabot_merge_audit.github_object", side_effect=({"id": 5}, malformed)),
                    self.assertRaises(AuditError) as failure,
                ):
                    read_verdict(REPO, None)
                self.assertEqual(failure.exception.kind, "invalid_metadata")

    def test_rejects_an_invalid_workflow_id_before_reading_runs(self) -> None:
        with (
            patch("dependabot_merge_audit.github_object", return_value={"id": None}) as api,
            self.assertRaises(AuditError) as failure,
        ):
            read_verdict(REPO, RUN, HEAD, BASE)
        self.assertEqual(failure.exception.kind, "invalid_metadata")
        api.assert_called_once()
