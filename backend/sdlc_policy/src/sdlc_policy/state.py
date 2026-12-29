"""What a stateful rule reads about its run (SDD §9.3). The runtime injects one reader per run (`RepoState` reads the
run's worktree); the protocol grows with the rules that read it. A read that fails raises, and so denies."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import NoReturn, Protocol, cast

PUSHED = "refs/harness/pushed"
"""Where the worker's git directory keeps what origin has of the run's branch: written at prepare and after each push,
never by the agent (the git directory is mounted read-only); the `pushed` stop rule counts the commits past it."""


@dataclass(frozen=True)
class Branches:
    """The branches no agent commits or pushes on: protected names or `fnmatch` patterns, and the state branches."""

    protected: tuple[str, ...]
    state: tuple[str, ...]


@dataclass(frozen=True)
class Node:
    """A plan node as the rules read it: its status, its agent, its branch, and whether its claim's lease holds.
    `draft`: a complete spec node whose re-freeze draft run holds a live claim on its `-s<n>` branch."""

    status: str
    agent: str
    branch: str
    live: bool
    draft: bool = False


@dataclass(frozen=True)
class Spend:
    """One spend tally in USD and the budget it counts against (None: no budget): the run's, later the plan's."""

    what: str
    spent: float
    budget: float | None


@dataclass(frozen=True)
class Limit:
    """One of the run's counts against its limit (SDD §6.7, D-56): `turn` (model calls) or `tool-call` (denied ones
    included), counted across resumes by the policy plugin."""

    what: str
    count: int
    limit: int


class State(Protocol):
    def statuses(self) -> Mapping[str, str]:
        """Each plan node's status (node id → status), from the plan the worker holds. Raises when it cannot be read."""
        ...

    def plan_status(self) -> str:
        """The plan's own status (`paused-budget` at its squad's budget); empty when the plan names none."""
        ...

    def verdict_runs(self) -> frozenset[str]:
        """The runs a verdict of the run's change names, `verdicts/history/` included. Raises when unreadable."""
        ...

    def unpushed(self) -> int:
        """The commits on the checked-out branch past `PUSHED` (critic M1): what origin lacks. Zero outside a run (no
        git directory named); raises when a run's git directory cannot count them."""
        ...

    def spend(self) -> Sequence[Spend]:
        """The spend tallies the runtime keeps for the run (SDD §6.7): the run's own from each model call's usage now,
        the plan's in M06. Empty when nothing is recorded. Raises when a tally cannot be read."""
        ...

    def limits(self) -> Sequence[Limit]:
        """The run's turn and tool-call counts against its limits (SDD §6.7, D-56), from the policy plugin. Empty when
        none are kept. Raises when they cannot be read."""
        ...

    def branch(self) -> str | None:
        """The branch the worktree has checked out; None for a detached HEAD."""
        ...

    def branches(self) -> Branches:
        """The protected and state branches, from the base branch's committed config and the defaults (main, develop,
        release/*, harness-state); never the worktree's own config. Raises when they cannot be read."""
        ...

    def scope(self) -> Mapping[str, Mapping[str, Sequence[str]]]:
        """The run's squad's `mcpScope` (server → dimension → values), as the squad file of record has it; empty when
        it narrows nothing. Raises when the squad file cannot be read."""
        ...

    def node(self, node_id: str) -> Node | None:
        """The node in the plan the worker holds, or None when the plan has no such node. Raises when the plan cannot
        be read."""
        ...

    def resolve(self, path: str) -> str | None:
        """A sandbox path as written (`/workspace/…`, not normalised) through its symlinks, applying each `..` after
        the links before it, a dangling link to where it would write: the normalised sandbox path it leads to, or None
        when it leads outside the worktree. Raises when it cannot follow it."""
        ...

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        """Each worktree-relative file a commit of these literal worktree-relative paths records (changed, added,
        deleted or untracked and not ignored), with the text it records: the file's whole new text (stricter than its
        diff), a link's target, nothing for a deletion. Raises when it cannot tell."""
        ...

    def frozen(self) -> Mapping[str, str]:
        """Each worktree-relative file frozen by a change whose plan is neither complete nor abandoned, with that
        change's id. Raises when a freeze record cannot be read."""
        ...


class _NoState:
    def __getattr__(self, name: str) -> NoReturn:
        raise RuntimeError(f"no run state: the engine was given no state reader ({name})")


NO_STATE = cast(State, _NoState())  # an engine given no reader: a rule that reads it raises, so the call denies
