"""Check whether a paginated GitHub response links a commit to a merged PR."""

import json
import sys
from itertools import chain


def contains_merge(pages: object, branch: str, sha: str) -> bool:
    """Require a merged pull request with the exact base branch and merge SHA."""
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise ValueError("Expected pages of pull requests")
    for pull in chain.from_iterable(pages):
        if not isinstance(pull, dict):
            raise TypeError("Expected a pull request object")
        base = pull.get("base")
        merged_at = pull.get("merged_at")
        if (
            isinstance(merged_at, str)
            and merged_at
            and isinstance(base, dict)
            and base.get("ref") == branch
            and pull.get("merge_commit_sha") == sha
        ):
            return True
    return False


def main() -> int:
    """Read the GitHub response and print the boolean consumed by the workflow."""
    branch, sha = sys.argv[1:]
    try:
        merged = contains_merge(json.load(sys.stdin.buffer), branch, sha)
    except (TypeError, ValueError):
        print("::error::Invalid GitHub pull request response.", file=sys.stderr)
        return 1
    print("true" if merged else "false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
