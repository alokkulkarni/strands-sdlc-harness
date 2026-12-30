"""run-record: `.harness/changes/<id>/runs/<run-id>.json`, one per node run, version 2 (D-52; owner, 2026-12-17).

The node run's fields the plan write fills (carried SH-10 §9.2, SH-02 §2), written at claim, complete, release and a
claim after an expired lease. The run ID is the file's name: one path segment.

M06's worker adds the agent run's fields, all optional so every version 2 record stays valid (ADR-0013, D-63): the
alias and the route the run used (D-55), each served model with its calls, tokens and cost (SDD §12), the runtime's
tally (D-33), the definitions commit, the Strands version, the policy bundle, the trace and span IDs (REQ-OBS-002),
and `paused-limit` with the limit that paused it (D-56).

M07's worker adds, again optional (ADR-0014): the run's operation keys (D-95, REQ-RUN-015), each written before its
call goes out and given its result after, so a resume reconciles a key without a result instead of repeating the
call; and `paused-ask`, a run waiting for a person's answer (D-97, SDD §6.1 5a).
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import (
    CHANGE_ID,
    DateTime,
    Int,
    NotBool,
    Opt,
    PausedReason,
    Profile,
    Strict,
    Uri,
    check_paused_reason,
)

NAME = "run-record"

RUN_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"

Executor = Literal[
    "claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host", "strands"
]
Status = Literal[
    "running", "succeeded", "released", "expired", "failed", "aborted", "paused-budget", "paused-limit", "paused-ask"
]
Route = Literal[
    "harness/fast",
    "harness/policy-classifier",
    "harness/reasoning",
    "harness/coding",
    "harness/bounded",
    "harness/economy",
]
Tokens = Annotated[Int, Field(ge=0)]
Usd = Annotated[float, Field(ge=0)]


def _hex(length: int) -> str:
    return f"^[0-9a-f]{{{length}}}$"


class RunModel(Strict):
    """The alias the agent names, and the route the run used (its own, or `harness/economy`, D-55) or, for a pinned
    run (D-28), its pin: exactly one of the two (owner, 2026-12-23)."""

    alias: Annotated[str, Field(pattern=r"^harness/[a-z][a-z0-9-]+$")]
    route: Opt[Route] = None
    pin: Opt[Annotated[str, Field(pattern=r"^harness/pin/[a-z0-9][a-z0-9._:/-]*$")]] = None

    @model_validator(mode="after")
    def _route_or_pin(self) -> Self:
        if (self.route is None) == (self.pin is None):
            raise PydanticCustomError("one_of", "a run names exactly one of route and pin")
        return self


class Served(Strict):
    """One model the gateway served the run (SDD §12), priced at that model by the runtime (D-33)."""

    provider: Annotated[str, Field(min_length=1)]
    model: Annotated[str, Field(min_length=1)]
    calls: Annotated[Int, Field(ge=1)]
    input_tokens: Tokens
    output_tokens: Tokens
    cache_read_tokens: Opt[Tokens] = None
    cost_usd: Usd


class Spend(Strict):
    cost_usd: Usd
    source: Literal["tally"]


class OperationResult(Strict):
    """What an operation's call returned (D-95): a push's ref and SHA, a PR's number and URL, a merge's SHA."""

    ref: Opt[Annotated[str, Field(min_length=1)]] = None
    sha: Opt[Annotated[str, Field(pattern=_hex(40))]] = None
    number: Opt[Annotated[Int, Field(ge=1)]] = None
    url: Opt[Uri] = None

    @model_validator(mode="after")
    def _not_empty(self) -> Self:
        if not self.model_fields_set:
            raise PydanticCustomError("min_properties", "a result names at least one of ref, sha, number and url")
        return self


class Operation(Strict):
    """A typed tool's call that changes something outside the run (REQ-RUN-015, D-95). The key is derived from the
    call itself; it is written before the call goes out and its result once the call returned."""

    key: Annotated[str, Field(min_length=1, max_length=512)]
    tool: Literal["push", "pr_open", "merge_request"]
    at: DateTime
    result: Opt[OperationResult] = None

    @model_validator(mode="after")
    def _keyed_by_tool(self) -> Self:
        if not self.key.startswith(f"{self.tool}:"):
            raise PydanticCustomError("pattern", "a {tool} key starts with '{tool}:'", {"tool": self.tool})
        returned = _RETURNED[self.tool]
        if self.result is not None and returned not in self.result.model_fields_set:
            context = {"tool": self.tool, "field": returned}
            raise PydanticCustomError("required", "a {tool} result names its {field}", context)
        return self


# What each tool's call returns and its result must name (D-95).
_RETURNED = {"push": "sha", "pr_open": "number", "merge_request": "sha"}


class Model(Strict):
    schema_version: Annotated[Literal[2], NotBool]
    run_id: Annotated[str, Field(pattern=RUN_ID)]
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    node: str
    agent: str
    attempt: Annotated[Int, Field(ge=1)]
    status: Status
    started_at: DateTime
    ended_at: Opt[DateTime] = None
    duration_ms: Opt[Annotated[Int, Field(ge=0)]] = None
    running_ms: Opt[Annotated[Int, Field(ge=0)]] = None
    profile: Opt[Profile] = None
    executor: Opt[Executor] = None
    paused_reason: Opt[PausedReason] = None
    model: Opt[RunModel] = None
    served: Opt[list[Served]] = None
    spend: Opt[Spend] = None
    definitions_commit: Opt[Annotated[str, Field(pattern=_hex(40))]] = None
    strands_version: Opt[Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]] = None
    policy_bundle: Opt[Annotated[str, Field(pattern=_hex(64))]] = None
    trace_id: Opt[Annotated[str, Field(pattern=_hex(32))]] = None
    span_id: Opt[Annotated[str, Field(pattern=_hex(16))]] = None
    operations: Opt[list[Operation]] = None

    @model_validator(mode="after")
    def _paused_reason(self) -> Self:
        check_paused_reason(self.status, self.paused_reason)
        return self
