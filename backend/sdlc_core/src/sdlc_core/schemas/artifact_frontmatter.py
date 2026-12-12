"""artifact-frontmatter: the YAML frontmatter of the chain artifacts (REQ-GOV-010, SDD 02 §13)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import CHANGE_ID, SHA256, SLUG, AgentSession, Opt, Strict

NAME = "artifact-frontmatter"


class LoginAuthor(Strict):
    login: Annotated[str, Field(min_length=1)]


class AgentAuthor(Strict):
    """An intent's drafting agent (no change, so no agent session)."""

    agent: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")]


# `oneOf` the three: each refuses unknown keys and requires a key the others lack (an agent session
# requires squadSessionId, which an agent author may not have), so no item matches two and a union is exact.
Author = LoginAuthor | AgentSession | AgentAuthor


class Upstream(Strict):
    path: Annotated[str, Field(min_length=1)]
    sha256: Annotated[str, Field(pattern=SHA256)]


class Dependency(Strict):
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    repo: str
    path: str


class Model(Strict):
    stage: Literal["intent", "requirements", "sdd", "plan", "plan-node", "conformance", "solution-architecture"]
    # `type: [string, null]` and required: an intent has no change yet (the conditionals below).
    change_id: Annotated[str, Field(pattern=CHANGE_ID)] | None
    title: Opt[str] = None
    squad: Opt[Annotated[str, Field(pattern=SLUG)]] = None
    authors: Annotated[list[Author], Field(min_length=1)]
    upstream: list[Upstream]
    depends_on: Opt[list[Dependency]] = None

    @model_validator(mode="after")
    def _change_id_by_stage(self) -> Self:
        if self.stage == "intent":
            if self.change_id is not None:
                raise PydanticCustomError("type", "property 'changeId' must be null for an intent")
        elif self.change_id is None:
            raise PydanticCustomError(
                "type", "property 'changeId' must be string for stage '{stage}'", {"stage": self.stage}
            )
        return self
