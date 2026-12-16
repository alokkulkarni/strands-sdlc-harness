"""S-19 offline: the router's rule data and the LiteLLM config agree, and both keep NFR-008's region pin.

No gateway needed. ``router_rules.json`` records the AgentCore rules as created; ``litellm.yaml`` is what agents
reach. These checks fail closed: a model processed outside the EU must carry an owner decision (D-29, D-30).
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

GATEWAY = Path(__file__).resolve().parents[1] / "gateway"
RULES = json.loads((GATEWAY / "router_rules.json").read_text())
LITELLM = {m["model_name"]: m["litellm_params"] for m in yaml.safe_load((GATEWAY / "litellm.yaml").read_text())["model_list"]}
CHAINS = {r["alias"]: [r["model"], *r["fallback"]["to"]] for r in RULES["rules"]}


def test_every_bedrock_model_is_an_eu_profile_or_has_an_owner_decision() -> None:
    models = {m for chain in CHAINS.values() for m in chain} | set(RULES["pins"].values())
    approved = {k for k in RULES["outside_region"] if not k.startswith("_")}
    outside = sorted(m for m in models if not m.startswith("eu.") and m not in approved)
    assert not outside, f"processed outside the EU with no recorded decision (NFR-008): {outside}"


def test_no_chain_routes_outside_the_eu() -> None:
    """D-58: a model processed outside the EU (Fable 5.2's global profile) is reached by pin only, never in a chain."""
    approved = {k for k in RULES["outside_region"] if not k.startswith("_")}
    for alias, chain in CHAINS.items():
        assert not approved & set(chain), f"{alias}: {sorted(approved & set(chain))} is pin-only (D-58)"


def test_every_outside_region_entry_names_its_decision() -> None:
    for model, why in RULES["outside_region"].items():
        if not model.startswith("_"):
            assert why.startswith("D-"), f"{model}: no decision id"


def test_no_rule_has_more_fallbacks_than_the_api_allows() -> None:
    for alias, chain in CHAINS.items():
        assert len(chain) - 1 <= 2, f"{alias}: {len(chain) - 1} fallbacks, the API allows 2"
        assert len(set(chain)) == len(chain), f"{alias}: a model appears twice in its chain"


def test_every_chain_model_has_a_pin() -> None:
    pinned = set(RULES["pins"].values())
    for alias, chain in CHAINS.items():
        assert set(chain) <= pinned, f"{alias}: no pin for {sorted(set(chain) - pinned)}"


def test_every_task_alias_reaches_its_rule_through_litellm() -> None:
    for alias, rule_alias in RULES["litellm_aliases"].items():
        assert rule_alias in CHAINS, f"{alias} names {rule_alias}, which has no rule"
        assert alias in LITELLM, f"{alias} missing from litellm.yaml"
        assert LITELLM[alias]["model"] == f"anthropic/{rule_alias}"


def test_every_pin_reaches_its_model_through_litellm() -> None:
    expected = {pin: f"anthropic/{RULES['target']}/{m}" for pin, m in RULES["pins"].items()}
    expected |= {pin: f"anthropic/{RULES['anthropic']['target']}/{m}" for pin, m in RULES["anthropic"]["pins"].items()}
    for pin, model in expected.items():
        assert pin in LITELLM, f"{pin} missing from litellm.yaml"
        assert LITELLM[pin]["model"] == model, f"{pin}: {LITELLM[pin]['model']} != {model}"


def test_no_rule_routes_to_the_anthropic_target() -> None:
    """D-29: the Anthropic API is reached by pin only; rules here all go to the Bedrock target."""
    assert RULES["target"] != RULES["anthropic"]["target"]
    anthropic_models = set(RULES["anthropic"]["pins"].values())
    for alias, chain in CHAINS.items():
        assert not anthropic_models & set(chain), f"{alias} chains an Anthropic API model"
