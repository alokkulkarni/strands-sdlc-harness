"""intent-acceptance: `intents/<slug>.json` on the harness-state branch."""

from typing import Annotated

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SHA256, DateTime, One, Opt, Strict

NAME = "intent-acceptance"



class Model(Strict):
    schema_version: One
    path: Annotated[str, Field(pattern=r"^intent/[a-z0-9][a-z0-9-]*\.md$")]
    sha256: Annotated[str, Field(pattern=SHA256)]
    pr: Opt[str] = None
    reviewed_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]
    ref: str
    approver: Annotated[str, Field(min_length=1)]
    accepted_at: Opt[DateTime] = None
    # `type: [string, null]`, required: null is a value here, not an absence.
    consumed_by: Annotated[str, Field(pattern=CHANGE_ID)] | None
