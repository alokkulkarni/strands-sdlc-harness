"""What a stateful rule reads about its run (SDD §9.3). The runtime injects one reader per run (`RepoState` reads the
run's worktree); the protocol grows with the rules that read it. A read that fails raises, and so denies."""

from collections.abc import Mapping, Sequence
from typing import NoReturn, Protocol, cast


class State(Protocol):
    def resolve(self, path: str) -> str | None:
        """A sandbox path as written (`/workspace/…`, not normalised) through its symlinks, applying each `..` after
        the links before it, a dangling link to where it would write: the normalised sandbox path it leads to, or None
        when it leads outside the worktree. Raises when it cannot follow it."""
        ...

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        """Each worktree-relative file a commit of these literal worktree-relative paths records (changed, added,
        deleted or untracked and not ignored), with the text it adds: its diff's added lines against HEAD, an untracked
        file's text, a link's target; nothing for a deletion. Raises when it cannot tell."""
        ...

    def frozen(self) -> Mapping[str, str]:
        """Each worktree-relative file frozen by a change whose plan is neither complete nor abandoned, with that
        change's id. Raises when a freeze record cannot be read."""
        ...


class _NoState:
    def __getattr__(self, name: str) -> NoReturn:
        raise RuntimeError(f"no run state: the engine was given no state reader ({name})")


NO_STATE = cast(State, _NoState())  # an engine given no reader: a rule that reads it raises, so the call denies
