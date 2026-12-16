"""feature: the feature record (`.harness/changes/<id>/feature.json`) and its harness-state index entry."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SLUG, DateTime, One, Opt, Strict

NAME = "feature"



class RepoFootprint(Strict):
    repo: Annotated[str, Field(pattern=SLUG)]
    paths: list[str]
    contracts: Opt[list[str]] = None
    schemas: Opt[list[str]] = None


class Footprint(Strict):
    """May be empty (`{}`) until M16."""

    repos: Opt[list[RepoFootprint]] = None
    source: Opt[Literal["plan", "diff"]] = None
    updated_at: Opt[DateTime] = None


class Running(Strict):
    node: str
    role: str
    lease_until: DateTime
    run_id: str
    holder: str


class Overlap(Strict):
    with_: str = Field(alias="with", pattern=CHANGE_ID)
    kind: Literal["potential", "same-squad-paths", "other-squad-paths", "contract", "schema"]
    resolution: Opt[Literal["advisory", "waiting", "released-by-tech-lead", "cross-squad-approval"]] = None
    hold_id: Opt[
        Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
    ] = None


class Snapshot(Strict):
    description_hash: Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
    taken_at: DateTime


class Acceptance(Strict):
    by: str
    ref: str
    at: DateTime


class HoldRelease(Strict):
    node: str
    by: str
    ref: str
    at: DateTime


class Abandonment(Strict):
    """ADR-0012: who abandoned the change (a GitHub login), why (one line) and when (carried SH-02 §6)."""

    by: str
    reason: Annotated[str, Field(min_length=1, max_length=200)]
    at: DateTime


class Model(Strict):
    schema_version: One
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    jira_key: Opt[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+-[0-9]+$")]] = None
    title: Opt[str] = None
    base_branch: Opt[str] = None
    squad: Annotated[str, Field(pattern=SLUG)]
    platform: Annotated[str, Field(pattern=SLUG)]
    rank: Opt[str] = None
    status: Literal[
        "queued",
        "analysis",
        "in-progress",
        "in-review",
        "merged",
        "ready-for-release",
        "released",
        "blocked",
        "abandoned",
    ]
    checks: Opt[Literal["none-configured"]] = None
    requested_by: Opt[str] = None
    footprint: Footprint
    running: Opt[list[Running]] = None
    overlaps: Opt[list[Overlap]] = None
    spent_usd: Opt[Annotated[float, Field(ge=0)]] = None
    links: Opt[dict[str, str]] = None
    snapshot: Opt[Snapshot] = None
    acceptance: Opt[Acceptance] = None
    hold_releases: Opt[list[HoldRelease]] = None
    abandonment: Opt[Abandonment] = None
