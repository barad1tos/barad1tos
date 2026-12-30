"""Select the Dependabot PR eligible to merge at a tested head."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, TypedDict

# GitHub response fragments are JSON with heterogeneous values.
GitHubObject = dict[str, Any]

PIN = re.compile(
    r"([+-])( +(?:- )?uses: )([\w.-]+/[\w.-]+)@([0-9a-f]{40}) # v\d+\.\d+\.\d+",
    re.ASCII,
)


class Policy(TypedDict):
    workflows: list[str]
    required_checks: dict[str, str]
    allowed_skipped_checks: dict[str, str]


def checks_passed(rollup: GitHubObject | None, policy: Policy) -> bool:
    if rollup is None or rollup["state"] != "SUCCESS":
        return False
    contexts = rollup["contexts"]
    if contexts["totalCount"] != len(contexts["nodes"]):
        return False

    missing = policy["required_checks"].copy()
    for check in contexts["nodes"]:
        if "state" in check:
            if check["state"] != "SUCCESS":
                return False
            continue

        name = check["name"]
        source = check["checkSuite"]["app"]["slug"]
        if check["conclusion"] == "SKIPPED" and policy["allowed_skipped_checks"].get(name) == source:
            continue
        if check["conclusion"] != "SUCCESS":
            return False
        if missing.get(name) == source:
            del missing[name]
    return not missing


def verified_pin_replacements(file: GitHubObject, workflows: list[str], tested_pins: set[str]) -> bool:
    if file["status"] != "modified" or file["filename"] not in workflows:
        return False
    patch = file.get("patch")
    if not isinstance(patch, str):
        return False
    pair_count = file["additions"]
    edits = [line for line in patch.split("\n") if line.startswith(("+", "-"))]
    if not pair_count or pair_count != file["deletions"] or len(edits) != 2 * pair_count:
        return False

    # Keep context lines in the comparison so a removed step can't move to a different slot.
    lines = iter(patch.split("\n"))
    for line in lines:
        if not line.startswith("-"):
            continue
        old = PIN.fullmatch(line)
        new = PIN.fullmatch(next(lines, ""))
        if old is None or new is None or new[1] != "+":
            return False
        if old.group(2, 3) != new.group(2, 3) or old[4] == new[4] or f"{new[3]}@{new[4]}" not in tested_pins:
            return False
    return True


def eligible_pull_number(
    response: GitHubObject,
    comparison: GitHubObject,
    policy: Policy,
    base_sha: str,
    tested_sha: str,
    tested_pins: set[str],
) -> int | None:
    if response.get("errors"):
        return None

    try:
        pulls = response["data"]["repository"]["pullRequests"]
        if pulls["totalCount"] != 1 or len(pulls["nodes"]) != 1:
            return None

        pull = pulls["nodes"][0]
        commits = pull["commits"]
        if commits["totalCount"] != 1 or len(commits["nodes"]) != 1:
            return None
        commit = commits["nodes"][0]["commit"]
        reviews = pull["latestReviews"]
        threads = pull["reviewThreads"]
        files = comparison["files"]
        number = pull["number"]

        if (
            type(number) is int
            and number > 0
            and pull["author"]["login"] == "dependabot"
            and pull["isCrossRepository"] is False
            and pull["isDraft"] is False
            and pull["baseRefOid"] == base_sha
            and pull["headRefOid"] == commit["oid"] == tested_sha
            and comparison["ahead_by"] == 1
            and comparison["behind_by"] == 0
            and pull["mergeStateStatus"] == "CLEAN"
            and pull["reviewDecision"] != "CHANGES_REQUESTED"
            and pull["reviewRequests"]["totalCount"] == 0
            and reviews["totalCount"] == len(reviews["nodes"])
            and all(review["state"] != "CHANGES_REQUESTED" for review in reviews["nodes"])
            and threads["totalCount"] == len(threads["nodes"])
            and all(thread["isResolved"] is True for thread in threads["nodes"])
            and checks_passed(commit["statusCheckRollup"], policy)
            and 0 < len(files) == pull["changedFiles"]
            and all(verified_pin_replacements(file, policy["workflows"], tested_pins) for file in files)
        ):
            return number
    except (KeyError, TypeError):
        # Missing and null API data cannot establish that the PR passed policy.
        return None
    return None


def main() -> None:
    policy_path, comparison_path, tested_pins_path = map(Path, sys.argv[1:])
    number = eligible_pull_number(
        json.load(sys.stdin),
        json.loads(comparison_path.read_text(encoding="utf-8")),
        json.loads(policy_path.read_text(encoding="utf-8")),
        os.environ["GITHUB_SHA"],
        os.environ["TESTED_SHA"],
        set(tested_pins_path.read_text(encoding="utf-8").splitlines()),
    )
    if number is not None:
        print(number)


if __name__ == "__main__":
    main()
