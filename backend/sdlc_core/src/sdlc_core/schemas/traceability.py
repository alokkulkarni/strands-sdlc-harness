"""traceability: the matrix, `.harness/changes/<id>/traceability.json`."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import CHANGE_ID, NotBool, Open, Opt, Strict

NAME = "traceability"

Outcome = Literal["pass", "fail", "skipped"]

# `enum: [1, 2]`. A `Literal` takes `True` for 1 (they hash alike), which the schema refuses.
SchemaVersion = Annotated[Literal[1, 2], NotBool]

class AcceptanceCriterion(Strict):
    id: str
    tests: list[str]
    code: list[Annotated[str, Field(pattern=r"^[^:]+:L[0-9]+(-L[0-9]+)?$")]]
    status: Opt[Literal["covered", "missing-test", "missing-code"]] = None
    results: Opt[dict[str, Outcome]] = None
    projects: Opt[dict[str, dict[str, Outcome]]] = None

class Requirement(Strict):
    id: Annotated[str, Field(pattern=r"^(REQ-[A-Z0-9]+-[0-9]{3,}|NFR-[0-9]{3,})$")]
    in_scope: bool
    acceptance_criteria: list[AcceptanceCriterion]

class UnmappedHunk(Open):
    """No `additionalProperties: false`: other properties are allowed."""

    location: str
    classification: Literal["creep", "test-support", "refactor", "generated"]
    note: Opt[str] = None

class Model(Strict):
    schema_version: SchemaVersion
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    base: str
    head: str
    requirements: list[Requirement]
    unmapped_hunks: list[UnmappedHunk]
