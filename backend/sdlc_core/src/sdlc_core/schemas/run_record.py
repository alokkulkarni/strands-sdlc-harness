"""run-record: `.harness/changes/<id>/runs/<run-id>.json`, one per node run, version 2 (D-52; owner, 2026-12-17).

The node run's fields the plan write fills (carried SH-10 §9.2, SH-02 §2), written at claim, complete, release and a
claim after an expired lease. The run ID is the file's name: one path segment. M06 adds the agent runs, models, tokens
and cost (REQ-OBS-002; the run-record change of spec PR #22).
"""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, DateTime, Int, NotBool, Opt, Profile, Strict

NAME = "run-record"

RUN_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"

Executor = Literal["claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host"]
Status = Literal["running", "succeeded", "released", "expired", "failed", "aborted", "paused-budget"]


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
    profile: Opt[Profile] = None
    executor: Opt[Executor] = None
