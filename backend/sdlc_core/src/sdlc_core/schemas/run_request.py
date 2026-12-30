"""run-request: `.harness/changes/<id>/requests/<request-id>.json`, version 1 (ADR-0014, D-96; owner, 2026-12-30).

What the API records, through `sdlc_state`, when someone asks for a node's run, so the worker's queue is derived from
state and survives a restart (REQ-STA-005). It names who asked, when and through which entry point, and the run once a
slot takes it. A run record keeps meaning a run that started.
"""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, DateTime, NotBool, Opt, Strict
from sdlc_core.schemas.run_record import RUN_ID

NAME = "run-request"


class Model(Strict):
    schema_version: Annotated[Literal[1], NotBool]
    request_id: Annotated[str, Field(pattern=RUN_ID)]
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    node: Annotated[str, Field(min_length=1)]
    requested_by: Annotated[str, Field(min_length=1, max_length=100)]
    requested_at: DateTime
    via: Literal["console", "cli", "actions"]
    run_id: Opt[Annotated[str, Field(pattern=RUN_ID)]] = None
