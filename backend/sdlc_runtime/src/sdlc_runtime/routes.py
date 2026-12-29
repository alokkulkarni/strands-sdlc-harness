"""Task routes (SDD §12, §6.7): which route a node run uses, and LiteLLM's model list for the routes.

- `route_for`: a run's model choice, made once when the run starts (a running node keeps its model, D-55). A pin is
  used as it is; otherwise, once the plan's spend reaches 80% of its budget, an alias that opts in (`stepDown`) and
  whose `evalScores.economy` meets `defaults.evalThreshold` runs on `harness/economy`; every other run uses its alias's
  own route. The register already refuses `stepDown` on the aliases and routes that never step down (D-64).
- `model_list`: LiteLLM's `model_list`, rendered from the routes of the register's enabled aliases (a route only
  disabled aliases bind is left out: the kill switch, gateway-config render.test.ts:96), `harness/economy` and the
  pins in `governance/router-rules.json`. Each route is priced at its chain's dearest model and each pin at its
  model, from `prices` (D-33), so the key's hard stop is conservative. An entry whose models the rules list under
  `chat_completions` goes through LiteLLM's OpenAI provider to the gateway's `/inference/v1`, every other through its
  Anthropic provider (D-75): a chain never mixes the two, since the gateway falls back with the request's own body.
- `prices`: the one price map of the tally and the model list (owner 2026-12-24): the map bundled in LiteLLM at its
  exact pin, never `litellm.model_cost` (fetched from LiteLLM's main branch at import), and the router rules'
  reviewed `prices` for models the pin lacks. An override fills a gap; it never moves a pinned price.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from litellm.litellm_core_utils.get_model_cost_map import GetModelCostMap
from sdlc_core.schemas.model_register import Model

ECONOMY = "harness/economy"
STEP_DOWN_AT = 0.8  # of the plan's budget (D-55)
KEY_PLACEHOLDER = "signer-replaces-this"  # the signing hop replaces it (M01 S-19); never a credential
BUNDLED: Mapping[str, Mapping[str, Any]] = GetModelCostMap.load_local_model_cost_map()
RATES = (
    "input_cost_per_token",
    "output_cost_per_token",
    "cache_read_input_token_cost",
    "cache_creation_input_token_cost",
)


def _rate(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def prices(rules: Mapping[str, Any]) -> Mapping[str, Mapping[str, Any]]:
    """The bundled map with the rules' overrides, each checked: a model the pin does not price, a finite rate of 0 or
    more for input and output, and only those rates the tally reads."""
    overrides = {m: r for m, r in rules.get("prices", {}).items() if not m.startswith("_")}
    for model, rate in overrides.items():
        if model in BUNDLED:
            raise ValueError(f"{model} has LiteLLM's pinned price: an override never moves it")
        known = isinstance(rate, Mapping) and set(rate) <= set(RATES) and all(_rate(v) for v in rate.values())
        if not known or not {RATES[0], RATES[1]} <= set(rate):
            raise ValueError(f"{model}: an override names finite input and output rates, and only {', '.join(RATES)}")
    return {**BUNDLED, **overrides}


@dataclass(frozen=True)
class Choice:
    """The run record's `model`: `{alias, route}`, or `{alias, pin}` for a pinned run (ADR-0013)."""

    alias: str
    route: str | None
    pin: str | None


def _enabled(name: str, register: Model) -> Any:
    """The register's alias `name`, refused when it holds none or has disabled it (the kill switch)."""
    alias = register.aliases.get(name)
    if alias is None:
        raise KeyError(f"the register holds no alias {name}")
    if alias.disabled:
        raise KeyError(f"alias {name} is disabled")
    return alias


def route_for(name: str, register: Model, *, spent: float, budget: float | None, pin: str | None = None) -> Choice:
    alias = _enabled(name, register)
    if pin is not None:
        return Choice(name, None, pin)
    strands = alias.bindings.strands
    near = budget is not None and spent >= STEP_DOWN_AT * budget
    scored = alias.governance.eval_scores.get("economy", 0.0) >= register.defaults.eval_threshold
    return Choice(name, ECONOMY if near and strands.step_down and scored else strands.route, None)


def model_of(choice: Choice) -> dict[str, str]:
    """The run record's `model` for `choice`: `{alias, route}`, or `{alias, pin}` (D-63: exactly one of the two)."""
    if choice.pin is not None:
        return {"alias": choice.alias, "pin": choice.pin}
    return {"alias": choice.alias, "route": str(choice.route)}


def choice_of(model: Mapping[str, Any]) -> Choice:
    """A record's `model` as the choice it was (D-55: a running node keeps its model)."""
    route, pin = model.get("route"), model.get("pin")
    if (route is None) == (pin is None):
        raise ValueError(f"a run's model names exactly one of route and pin (D-63), not {dict(model)}")
    return Choice(str(model["alias"]), route, pin)


@dataclass(frozen=True)
class Routed:
    """One choice as everything in a run uses it: the record's `model`, the name the gateway is asked for, the tally's
    chain and the most a call writes. Only the record's alias differs from the route after a step-down."""

    model: dict[str, str]
    name: str
    chain: list[str]
    max_tokens: int


def routed(choice: Choice, rules: Mapping[str, Any], register: Model) -> Routed:
    """A pinned run (D-28) runs on its pin's one model, Bedrock or Anthropic target, at its alias's own route's
    max_tokens (owner 2026-12-24); any other on its route's chain. A resume routes its record's choice, so the kill
    switch is checked here too (security review 2026-12-24)."""
    alias = _enabled(choice.alias, register)
    if choice.pin is not None:
        pins = {**rules["pins"], **rules["anthropic"]["pins"]}
        if choice.pin not in pins:
            raise KeyError(f"the router's rules hold no pin {choice.pin}")
        bound = alias.bindings.strands.route
        return Routed(model_of(choice), choice.pin, [pins[choice.pin]], max_tokens_for(bound, rules))
    route = str(choice.route)
    chain = chains(rules).get(route)
    if chain is None:
        raise KeyError(f"{route} has no chain in the router's rules")
    return Routed(model_of(choice), route, chain, max_tokens_for(route, rules))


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


def _price(models: list[str], priced: Mapping[str, Mapping[str, Any]]) -> dict[str, float]:
    missing = [m for m in models if m not in priced]
    if missing:
        raise ValueError(f"no price for {', '.join(missing)}: LiteLLM's pinned map lacks it and no override names it")
    return {key: max(float(priced[m][key]) for m in models) for key in RATES[:2]}


def _dialect(name: str, models: list[str], rules: Mapping[str, Any]) -> str:
    """LiteLLM's provider for an entry: `openai` when every model is served over Chat Completions, else `anthropic`."""
    chat = set(rules.get("chat_completions", {}).get("models", []))
    formats = {model in chat for model in models}
    if len(formats) != 1:
        raise ValueError(f"{name} mixes Chat Completions and Messages models: a rule falls back with one body (D-75)")
    return "openai" if formats == {True} else "anthropic"


def model_list(register: Model, rules: Mapping[str, Any], *, api_base: str) -> list[dict[str, Any]]:
    routes = sorted({a.bindings.strands.route for a in register.aliases.values() if not a.disabled} | {ECONOMY})
    chain_of = chains(rules)
    unruled = [route for route in routes if route not in chain_of]
    if unruled:
        raise ValueError(f"no router rule for {', '.join(unruled)}")

    priced_at = prices(rules)

    def entry(name: str, model: str, priced: list[str], **more: Any) -> dict[str, Any]:
        rates = _price(priced, priced_at)
        dialect = _dialect(name, priced, rules)
        base = f"{api_base}/v1" if dialect == "openai" else api_base  # LiteLLM's OpenAI provider adds /chat/completions
        params = {"model": f"{dialect}/{model}", "api_base": base, "api_key": KEY_PLACEHOLDER, **rates}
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
