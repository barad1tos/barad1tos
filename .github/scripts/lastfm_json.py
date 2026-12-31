"""Enforce standard JSON in CLI inputs."""

from typing import NoReturn


def reject_json_constant(_token: str) -> NoReturn:
    """Reject non-JSON values accepted by the default decoder."""
    raise ValueError("Invalid JSON constant")
