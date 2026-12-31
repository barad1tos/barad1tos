"""Test the release checks without GitHub or Terraform credentials."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

from lastfm_merge import contains_merge
from lastfm_terraform_log import format_event

SCRIPTS = Path(__file__).parent
SHA = "a" * 40
PRIVATE = "terraform-private-example"


class LastfmMergeTests(unittest.TestCase):
    def test_requires_a_merged_pull_on_the_exact_branch_and_sha(self) -> None:
        pull = {
            "merged_at": "2026-12-29T12:00:00Z",
            "base": {"ref": "main"},
            "merge_commit_sha": SHA,
        }
        for change in (
            {"merged_at": None},
            {"base": {"ref": "dev"}},
            {"merge_commit_sha": SHA[:-1]},
            {"merge_commit_sha": "b" * 40},
        ):
            with self.subTest(change=change):
                self.assertFalse(contains_merge([[pull | change]], "main", SHA))
        self.assertFalse(contains_merge([[]], "main", SHA))
        self.assertTrue(contains_merge([[], [pull]], "main", SHA))

    def test_conditions_must_match_one_pull_request(self) -> None:
        matching_pull = {
            "merged_at": "2026-12-29T12:00:00Z",
            "base": {"ref": "main"},
            "merge_commit_sha": SHA,
        }
        wrong_sha = matching_pull | {"merge_commit_sha": "b" * 40}
        wrong_branch = matching_pull | {"base": {"ref": "dev"}}
        pages = [[wrong_sha], [wrong_branch]]
        self.assertFalse(contains_merge(pages, "main", SHA))
        self.assertTrue(contains_merge([*pages, [matching_pull]], "main", SHA))

    def test_cli_prints_only_the_verdict(self) -> None:
        command = [sys.executable, str(SCRIPTS / "lastfm_merge.py"), "main", SHA]
        pull = {
            "merged_at": "2026-12-29T12:00:00Z",
            "base": {"ref": "main"},
            "merge_commit_sha": SHA,
        }
        for payload, expected in (([[], [pull]], "true\n"), ([[]], "false\n")):
            with self.subTest(expected=expected):
                result = subprocess.run(
                    command,
                    check=False,
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                )
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr), (0, expected, "")
                )

    def test_malformed_merge_responses_fail_without_echoing_the_payload(self) -> None:
        command = [sys.executable, str(SCRIPTS / "lastfm_merge.py"), "main", SHA]
        pull = {
            "merged_at": "2026-12-29T12:00:00Z",
            "merge_commit_sha": SHA,
            "title": PRIVATE,
        }
        matching_pull = pull | {"base": {"ref": "main"}}
        malformed = (
            PRIVATE,
            json.dumps([[pull]]),
            json.dumps([[pull | {"base": None}]]),
            json.dumps([[pull], [matching_pull]]),
            json.dumps([[matching_pull], [pull]]),
            json.dumps([[pull | {"base": {"ref": "main"}, "bad_value": float("nan")}]]),
        )
        for payload in malformed:
            result = subprocess.run(
                command, check=False, input=payload, text=True, capture_output=True
            )
            with self.subTest(payload=payload):
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertEqual(
                    result.stderr, "::error::Invalid GitHub pull request response.\n"
                )


class LastfmTerraformLogTests(unittest.TestCase):
    def test_ignores_events_that_have_no_public_summary(self) -> None:
        self.assertIsNone(format_event({"type": "planned_change", "@message": PRIVATE}))

    def test_formats_only_integer_change_counts(self) -> None:
        event = {
            "type": "change_summary",
            "changes": {"add": 2, "change": 1, "remove": 3, "summary": PRIVATE},
        }
        self.assertEqual(
            format_event(event), ("2 to add, 1 to change, 3 to remove.", False)
        )
        for invalid in (True, "0", 0.5, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                format_event(
                    event | {"changes": {"add": invalid, "change": 0, "remove": 0}}
                )

    def test_diagnostics_redact_provider_details_and_fail_the_step(self) -> None:
        for severity in ("warning", "error"):
            diagnostic = {"severity": severity, "summary": PRIVATE, "detail": PRIVATE}
            event = {
                "type": "diagnostic",
                "diagnostic": diagnostic,
                "@message": PRIVATE,
            }
            result = self.run_filter(json.dumps(event))
            with self.subTest(severity=severity):
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertEqual(
                    result.stderr,
                    f"::error::Terraform {severity}. Inspect the command locally.\n",
                )

    def test_bad_streams_fail_without_echoing_input(self) -> None:
        for raw in (
            PRIVATE,
            "null",
            '{"type":"version","not_json":NaN}',
            '{"type":"change_summary","changes":{}}',
        ):
            result = self.run_filter(raw)
            with self.subTest(raw=raw):
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertEqual(
                    result.stderr, "::error::Invalid Terraform log stream.\n"
                )

    def test_pipeline_keeps_terraform_detailed_exit_codes(self) -> None:
        events = (
            {"type": "planned_change", "@message": PRIVATE},
            {"type": "change_summary", "changes": {"add": 0, "change": 0, "remove": 0}},
        )
        for plan_status in (0, 1, 2):
            result = self.run_pipeline(events, plan_status)
            with self.subTest(plan_status=plan_status):
                self.assertEqual(result.returncode, plan_status)
                self.assertEqual(result.stdout, "0 to add, 0 to change, 0 to remove.\n")
                self.assertEqual(result.stderr, "")

    def test_summary_cannot_clear_a_terraform_diagnostic(self) -> None:
        summary = {
            "type": "change_summary",
            "changes": {"add": 2, "change": 1, "remove": 3},
        }
        for severity in ("warning", "error"):
            diagnostic = {
                "type": "diagnostic",
                "diagnostic": {"severity": severity, "detail": PRIVATE},
            }
            result = self.run_pipeline((diagnostic, summary), 2)
            with self.subTest(severity=severity):
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "2 to add, 1 to change, 3 to remove.\n")
                self.assertEqual(
                    result.stderr,
                    f"::error::Terraform {severity}. Inspect the command locally.\n",
                )

    @staticmethod
    def run_pipeline(
        events: tuple[object, ...], plan_status: int
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "bash",
                "-o",
                "pipefail",
                "-c",
                '(cat; exit "$1") | "$2" "$3"',
                "test-pipeline",
                str(plan_status),
                sys.executable,
                str(SCRIPTS / "lastfm_terraform_log.py"),
            ],
            check=False,
            input="\n".join(map(json.dumps, events)),
            text=True,
            capture_output=True,
        )

    @staticmethod
    def run_filter(raw: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "lastfm_terraform_log.py")],
            check=False,
            input=raw,
            text=True,
            capture_output=True,
        )
