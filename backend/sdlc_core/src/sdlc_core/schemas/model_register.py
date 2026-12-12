"""model-register, version 2: `governance/models.yaml` (D-41, D-45, SDD §12).

Version 1's per-tool bindings are replaced by one `strands` binding per alias, which names the task
route that picks the model; `defaults` and `governance` are as in version 1. Version 1 is refused.
"""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import Date, Int, NotBool, Opt, Strict, Uri

NAME = "model-register"

# The task routes of SDD §12 (D-32, D-41).
Route = Literal["harness/fast", "harness/policy-classifier", "harness/reasoning", "harness/coding", "harness/bounded"]

Score = Annotated[float, Field(ge=0, le=1)]
PerMinute = Annotated[Int, Field(ge=1)]


class RateLimit(Strict):
    rpm: Opt[PerMinute] = None
    tpm: Opt[PerMinute] = None


class RateLimits(Strict):
    person: Opt[RateLimit] = None
    squad_node: Opt[RateLimit] = None
    model_tasks: Opt[RateLimit] = None


class Defaults(Strict):
    eval_threshold: Score
    allowed_regions: Annotated[list[str], Field(min_length=1)]
    gateway: Opt[Uri] = None
    rate_limits: Opt[RateLimits] = None


class StrandsBinding(Strict):
    route: Route


class Bindings(Strict):
    strands: StrandsBinding


class Governance(Strict):
    approved_by: str
    approved_on: Date
    evaluated_on: Opt[Date] = None
    review_by: Date
    eval_scores: dict[str, Score]
    data_classifications: list[Literal["public", "internal", "confidential", "restricted"]]
    notes: Opt[str] = None


class Alias(Strict):
    role: str
    description: Opt[str] = None
    disabled: Opt[bool] = None
    bindings: Bindings
    governance: Governance


class Model(Strict):
    version: Annotated[Literal[2], NotBool]
    defaults: Defaults
    aliases: dict[Annotated[str, Field(pattern=r"^(harness|tasks)/[a-z][a-z0-9-]+$")], Alias]
