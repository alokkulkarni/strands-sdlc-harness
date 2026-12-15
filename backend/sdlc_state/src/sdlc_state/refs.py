"""Branch names from config and options are data (CLAUDE.md rule 19), checked before git sees them.

Ported from sdlc-harness `21adf8c` `packages/cli/src/refs.ts`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sdlc_state.errors import UsageError
from sdlc_state.git import git_ok


def assert_branch_name(cwd: Path | str, name: object, what: str) -> str:
    """`name` when git takes it as a branch name and it cannot be read as an option; else a UsageError."""
    if (
        not isinstance(name, str)
        or name == ""
        or name.startswith("-")
        or re.search(r"\s", name)
        or not git_ok(cwd, ["check-ref-format", "--branch", name])
    ):
        raise UsageError(
            f"{what} {json.dumps(name)} is not a valid branch name: pick a name git check-ref-format --branch accepts"
        )
    return name


def assert_release_prefix(cwd: Path | str, prefix: object) -> str:
    """The release branch prefix must be a non-empty branch-name prefix such as `release/`."""
    if not isinstance(prefix, str) or prefix == "":
        raise UsageError(
            "git.releaseBranchPrefix must be a non-empty prefix: set it to release/ in .harness/config.yaml"
        )
    assert_branch_name(cwd, f"{prefix}x", "git.releaseBranchPrefix")
    return prefix
