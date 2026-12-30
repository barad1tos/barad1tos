from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from functools import cache
from pathlib import Path
from typing import Any

from allow_dependabot import Policy, eligible_pull_number

POLICY_PATH = Path(__file__).resolve().parents[1] / ".github" / "dependabot-policy.yml"
DEPLOY_WORKFLOW = ".github/workflows/deploy-worker.yml"
MERGE_WORKFLOW = ".github/workflows/dependabot-auto-merge.yml"
OLD_PIN = "a" * 40
NEW_PIN = "b" * 40
TESTED_PINS = {"actions/checkout@" + NEW_PIN}


def check_run(name: str, source: str, conclusion: str = "SUCCESS") -> dict[str, Any]:
    return {"name": name, "conclusion": conclusion, "checkSuite": {"app": {"slug": source}}}


def candidate() -> tuple[dict[str, Any], dict[str, Any]]:
    checks = [
        check_run("Verify Worker", "github-actions"),
        check_run("Deploy Worker", "github-actions", "SKIPPED"),
        check_run("GitGuardian Security Checks", "gitguardian"),
        check_run("Sourcery review", "sourcery-ai"),
        {"state": "SUCCESS"},
    ]
    rollup = {"state": "SUCCESS", "contexts": {"totalCount": len(checks), "nodes": checks}}
    pull = {
        "number": 123,
        "author": {"login": "dependabot"},
        "changedFiles": 2,
        "isCrossRepository": False,
        "isDraft": False,
        "baseRefOid": "main",
        "headRefOid": "tested",
        "mergeStateStatus": "CLEAN",
        "reviewDecision": None,
        "reviewRequests": {"totalCount": 0},
        "latestReviews": {"totalCount": 1, "nodes": [{"state": "COMMENTED"}]},
        "reviewThreads": {"totalCount": 1, "nodes": [{"isResolved": True}]},
        "commits": {"totalCount": 1, "nodes": [{"commit": {"oid": "tested", "statusCheckRollup": rollup}}]},
    }
    file = {
        "filename": DEPLOY_WORKFLOW,
        "status": "modified",
        "additions": 1,
        "deletions": 1,
        "patch": (
            "@@ -1 +1 @@\n"
            f"-      - uses: actions/checkout@{OLD_PIN} # v7.0.1\n"
            f"+      - uses: actions/checkout@{NEW_PIN} # v8.0.0"
        ),
    }
    response = {"data": {"repository": {"pullRequests": {"totalCount": 1, "nodes": [pull]}}}}
    comparison = {"ahead_by": 1, "behind_by": 0, "files": [file, {**file, "filename": MERGE_WORKFLOW}]}
    return response, comparison


@cache
def fixture_policy() -> Policy:
    return json.loads(subprocess.check_output(["yq", "-o=json", ".", str(POLICY_PATH)], text=True))


class DependabotPolicyTest(unittest.TestCase):
    def test_green_pinned_updates_across_workflows_include_major_versions(self) -> None:
        response, comparison = candidate()
        self.assertEqual(
            eligible_pull_number(response, comparison, fixture_policy(), "main", "tested", TESTED_PINS), 123
        )

    def test_blocks_ineligible_prs(self) -> None:
        _, original_comparison = candidate()
        pulls_path = ("data", "repository", "pullRequests")
        pull_path = (*pulls_path, "nodes", 0)
        commit_path = (*pull_path, "commits", "nodes", 0, "commit")
        rollup_path = (*commit_path, "statusCheckRollup")
        checks_path = (*rollup_path, "contexts", "nodes")
        file_path = ("files", 0)
        patch = original_comparison["files"][0]["patch"]
        response_cases = {
            "GraphQL errors": (("errors",), [{"message": "Partial response"}]),
            "multiple PRs": ((*pulls_path, "totalCount"), 2),
            "missing PR body": ((*pulls_path, "nodes"), []),
            "human author": ((*pull_path, "author"), {}),
            "missing author": ((*pull_path, "author"), None),
            "fork": ((*pull_path, "isCrossRepository"), True),
            "draft": ((*pull_path, "isDraft"), True),
            "updated head": ((*pull_path, "headRefOid"), "new"),
            "updated main": ((*pull_path, "baseRefOid"), "new"),
            "stale checks": ((*commit_path, "oid"), "old"),
            "extra commit": ((*pull_path, "commits", "totalCount"), 2),
            "merge conflict": ((*pull_path, "mergeStateStatus"), "DIRTY"),
            "requested review": ((*pull_path, "reviewRequests", "totalCount"), 1),
            "review decision": ((*pull_path, "reviewDecision"), "CHANGES_REQUESTED"),
            "requested changes": ((*pull_path, "latestReviews", "nodes", 0, "state"), "CHANGES_REQUESTED"),
            "open thread": ((*pull_path, "reviewThreads", "nodes", 0, "isResolved"), False),
            "incomplete reviews": ((*pull_path, "latestReviews", "totalCount"), 2),
            "incomplete threads": ((*pull_path, "reviewThreads", "totalCount"), 2),
            "missing rollup": (rollup_path, None),
            "pending CI": ((*rollup_path, "state"), "PENDING"),
            "incomplete checks": ((*rollup_path, "contexts", "totalCount"), 6),
            "skipped verification": ((*checks_path, 0, "conclusion"), "SKIPPED"),
            "failed deploy": ((*checks_path, 1, "conclusion"), "FAILURE"),
            "wrong skip source": ((*checks_path, 1, "checkSuite", "app", "slug"), "other"),
            "wrong check source": ((*checks_path, 2, "checkSuite", "app", "slug"), "other"),
            "missing review check": ((*checks_path, 3, "name"), "Other"),
            "neutral review check": ((*checks_path, 3, "conclusion"), "NEUTRAL"),
            "failed status": ((*checks_path, 4, "state"), "FAILURE"),
            "missing changed file": ((*pull_path, "changedFiles"), 3),
            "unknown skipped check with missing source": (
                (*checks_path, 1),
                {"name": "Unknown", "conclusion": "SKIPPED", "checkSuite": {"app": {"slug": None}}},
            ),
        }
        comparison_cases = {
            "behind main": (("behind_by",), 1),
            "no files": (("files",), []),
            "other file": ((*file_path, "filename"), "worker/widget.mjs"),
            "new workflow": ((*file_path, "status"), "added"),
            "missing patch": ((*file_path, "patch"), None),
            "incomplete pair": ((*file_path, "patch"), patch.split("\n+")[0]),
            "no removed pin": ((*file_path, "patch"), patch.replace("\n-", "\n+", 1)),
            "truncated patch": ((*file_path, "additions"), 2),
            "changed action": (
                (*file_path, "patch"),
                patch.replace("+      - uses: actions/", "+      - uses: other/"),
            ),
            "unpinned version": ((*file_path, "patch"), patch.replace(NEW_PIN, "v8")),
            "untested SHA despite another tested change": (
                ("files", 1, "patch"),
                patch.replace(NEW_PIN, "c" * 40),
            ),
            "version comment only": ((*file_path, "patch"), patch.replace(OLD_PIN, NEW_PIN)),
            "additional command": ((*file_path, "patch"), patch + "\n+      - run: echo unexpected"),
            "moved step": ((*file_path, "patch"), patch.replace("\n+", "\n       - run: echo existing\n+")),
        }
        for cases, is_response in ((response_cases, True), (comparison_cases, False)):
            for reason, (path, value) in cases.items():
                with self.subTest(reason=reason):
                    response, comparison = candidate()
                    payload = response if is_response else comparison
                    root_key, *nested_keys = path
                    assert isinstance(root_key, str)
                    if nested_keys:
                        target = payload[root_key]
                        for key in nested_keys[:-1]:
                            target = target[key]
                        target[nested_keys[-1]] = value
                    else:
                        payload[root_key] = value
                    self.assertIsNone(
                        eligible_pull_number(response, comparison, fixture_policy(), "main", "tested", TESTED_PINS)
                    )

    def test_rejects_untested_pins_in_each_workflow(self) -> None:
        for workflow in (DEPLOY_WORKFLOW, MERGE_WORKFLOW):
            with self.subTest(workflow=workflow):
                response, comparison = candidate()
                response["data"]["repository"]["pullRequests"]["nodes"][0]["changedFiles"] = 1
                comparison["files"] = [file for file in comparison["files"] if file["filename"] == workflow]
                self.assertIsNone(eligible_pull_number(response, comparison, fixture_policy(), "main", "tested", set()))

    def test_cli_emits_only_the_number_for_the_tested_sha(self) -> None:
        response, comparison = candidate()
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            inputs = (temp / "policy.json", temp / "comparison.json", temp / "tested.txt")
            inputs[0].write_text(json.dumps(fixture_policy()), encoding="utf-8")
            inputs[1].write_text(json.dumps(comparison), encoding="utf-8")
            inputs[2].write_text("\n".join(TESTED_PINS), encoding="utf-8")
            for sha, expected in (("tested", "123\n"), ("old", "")):
                with self.subTest(sha=sha):
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name("allow_dependabot.py")), *map(str, inputs)],
                        input=json.dumps(response),
                        env={**os.environ, "GITHUB_SHA": "main", "TESTED_SHA": sha},
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.stdout, expected)
                    self.assertEqual(result.stderr, "")

    def test_cli_reports_invalid_policy(self) -> None:
        response, comparison = candidate()
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            inputs = (temp / "policy.json", temp / "comparison.json", temp / "tested.txt")
            inputs[1].write_text(json.dumps(comparison), encoding="utf-8")
            inputs[2].write_text("\n".join(TESTED_PINS), encoding="utf-8")
            valid_policy = dict(fixture_policy().items())
            policies = [
                ("required_checks", {key: value for key, value in valid_policy.items() if key != "required_checks"}),
                ("required_checks", valid_policy | {"required_checks": {}}),
                ("allowed_skipped_checks", valid_policy | {"allowed_skipped_checks": {"Deploy Worker": None}}),
            ]
            for field, invalid_policy in policies:
                with self.subTest(field=field, policy=invalid_policy):
                    inputs[0].write_text(json.dumps(invalid_policy), encoding="utf-8")
                    result = subprocess.run(
                        [sys.executable, str(Path(__file__).with_name("allow_dependabot.py")), *map(str, inputs)],
                        input=json.dumps(response),
                        env={**os.environ, "GITHUB_SHA": "main", "TESTED_SHA": "tested"},
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(field, result.stderr)
                    self.assertEqual(result.stdout, "")
