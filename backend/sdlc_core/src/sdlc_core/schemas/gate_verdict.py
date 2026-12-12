"""gate-verdict: `.harness/verdicts/<node>.<gate>.json`."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import CHANGE_ID, SHA256, AgentSession, DateTime, GateId, One, Opt, Strict, require

NAME = "gate-verdict"



class Reviewer(Strict):
    kind: Literal["agent", "human", "tool"]
    id: str
    session: Opt[AgentSession] = None
    model_alias: Opt[str] = None
    model: Opt[str] = None
    reference: Opt[str] = None

    @model_validator(mode="after")
    def _by_kind(self) -> Self:
        if self.kind == "agent":
            require(self, "session", "model_alias", because="for an agent reviewer")
        elif self.kind == "human":
            require(self, "reference", because="for a human reviewer")
        return self


class Finding(Strict):
    id: str
    severity: Literal["blocker", "major", "minor", "info"]
    message: str
    requirement: Opt[str] = None
    location: Opt[str] = None
    suggestion: Opt[str] = None


class Model(Strict):
    schema_version: One
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    node: str
    gate: GateId
    verdict: Literal["pass", "changes-required", "fail"]
    reviewer: Reviewer
    authors: Opt[Annotated[list[AgentSession], Field(min_length=1)]] = None
    created_at: DateTime
    spec_freeze_hash: Opt[Annotated[str, Field(pattern=SHA256)]] = None
    reviewed_commit: Opt[Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")]] = None
    diff_hash: Opt[Annotated[str, Field(pattern=SHA256)]] = None
    summary: Opt[Annotated[str, Field(max_length=1000)]] = None
    findings: list[Finding]

    @model_validator(mode="after")
    def _conditionals(self) -> Self:
        if self.verdict == "pass" and any(finding.severity == "blocker" for finding in self.findings):
            raise PydanticCustomError("pass_with_blocker", "a pass verdict must not have a blocker finding")
        if self.reviewer.kind == "agent":
            require(self, "authors", because="for an agent reviewer")
        return self
