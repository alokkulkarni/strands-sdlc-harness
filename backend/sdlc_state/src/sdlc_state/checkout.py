"""What the `sdlc` command needs of git without reaching the state library's plumbing (an import-linter contract keeps
`sdlc_state.git` in `sdlc_state`): the checkout a folder is in, and git's own error, which the command reports as
refused (exit 1), as sdlc-harness `21adf8c` `packages/cli/src/cli.ts` does."""

from __future__ import annotations

from pathlib import Path

from sdlc_state.errors import UsageError
from sdlc_state.git import GitError, safe_git

__all__ = ["GitError", "repo_root"]


def repo_root(cwd: Path | str) -> Path:
    """The top of the checkout `cwd` is in; a UsageError outside one."""
    try:
        return Path(safe_git(cwd, ["rev-parse", "--show-toplevel"]))
    except (GitError, OSError):
        raise UsageError(f"{cwd} is not inside a git repository") from None
