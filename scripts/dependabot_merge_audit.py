"""Read a Dependabot verdict already published by the profile's GitHub CI."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any, TypedDict

WORKFLOW = ".github/workflows/dependabot-auto-merge.yml"
PREFIX = "Dependabot verdict v1 "
SHA = re.compile(r"[0-9a-f]{40}")


REPOSITORY = re.compile(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+")
HTTP_STATUS = re.compile(r"\(HTTP ([0-9]{3})\)")


class VerdictFields(TypedDict):
    run_id: int
    run_attempt: int
    head_sha: str
    base_sha: str
    decision: str


class Verdict(VerdictFields, total=False):
    pull_request: int


@dataclass
class AuditError(ValueError):
    kind: str
    message: str
    next_step: str
    retryable: bool = False

    def __str__(self) -> str:
        return self.message


def github_object(repository: str, endpoint: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            ["gh", "api", f"repos/{repository}/{endpoint}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except subprocess.TimeoutExpired as exc:
        raise AuditError(
            "github_timeout", f"GitHub timed out reading {endpoint}", "Retry the read later", retryable=True
        ) from exc
    except OSError as exc:
        raise AuditError(
            "github_cli_unavailable", "Could not start GitHub CLI", "Check that gh is installed and executable"
        ) from exc

    if result.returncode:
        status = HTTP_STATUS.search(result.stderr)
        code = int(status[1]) if status else None
        if code == 429:
            raise AuditError(
                "rate_limited", f"GitHub rate-limited {endpoint}", "Retry after the limit resets", retryable=True
            )
        if code is not None and code >= 500:
            raise AuditError(
                "github_unavailable",
                f"GitHub returned HTTP {code} for {endpoint}",
                "Retry the read later",
                retryable=True,
            )
        raise AuditError(
            "github_read_failed",
            f"Could not read {endpoint}",
            "Check the repository, run ID, and GitHub Actions read access",
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise AuditError(
            "invalid_metadata", f"Invalid JSON for {endpoint}", "Inspect the source run in GitHub"
        ) from exc
    if not isinstance(payload, dict):
        raise AuditError("invalid_metadata", f"Unexpected response for {endpoint}", "Inspect the source run in GitHub")
    return payload


def trusted_run(
    workflow: dict[str, Any],
    run: dict[str, Any],
    repository: str,
    run_id: int,
    base_sha: str | None,
) -> tuple[int, str]:
    try:
        attempt = run["run_attempt"]
        run_base = run["head_sha"]
        if (
            run["id"] != run_id
            or run["workflow_id"] != workflow["id"]
            or run["path"] != WORKFLOW
            or run["event"] != "workflow_run"
            or run["head_branch"] != "main"
            or not SHA.fullmatch(run_base)
            or (base_sha is not None and run_base != base_sha)
            or run["repository"]["full_name"] != repository
            or run["head_repository"]["full_name"] != repository
            or type(attempt) is not int
            or attempt < 1
        ):
            raise AuditError(
                "untrusted_run",
                "Run is not the trusted workflow for the requested base SHA",
                "Select a Dependabot merge workflow run on the requested main commit",
            )
        if run["status"] != "completed":
            raise AuditError(
                "run_pending", "The trusted run is still in progress", "Retry after completion", retryable=True
            )
        if run["conclusion"] != "success":
            raise AuditError(
                "run_unsuccessful", "The trusted run did not succeed", "Inspect the run or select a successful one"
            )
    except (KeyError, TypeError) as exc:
        raise AuditError(
            "invalid_metadata", "Incomplete workflow run metadata", "Inspect the source run in GitHub"
        ) from exc
    return attempt, run_base


def verdict_from_jobs(
    page: dict[str, Any],
    run_id: int,
    attempt: int,
    run_base: str,
    head_sha: str | None,
) -> Verdict:
    try:
        jobs = page["jobs"]
        if page["total_count"] != len(jobs):
            raise AuditError("incomplete_jobs", "Workflow jobs are incomplete", "Inspect the source run in GitHub")
        merge_jobs = [job for job in jobs if job["name"] == "merge"]
        if len(merge_jobs) != 1 or merge_jobs[0]["conclusion"] != "success":
            raise AuditError(
                "missing_merge_job", "Trusted merge job was not observed", "Select a run with a successful merge job"
            )
        verdicts = [step for step in merge_jobs[0]["steps"] if step["name"].startswith(PREFIX)]
        if len(verdicts) != 1 or verdicts[0]["conclusion"] != "success":
            raise AuditError(
                "missing_verdict",
                "A single successful verdict was not observed",
                "Select a run that published one verdict",
            )
        match = re.fullmatch(
            r"(hold|eligible-([1-9][0-9]*)) ([0-9a-f]{40}) ([0-9a-f]{40})", verdicts[0]["name"].removeprefix(PREFIX)
        )
        if match is None or match[4] != run_base or (head_sha is not None and match[3] != head_sha):
            raise AuditError(
                "sha_mismatch",
                "Verdict does not match the requested head and base SHAs",
                "Check both SHAs against the run",
            )
    except (KeyError, TypeError, AttributeError) as exc:
        raise AuditError(
            "invalid_metadata", "Incomplete workflow job metadata", "Inspect the source run in GitHub"
        ) from exc

    verdict: Verdict = {
        "run_id": run_id,
        "run_attempt": attempt,
        "head_sha": match[3],
        "base_sha": match[4],
        "decision": "eligible" if match[2] else "hold",
    }
    if match[2]:
        verdict["pull_request"] = int(match[2])
    return verdict


def read_verdict(repository: str, run_id: int, head_sha: str | None = None, base_sha: str | None = None) -> Verdict:
    if (
        not REPOSITORY.fullmatch(repository)
        or run_id < 1
        or any(sha is not None and not SHA.fullmatch(sha) for sha in (head_sha, base_sha))
    ):
        raise AuditError(
            "invalid_input",
            "Invalid repository, run ID, or SHA",
            "Provide owner/repo, a positive run ID, and full SHAs",
        )

    workflow = github_object(repository, f"actions/workflows/{WORKFLOW.rsplit('/', 1)[1]}")
    run = github_object(repository, f"actions/runs/{run_id}")
    attempt, run_base = trusted_run(workflow, run, repository, run_id, base_sha)
    page = github_object(repository, f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    return verdict_from_jobs(page, run_id, attempt, run_base, head_sha)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("run_id", type=int)
    parser.add_argument("--head-sha")
    parser.add_argument("--base-sha")
    args = parser.parse_args()
    try:
        verdict = read_verdict(args.repository, args.run_id, args.head_sha, args.base_sha)
    except AuditError as exc:
        error = {
            "error": exc.kind,
            "retryable": exc.retryable,
            "run_id": args.run_id,
            "repository": args.repository if REPOSITORY.fullmatch(args.repository) else None,
            "message": str(exc),
            "next_step": exc.next_step,
        }
        raise SystemExit(json.dumps(error)) from exc
    print(json.dumps(verdict))


if __name__ == "__main__":
    main()
