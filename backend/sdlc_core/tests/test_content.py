"""The carried content as this repository ships it (SDD §16, plan M03).

Profiles without plugin references and with `smart` (ADR-0011); the model register at version 2 with one
`strands` route per alias (D-41, D-45); build hosts with none registered yet (SDD §6.5).
"""

from typing import Any

import pytest
from core_oracle import DATA, REPO
from sdlc_core.load import read_data
from sdlc_core.schemas import validate_schema

PROFILES = REPO / "definitions" / "profiles"
GOVERNANCE = REPO / "governance"


def profile(name: str) -> Any:
    return read_data(PROFILES / f"{name}.yaml")


def test_there_are_exactly_the_three_profiles() -> None:
    assert sorted(path.name for path in PROFILES.iterdir()) == ["lite.yaml", "regulated.yaml", "smart.yaml"]


@pytest.mark.parametrize("name", ["lite", "regulated", "smart"])
def test_each_profile_validates_under_its_name_without_plugin_references(name: str) -> None:
    data = profile(name)
    assert validate_schema("profile", data).issues == []
    assert data["name"] == name
    assert "plugins" not in data


def test_smart_is_lite_apart_from_its_name() -> None:
    # ADR-0011: smart has lite's gates, thresholds, evidence, merge policy and enforcement; it differs only in
    # who decides the step-4 tool calls, which is the policy engine's business, not the profile file's.
    lite, smart = profile("lite"), profile("smart")
    assert {**smart, "name": "lite"} == lite


def test_the_model_register_is_version_2_and_validates() -> None:
    register = read_data(GOVERNANCE / "models.yaml")
    assert register["version"] == 2
    assert validate_schema("model-register", register).issues == []


def test_the_carried_version_1_register_is_refused() -> None:
    assert not validate_schema("model-register", read_data(DATA / "examples" / "models.yaml")).ok


# D-41: the route each role alias's `strands` binding names.
ROUTES = {
    "harness/reasoning": [
        "orchestrator", "spec", "critic", "validator", "re-rules", "migration", "analyst", "designer", "security",
        "release",
    ],
    "harness/coding": ["coder", "tester"],
    "harness/fast": ["re-mapper", "documenter"],
    "harness/policy-classifier": ["policy-classifier"],
}


def test_each_alias_names_the_route_d_41_assigns() -> None:
    aliases = read_data(GOVERNANCE / "models.yaml")["aliases"]
    expected = {f"harness/{role}": route for route, roles in ROUTES.items() for role in roles}
    expected |= {f"tasks/{task}": "harness/bounded" for task in ["bulk-summarise", "classify", "extract"]}
    assert {name: alias["bindings"]["strands"]["route"] for name, alias in aliases.items()} == expected


def test_build_hosts_validates_with_no_host_registered() -> None:
    hosts = read_data(GOVERNANCE / "build-hosts.yaml")
    assert validate_schema("build-hosts", hosts).issues == []
    assert hosts["hosts"] == {}
