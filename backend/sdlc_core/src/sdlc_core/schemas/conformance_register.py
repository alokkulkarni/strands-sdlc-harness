"""conformance-register: the per-change conformance and divergence register (REQ-GOV-009, SDD 02 §13)."""

import re
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import CHANGE_ID, SHA256, Date, DateTime, NotBool, Opt, Strict, Unique, require

NAME = "conformance-register"

NonEmpty = Annotated[str, Field(min_length=1)]

# `^CHANGE/[a-z0-9]+(-[a-z0-9]+)*$`, matched against the whole string (Python's `$` takes a final newline).
_CHANGE_ROW = re.compile(r"CHANGE/[a-z0-9]+(?:-[a-z0-9]+)*")

SchemaVersion = Annotated[Literal[1, 2, 3], NotBool]

class Upstream(Strict):
    path: NonEmpty
    sha256: Annotated[str, Field(pattern=SHA256)]

class Inspection(Strict):
    """`$defs/inspection` (owner decision 134, D-50)."""

    kind: Literal["inspection"]
    cite: Annotated[str, Field(pattern=r"^[^:/\\-][^:\\]*:L[1-9][0-9]*-L[1-9][0-9]*$")]
    reviewer: NonEmpty

class Debt(Strict):
    type: Literal["tech", "feature", "test", "doc", "security"]
    severity: Literal["critical", "high", "medium", "low"]
    owner: NonEmpty
    due: Date

class Row(Strict):
    """`$defs/row`."""

    requirement: NonEmpty
    status: Literal["met", "inspected", "partial", "diverged", "deferred", "dropped"]
    # `oneOf` an array or an object: the two can never both match, so a union is exact.
    evidence: list[str] | Inspection
    divergence: Opt[NonEmpty] = None
    debt: Opt[Debt] = None
    projects: Opt[Unique[Annotated[list[NonEmpty], Field(min_length=1)]]] = None

    @model_validator(mode="after")
    def _conditionals(self) -> Self:
        if self.status not in ("met", "inspected"):
            require(self, "divergence", "debt", because=f"for a {self.status} row")
        if self.status == "inspected":
            if not isinstance(self.evidence, Inspection):
                raise PydanticCustomError("inspection", "an inspected row's evidence must be an inspection")
        elif not isinstance(self.evidence, list):
            raise PydanticCustomError("type", "evidence must be array unless the row is inspected")
        if self.requirement.startswith("CHANGE/"):
            if not _CHANGE_ROW.fullmatch(self.requirement):
                raise PydanticCustomError(
                    "pattern",
                    'requirement must match pattern "^CHANGE/[a-z0-9]+(-[a-z0-9]+)*$"',
                )
            if self.status != "diverged":
                raise PydanticCustomError("const", "a change-level row's status must be equal to constant 'diverged'")
        return self

class Model(Strict):
    schema_version: SchemaVersion
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    generated_at: DateTime
    upstream: Annotated[list[Upstream], Field(min_length=1)]
    rows: Annotated[list[Row], Field(min_length=1)]
