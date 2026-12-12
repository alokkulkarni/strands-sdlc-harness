"""run-record: `.harness/changes/<id>/runs/<run-id>.json`, the source of cost and model data for evidence."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SLUG, DateTime, Int, One, Opt, Profile, Strict

NAME = "run-record"

Executor = Literal["claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host"]
Count = Annotated[Int, Field(ge=0)]


class RunModel(Strict):
    alias: str
    binding: Literal["claude-code", "copilot-ide", "copilot-cli", "copilot-cloud", "model-tasks"]
    provider: str
    model: str
    routed_via_gateway: Opt[bool] = None


class Usage(Strict):
    input_tokens: Count
    output_tokens: Count
    cache_read_tokens: Opt[Count] = None
    cost_usd: Annotated[float, Field(ge=0)]
    source: Opt[Literal["gateway", "client-report", "estimate"]] = None


class Identity(Strict):
    mode: Literal["person", "service"]
    requested_by: str
    acting_identity: str


class Model(Strict):
    schema_version: One
    run_id: str
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    profile: Opt[Profile] = None
    node: str
    agent: str
    executor: Executor
    squad_session_id: Annotated[str, Field(pattern=r"^SQS-[a-z][a-z0-9-]*-[0-9A-HJKMNP-TV-Z]{26}$")]
    agent_run_id: Annotated[str, Field(min_length=1)]
    parent_agent_run_id: Opt[Annotated[str, Field(min_length=1)]] = None
    started_at: DateTime
    ended_at: Opt[DateTime] = None
    status: Literal["running", "succeeded", "failed", "aborted", "paused-budget"]
    attempt: Opt[Annotated[Int, Field(ge=1)]] = None
    model: RunModel
    usage: Usage
    commits: Opt[list[str]] = None
    pr: Opt[Int] = None
    squad: Opt[Annotated[str, Field(pattern=SLUG)]] = None
    identity: Identity
