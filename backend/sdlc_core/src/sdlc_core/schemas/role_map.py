"""role-map: `governance/roles.yaml`, version 1 (ADR-0014 decision 4, read as ADR-0015 says; D-98; REQ-CON-001).

The identity provider's groups, from the ID token's `groups` claim, mapped to the roles of requirements §2. The groups
are placeholders until an identity provider is chosen (D-18). A person in several groups has the highest of their roles.
"""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import One, Strict

NAME = "role-map"

Role = Literal["viewer", "operator", "approver", "maintainer", "platform-admin"]


class Model(Strict):
    version: One
    groups: Annotated[dict[Annotated[str, Field(min_length=1, max_length=256)], Role], Field(min_length=1)]
