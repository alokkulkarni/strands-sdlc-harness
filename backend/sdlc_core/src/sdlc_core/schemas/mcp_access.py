"""mcp-access: `governance/mcp-access.yaml`, default deny."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import SLUG, One, Opt, Strict, present

NAME = "mcp-access"

Role = Literal[
    "orchestrator",
    "analyst",
    "author",
    "designer",
    "coder",
    "tester",
    "reviewer",
    "release",
    "documenter",
    "mapper",
]


class Grant(Strict):
    role: Opt[Role] = None
    agent: Opt[Annotated[str, Field(pattern=SLUG)]] = None
    server: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")]
    # `oneOf` an array or the string: the two can never both match, so a union is exact.
    tools: Annotated[list[str], Field(min_length=1)] | Literal["all-read"]
    environments: Annotated[list[Literal["dev", "test", "staging", "none"]], Field(min_length=1)]
    reason: Opt[str] = None
    # The grant's tools that reach policy step 4 (D-59, SDD §9.4): names, all or none. Absent, its write tools.
    ask: Opt[Annotated[list[str], Field(min_length=1)] | Literal["all", "none"]] = None

    @model_validator(mode="after")
    def _role_or_agent(self) -> Self:
        # `oneOf: [{required: [role]}, {required: [agent]}]`: exactly one of the two.
        if present(self, "role") == present(self, "agent"):
            raise PydanticCustomError("role_or_agent", "must have exactly one of 'role' and 'agent'")
        return self


class Model(Strict):
    version: One
    default: Literal["deny"]
    grants: Annotated[list[Grant], Field(min_length=1)]
