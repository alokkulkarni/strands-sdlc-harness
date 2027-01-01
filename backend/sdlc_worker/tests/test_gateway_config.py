"""The gateway's config rendered from the register, the router's rules and the platform's squads (D-94, REQ-SEC-008,
REQ-SQD-007, REQ-MCP-003): LiteLLM's model list (M06, `sdlc_runtime.routes.model_list`), its settings, one team per
squad and the rate-limit classes. Ports sdlc-harness gateway-config render.test.ts :217, :242, :260 and :279 (M06
ported the model half); the stack settings are the ones M06's hand-edited config carried (SDD §14, REQ-MDL-003)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_runtime.gateway import TAG_HEADERS
from sdlc_runtime.routes import model_list
from sdlc_worker.gateway_config import SIGNER, RenderError, render

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER_DATA = read_data(ROOT / "governance/models.yaml")
ACCOUNTS = read_data(ROOT / "fixtures/sample-platform/squads/accounts.yaml")
CARDS = read_data(ROOT / "fixtures/sample-platform/squads/cards.yaml")


def register(**defaults: Any) -> Model:
    data = copy.deepcopy(REGISTER_DATA)
    data["defaults"].update(defaults)
    return Model.model_validate(data)


def test_the_model_list_is_the_routes_own_and_the_settings_are_the_stacks() -> None:
    """The model list is M06's (`routes.model_list`, through the signing hop); the gateway keeps no prompt or
    completion on its spans and logs every tag the runtime sends (SDD §14, REQ-MDL-003)."""
    rendered = render(register(), RULES)
    assert rendered.litellm["model_list"] == model_list(register(), RULES, api_base=SIGNER)
    settings = rendered.litellm["litellm_settings"]
    assert settings["callbacks"] == ["otel"]
    assert settings["turn_off_message_logging"] is True
    assert settings["extra_spend_tag_headers"] == list(TAG_HEADERS)
    assert settings["drop_params"] is True


def test_general_settings_take_the_master_key_and_database_from_the_environment_and_stub_adds_a_mock() -> None:
    """render.test.ts:279: no secret in the file; `stub` adds a mock model for tests (the docker cases)."""
    rendered = render(register(), RULES, stub=True)
    assert rendered.litellm["general_settings"] == {
        "master_key": "os.environ/LITELLM_MASTER_KEY",
        "database_url": "os.environ/DATABASE_URL",
    }
    assert rendered.litellm["model_list"][-1] == {
        "model_name": "stub",
        "litellm_params": {"model": "openai/stub", "mock_response": "stub reply", "api_key": "unused"},
    }
    assert "stub" not in [m["model_name"] for m in render(register(), RULES).litellm["model_list"]]


def test_the_person_class_is_every_keys_default_and_the_largest_class_the_upper_bound() -> None:
    """render.test.ts:217 (owner 2027-01-01: the classes are carried, none set in governance/models.yaml)."""
    limits = {"person": {"rpm": 60, "tpm": 400000}, "squadNode": {"rpm": 300}, "modelTasks": {"rpm": 600}}
    settings = render(register(rateLimits=limits), RULES).litellm["litellm_settings"]
    assert settings["default_key_generate_params"] == {"rpm_limit": 60, "tpm_limit": 400000}
    assert settings["upperbound_key_generate_params"] == {"rpm_limit": 600, "tpm_limit": 400000}
    assert render(register(rateLimits=limits), RULES).key_classes == {
        "person": {"rpm_limit": 60, "tpm_limit": 400000},
        "squadNode": {"rpm_limit": 300},
        "modelTasks": {"rpm_limit": 600},
    }
    none = render(register(), RULES)
    assert "default_key_generate_params" not in none.litellm["litellm_settings"]
    assert "upperbound_key_generate_params" not in none.litellm["litellm_settings"]
    assert none.key_classes == {}
    assert render(register(rateLimits={"person": {}}), RULES).key_classes == {}  # a class with no limit


def test_one_team_per_squad_named_by_platform_and_squad_with_every_served_model_and_the_monthly_budget() -> None:
    """render.test.ts:242, REQ-SQD-007: the team's ID is its alias, so the broker names it without a lookup."""
    rendered = render(register(), RULES, squads=[ACCOUNTS, CARDS])
    names = sorted(m["model_name"] for m in rendered.litellm["model_list"])
    assert rendered.teams == [
        {
            "team_id": "payments/accounts",
            "team_alias": "payments/accounts",
            "models": names,
            "max_budget": 1500.0,
            "budget_duration": "1mo",
            "metadata": {"platform": "payments", "squad": "accounts"},
        },
        {
            "team_id": "payments/cards",
            "team_alias": "payments/cards",
            "models": names,
            "max_budget": 1000.0,
            "budget_duration": "1mo",
            "metadata": {"platform": "payments", "squad": "cards"},
        },
    ]
    assert rendered.warnings == []


def test_a_squad_without_a_budget_gets_an_unbounded_team_and_a_warning() -> None:
    """render.test.ts:260, first half."""
    squad = copy.deepcopy(ACCOUNTS)
    del squad["budgets"]
    rendered = render(register(), RULES, squads=[squad])
    assert "max_budget" not in rendered.teams[0]
    assert "budget_duration" not in rendered.teams[0]
    assert rendered.warnings == ["squad payments/accounts has no monthly budget: its team is unbounded"]


def test_an_invalid_squad_or_a_duplicate_team_is_refused_and_nothing_is_rendered() -> None:
    """render.test.ts:260, second half: the rule and where, for each problem."""
    broken = copy.deepcopy(ACCOUNTS)
    broken["wipLimit"] = "two"
    with pytest.raises(RenderError) as invalid:
        render(register(), RULES, squads=[broken])
    assert [(i.rule, i.path) for i in invalid.value.issues] == [("squad", "/squads/0/wipLimit")]
    with pytest.raises(RenderError) as twice:
        render(register(), RULES, squads=[ACCOUNTS, ACCOUNTS])
    assert [(i.rule, i.path) for i in twice.value.issues] == [("team-duplicate", "/squads/1")]
    assert "team-duplicate /squads/1" in str(twice.value)


def test_a_route_without_a_rule_is_a_render_problem_not_a_crash() -> None:
    """The model half's refusals (M06: a route with no rule) come back as the render's problem."""
    rules = copy.deepcopy(RULES)
    del rules["litellm_aliases"]["harness/fast"]
    with pytest.raises(RenderError) as refused:
        render(register(), rules)
    assert [i.rule for i in refused.value.issues] == ["model-list"]
    assert "no router rule for harness/fast" in refused.value.issues[0].message
