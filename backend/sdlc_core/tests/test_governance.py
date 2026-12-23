"""The governance validators: model register version 2, MCP registry and access policy.

Ported from sdlc-harness `models.test.ts`, `mcp.test.ts` and the `harness mcp validate` block of
`mcp-governance.test.ts`. Register version 2 drops carried SH-04 §2 rules 1, 2 and 6 with the per-tool bindings,
and rule 3's Region check moves to the route chains (D-41): their cases are not ported. Rules 4 and 5, the
placeholder rule and the alias check (an agent names an alias the register has, REQ-MDL-001) stay. `today` is a
`date`, so the carried "today must be an ISO date" cases are the type's business.
"""

import copy
import os
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from core_oracle import DATA, REPO
from sdlc_core.definitions import load_agents
from sdlc_core.governance import validate_mcp_access, validate_mcp_registry, validate_model_register
from sdlc_core.load import read_data

AGENTS = [a.definition for a in load_agents(REPO / "definitions" / "agents")]
GOVERNED = read_data(REPO / "governance" / "models.yaml")
SAMPLE = read_data(DATA / "governance" / "models.yaml")  # one alias per route, every optional field
TODAY = date(2026, 12, 12)


def rules(register: object, **options: Any) -> list[str]:
    options.setdefault("today", TODAY)
    return [i.rule for i in validate_model_register(register, **options).issues]


def scored(register: Any, score: float) -> Any:
    register = copy.deepcopy(register)
    for alias in register["aliases"].values():
        for role in alias["governance"]["evalScores"]:
            alias["governance"]["evalScores"][role] = score
    return register


# ---- model register (models.test.ts) ----------------------------------------------------------------------------


def test_the_governed_register_passes_every_rule_and_only_eval_scores_fail_strict() -> None:
    assert validate_model_register(GOVERNED, today=TODAY, agents=AGENTS).issues == []
    strict = rules(GOVERNED, agents=AGENTS, strict=True)
    assert strict and set(strict) == {"eval-score"}


def test_the_sample_passes_every_rule_without_strict() -> None:
    assert validate_model_register(SAMPLE, today=TODAY).issues == []


def test_placeholders_are_accepted_without_strict_and_rejected_with_it() -> None:
    register = scored(SAMPLE, 0.9)
    register["aliases"]["harness/orchestrator"]["governance"]["approvedBy"] = "<platform-lead>"
    assert "placeholder" not in rules(register)
    issues = validate_model_register(register, today=TODAY, strict=True).issues
    assert [i.path for i in issues if i.rule == "placeholder"] == [
        "/aliases/harness~1orchestrator/governance/approvedBy"
    ]


def test_issue_paths_are_json_pointers() -> None:
    issues = validate_model_register(SAMPLE, today=date(2027, 4, 1)).issues
    assert "/aliases/harness~1orchestrator/governance/reviewBy" in [i.path for i in issues]


def test_rate_limits_and_a_disabled_alias_are_part_of_the_register() -> None:
    register = copy.deepcopy(SAMPLE)
    register["aliases"]["harness/orchestrator"]["disabled"] = True
    assert validate_model_register(register, today=TODAY).issues == []
    register["defaults"]["rateLimits"] = {"robots": {"rpm": 1}}
    assert "schema" in rules(register)
    register["defaults"]["rateLimits"] = {"person": {"rpm": -1}}
    assert "schema" in rules(register)


def test_rule_4_an_expired_review_by_fails_against_today() -> None:
    assert "review-date" in rules(GOVERNED, today=date(2027, 1, 31))
    assert "review-date" not in rules(GOVERNED, today=date(2027, 1, 30))


def test_rule_5_eval_scores_below_the_threshold_fail_only_with_strict() -> None:
    assert "eval-score" not in rules(GOVERNED)
    assert "eval-score" in rules(GOVERNED, strict=True)
    assert "eval-score" not in rules(scored(GOVERNED, 0.9), strict=True)


def test_rule_5_a_missing_score_for_the_role_fails_with_strict() -> None:
    register = scored(SAMPLE, 0.9)
    assert register["aliases"]["harness/documenter"]["governance"]["evalScores"] == {}
    issues = validate_model_register(register, today=TODAY, strict=True).issues
    assert [(i.rule, i.path) for i in issues] == [("eval-score", "/aliases/harness~1documenter/governance/evalScores")]
    assert "missing" in issues[0].message


def test_rule_5_uses_the_registers_threshold() -> None:
    register = scored(GOVERNED, 0.85)
    assert "eval-score" not in rules(register, strict=True)
    register["defaults"]["evalThreshold"] = 0.9
    assert "eval-score" in rules(register, strict=True)


def test_an_agent_naming_an_alias_that_is_not_in_the_register_fails() -> None:
    register = copy.deepcopy(GOVERNED)
    del register["aliases"]["harness/documenter"]
    issues = validate_model_register(register, today=TODAY, agents=AGENTS).issues
    assert {i.rule for i in issues} == {"alias"}
    assert {i.path for i in issues} == {"/aliases/harness~1documenter"}


def test_object_attribute_names_are_not_aliases() -> None:
    ghost = {**AGENTS[0], "model": "constructor"}
    assert rules(GOVERNED, agents=[ghost]) == ["alias"]


def test_an_agent_without_a_model_is_an_alias_issue_not_a_crash() -> None:
    # Loaders hand over unvalidated definitions; the carried own(aliases, undefined) reports the alias.
    ghost = {k: v for k, v in AGENTS[0].items() if k != "model"}
    assert rules(GOVERNED, agents=[ghost]) == ["alias"]


def test_schema_errors_are_reported_before_rules() -> None:
    found = rules({"version": 1})
    assert found and set(found) == {"schema"}
    found = rules({**GOVERNED, "version": 1})  # the carried version is refused
    assert found and set(found) == {"schema"}


# ---- MCP registry and access (mcp.test.ts) ----------------------------------------------------------------------

REGISTRY = read_data(REPO / "governance" / "mcp-registry.yaml")
ACCESS = read_data(REPO / "governance" / "mcp-access.yaml")
EXAMPLE_REGISTRY = read_data(DATA / "examples" / "mcp-registry.yaml")
# The carried example names sdlc-harness's path for its snapshot; here the same bytes live under the test data.
EXAMPLE_REGISTRY["servers"]["code-intel"]["definitionsFile"] = (
    (DATA / "examples" / "mcp-tools" / "code-intel.json").relative_to(REPO).as_posix()
)
EXAMPLE_ACCESS = read_data(DATA / "examples" / "mcp-access.yaml")


def access_rules(access: object, registry: object = REGISTRY, **options: Any) -> list[str]:
    return [i.rule for i in validate_mcp_access(access, registry=registry, agents=AGENTS, **options).issues]


def grant(**fields: object) -> dict[str, object]:
    return {"role": "orchestrator", "environments": ["none"], **fields}


def test_the_seeded_governance_files_validate_with_their_cross_file_checks() -> None:
    assert validate_mcp_registry(REGISTRY).issues == []
    assert validate_mcp_access(ACCESS, registry=REGISTRY, agents=AGENTS).issues == []


def test_any_destructive_grant_fails() -> None:
    access = copy.deepcopy(ACCESS)
    access["grants"].append(grant(server="github", tools=["merge_pull_request"]))
    assert "destructive-grant" in access_rules(access)


def test_a_tool_listed_twice_is_destructive_if_either_entry_is() -> None:
    # The carried lookup takes the first entry of a name; a later read entry must not hide a destructive one.
    registry = copy.deepcopy(REGISTRY)
    tools = registry["servers"]["github"]["tools"]
    tools.append({**next(t for t in tools if t["name"] == "merge_pull_request"), "risk": "read"})
    access = copy.deepcopy(ACCESS)
    access["grants"].append(grant(server="github", tools=["merge_pull_request"]))
    assert "destructive-grant" in access_rules(access, registry)


def test_a_grant_naming_a_tool_the_server_does_not_have_fails() -> None:
    access = copy.deepcopy(ACCESS)
    access["grants"][0]["tools"] = ["get_issue", "no_such_tool"]
    assert "unknown-tool" in access_rules(access)


def test_a_grants_ask_names_only_tools_the_grant_gives() -> None:
    """D-59 (owner 2026-12-22, 2026-12-23): `ask` names more of the grant's tools to reach policy step 4 (its writes
    always do); one it does not grant fails."""
    access = copy.deepcopy(ACCESS)
    first = access["grants"][0]
    assert first["server"] == "github" and {"get_issue", "create_issue"} <= set(first["tools"])
    for ask in (["create_issue", "get_issue"], "all"):
        first["ask"] = ask
        assert access_rules(access) == [], ask
    first["ask"] = ["create_issue", "update_issue"]
    assert access_rules(access) == ["ask-not-granted"]


def test_an_all_read_grants_ask_names_only_the_servers_read_tools() -> None:
    access = copy.deepcopy(ACCESS)
    index, code_intel = next((i, g) for i, g in enumerate(access["grants"]) if g["tools"] == "all-read")
    reads = [t["name"] for t in REGISTRY["servers"][code_intel["server"]]["tools"] if t["risk"] == "read"]
    code_intel["ask"] = reads[:1]
    assert access_rules(access) == []
    code_intel["ask"] = [*reads[:1], "no_such_tool"]
    issues = validate_mcp_access(access, registry=REGISTRY, agents=AGENTS).issues
    assert [(i.rule, i.path) for i in issues] == [("ask-not-granted", f"/grants/{index}/ask")]


def test_an_ask_naming_a_tool_the_server_has_but_the_grant_does_not_give_fails() -> None:
    """Critic (spec review): the server's own tools, outside the grant, are not the grant's to ask about."""
    access = copy.deepcopy(ACCESS)
    release = next(g for g in access["grants"] if g.get("role") == "release" and g["server"] == "github")
    assert "create_issue" not in release["tools"]
    release["ask"] = ["create_issue"]
    assert access_rules(access) == ["ask-not-granted"]
    reads = copy.deepcopy(ACCESS)
    reads["grants"].append(grant(server="github", tools="all-read", ask=["get_issue"]))
    assert access_rules(reads) == []
    reads["grants"][-1]["ask"] = ["get_issue", "create_issue"]  # a write: no all-read grant gives it
    assert access_rules(reads) == ["ask-not-granted"]


@pytest.mark.parametrize("ask", [[], "some", "none", [1], ["create_issue", None]])
def test_an_ask_that_is_no_list_of_names_or_all_fails_its_schema(ask: object) -> None:
    """D-59 (owner 2026-12-23): `ask` only adds, so there is no `none`: a grant's writes always reach step 4."""
    access = copy.deepcopy(ACCESS)
    access["grants"][0]["ask"] = ask
    assert set(access_rules(access)) == {"schema"}


def test_a_grant_to_a_server_that_is_not_in_the_registry_fails() -> None:
    access = copy.deepcopy(ACCESS)
    access["grants"][0]["server"] = "nope"
    assert "unknown-server" in access_rules(access)


def test_an_agent_listing_an_mcp_server_that_is_not_in_the_registry_fails() -> None:
    registry = copy.deepcopy(REGISTRY)
    del registry["servers"]["snyk"]
    assert "agent-mcp" in access_rules(ACCESS, registry)


def test_an_agent_with_null_mcp_lists_no_servers() -> None:
    agents = [{**AGENTS[0], "mcp": None, "mcpOptional": None}, *AGENTS[1:]]
    assert validate_mcp_access(ACCESS, registry=REGISTRY, agents=agents).issues == []


def test_a_grant_to_an_agent_that_does_not_exist_fails() -> None:
    access = copy.deepcopy(ACCESS)
    access["grants"].append({"agent": "ghost", "server": "code-intel", "tools": "all-read", "environments": ["none"]})
    assert "unknown-agent" in access_rules(access)


def test_placeholders_pass_without_strict_and_with_strict_only_proposed_entries_may_carry_them() -> None:
    # The gateway URL is not an entry: it must be real before strict passes.
    assert [i.path for i in validate_mcp_registry(REGISTRY, strict=True).issues] == ["/gateway/url"]
    real = copy.deepcopy(REGISTRY)
    real["gateway"]["url"] = "https://gateway.example.com/mcp"
    assert validate_mcp_registry(real, strict=True).issues == []
    registry = copy.deepcopy(REGISTRY)
    registry["servers"]["github"] |= {
        "status": "approved",
        "approvedBy": "@platform-lead",
        "approvedAt": "2026-10-24",
        "reviewBy": "2027-04-30",
        "requestedBy": "@alokkulkarni",
        "evidence": "https://example.invalid/evidence",
        "definitionsFile": "governance/mcp-tools/github.json",
        "definitionsHash": f"sha256:{'0' * 64}",
    }
    assert "placeholder" not in [i.rule for i in validate_mcp_registry(registry).issues]
    assert "placeholder" in [i.rule for i in validate_mcp_registry(registry, strict=True).issues]


def test_an_approved_entrys_tool_snapshot_must_match_its_recorded_hash() -> None:
    assert validate_mcp_registry(EXAMPLE_REGISTRY, root=REPO).issues == []
    bad = copy.deepcopy(EXAMPLE_REGISTRY)
    bad["servers"]["code-intel"]["definitionsHash"] = f"sha256:{'0' * 64}"
    assert "snapshot-hash" in [i.rule for i in validate_mcp_registry(bad, root=REPO).issues]
    missing = copy.deepcopy(EXAMPLE_REGISTRY)
    missing["servers"]["code-intel"]["definitionsFile"] = "governance/mcp-tools/missing.json"
    assert "snapshot-hash" in [i.rule for i in validate_mcp_registry(missing, root=REPO).issues]


def test_schema_errors_are_reported_for_the_registry_and_the_access_policy() -> None:
    assert not validate_mcp_registry({}).ok
    assert not validate_mcp_access({}, registry=REGISTRY, agents=AGENTS).ok


def test_an_invalid_registry_is_reported_through_the_access_policy_under_registry() -> None:
    issues = validate_mcp_access(ACCESS, registry={}, agents=AGENTS).issues
    assert issues and all(i.path.startswith("registry") for i in issues)


@pytest.mark.parametrize("file", ["../../../../../../../etc/hosts", "/etc/hosts", "governance"])
def test_a_snapshot_path_outside_the_repository_or_not_a_file_is_reported_never_read(file: str) -> None:
    registry = copy.deepcopy(EXAMPLE_REGISTRY)
    registry["servers"]["code-intel"]["definitionsFile"] = file
    hit = next(i for i in validate_mcp_registry(registry, root=REPO).issues if i.rule == "snapshot-hash")
    assert "is sha256:" not in hit.message


def test_validate_mcp_access_passes_root_through() -> None:
    bad = copy.deepcopy(EXAMPLE_REGISTRY)
    bad["servers"]["code-intel"]["definitionsHash"] = f"sha256:{'0' * 64}"
    issues = validate_mcp_access(EXAMPLE_ACCESS, registry=bad, agents=[], root=REPO).issues
    assert "snapshot-hash" in [i.rule for i in issues]


def test_an_approved_entry_with_an_empty_definitions_file_still_fails_the_snapshot_check() -> None:
    registry = copy.deepcopy(EXAMPLE_REGISTRY)
    registry["servers"]["code-intel"]["definitionsFile"] = ""
    assert "snapshot-hash" in [i.rule for i in validate_mcp_registry(registry, root=REPO).issues]


def test_a_snapshot_symlinked_to_a_file_outside_the_repository_is_not_read(tmp_path: Path) -> None:
    outside, root = tmp_path / "outside", tmp_path / "root"
    outside.mkdir()
    (root / "governance").mkdir(parents=True)
    (outside / "tools.json").write_text("{}")
    os.symlink(outside / "tools.json", root / "governance" / "tools.json")
    registry = copy.deepcopy(EXAMPLE_REGISTRY)
    registry["servers"]["code-intel"]["definitionsFile"] = "governance/tools.json"
    hit = next(i for i in validate_mcp_registry(registry, root=root).issues if i.rule == "snapshot-hash")
    assert "links outside the repository" in hit.message


def test_object_attribute_names_are_not_registered_servers() -> None:
    access = copy.deepcopy(ACCESS)
    access["grants"] += [grant(server="constructor", tools="all-read"), grant(server="constructor", tools=["x"])]
    assert access_rules(access).count("unknown-server") == 2
    ghost = {**AGENTS[0], "mcp": ["constructor"]}
    issues = validate_mcp_access(ACCESS, registry=REGISTRY, agents=[ghost]).issues
    assert "agent-mcp" in [i.rule for i in issues]


# ---- harness mcp validate rules (mcp-governance.test.ts, REQ-MCP-001) -------------------------------------------


def registry_rules(registry: object) -> list[str]:
    return [i.rule for i in validate_mcp_registry(registry).issues]


@pytest.mark.parametrize(
    "bad", ["latest", "^1.2.3", "~1.2", "1.x", "*", ">=1.0.0", "1.2", "\uff11.\uff12.\uff13", "\u0661.\u0662.\u0663"]
)
def test_an_unpinned_version_is_rejected_in_pin_server_json_and_packages(bad: str) -> None:
    pin = copy.deepcopy(REGISTRY)
    pin["servers"]["code-intel"]["pin"] = bad
    assert "unpinned" in registry_rules(pin)
    server_json = copy.deepcopy(REGISTRY)
    server_json["servers"]["code-intel"]["serverJson"]["version"] = bad
    assert "unpinned" in registry_rules(server_json)
    package = copy.deepcopy(REGISTRY)
    package["servers"]["aws"]["serverJson"]["packages"][0]["version"] = bad
    assert "unpinned" in registry_rules(package)


@pytest.mark.parametrize("good", ["0.1.0", "v1.104.3", "2.0.0-beta.1", f"sha256:{'c' * 64}"])
def test_exact_versions_and_digests_are_pins(good: str) -> None:
    registry = copy.deepcopy(REGISTRY)
    registry["servers"]["code-intel"]["pin"] = good
    assert "unpinned" not in registry_rules(registry)


def test_snapshot_is_a_pin_only_in_pin() -> None:
    registry = copy.deepcopy(REGISTRY)  # the schema allows a snapshot pin with a snapshot file only
    registry["servers"]["github"] |= {
        "pin": "snapshot",
        "definitionsFile": "governance/mcp-tools/github.json",
        "definitionsHash": f"sha256:{'0' * 64}",
    }
    assert registry_rules(registry) == []
    registry["servers"]["github"]["serverJson"]["version"] = "snapshot"
    assert registry_rules(registry) == ["unpinned"]


def test_placeholders_are_not_judged_as_pins() -> None:
    assert registry_rules(REGISTRY) == []


def test_a_tool_without_a_risk_class_is_rejected() -> None:
    registry = copy.deepcopy(REGISTRY)
    del registry["servers"]["github"]["tools"][0]["risk"]
    assert not validate_mcp_registry(registry).ok


@pytest.mark.parametrize("field", ["approvedBy", "reviewBy", "definitionsFile", "definitionsHash"])
def test_an_approved_entry_without_approver_review_date_or_snapshot_is_rejected(field: str) -> None:
    registry = copy.deepcopy(REGISTRY)
    entry = copy.deepcopy(registry["servers"]["feature-flags"]) | {
        "serverJson": {"name": "example/mcp-feature-flags", "version": "0.1.0"},
        "pin": f"sha256:{'a' * 64}",
        "status": "approved",
        "requestedBy": "@requester",
        "approvedBy": "@platform-lead",
        "approvedAt": "2026-11-01",
        "reviewBy": "2027-05-01",
        "evidence": "governance/mcp-evidence/feature-flags/evidence.json",
        "definitionsFile": "governance/mcp-tools/feature-flags.json",
        "definitionsHash": f"sha256:{'b' * 64}",
    }
    del entry[field]
    registry["servers"]["feature-flags"] = entry
    assert not validate_mcp_registry(registry).ok


def test_a_local_server_with_credentials_and_no_exception_is_rejected() -> None:
    registry = copy.deepcopy(REGISTRY)
    del registry["servers"]["snyk"]["localException"]
    assert not validate_mcp_registry(registry).ok


def test_the_registry_may_name_its_platform_approvers() -> None:
    assert validate_mcp_registry({**copy.deepcopy(REGISTRY), "approvers": ["@platform-lead"]}).issues == []


SIGNER = {
    "issuer": "https://token.actions.githubusercontent.com",
    "identity": "https://github.com/acme/mcp-aws/.github/workflows/harness-release.yml@refs/heads/main",
}


def test_the_registry_may_name_its_image_signers() -> None:
    assert validate_mcp_registry({**copy.deepcopy(REGISTRY), "imageSigners": [SIGNER]}).issues == []


@pytest.mark.parametrize(
    "bad",
    [
        [{**SIGNER, "issuer": "http://token.actions.githubusercontent.com"}],
        [{"issuer": SIGNER["issuer"]}],
        [{"identity": SIGNER["identity"]}],
        [{**SIGNER, "identity": ""}],
        [{**SIGNER, "identity": "a b"}],
        [{**SIGNER, "identityRegexp": ".*"}],
        [SIGNER["identity"]],
        SIGNER,
    ],
)
def test_image_signers_are_issuer_identity_pairs_and_nothing_else(bad: object) -> None:
    assert "schema" in registry_rules({**copy.deepcopy(REGISTRY), "imageSigners": bad})
