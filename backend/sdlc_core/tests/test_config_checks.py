"""Schema-level checks on config, evidence and feature records.

Ported from sdlc-harness `config-checks.test.ts` and the config/evidence cases of `definitions.test.ts` (rule 11):
D-54 `github.checks: none` is lite only; D-29/D-42 regulated runs through the gateway; the evidence pack's
`modelAccess` names every `models.access` value.
"""

import copy
from typing import Any

import pytest
from core_oracle import DATA
from sdlc_core.load import read_data
from sdlc_core.schemas import validate_schema

CONFIG: Any = read_data(DATA / "examples" / "config.yaml")
EVIDENCE: Any = read_data(DATA / "examples" / "evidence.json")
FEATURE: Any = read_data(DATA / "examples" / "feature.json")
BYPASS = ["claude-subscription", "anthropic-api", "bedrock"]


def test_github_checks_none_is_lite_only_and_nothing_else_is_a_value() -> None:
    config = copy.deepcopy(CONFIG) | {"profile": "lite"}
    config["github"] = {"owner": "acme", "enforcement": "github", "checks": "none"}
    assert validate_schema("harness-config", config).issues == []
    config["profile"] = "regulated"
    config["models"] = {**config["models"], "access": "gateway"}
    assert not validate_schema("harness-config", config).ok
    del config["github"]["checks"]
    assert validate_schema("harness-config", config).issues == []
    config["profile"] = "lite"
    config["github"]["checks"] = "required"
    assert not validate_schema("harness-config", config).ok


@pytest.mark.parametrize(("name", "record"), [("evidence-pack", EVIDENCE), ("feature", FEATURE)])
def test_the_evidence_pack_and_the_feature_record_take_checks_none_configured_only(name: str, record: Any) -> None:
    assert validate_schema(name, {**record, "checks": "none-configured"}).issues == []
    assert not validate_schema(name, {**record, "checks": "green"}).ok


@pytest.mark.parametrize("access", BYPASS)
def test_regulated_with_a_gateway_bypassing_model_access_fails_and_lite_accepts_it(access: str) -> None:
    lite = copy.deepcopy(CONFIG) | {"profile": "lite"}
    lite["models"] = {**lite["models"], "access": access}
    assert validate_schema("harness-config", lite).ok
    assert not validate_schema("harness-config", {**lite, "profile": "regulated"}).ok
    gateway = {**lite, "profile": "regulated", "models": {**lite["models"], "access": "gateway"}}
    assert validate_schema("harness-config", gateway).ok


@pytest.mark.parametrize("access", ["gateway", "bedrock-oidc", *BYPASS])
def test_evidence_model_access_names_every_models_access_value(access: str) -> None:
    assert validate_schema("evidence-pack", {**EVIDENCE, "modelAccess": access}).issues == []


def test_evidence_model_access_refuses_anything_else() -> None:
    assert not validate_schema("evidence-pack", {**EVIDENCE, "modelAccess": "vertex"}).ok
