"""profile: a governance profile, `definitions/profiles/<profile>.yaml`."""

from typing import Literal

from sdlc_core.schemas._base import GateId, Opt, Profile, Strict

NAME = "profile"

ReviewDates = Literal["advisory", "blocking"]


class Model(Strict):
    name: Profile
    required_gates: list[GateId]
    approver_must_differ_from_requester: Opt[bool] = None
    merge: Literal["auto-on-green", "auto-after-human-approval"]
    evidence: Literal["core", "full"]
    audit: Literal["local", "shipped-retention-lock"]
    security_block_on: Opt[list[Literal["critical", "high", "medium", "low"]]] = None
    model_review_dates: ReviewDates
    mcp_review_dates: ReviewDates
    plugins: Opt[list[str]] = None
    allowed_enforcement: Opt[list[Literal["github", "harness-fallback"]]] = None
