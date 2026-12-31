"""Check whether a paginated GitHub response links a commit to a merged PR."""

import json
import sys
from itertools import chain

from lastfm_json import reject_json_constant


def contains_merge(pages: object, branch: str, sha: str) -> bool:
    """Validate each page and look for a merged pull with the exact base and SHA."""
    if not isinstance(pages, list) or any(not isinstance(page, list) for page in pages):
        raise ValueError("Expected pages of pull requests")
    matched = False
    for pull in chain.from_iterable(pages):
        if not isinstance(pull, dict):
            raise TypeError("Expected a pull request object")
        merged_at = pull.get("merged_at")
        if not isinstance(merged_at, str) or not merged_at:
            continue
        base = pull.get("base")
        if not isinstance(base, dict):
            raise TypeError("Expected a pull request base object")
        if base.get("ref") == branch and pull.get("merge_commit_sha") == sha:
            matched = True
    return matched


def main() -> int:
    """Read the GitHub response and print the boolean consumed by the workflow."""
    branch, sha = sys.argv[1:]
    try:
        pages = json.load(sys.stdin.buffer, parse_constant=reject_json_constant)
        merged = contains_merge(pages, branch, sha)
    except (TypeError, ValueError):
        print("::error::Invalid GitHub pull request response.", file=sys.stderr)
        return 1
    print("true" if merged else "false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
