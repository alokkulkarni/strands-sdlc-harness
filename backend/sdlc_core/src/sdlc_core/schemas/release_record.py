"""release-record: `releases/<release-id>.json` on the harness-state branch (SDD 12 §6)."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SLUG, DateTime, Int, One, Opt, Strict

NAME = "release-record"



class Acceptance(Strict):
    by: str
    ref: str
    at: DateTime


class Feature(Strict):
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    jira_key: Opt[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+-[0-9]+$")]] = None
    squad: Annotated[str, Field(pattern=SLUG)]
    acceptance: Acceptance
    evidence: str


class Deployment(Strict):
    tier: Literal["dev", "test", "staging", "prod"]
    run: str
    status: Literal["succeeded", "failed", "waiting"]


class Repo(Strict):
    repo: Annotated[str, Field(pattern=SLUG)]
    version: str
    order: Annotated[Int, Field(ge=1)]
    deployments: Opt[list[Deployment]] = None


class Approval(Strict):
    gate: Literal["prod-release-approval"]
    by: str
    ref: str
    at: DateTime


class Model(Strict):
    schema_version: One
    release_id: Annotated[str, Field(pattern=r"^REL-[0-9]{4}-[0-9]{2}-[0-9]{2}-[0-9]+$")]
    platform: Annotated[str, Field(pattern=SLUG)]
    trigger: Opt[Literal["schedule", "on-acceptance", "manual"]] = None
    requested_by: str
    status: Literal["assembling", "non-prod", "awaiting-approval", "released", "rolled-back", "failed"]
    features: Annotated[list[Feature], Field(min_length=1)]
    repos: Annotated[list[Repo], Field(min_length=1)]
    approvals: Opt[list[Approval]] = None
    jira_fix_version: Opt[str] = None
    change_record: Opt[str] = None
