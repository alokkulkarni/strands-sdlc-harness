"""state-lock: a merge lock, `locks/<repo>.json` on the harness-state branch."""

from typing import Annotated

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, SLUG, DateTime, Int, One, Opt, Strict

NAME = "state-lock"


class Model(Strict):
    schema_version: One
    repo: Annotated[str, Field(pattern=SLUG)]
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    pr: Opt[Int] = None
    holder: str
    lease_until: DateTime
