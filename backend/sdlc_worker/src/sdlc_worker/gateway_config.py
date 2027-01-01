"""The gateway's config, rendered from the register, the router's rules and the platform's squads (D-94, REQ-SEC-008,
REQ-SQD-007, REQ-MCP-003), in place of M01's hand-edited `spikes/gateway/litellm.yaml` (D-87).

- **The model list** is `sdlc_runtime.routes.model_list` (M06), every entry through the signing hop.
- **Settings** are the stack's (SDD §14, REQ-MDL-003): the otel callback with message logging off, so the gateway's
  spans carry no content, and every tag header the runtime sends as a spend tag. The master key and database come from
  the environment, so the file holds no secret.
- **Rate-limit classes** (owner 2027-01-01: carried, none set in `governance/models.yaml`): the person class is every
  key's default and the largest class the upper bound (gateway-config render.test.ts:217); the broker gives a run key
  the `squadNode` class.
- **Teams**: one per squad, `<platform>/<squad>`, with every served model and the squad's monthly budget
  (REQ-SQD-007). Its ID is its alias: the pinned gateway takes a chosen `team_id`, and it mints a key for a team that
  does not exist, so the broker must name the squad's team itself, from this render.

A problem anywhere renders nothing (`RenderError`, naming each rule and where).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sdlc_core.schemas import validate_schema
from sdlc_core.schemas.model_register import Model
from sdlc_runtime.gateway import TAG_HEADERS
from sdlc_runtime.routes import model_list

SIGNER = "http://agentcore-signer:8080/inference"  # the signing hop (D-27); only the gateway reaches it
STUB = {
    "model_name": "stub",
    "litellm_params": {"model": "openai/stub", "mock_response": "stub reply", "api_key": "unused"},
}


@dataclass(frozen=True)
class Issue:
    rule: str
    path: str
    message: str


class RenderError(Exception):
    """The register, the rules or a squad failed a rule: nothing is rendered."""

    def __init__(self, issues: Sequence[Issue]) -> None:
        self.issues = list(issues)
        super().__init__(f"{len(self.issues)} problem(s): " + ", ".join(f"{i.rule} {i.path}" for i in self.issues))


@dataclass(frozen=True)
class Rendered:
    """LiteLLM's config file, the teams the admin API creates, and the rate-limit classes by name."""

    litellm: dict[str, Any]
    teams: list[dict[str, Any]]
    key_classes: dict[str, dict[str, int]]
    warnings: list[str] = field(default_factory=list)


def _classes(register: Model) -> dict[str, dict[str, int]]:
    limits = register.defaults.rate_limits
    if limits is None:
        return {}
    out: dict[str, dict[str, int]] = {}
    for name, limit in limits.model_dump(by_alias=True, exclude_none=True).items():
        given = {f"{k}_limit": int(v) for k, v in limit.items() if k in ("rpm", "tpm")}
        if given:
            out[name] = given
    return out


def _bound(classes: Mapping[str, Mapping[str, int]]) -> dict[str, int]:
    bound: dict[str, int] = {}
    for limit in classes.values():
        for key, value in limit.items():
            bound[key] = max(bound.get(key, 0), value)
    return bound


def _teams(
    squads: Sequence[Mapping[str, Any]], models: list[str], issues: list[Issue], warnings: list[str]
) -> list[dict[str, Any]]:
    teams: list[dict[str, Any]] = []
    for i, squad in enumerate(squads):
        problems = validate_schema("squad", squad).issues
        if problems:
            issues.extend(Issue("squad", f"/squads/{i}{p.path}", p.message) for p in problems)
            continue
        alias = f"{squad['platform']}/{squad['id']}"  # squad IDs repeat across platforms on one gateway
        if any(t["team_alias"] == alias for t in teams):
            issues.append(Issue("team-duplicate", f"/squads/{i}", f"squad {alias} is listed twice"))
            continue
        team: dict[str, Any] = {"team_id": alias, "team_alias": alias, "models": models}
        budget = (squad.get("budgets") or {}).get("monthlyUsd")
        if budget is None:
            warnings.append(f"squad {alias} has no monthly budget: its team is unbounded")
        else:
            team |= {"max_budget": float(budget), "budget_duration": "1mo"}
        teams.append(team | {"metadata": {"platform": squad["platform"], "squad": squad["id"]}})
    return teams


def render(
    register: Model,
    rules: Mapping[str, Any],
    *,
    squads: Sequence[Mapping[str, Any]] = (),
    stub: bool = False,
    api_base: str = SIGNER,
) -> Rendered:
    issues: list[Issue] = []
    try:
        models = model_list(register, rules, api_base=api_base)
    except (ValueError, KeyError) as error:
        raise RenderError([Issue("model-list", "/", str(error).strip("'\""))]) from error
    classes = _classes(register)
    warnings: list[str] = []
    teams = _teams(squads, sorted(m["model_name"] for m in models), issues, warnings)
    if issues:
        raise RenderError(issues)
    settings: dict[str, Any] = {
        "drop_params": True,
        "callbacks": ["otel"],
        "turn_off_message_logging": True,  # SDD §14: no prompt or completion on the gateway's spans (otel NO_CONTENT)
        "extra_spend_tag_headers": list(TAG_HEADERS),
    }
    if "person" in classes:
        settings["default_key_generate_params"] = dict(classes["person"])
    if classes:
        settings["upperbound_key_generate_params"] = _bound(classes)
    return Rendered(
        litellm={
            "model_list": [*models, *([STUB] if stub else [])],
            "litellm_settings": settings,
            "general_settings": {
                "master_key": "os.environ/LITELLM_MASTER_KEY",
                "database_url": "os.environ/DATABASE_URL",
            },
        },
        teams=teams,
        key_classes=classes,
        warnings=warnings,
    )
