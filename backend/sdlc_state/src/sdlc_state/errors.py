"""The two ways a state operation turns a person away, as sdlc-harness `21adf8c` `packages/cli/src/errors.ts` does.

`sdlc` exits 2 for a `UsageError` and 1 for a `RefusedError` (as for git's own `GitError`).
"""

from collections.abc import Mapping
from typing import Any


class UsageError(Exception):
    """The request cannot run as given: a missing or invalid file, option or name the person can fix."""


class RefusedError(Exception):
    """The request is well formed, but a rule of the harness refuses it. `details` carries what a caller shows beside
    the message (a failed review's findings, the attempts it counted)."""

    def __init__(self, message: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details: dict[str, Any] = dict(details or {})
