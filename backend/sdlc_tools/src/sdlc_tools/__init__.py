"""Typed tools (SDD §7, ADR-0006): run by the worker outside the sandbox. Never imports strands; `sdlc_runtime`
adapts them. M06 builds the exit-run minimum (owner 2026-12-23): `commit` and `push` through the worker's git port,
and `plan_status`; M07 adds `pr_open` and `merge_request` through its PR port (D-90), which no agent is given before
M10's orchestrator. Each has a closed Pydantic input; none takes a credential or a URL. The worker supplies the ports,
which hold what a tool must not (credentials only in sdlc_worker and sdlc_api, SDD §5)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sdlc_state.plan_dag import plan_status

# read: reads only; state: writes the change's state through sdlc_state; write: changes the repository or the world.
# The policy's budget and limit rules let read and state tools run past a limit (SDD §6.7).
Kind = Literal["read", "state", "write"]


class ToolError(Exception):
    """A refusal the agent reads as the tool's result: its arguments, or what a port refused."""


class GitPort(Protocol):
    """The worker's git for the run's worktree: commit through the git boundary while the container is frozen, push the
    run's branch with the squad's credential."""

    def commit(self, paths: Sequence[str], message: str) -> str: ...

    def push(self) -> str: ...


@dataclass(frozen=True)
class Opened:
    """A PR `pr_open` opened, or found opened before: its number, the branch it goes into, and its page."""

    number: int
    base: str
    url: str


class PullPort(Protocol):
    """The worker's PRs for the run (D-90): the run's PR opened from its branch into the branch the plan says, as a
    draft; a node or phase PR merged through `merge_request`'s checks, returning its merge commit."""

    def open(self, title: str, body: str) -> Opened: ...

    def merge(self, number: int) -> str: ...


@dataclass(frozen=True)
class Context:
    """What a run's typed tools act on: the coordination checkout, the run's change, and the worker's ports (no PR port:
    the run opens and merges no PR)."""

    root: Path
    change: str
    git: GitPort
    pulls: PullPort | None = None


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CommitInput(_Input):
    paths: list[str] = Field(min_length=1, description="The files to commit, relative to the repository root.")
    message: str = Field(min_length=1, description="The commit message (type(scope): summary).")

    def model_post_init(self, _: Any) -> None:
        if any(not p for p in self.paths):
            raise ValueError("a path is empty")


class NoInput(_Input):
    pass


class PrOpenInput(_Input):
    title: str = Field(min_length=1, max_length=256, description="The PR's title.")
    body: str = Field(max_length=65536, description="The PR's description (markdown).")


class MergeInput(_Input):
    pr: int = Field(ge=1, strict=True, description="The number of the node or phase PR to merge.")


@dataclass(frozen=True)
class TypedTool:
    name: str
    kind: Kind
    description: str
    input: type[_Input]
    run: Callable[[Any, Context], str]

    def input_schema(self) -> dict[str, Any]:
        return self.input.model_json_schema()

    def call(self, arguments: Mapping[str, Any], context: Context) -> str:
        """The tool's result for `arguments`; ToolError when they are outside its schema or a port refuses."""
        try:
            given = self.input.model_validate(dict(arguments))
        except (ValidationError, ValueError) as error:
            raise ToolError(f"{self.name}: {error}") from None
        return self.run(given, context)


def _commit(given: CommitInput, context: Context) -> str:
    return f"committed {context.git.commit(given.paths, given.message)[:12]}"


def _push(_: NoInput, context: Context) -> str:
    return f"pushed {context.git.push()}"


def _pr_open(given: PrOpenInput, context: Context) -> str:
    if context.pulls is None:
        raise ToolError("this run opens no PR")
    o = context.pulls.open(given.title, given.body)
    return f"PR #{o.number} into {o.base}, a draft until its gates pass: {o.url}"


def _merge_request(given: MergeInput, context: Context) -> str:
    if context.pulls is None:
        raise ToolError("this run merges no PR")
    return f"merged PR #{given.pr} ({context.pulls.merge(given.pr)[:12]})"


def _plan_status(_: NoInput, context: Context) -> str:
    status = asdict(plan_status(context.root, context.change))
    shown = {"changeId": status.pop("change_id"), "specFreeze": status.pop("spec_freeze"), **status}
    return json.dumps(shown, default=str)


TOOLS: dict[str, TypedTool] = {
    t.name: t
    for t in (
        TypedTool("commit", "write", "Commit files of the run's worktree to its branch.", CommitInput, _commit),
        TypedTool("push", "write", "Push the run's branch to its repository.", NoInput, _push),
        TypedTool("plan_status", "read", "The change's nodes and their status.", NoInput, _plan_status),
        TypedTool(
            "pr_open",
            "write",
            "Open the run's PR, from its branch into the branch the plan says, as a draft.",
            PrOpenInput,
            _pr_open,
        ),
        TypedTool(
            "merge_request",
            "write",
            "Merge a node or phase PR once its gates and a listed approver's review of its head allow it.",
            MergeInput,
            _merge_request,
        ),
    )
}


def typed_tools_for(names: Iterable[str]) -> list[TypedTool]:
    """The typed tools `names` grants, in the catalogue's order; KeyError for a name that is no typed tool yet."""
    wanted = set(names)
    unknown = sorted(wanted - TOOLS.keys())
    if unknown:
        raise KeyError(f"no typed tool {', '.join(unknown)} yet")
    return [t for name, t in TOOLS.items() if name in wanted]
