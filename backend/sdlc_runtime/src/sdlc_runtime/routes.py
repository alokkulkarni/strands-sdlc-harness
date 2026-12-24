"""Task routes (SDD §12, §6.7): which route a node run uses, and LiteLLM's model list for the routes.

- `route_for`: a run's model choice, made once when the run starts (a running node keeps its model, D-55). A pin is
  used as it is; otherwise, once the plan's spend reaches 80% of its budget, an alias that opts in (`stepDown`) and
  whose `evalScores.economy` meets `defaults.evalThreshold` runs on `harness/economy`; every other run uses its alias's
  own route. The register already refuses `stepDown` on the aliases and routes that never step down (D-64).
- `model_list`: LiteLLM's `model_list`, rendered from the routes of the register's enabled aliases (a route only
  disabled aliases bind is left out: the kill switch, gateway-config render.test.ts:96), `harness/economy` and the
  pins in `governance/router-rules.json`. Each route is priced at its chain's dearest model and each pin at its
  model, from LiteLLM's own price map at the pinned version (D-33, owner 2026-12-23), so the key's hard stop is
  conservative.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import litellm
from sdlc_core.schemas.model_register import Model

ECONOMY = "harness/economy"
STEP_DOWN_AT = 0.8  # of the plan's budget (D-55)
KEY_PLACEHOLDER = "signer-replaces-this"  # the signing hop replaces it (M01 S-19); never a credential


@dataclass(frozen=True)
class Choice:
    """The run record's `model`: `{alias, route}`, or `{alias, pin}` for a pinned run (ADR-0013)."""

    alias: str
    route: str | None
    pin: str | None


def route_for(name: str, register: Model, *, spent: float, budget: float | None, pin: str | None = None) -> Choice:
    alias = register.aliases.get(name)
    if alias is None:
        raise KeyError(f"the register holds no alias {name}")
    if alias.disabled:
        raise KeyError(f"alias {name} is disabled")
    if pin is not None:
        return Choice(name, None, pin)
    strands = alias.bindings.strands
    near = budget is not None and spent >= STEP_DOWN_AT * budget
    scored = alias.governance.eval_scores.get("economy", 0.0) >= register.defaults.eval_threshold
    return Choice(name, ECONOMY if near and strands.step_down and scored else strands.route, None)


def chains(rules: Mapping[str, Any]) -> dict[str, list[str]]:
    """Each task route's model chain, best first, from the router's rules."""
    by_rule = {rule["alias"]: [rule["model"], *rule["fallback"]["to"]] for rule in rules["rules"]}
    return {route: by_rule[rule] for route, rule in rules["litellm_aliases"].items() if rule in by_rule}


def max_tokens_for(route: str, rules: Mapping[str, Any]) -> int:
    """The most a call of `route` writes (SDD §6.7; owner 2026-12-23: per route, beside the router's rules)."""
    value = rules.get("max_tokens", {}).get(route)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise KeyError(f"no max_tokens for {route} in the router's rules")
    return value


def _price(models: list[str]) -> dict[str, float]:
    missing = [m for m in models if m not in litellm.model_cost]
    if missing:
        raise ValueError(f"LiteLLM's price map has no price for {', '.join(missing)}")
    costs = [litellm.model_cost[m] for m in models]
    return {key: max(float(c[key]) for c in costs) for key in ("input_cost_per_token", "output_cost_per_token")}


def model_list(register: Model, rules: Mapping[str, Any], *, api_base: str) -> list[dict[str, Any]]:
    routes = sorted({a.bindings.strands.route for a in register.aliases.values() if not a.disabled} | {ECONOMY})
    chain_of = chains(rules)
    unruled = [route for route in routes if route not in chain_of]
    if unruled:
        raise ValueError(f"no router rule for {', '.join(unruled)}")

    def entry(name: str, model: str, priced: list[str], **more: Any) -> dict[str, Any]:
        params = {"model": f"anthropic/{model}", "api_base": api_base, "api_key": KEY_PLACEHOLDER, **_price(priced)}
        return {"model_name": name, "litellm_params": {**params, **more}}

    entries = [
        entry(route, rules["litellm_aliases"][route], chain_of[route], max_tokens=max_tokens_for(route, rules))
        for route in routes
    ]
    entries += [entry(pin, f"{rules['target']}/{model}", [model]) for pin, model in sorted(rules["pins"].items())]
    anthropic = rules["anthropic"]
    entries += [
        entry(pin, f"{anthropic['target']}/{model}", [model]) for pin, model in sorted(anthropic["pins"].items())
    ]
    return entries
