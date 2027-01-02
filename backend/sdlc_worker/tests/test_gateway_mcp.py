"""The gateway's MCP servers and each squad team's grants, rendered from the MCP registry and the policy bundle's grants
(REQ-MCP-003, REQ-SEC-005, D-94). Ports sdlc-harness gateway-config mcp.test.ts: :40 (the golden file), :51, :60, :70,
:94, :104, :157, :166 and :174; :120 and :132 (person and node-role key templates) are replaced by the broker, which
mints each run's key with the run's own grants (ADR-0015 decision 7: no gateway key per person). A team's grants are
its roster agents' from the compiled bundle (`sdlc_policy`, REQ-MCP-002: access grant ∩ the agent's own list, approved
servers only), kept to the servers the gateway serves; carried core mcp-governance.ts :563 (gateway server names)."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_worker.gateway_admin import NO_MCP
from sdlc_worker.gateway_config import (
    ATTRIBUTION_HEADERS,
    HOSTED_PORT,
    McpInput,
    RenderError,
    gateway_server_name,
    render,
)

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "fixtures/mcp-gateway"
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
REGISTRY = read_data(FIXTURE / "governance/mcp-registry.yaml")
ACCOUNTS = read_data(FIXTURE / "squads/accounts.yaml")
CARDS = read_data(FIXTURE / "squads/cards.yaml")
GOLDEN = Path(__file__).resolve().parent / "golden" / "gateway-mcp.json"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    """This repository's agents under the fixture's registry and access policy."""
    root = tmp_path_factory.mktemp("platform")
    (root / "docs/sdd").mkdir(parents=True)
    (root / "governance").mkdir()
    (root / "definitions").symlink_to(ROOT / "definitions")
    (root / "docs/sdd/command-map.md").symlink_to(ROOT / "docs/sdd/command-map.md")
    for name in ("mcp-registry.yaml", "mcp-access.yaml", "mcp-tools", "mcp-evidence"):
        (root / "governance" / name).symlink_to(FIXTURE / "governance" / name)
    return compile_bundle(root)


def mcp(bundle: Bundle, registry: dict[str, Any] | None = None) -> McpInput:
    return McpInput(registry=copy.deepcopy(REGISTRY) if registry is None else registry, bundle=bundle)


def test_the_fixture_platform_renders_as_the_golden_file(bundle: Bundle) -> None:
    """mcp.test.ts:40. SDLC_UPDATE_GOLDEN=1 rewrites it (review the diff)."""
    rendered = render(REGISTER, RULES, squads=[ACCOUNTS, CARDS], mcp=mcp(bundle))
    assert rendered.mcp is not None
    got = {
        "servers": rendered.mcp.servers,
        "teams": {t["team_alias"]: t["object_permission"] for t in rendered.teams},
        "snapshots": rendered.mcp.snapshots,
        "blocked": rendered.mcp.blocked,
        "warnings": rendered.warnings,
    }
    if os.environ.get("SDLC_UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=2, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


def test_one_server_per_approved_remote_or_gateway_hosted_entry_and_no_other(bundle: Bundle) -> None:
    """mcp.test.ts:51: a local, proposed, deprecated or blocked entry is not served; a proposed one is named."""
    rendered = render(REGISTER, RULES, squads=[ACCOUNTS], mcp=mcp(bundle))
    assert rendered.mcp is not None
    assert sorted(rendered.mcp.servers) == ["atlassian", "aws", "github"]
    assert rendered.mcp.blocked == ["figma"]
    assert rendered.warnings == [
        "MCP server azure is proposed: not served until approved (SDD 13 §2)",
        "MCP server feature-flags is proposed: not served until approved (SDD 13 §2)",
    ]


def test_allowed_tools_are_the_registrys_own_and_never_a_destructive_one(bundle: Bundle) -> None:
    """mcp.test.ts:60: a tool the server adds later is not listed, so not served; each server forwards the run's
    attribution headers and takes at most 20 requests at once."""
    rendered = render(REGISTER, RULES, mcp=mcp(bundle))
    assert rendered.mcp is not None
    github = rendered.mcp.servers["github"]
    assert github == {
        "url": "https://api.githubcopilot.com/mcp/",
        "transport": "http",
        "description": REGISTRY["servers"]["github"]["description"],
        "allowed_tools": [
            "get_issue",
            "search_issues",
            "get_pull_request",
            "get_file_contents",
            "create_issue",
            "add_issue_comment",
            "create_pull_request",
        ],
        "extra_headers": list(ATTRIBUTION_HEADERS),
        "max_concurrent_requests": 20,
    }
    assert "merge_pull_request" not in github["allowed_tools"]


def test_a_gateway_hosted_server_is_reached_beside_the_gateway_and_names_drop_the_separator(bundle: Bundle) -> None:
    """mcp.test.ts:70, mcp-governance.ts :563: LiteLLM refuses `-` in a server name."""
    rendered = render(REGISTER, RULES, mcp=mcp(bundle))
    assert rendered.mcp is not None
    assert rendered.mcp.servers["aws"]["url"] == f"http://mcp-aws:{HOSTED_PORT}/mcp"
    assert gateway_server_name("feature-flags") == "feature_flags"
    assert gateway_server_name("code-intel") == "code_intel"


def test_a_squads_team_holds_the_union_of_its_agents_grants_and_no_server_none_of_them_is_granted(
    bundle: Bundle,
) -> None:
    """mcp.test.ts:94. The accounts roster's orchestrator, requirements analyst and validator are granted atlassian
    and github tools; no agent of it is granted aws (the release manager is), and code-intel is not on the gateway."""
    rendered = render(REGISTER, RULES, squads=[ACCOUNTS], mcp=mcp(bundle))
    permission = rendered.teams[0]["object_permission"]
    assert permission["mcp_servers"] == ["atlassian", "github"]
    tools = permission["mcp_tool_permissions"]
    assert tools["atlassian"] == [
        "addCommentToJiraIssue",
        "getConfluencePage",
        "getJiraIssue",
        "getTransitionsForJiraIssue",
        "searchConfluenceUsingCql",
        "searchJiraIssuesUsingJql",
        "transitionJiraIssue",
    ]
    assert "merge_pull_request" not in tools["github"]


def test_a_team_granted_no_served_server_gets_the_no_server_sentinel_never_an_empty_list(bundle: Bundle) -> None:
    """LiteLLM reads an empty `mcp_servers` as every server (gateway-config mcp.ts NO_MCP)."""
    squad = copy.deepcopy(ACCOUNTS)
    squad["roster"] = {"developer": {"agents": ["java-engineer"], "instances": 1}}
    rendered = render(REGISTER, RULES, squads=[squad], mcp=mcp(bundle))
    assert rendered.teams[0]["object_permission"] == {"mcp_servers": [NO_MCP]}


def test_a_server_with_no_tool_to_allow_is_not_served(bundle: Bundle) -> None:
    """mcp.test.ts:104: LiteLLM v1.104.3 reads an empty allowed_tools as every tool."""
    registry = copy.deepcopy(REGISTRY)
    registry["servers"]["github"]["tools"] = [{"name": "merge_pull_request", "risk": "destructive"}]
    rendered = render(REGISTER, RULES, mcp=mcp(bundle, registry))
    assert rendered.mcp is not None
    assert "github" not in rendered.mcp.servers
    assert "MCP server github has no tool to allow: not served" in rendered.warnings


def test_a_server_without_a_usable_url_is_not_served(bundle: Bundle) -> None:
    """A remote entry's URL still a placeholder is never a route."""
    registry = copy.deepcopy(REGISTRY)
    registry["servers"]["github"]["serverJson"]["remotes"] = [{"type": "streamable-http", "url": "<endpoint>"}]
    rendered = render(REGISTER, RULES, mcp=mcp(bundle, registry))
    assert rendered.mcp is not None
    assert "github" not in rendered.mcp.servers
    assert "MCP server github has no usable upstream URL: not served" in rendered.warnings


def test_snapshots_carry_each_served_servers_pin_and_definitions_hash(bundle: Bundle) -> None:
    """mcp.test.ts:157: what the drift job compares and the audit records."""
    rendered = render(REGISTER, RULES, mcp=mcp(bundle))
    assert rendered.mcp is not None
    github = REGISTRY["servers"]["github"]
    assert rendered.mcp.snapshots["github"] == {
        "registryId": "github",
        "pin": github["pin"],
        "definitionsHash": github["definitionsHash"],
        "tools": rendered.mcp.servers["github"]["allowed_tools"],
    }
    assert sorted(rendered.mcp.snapshots) == sorted(rendered.mcp.servers)


def test_an_invalid_registry_is_refused(bundle: Bundle) -> None:
    """mcp.test.ts:166 (the access policy is checked when the bundle is compiled)."""
    registry = copy.deepcopy(REGISTRY)
    del registry["servers"]["github"]["tools"]
    with pytest.raises(RenderError) as refused:
        render(REGISTER, RULES, mcp=mcp(bundle, registry))
    assert {i.rule for i in refused.value.issues} == {"mcp"}


def test_without_the_mcp_input_the_render_has_no_servers_and_teams_no_permission() -> None:
    """mcp.test.ts:174."""
    rendered = render(REGISTER, RULES, squads=[ACCOUNTS])
    assert rendered.mcp is None
    assert "object_permission" not in rendered.teams[0]


def test_a_tool_marked_destructive_anywhere_is_never_allowed_nor_granted_to_a_team(bundle: Bundle) -> None:
    """Security review (2027-01-01): the registry's check accepts one tool name twice, once `read` and once
    `destructive`; the gateway allows a tool by name, so a name marked destructive anywhere is never allowed, and a
    team is granted only tools its server allows, whatever the bundle says (fail closed)."""
    registry = copy.deepcopy(REGISTRY)
    registry["servers"]["github"]["tools"].append({"name": "merge_pull_request", "risk": "read"})
    rendered = render(REGISTER, RULES, squads=[ACCOUNTS], mcp=mcp(bundle, registry))
    assert rendered.mcp is not None
    assert "merge_pull_request" not in rendered.mcp.servers["github"]["allowed_tools"]
    assert "merge_pull_request" not in rendered.mcp.snapshots["github"]["tools"]
    manifest = json.loads(bundle.manifest)
    manifest["agents"]["sdlc-core/orchestrator"]["mcp"].append("mcp:github:merge_pull_request")
    widened = Bundle(policies=bundle.policies, schema=bundle.schema, manifest=json.dumps(manifest))
    team = render(REGISTER, RULES, squads=[ACCOUNTS], mcp=mcp(widened)).teams[0]["object_permission"]
    assert "merge_pull_request" not in team["mcp_tool_permissions"]["github"]
