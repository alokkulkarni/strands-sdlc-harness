"""spec-freeze: `.harness/changes/<change-id>/spec-freeze.json`, and the harness repo's own."""

from typing import Annotated

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SHA256, DateTime, One, Opt, Strict

NAME = "spec-freeze"



class Input(Strict):
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    repo: str
    path: str
    sha256: Annotated[str, Field(pattern=SHA256)]


class Model(Strict):
    schema_version: One
    change_id: Annotated[str, Field(pattern=r"^(CHG-[0-9]{4,}|HARNESS-SPEC-[0-9]{3,})$")]
    files: Annotated[dict[str, Annotated[str, Field(pattern=SHA256)]], Field(min_length=1)]
    requested_by: str
    approved_by: str
    approved_at: DateTime
    approval_reference: Opt[str] = None
    critic_verdict: Opt[str] = None
    supersedes: Opt[str] = None
    inputs: Opt[list[Input]] = None
