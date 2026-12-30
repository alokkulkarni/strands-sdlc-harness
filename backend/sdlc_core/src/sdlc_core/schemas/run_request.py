"""run-request: `.harness/changes/<id>/requests/<request-id>.json`, version 1 (ADR-0014, D-96; owner, 2026-12-30).

What the worker records, through `sdlc_state` on the change branch, when a person asks the API for a node's run, so the
worker's queue is derived from state and survives a restart (REQ-STA-005). It names who asked, when and through which
entry point, and the run once a slot takes it, or why it was closed. A run record keeps meaning a run that started.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import CHANGE_ID, DateTime, NotBool, Opt, Strict
from sdlc_core.schemas.run_record import RUN_ID

NAME = "run-request"


class Closed(Strict):
    """Why a request no slot took was closed (D-96): its requester cancelled it, or its node can no longer run."""

    reason: Literal["cancelled", "not-runnable"]
    at: DateTime
    by: Opt[Annotated[str, Field(min_length=1, max_length=100)]] = None

    @model_validator(mode="after")
    def _cancelled_by_someone(self) -> Self:
        if self.reason == "cancelled" and self.by is None:
            raise PydanticCustomError("required", "a cancelled request names who cancelled it")
        return self


class Model(Strict):
    schema_version: Annotated[Literal[1], NotBool]
    request_id: Annotated[str, Field(pattern=RUN_ID)]
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    node: Annotated[str, Field(min_length=1)]
    requested_by: Annotated[str, Field(min_length=1, max_length=100)]
    requested_at: DateTime
    via: Literal["console", "cli", "actions"]
    run_id: Opt[Annotated[str, Field(pattern=RUN_ID)]] = None
    closed: Opt[Closed] = None

    @model_validator(mode="after")
    def _taken_or_closed(self) -> Self:
        if self.run_id is not None and self.closed is not None:
            raise PydanticCustomError("not", "a request is taken by a run or closed, not both")
        return self
