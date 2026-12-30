"""Read a Dependabot verdict already published by the profile's GitHub CI."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import dataclass
from typing import Any, TypedDict

WORKFLOW = ".github/workflows/dependabot-auto-merge.yml"
VERIFY_WORKFLOW = ".github/workflows/deploy-worker.yml"
PREFIX = "Dependabot verdict v2 "
SHA = re.compile(r"[0-9a-f]{40}")


REPOSITORY = re.compile(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+")
HTTP_STATUS = re.compile(r"\(HTTP ([0-9]{3})\)")
EXHAUSTED_LIMIT = re.compile(r"^x-ratelimit-remaining:[ \t]*0[ \t]*$", re.IGNORECASE | re.MULTILINE)
TRANSPORT_TIMEOUT = re.compile(r"context deadline exceeded|i/o timeout", re.IGNORECASE)
LIMIT_MESSAGE = re.compile(r"api rate limit exceeded|secondary rate limit", re.IGNORECASE)


class VerdictFields(TypedDict):
    run_id: int
    run_attempt: int
    head_sha: str
    base_sha: str
    decision: str
    verification_run_id: int
    verification_attempt: int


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


def github_read_error(endpoint: str, headers: str, body: str, stderr: str) -> AuditError:
    status = HTTP_STATUS.search(stderr)
    code = int(status[1]) if status else None
    if code == 429 or (code == 403 and (EXHAUSTED_LIMIT.search(headers) or LIMIT_MESSAGE.search(body + stderr))):
        return AuditError(
            "rate_limited", f"GitHub rate-limited {endpoint}", "Retry after the limit resets", retryable=True
        )
    if code is None and TRANSPORT_TIMEOUT.search(stderr):
        return AuditError(
            "github_timeout", f"GitHub timed out reading {endpoint}", "Retry the read later", retryable=True
        )
    if code is not None and code >= 500:
        return AuditError(
            "github_unavailable",
            f"GitHub returned HTTP {code} for {endpoint}",
            "Retry the read later",
            retryable=True,
        )
    return AuditError(
        "github_read_failed",
        f"Could not read {endpoint}",
        "Check the repository, run ID, and GitHub Actions read access",
    )


def github_object(repository: str, endpoint: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            ["gh", "api", "--include", f"repos/{repository}/{endpoint}"],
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

    headers, _, body = result.stdout.partition("\n\n")
    if result.returncode:
        raise github_read_error(endpoint, headers, body, result.stderr)
    try:
        payload = json.loads(body)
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
    expected_attempt: int | None,
) -> tuple[int, str]:
    try:
        attempt = run["run_attempt"]
        run_base = run["head_sha"]
        if (
            type(run["id"]) is not int
            or run["id"] != run_id
            or type(workflow["id"]) is not int
            or workflow["id"] < 1
            or type(run["workflow_id"]) is not int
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
        if expected_attempt is not None and attempt != expected_attempt:
            raise AuditError(
                "attempt_mismatch",
                "The run attempt differs from the triggering event",
                "Inspect the original workflow attempt",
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
            r"(hold|eligible-([1-9][0-9]*)) ([0-9a-f]{40}) ([0-9a-f]{40}) ([1-9][0-9]*) ([1-9][0-9]*)",
            verdicts[0]["name"].removeprefix(PREFIX),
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
        "verification_run_id": int(match[5]),
        "verification_attempt": int(match[6]),
    }
    if match[2]:
        verdict["pull_request"] = int(match[2])
    return verdict


def verify_source_run(source: dict[str, Any], verdict: Verdict, repository: str) -> None:
    try:
        if (
            type(source["id"]) is int
            and source["id"] == verdict["verification_run_id"]
            and type(source["run_attempt"]) is int
            and source["run_attempt"] == verdict["verification_attempt"]
            and source["path"] == VERIFY_WORKFLOW
            and source["event"] == "pull_request"
            and source["head_sha"] == verdict["head_sha"]
            and source["repository"]["full_name"] == repository
            and source["head_repository"]["full_name"] == repository
            and source["status"] == "completed"
            and source["conclusion"] == "success"
        ):
            return
    except (KeyError, TypeError) as exc:
        raise AuditError(
            "invalid_metadata", "Incomplete verification run metadata", "Inspect Verify Worker in GitHub"
        ) from exc
    raise AuditError(
        "untrusted_verification",
        "The receipt does not match a successful Verify Worker attempt",
        "Check the recorded verification run and head SHA",
    )


def latest_successful_run(repository: str, workflow_id: int) -> tuple[int, int] | None:
    recent = github_object(
        repository,
        f"actions/workflows/{workflow_id}/runs?branch=main&event=workflow_run&status=success&per_page=1",
    )
    runs = recent.get("workflow_runs")
    total = recent.get("total_count")
    if type(total) is int and total >= 0 and isinstance(runs, list) and len(runs) == min(total, 1):
        if not runs:
            return None
        latest = runs[0]
        if isinstance(latest, dict):
            run_id, attempt = latest.get("id"), latest.get("run_attempt")
            if type(run_id) is int and run_id > 0 and type(attempt) is int and attempt > 0:
                return run_id, attempt
    raise AuditError(
        "invalid_metadata", "Invalid metadata for the latest workflow run", "Inspect the source workflow in GitHub"
    )


def read_verdict(
    repository: str,
    run_id: int | None,
    head_sha: str | None = None,
    base_sha: str | None = None,
    attempt: int | None = None,
) -> Verdict | None:
    if (
        not REPOSITORY.fullmatch(repository)
        or (run_id is None and any(value is not None for value in (head_sha, base_sha, attempt)))
        or (run_id is not None and run_id < 1)
        or (attempt is not None and attempt < 1)
        or any(sha is not None and not SHA.fullmatch(sha) for sha in (head_sha, base_sha))
    ):
        raise AuditError(
            "invalid_input",
            "Invalid repository, run ID, or SHA",
            "Provide owner/repo, a positive run ID, and full SHAs",
        )

    workflow = github_object(repository, f"actions/workflows/{WORKFLOW.rsplit('/', 1)[1]}")
    if type(workflow.get("id")) is not int or workflow["id"] < 1:
        raise AuditError("invalid_metadata", "Invalid trusted workflow ID", "Inspect the source workflow in GitHub")
    if run_id is None:
        latest = latest_successful_run(repository, workflow["id"])
        if latest is None:
            return None
        run_id, attempt = latest
    run_path = f"actions/runs/{run_id}"
    if attempt is not None:
        run_path += f"/attempts/{attempt}"
    run = github_object(repository, run_path)
    run_attempt, run_base = trusted_run(workflow, run, repository, run_id, base_sha, attempt)
    page = github_object(repository, f"actions/runs/{run_id}/attempts/{run_attempt}/jobs?per_page=100")
    verdict = verdict_from_jobs(page, run_id, run_attempt, run_base, head_sha)
    verification_path = f"actions/runs/{verdict['verification_run_id']}/attempts/{verdict['verification_attempt']}"
    verify_source_run(github_object(repository, verification_path), verdict, repository)
    return verdict


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository")
    parser.add_argument("run_id", type=int, nargs="?")
    parser.add_argument("--head-sha")
    parser.add_argument("--base-sha")
    parser.add_argument("--attempt", type=int)
    args = parser.parse_args()
    try:
        verdict = read_verdict(args.repository, args.run_id, args.head_sha, args.base_sha, args.attempt)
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
    if verdict is None:
        print(json.dumps({"decision": "unavailable", "reason": "no_successful_run"}))
        return
    print(json.dumps(verdict))


if __name__ == "__main__":
    main()
