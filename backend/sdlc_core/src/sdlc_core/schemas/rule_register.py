"""rule-register: the business rule register, `.harness/re/rules/register.json`."""

from typing import Annotated, Any, Literal

from pydantic import Field

from sdlc_core.schemas._base import DateTime, One, Open, Opt, Strict

NAME = "rule-register"


class Inconsistency(Open):
    with_: Opt[list[str]] = Field(default=None, alias="with")
    difference: Opt[str] = None


class Example(Open):
    given: dict[str, Any]
    expect: dict[str, Any]


class Rule(Strict):
    id: Annotated[str, Field(pattern=r"^BR-[A-Z0-9]+-[0-9]{3,}$")]
    name: str
    domain: str
    description: Opt[str] = None
    condition: str
    action: str
    inputs: Opt[list[str]] = None
    outputs: Opt[list[str]] = None
    sources: Annotated[list[Annotated[str, Field(pattern=r"^[^:]+:L[0-9]+(-L[0-9]+)?$")]], Field(min_length=1)]
    confidence: Literal["high", "medium", "low"]
    status: Literal["extracted", "reviewed", "sme-confirmed", "rejected", "superseded"]
    confirmed_by: Opt[str] = None
    confirmed_at: Opt[DateTime] = None
    via: Opt[Literal["lite-author-approval"]] = None
    duplicates: Opt[list[str]] = None
    inconsistency: Opt[Inconsistency] = None
    decision_table: Opt[str] = None
    gherkin: Opt[str] = None
    examples: Opt[list[Example]] = None
    numeric_semantics: Opt[str] = None


class Model(Strict):
    schema_version: One
    repo: str
    commit: Opt[str] = None
    extracted_at: DateTime
    rules: list[Rule]
