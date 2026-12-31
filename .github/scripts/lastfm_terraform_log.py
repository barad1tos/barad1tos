"""Convert Terraform JSON events to safe public messages."""

from __future__ import annotations

import json
import sys

from lastfm_json import reject_json_constant


def format_event(event: object) -> tuple[str, bool] | None:
    """Return a safe message and failure flag, or None for ignored events."""
    if not isinstance(event, dict):
        raise TypeError("Expected a Terraform event object")
    if event.get("type") == "diagnostic":
        diagnostic = event.get("diagnostic")
        if not isinstance(diagnostic, dict):
            raise ValueError("Expected a diagnostic object")
        level = "warning" if diagnostic.get("severity") == "warning" else "error"
        return f"::error::Terraform {level}. Inspect the command locally.", True
    if event.get("type") == "change_summary":
        changes = event.get("changes")
        if not isinstance(changes, dict):
            raise ValueError("Expected a change summary object")
        add, change, remove = (changes.get(key) for key in ("add", "change", "remove"))
        if any(type(count) is not int for count in (add, change, remove)):
            raise ValueError("Expected integer change counts")
        return f"{add} to add, {change} to change, {remove} to remove.", False
    return None


def main() -> int:
    """Stream safe messages and fail on diagnostics or invalid event data."""
    failed = False
    try:
        for line in sys.stdin.buffer:
            output = format_event(json.loads(line, parse_constant=reject_json_constant))
            if output is None:
                continue
            message, is_diagnostic = output
            print(message, file=sys.stderr if is_diagnostic else sys.stdout)
            failed |= is_diagnostic
    except (TypeError, ValueError):
        print("::error::Invalid Terraform log stream.", file=sys.stderr)
        return 1
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
