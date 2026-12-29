"""Task routes (SDD §12, §6.7): the router's rules in `governance/router-rules.json` (promoted from M01's spike, the
economy rule added, owner 2026-12-23), checked offline as M01 checked them (S-19); the step-down to `harness/economy`
near the plan budget (D-55); and LiteLLM's model list rendered from register v2's routes, each priced at its chain's
dearest model from LiteLLM's own price map (D-33, owner 2026-12-23)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import litellm
import pytest
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_runtime.routes import (
    BUNDLED,
    ECONOMY,
    Choice,
    Routed,
    chains,
    choice_of,
    max_tokens_for,
    model_list,
    model_of,
    prices,
    route_for,
    routed,
)

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
CHAINS = chains(RULES)
OUTSIDE = {k for k in RULES["outside_region"] if not k.startswith("_")}
IN_REGION = {k for k in RULES.get("in_region", {}) if not k.startswith("_")}
CHAT = set(RULES.get("chat_completions", {}).get("models", []))
PRICES = prices(RULES)
QWEN = ["qwen.qwen3-coder-480b-a35b-v1:0", "qwen.qwen3-coder-next"]
GOLDEN = Path(__file__).resolve().parent / "golden" / "litellm-model-list.json"


# --- M01's offline checks, now on the governance file (S-19; spikes/tests/test_router_rules.py) -----------------------


def test_every_bedrock_model_is_an_eu_profile_or_has_an_owner_decision() -> None:
    """NFR-008: an EU profile, an in-region model the owner chose (Qwen on demand in eu-west-2 has no EU profile,
    owner 2026-12-29), or a recorded decision to process it outside the EU."""
    models = {m for chain in CHAINS.values() for m in chain} | set(RULES["pins"].values())
    outside = sorted(m for m in models if not m.startswith("eu.") and m not in OUTSIDE | IN_REGION)
    assert not outside, f"processed outside the EU with no recorded decision (NFR-008): {outside}"


def test_every_in_region_model_names_its_decision_and_is_a_base_model_not_a_profile() -> None:
    """A base model id is served in the gateway's own region, eu-west-2; a geo or global profile id is not."""
    for model, why in RULES.get("in_region", {}).items():
        if not model.startswith("_"):
            assert why.startswith("D-"), f"{model}: no decision id"
            assert model.split(".")[0] not in {"eu", "us", "apac", "global"}, f"{model} is a cross-region profile"


def test_no_chain_routes_outside_the_eu() -> None:
    """D-58: a model processed outside the EU (Fable 5.2's global profile) is reached by pin only, never in a chain."""
    for route, chain in CHAINS.items():
        assert not OUTSIDE & set(chain), f"{route}: {sorted(OUTSIDE & set(chain))} is pin-only (D-58)"


def test_every_outside_region_entry_names_its_decision() -> None:
    for model, why in RULES["outside_region"].items():
        if not model.startswith("_"):
            assert why.startswith("D-"), f"{model}: no decision id"


def test_no_rule_has_more_fallbacks_than_the_api_allows() -> None:
    for route, chain in CHAINS.items():
        assert len(chain) - 1 <= 2, f"{route}: {len(chain) - 1} fallbacks, the API allows 2"
        assert len(set(chain)) == len(chain), f"{route}: a model appears twice in its chain"


def test_every_chain_model_has_a_pin() -> None:
    pinned = set(RULES["pins"].values())
    for route, chain in CHAINS.items():
        assert set(chain) <= pinned, f"{route}: no pin for {sorted(set(chain) - pinned)}"


def test_no_rule_routes_to_the_anthropic_target() -> None:
    """D-29: the Anthropic API is reached by pin only; rules here all go to the Bedrock target."""
    assert RULES["target"] != RULES["anthropic"]["target"]
    anthropic_models = set(RULES["anthropic"]["pins"].values())
    for route, chain in CHAINS.items():
        assert not anthropic_models & set(chain), f"{route} chains an Anthropic API model"


def test_the_economy_rule_is_the_owners_chain() -> None:
    """SDD §12, D-55: Sonnet 5.5 → Sonnet 4.6, EU profiles; bound to no alias, only a step-down target."""
    assert CHAINS[ECONOMY] == ["eu.anthropic.claude-sonnet-5-5", "eu.anthropic.claude-sonnet-4-6"]
    assert all(a.bindings.strands.route != ECONOMY for a in REGISTER.aliases.values())


def test_every_route_the_register_binds_has_a_rule() -> None:
    bound = {a.bindings.strands.route for a in REGISTER.aliases.values()}
    assert bound - set(CHAINS) == set()


def test_the_bounded_rule_is_the_owners_qwen_chain_over_chat_completions() -> None:
    """Owner 2026-12-29 (amends D-41): the gateway speaks no Converse and never converts a body between schemas, and
    Nova Pro serves only its own Invoke body and Converse, so bounded is Qwen3 Coder 480B, then Qwen3 Coder Next, both
    on demand in eu-west-2 and served over OpenAI Chat Completions."""
    assert CHAINS["harness/bounded"] == QWEN
    assert set(QWEN) <= CHAT and set(QWEN) <= IN_REGION


def test_only_models_bedrock_serves_over_chat_completions_are_listed_so() -> None:
    """Claude on Bedrock takes the Messages format (S-19); a model is listed only when a chain or a pin uses it."""
    used = {m for chain in CHAINS.values() for m in chain} | set(RULES["pins"].values())
    assert CHAT <= used
    assert not any(".anthropic." in m or m.startswith("anthropic.") for m in CHAT)


# --- the step-down near the plan budget (SDD §6.7, D-55, D-64) --------------------------------------------------------


def register(**coder: Any) -> Model:
    """A fixture register: the threshold 0.8; harness/coder opts in with the given economy score."""
    data = read_data(ROOT / "governance/models.yaml")
    data["defaults"]["evalThreshold"] = 0.8
    entry = data["aliases"]["harness/coder"]
    entry["bindings"]["strands"]["stepDown"] = coder.get("step_down", True)
    entry["governance"]["evalScores"]["economy"] = coder.get("economy", 0.85)
    return Model.model_validate(data)


def test_an_opted_in_alias_that_meets_the_threshold_steps_down_at_80_percent() -> None:
    assert route_for("harness/coder", register(), spent=80.0, budget=100.0) == Choice("harness/coder", ECONOMY, None)


@pytest.mark.parametrize(
    ("name", "fixture", "spent", "budget", "pin", "expected"),
    [
        ("harness/coder", {"economy": 0.79}, 90.0, 100.0, None, "harness/coding"),  # below the threshold
        ("harness/coder", {"step_down": False}, 90.0, 100.0, None, "harness/coding"),  # not opted in
        ("harness/coder", {}, 79.99, 100.0, None, "harness/coding"),  # under 80%
        ("harness/coder", {}, 500.0, None, None, "harness/coding"),  # a plan without a budget (D-64)
        ("harness/critic", {}, 90.0, 100.0, None, "harness/reasoning"),  # a reviewer never steps down
    ],
)
def test_otherwise_the_alias_runs_on_its_own_route(
    name: str, fixture: dict[str, Any], spent: float, budget: float | None, pin: str | None, expected: str
) -> None:
    assert route_for(name, register(**fixture), spent=spent, budget=budget, pin=pin) == Choice(name, expected, None)


def test_a_pinned_run_names_its_pin_and_no_route() -> None:
    """D-64, ADR-0013: a pinned run is recorded as {alias, pin}; a pin never steps down."""
    pin = "harness/pin/claude-sonnet-5-5"
    assert route_for("harness/coder", register(), spent=95.0, budget=100.0, pin=pin) == Choice(
        "harness/coder", None, pin
    )


def test_an_alias_the_register_does_not_hold_or_has_disabled_is_refused() -> None:
    with pytest.raises(KeyError, match="harness/nobody"):
        route_for("harness/nobody", register(), spent=0.0, budget=None)
    data = read_data(ROOT / "governance/models.yaml")
    data["aliases"]["harness/coder"]["disabled"] = True
    with pytest.raises(KeyError, match="disabled"):
        route_for("harness/coder", Model.model_validate(data), spent=0.0, budget=None)


# --- LiteLLM's model list, rendered from the register's routes (owner 2026-12-23; D-33) ------------------------------


def test_a_stepped_down_choice_is_one_route_for_the_gateway_the_tally_and_max_tokens() -> None:
    """Advisor 2026-12-24: after a step-down the alias and the route differ; everything but the record's alias
    follows the route, so the gateway's model, the tally's chain and a call's max_tokens never drift apart."""
    choice = route_for("harness/coder", register(), spent=80.0, budget=100.0)
    assert routed(choice, RULES, REGISTER) == Routed(
        model={"alias": "harness/coder", "route": ECONOMY},
        name=ECONOMY,
        chain=chains(RULES)[ECONOMY],
        max_tokens=max_tokens_for(ECONOMY, RULES),
    )


def test_a_records_model_is_its_choice_again_so_a_resume_keeps_its_route_whatever_the_plan_spent() -> None:
    """D-55: a running node keeps its model; a resume routes the record's choice, never a new route_for."""
    model = {"alias": "harness/coder", "route": "harness/coding"}
    assert choice_of(model) == Choice("harness/coder", "harness/coding", None)
    assert model_of(choice_of(model)) == model
    assert routed(choice_of(model), RULES, REGISTER).chain == chains(RULES)["harness/coding"]


def test_a_pinned_choice_is_recorded_without_a_route_and_runs_on_its_one_model_at_its_aliass_max_tokens() -> None:
    """Owner 2026-12-24: a pinned run (D-28) writes at most what its alias's own route does; its chain is the pin's
    model (a pin skips the rules)."""
    pin = "harness/pin/claude-opus-5-5"
    choice = route_for("harness/coder", REGISTER, spent=0.0, budget=None, pin=pin)
    assert model_of(choice) == {"alias": "harness/coder", "pin": pin}  # no `route: None` (D-63)
    assert choice_of(model_of(choice)) == choice
    assert routed(choice, RULES, REGISTER) == Routed(
        model={"alias": "harness/coder", "pin": pin},
        name=pin,
        chain=[RULES["pins"][pin]],
        max_tokens=max_tokens_for("harness/coding", RULES),
    )


def test_an_anthropic_pin_runs_on_its_anthropic_model_and_an_unknown_pin_is_refused() -> None:
    pin = next(iter(RULES["anthropic"]["pins"]))
    assert routed(Choice("harness/coder", None, pin), RULES, REGISTER).chain == [RULES["anthropic"]["pins"][pin]]
    with pytest.raises(KeyError, match="no pin harness/pin/nothing"):
        routed(Choice("harness/coder", None, "harness/pin/nothing"), RULES, REGISTER)


@pytest.mark.parametrize(
    "model",
    [{"alias": "harness/coding"}, {"alias": "harness/coding", "route": "harness/coding", "pin": "harness/pin/x"}, {}],
)
def test_a_record_model_with_neither_or_both_of_route_and_pin_is_no_choice(model: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="exactly one of route and pin"):
        choice_of(model)


@pytest.mark.parametrize(
    "choice",
    [Choice("harness/coder", "harness/coding", None), Choice("harness/coder", None, "harness/pin/claude-opus-5-5")],
)
def test_a_resumed_choice_whose_alias_is_disabled_or_gone_is_not_routed(choice: Choice) -> None:
    """Security review 2026-12-24: the kill switch holds on a resume too, which routes the record's choice without
    route_for."""
    data = read_data(ROOT / "governance/models.yaml")
    data["aliases"]["harness/coder"]["disabled"] = True
    with pytest.raises(KeyError, match="alias harness/coder is disabled"):
        routed(choice, RULES, Model.model_validate(data))
    del data["aliases"]["harness/coder"]
    with pytest.raises(KeyError, match="the register holds no alias harness/coder"):
        routed(choice, RULES, Model.model_validate(data))


def test_a_route_with_no_chain_is_not_routed() -> None:
    with pytest.raises(KeyError, match="no chain"):
        routed(Choice("tasks/bulk-summarise", "harness/nothing", None), RULES, REGISTER)


def test_a_bounded_choice_runs_on_the_qwen_chain_at_its_own_max_tokens() -> None:
    choice = route_for("tasks/bulk-summarise", REGISTER, spent=0.0, budget=None)
    assert routed(choice, RULES, REGISTER) == Routed(
        model={"alias": "tasks/bulk-summarise", "route": "harness/bounded"},
        name="harness/bounded",
        chain=QWEN,
        max_tokens=max_tokens_for("harness/bounded", RULES),
    )


def dearest(models: list[str]) -> tuple[float, float]:
    rates = [PRICES[m] for m in models]
    return max(p["input_cost_per_token"] for p in rates), max(p["output_cost_per_token"] for p in rates)


SIGNER = "http://agentcore-signer:8080/inference"


def rendered(**over: Any) -> dict[str, dict[str, Any]]:
    entries = model_list(REGISTER, {**RULES, **over}, api_base=SIGNER)
    return {e["model_name"]: e["litellm_params"] for e in entries}


def test_each_route_economy_included_reaches_its_rule_priced_at_its_dearest_model() -> None:
    entries = rendered()
    for route in ("harness/fast", "harness/policy-classifier", "harness/reasoning", "harness/coding", ECONOMY):
        params = entries[route]
        assert params["model"] == f"anthropic/{RULES['litellm_aliases'][route]}"
        assert (params["input_cost_per_token"], params["output_cost_per_token"]) == dearest(CHAINS[route])
        assert params["api_base"] == SIGNER
    assert entries[ECONOMY]["input_cost_per_token"] == PRICES["eu.anthropic.claude-sonnet-4-6"]["input_cost_per_token"]


def test_the_bounded_route_reaches_its_rule_over_chat_completions_priced_at_its_dearest_model() -> None:
    """LiteLLM's OpenAI provider posts to {api_base}/chat/completions, the gateway's /inference/v1/chat/completions."""
    params = rendered()["harness/bounded"]
    assert params["model"] == "openai/harness-bounded"
    assert params["api_base"] == f"{SIGNER}/v1"
    assert (params["input_cost_per_token"], params["output_cost_per_token"]) == dearest(QWEN)
    assert params["max_tokens"] == max_tokens_for("harness/bounded", RULES)


def test_each_pin_reaches_its_model_priced_at_that_model() -> None:
    entries = rendered()
    for pin, model in RULES["pins"].items():
        dialect, base = ("openai", f"{SIGNER}/v1") if model in CHAT else ("anthropic", SIGNER)
        assert entries[pin]["model"] == f"{dialect}/{RULES['target']}/{model}"
        assert entries[pin]["api_base"] == base
        assert entries[pin]["input_cost_per_token"] == PRICES[model]["input_cost_per_token"]
    for pin, model in RULES["anthropic"]["pins"].items():
        assert entries[pin]["model"] == f"anthropic/{RULES['anthropic']['target']}/{model}"
        assert entries[pin]["output_cost_per_token"] == PRICES[model]["output_cost_per_token"]


def test_a_route_only_disabled_aliases_bind_is_left_out() -> None:
    """gateway-config render.test.ts:96 (the kill switch): a disabled alias is not routed. In v2 aliases share routes,
    so a route goes when every alias bound to it is disabled; one alias of a shared route is stopped by route_for."""
    data = read_data(ROOT / "governance/models.yaml")
    fast = [name for name, a in data["aliases"].items() if a["bindings"]["strands"]["route"] == "harness/fast"]
    assert fast
    for name in fast:
        data["aliases"][name]["disabled"] = True
    names = {e["model_name"] for e in model_list(Model.model_validate(data), RULES, api_base="http://x")}
    assert "harness/fast" not in names and "harness/policy-classifier" in names


def test_every_route_has_a_realistic_max_tokens_and_its_entry_carries_it() -> None:
    """SDD §6.7: the gateway reserves calls in flight times max_tokens against the run key, so each route sets one; kept
    beside the rules, not in them, which are AgentCore's shapes (owner 2026-12-23: per route, rendered too)."""
    assert set(RULES["max_tokens"]) == set(RULES["litellm_aliases"])
    assert all(isinstance(n, int) and 256 <= n <= 64000 for n in RULES["max_tokens"].values())
    entries = rendered()
    for route in RULES["litellm_aliases"]:
        assert entries[route]["max_tokens"] == max_tokens_for(route, RULES)


def test_a_route_with_no_max_tokens_is_refused() -> None:
    with pytest.raises(KeyError, match="no max_tokens for harness/nothing"):
        max_tokens_for("harness/nothing", RULES)


def test_the_rendered_list_holds_no_credential() -> None:
    """CLAUDE.md 18: the signing hop replaces the placeholder; no key is rendered."""
    assert {params["api_key"] for params in rendered().values()} == {"signer-replaces-this"}


def test_a_route_with_no_rule_or_a_model_with_no_price_is_refused() -> None:
    unruled = {k: v for k, v in RULES["litellm_aliases"].items() if k != "harness/bounded"}
    with pytest.raises(ValueError, match="harness/bounded"):
        model_list(REGISTER, {**RULES, "litellm_aliases": unruled}, api_base="http://x")
    unpriced = {**RULES, "pins": {**RULES["pins"], "harness/pin/nothing": "eu.example.no-such-model"}}
    with pytest.raises(ValueError, match="no-such-model"):
        rendered(pins=unpriced["pins"])


def test_a_chain_that_mixes_the_messages_and_chat_completions_formats_is_refused() -> None:
    """The gateway falls back within a rule with the request's own body and never converts one schema into another,
    so a rule's models share a format (AgentCore inference targets, 2026-12-29)."""
    with pytest.raises(ValueError, match="harness/bounded mixes"):
        rendered(chat_completions={"models": QWEN[:1]})  # Qwen3 Coder Next left in the Messages format


def test_the_rendered_model_list_is_its_golden_file() -> None:
    """render.test.ts:25 (the model list only; teams and keys are M07's): the whole list LiteLLM is given, so any
    change to a route, pin, price or max_tokens shows in review."""
    entries = model_list(REGISTER, RULES, api_base=SIGNER)
    assert json.loads(GOLDEN.read_text()) == entries


# --- One price source (owner 2026-12-24): the map bundled at LiteLLM's pin, and reviewed overrides for what it lacks --


def test_prices_are_the_pins_bundled_map_and_the_rules_overrides_for_what_it_lacks() -> None:
    fable = "global.anthropic.claude-fable-5-2"
    assert fable not in BUNDLED  # LiteLLM 1.106.12 predates Fable 5.2
    assert PRICES[fable]["input_cost_per_token"] == RULES["prices"][fable]["input_cost_per_token"]
    assert PRICES["eu.anthropic.claude-opus-5-5"] == BUNDLED["eu.anthropic.claude-opus-5-5"]
    assert "_comment" not in PRICES


def test_every_model_the_rules_name_has_a_price() -> None:
    models = {m for chain in CHAINS.values() for m in chain} | set(RULES["pins"].values())
    models |= set(RULES["anthropic"]["pins"].values())
    assert sorted(m for m in models if m not in PRICES) == []


def test_an_override_of_a_model_the_pin_already_prices_is_refused() -> None:
    """An override fills a gap; it never moves a pinned price."""
    rate = {"input_cost_per_token": 1e-6, "output_cost_per_token": 1e-6}
    with pytest.raises(ValueError, match=r"eu\.anthropic\.claude-opus-5-5"):
        prices({"prices": {"eu.anthropic.claude-opus-5-5": rate}})


@pytest.mark.parametrize(
    "rate",
    [
        {"output_cost_per_token": 1e-6},
        {"input_cost_per_token": -1e-6, "output_cost_per_token": 1e-6},
        {"input_cost_per_token": True, "output_cost_per_token": 1e-6},
        {"input_cost_per_token": "1e-6", "output_cost_per_token": 1e-6},
        {"input_cost_per_token": 1e-6, "output_cost_per_token": 1e-6, "cache_read_input_token_cost": float("nan")},
    ],
)
def test_an_override_without_a_finite_input_and_output_rate_is_refused(rate: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"eu\.example\.new"):
        prices({"prices": {"eu.example.new": rate}})


def test_the_model_list_never_reads_the_map_litellm_fetched_at_import(monkeypatch: pytest.MonkeyPatch) -> None:
    before = rendered()
    monkeypatch.setitem(litellm.model_cost, "eu.anthropic.claude-opus-5-5", {"input_cost_per_token": 1.0})
    monkeypatch.delitem(litellm.model_cost, "global.anthropic.claude-fable-5-2", raising=False)
    assert rendered() == before
