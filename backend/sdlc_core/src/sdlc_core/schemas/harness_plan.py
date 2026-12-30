"""harness-plan: `.harness/plan.json`, the plan DAG."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import (
    CHANGE_ID,
    SHA256,
    SLUG,
    DateTime,
    GateId,
    Int,
    One,
    Open,
    Opt,
    PausedReason,
    Profile,
    Strict,
    check_paused_reason,
    present,
    require,
)

NAME = "harness-plan"

Executor = Literal[
    "claude-code",
    "claude-code-headless",
    "copilot-ide",
    "copilot-cli",
    "copilot-cloud",
    "macos-host",
    # ADR-0013 (D-61): M06's Strands worker.
    "strands",
]


class PullRequest(Strict):
    """`$defs/pullRequest`."""

    number: Annotated[Int, Field(ge=1)]
    head: Opt[Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]] = None
    review: Opt[str] = None


class PhaseBranch(Strict):
    """`$defs/phaseBranch`."""

    phase: Annotated[str, Field(pattern=r"^(1|2|3|4|5|6|8|B[1-3]|B[5-7])$")]
    branch: Annotated[str, Field(min_length=1)]
    status: Literal["open", "pr-open", "merged"]
    pr: Opt[PullRequest] = None


class HistoryEntry(Strict):
    branch: Annotated[str, Field(min_length=1)]
    pr: PullRequest


class Claim(Strict):
    run_id: str
    executor: Executor
    lease_until: DateTime
    claimed_at: Opt[DateTime] = None


class Dispatch(Open):
    """Copilot cloud-agent mapping (ADR-0012); the schema allows properties it does not name."""

    issue: Opt[Int] = None
    pr: Opt[Int] = None


class NodeLimits(Strict):
    """ADR-0013 (REQ-RUN-017): the limits a person raised to resume the node, each overriding its agent's."""

    max_turns: Opt[Annotated[Int, Field(ge=1)]] = None
    max_tool_calls: Opt[Annotated[Int, Field(ge=1)]] = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise PydanticCustomError("min_properties", "must have at least 1 property")
        return self


class Node(Strict):
    """`$defs/node`."""

    id: Annotated[str, Field(pattern=r"^N[0-9]{2,}-[a-z0-9-]+$")]
    agent: Opt[str] = None
    phase: Annotated[str, Field(pattern=r"^(0|1|2|3|4|5|6|7|8|B[1-7])$")]
    repo: Opt[str] = None
    description: Opt[str] = None
    inputs: list[str]
    outputs: list[str]
    depends_on: list[str]
    gates: list[GateId]
    executor: Opt[Literal["any", Executor]] = None
    isolation: Opt[Literal["none", "worktree"]] = None
    branch: Opt[str] = None
    pr: Opt[PullRequest] = None
    history: Opt[list[HistoryEntry]] = None
    status: Literal[
        "pending",
        "ready",
        "running",
        "awaiting-gates",
        "awaiting-merge",
        "complete",
        "failed",
        "blocked",
        "paused-budget",
        # ADR-0013 (D-56): paused at its turn or tool-call limit, with `pausedReason`.
        "paused-limit",
        # ADR-0014 (D-97): its run waits for a person's answer; it keeps its claim and takes no run slot.
        "paused-ask",
    ]
    paused_reason: Opt[PausedReason] = None
    limits: Opt[NodeLimits] = None
    attempts: Opt[Annotated[Int, Field(ge=0)]] = None
    # The schema's `default: 3` is an annotation; validation does not apply it.
    max_attempts: Opt[Annotated[Int, Field(ge=1)]] = None
    budget_usd: Opt[Annotated[float, Field(ge=0)]] = None
    claim: Opt[Claim] = None
    dispatch: Opt[Dispatch] = None
    kind: Literal["agent", "human-gate"]
    approvers: Opt[list[str]] = None
    blocked_reason: Opt[
        Literal["attempts-exhausted", "overlap", "cross-squad", "role-unavailable", "budget", "human"]
    ] = None

    @model_validator(mode="after")
    def _by_kind(self) -> Self:
        check_paused_reason(self.status, self.paused_reason)
        # `if: {properties: {kind: {const: agent}}}` has no `required`, so it would also hold with kind
        # absent; kind is required on a node, so testing its value is the whole conditional.
        if self.kind == "agent":
            require(self, "agent", because="for an agent node")
        else:
            require(self, "approvers", because="for a human-gate node")
            if present(self, "agent"):
                raise PydanticCustomError("not", "a human-gate node must not have property 'agent'")
        return self


class Intent(Strict):
    path: str
    sha256: Annotated[str, Field(pattern=SHA256)]
    acceptance_ref: str


class Trace(Strict):
    """D-70 (carried REQ-OBS-001): the change's trace, minted by `plan create` and never changed."""

    trace_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]

    @model_validator(mode="after")
    def _not_all_zero(self) -> Self:
        if self.trace_id == "0" * 32:
            raise PydanticCustomError("not", "must not be the all-zero trace ID")
        return self


class Model(Strict):
    schema_version: One
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    title: Opt[str] = None
    mode: Literal["greenfield", "brownfield", "as-is", "migration", "upgrade"]
    template: Opt[Literal["smoke", "docs-only", "migration", "upgrade"]] = None
    profile: Opt[Profile] = None
    # `type: [string, null]` and required: null is a value here, absence is not.
    spec_freeze: str | None
    budget_usd: Opt[Annotated[float, Field(ge=0)]] = None
    paused_reason: Opt[Literal["plan", "squad"]] = None
    spent_usd: Opt[Annotated[float, Field(ge=0)]] = None
    status: Opt[Literal["queued", "draft", "active", "paused-budget", "blocked", "complete", "abandoned"]] = None
    nodes: Annotated[list[Node], Field(min_length=1)]
    branch: str
    base_branch: str
    branching: Opt[Literal["three-level"]] = None
    phases: Opt[list[PhaseBranch]] = None
    pr: Opt[PullRequest] = None
    squad: Opt[Annotated[str, Field(pattern=SLUG)]] = None
    jira_key: Opt[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+-[0-9]+$")]] = None
    # `oneOf: [{type: null}, {object}]`: the branches cannot overlap, so a union is exact.
    intent: Intent | None
    trace: Opt[Trace] = None
