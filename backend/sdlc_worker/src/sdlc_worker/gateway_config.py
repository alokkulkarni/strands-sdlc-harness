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
- **MCP** (REQ-MCP-003, REQ-SEC-005): one gateway server per approved entry reached through the gateway
  (`remote-via-gateway`, `gateway-hosted`), allowing exactly the registry's tools that are not destructive; each team's
  `object_permission` is the union of its roster agents' grants in the policy bundle (access grant ∩ the agent's own
  list, approved servers only), kept to the servers the gateway serves. The servers are registered through the
  gateway's admin API (`gateway_admin`), never written into its config file, so a change and the kill switch act at
  once; blocked entries are listed for that reconcile to delete.

A problem anywhere renders nothing (`RenderError`, naming each rule and where).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sdlc_core.governance import validate_mcp_registry
from sdlc_core.schemas import validate_schema
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle
from sdlc_runtime.gateway import TAG_HEADERS
from sdlc_runtime.routes import model_list

SIGNER = "http://agentcore-signer:8080/inference"  # the signing hop (D-27); only the gateway reaches it
STUB = {
    "model_name": "stub",
    "litellm_params": {"model": "openai/stub", "mock_response": "stub reply", "api_key": "unused"},
}


ATTRIBUTION_HEADERS = (  # the run's headers (SDD §12), forwarded to every MCP server
    "x-harness-change-id",
    "x-harness-squad-session-id",
    "x-harness-node-id",
    "x-harness-agent",
)
HOSTED_PORT = 7430  # a gateway-hosted server listens beside the gateway on this port
NO_MCP = "no-mcp-servers"  # LiteLLM's sentinel for no MCP server: an empty list would mean every server
PLACEHOLDER = re.compile(r"<[^<>]+>")


def gateway_server_name(server: str) -> str:
    """A registry ID as the gateway names its server: LiteLLM refuses `-` there (mcp-governance.ts :545)."""
    return server.replace("-", "_")


@dataclass(frozen=True)
class McpInput:
    """The MCP registry (`governance/mcp-registry.yaml`) and the policy bundle compiled beside it (its grants)."""

    registry: Mapping[str, Any]
    bundle: Bundle


@dataclass(frozen=True)
class McpRendered:
    servers: dict[str, dict[str, Any]]  # gateway server name → the admin API's entry
    snapshots: dict[str, dict[str, Any]]  # per served server: what the drift job compares and the audit records
    blocked: list[str]  # registry IDs the reconcile deletes from the gateway at once (the kill switch)
    teams: dict[str, dict[str, Any]]  # team alias → object_permission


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
    mcp: McpRendered | None = None


def _upstream(server: str, entry: Mapping[str, Any]) -> str | None:
    if entry["hosting"] == "gateway-hosted":
        return f"http://mcp-{server}:{HOSTED_PORT}/mcp"
    remotes = (entry.get("serverJson") or {}).get("remotes") or [{}]
    url = remotes[0].get("url")
    return url if isinstance(url, str) and url and not PLACEHOLDER.search(url) else None


def _granted(bundle: Bundle, agents: Sequence[str]) -> set[tuple[str, str]]:
    """The (registry ID, tool) pairs the bundle grants the named agents (bare IDs, as a roster names them)."""
    manifest = json.loads(bundle.manifest)["agents"]
    pairs: set[tuple[str, str]] = set()
    for who, entry in manifest.items():
        if who.split("/", 1)[-1] in agents:
            for grant in entry.get("mcp", ()):
                _, server, tool = grant.split(":", 2)
                pairs.add((server, tool))
    return pairs


def _permission(
    pairs: set[tuple[str, str]], served: Mapping[str, str], allowed: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    """A team's grants: its agents' tools on served servers, each one its server allows (fail closed)."""
    by_server: dict[str, set[str]] = {}
    for server, tool in pairs:
        if server in served and tool in allowed[served[server]]:
            by_server.setdefault(served[server], set()).add(tool)
    if not by_server:
        return {"mcp_servers": [NO_MCP]}
    names = sorted(by_server)
    return {"mcp_servers": names, "mcp_tool_permissions": {n: sorted(by_server[n]) for n in names}}


def _mcp(given: McpInput, squads: Sequence[Mapping[str, Any]], issues: list[Issue], warnings: list[str]) -> McpRendered:
    checked = validate_mcp_registry(given.registry)
    if not checked.ok:
        issues.extend(Issue("mcp", i.path, i.message) for i in checked.issues)
        return McpRendered({}, {}, [], {})
    servers: dict[str, dict[str, Any]] = {}
    snapshots: dict[str, dict[str, Any]] = {}
    blocked: list[str] = []
    served: dict[str, str] = {}  # registry ID → gateway name
    for server, entry in given.registry["servers"].items():
        if entry["status"] == "blocked":
            blocked.append(server)
            continue
        if entry["hosting"] == "local-stdio" or entry["status"] == "deprecated":
            continue
        if entry["status"] != "approved":
            warnings.append(f"MCP server {server} is {entry['status']}: not served until approved (SDD 13 §2)")
            continue
        url = _upstream(server, entry)
        if url is None:
            warnings.append(f"MCP server {server} has no usable upstream URL: not served")
            continue
        # by name: the gateway allows a tool by name, so one the registry marks destructive anywhere is never allowed
        destructive = {t["name"] for t in entry["tools"] if t["risk"] == "destructive"}
        tools = list(dict.fromkeys(t["name"] for t in entry["tools"] if t["name"] not in destructive))
        if not tools:  # LiteLLM v1.104.3 reads an empty allowed_tools as every tool
            warnings.append(f"MCP server {server} has no tool to allow: not served")
            continue
        name = gateway_server_name(server)
        servers[name] = {
            "url": url,
            "transport": "http",
            "description": entry["description"],
            "allowed_tools": tools,
            "extra_headers": list(ATTRIBUTION_HEADERS),
            "max_concurrent_requests": 20,
        }
        snapshots[name] = {
            "registryId": server,
            "pin": entry["pin"],
            **({"definitionsHash": entry["definitionsHash"]} if entry.get("definitionsHash") else {}),
            "tools": tools,
        }
        served[server] = name
    teams = {
        f"{squad['platform']}/{squad['id']}": _permission(
            _granted(given.bundle, [a for slot in squad["roster"].values() for a in slot.get("agents", ())]),
            served,
            {name: server["allowed_tools"] for name, server in servers.items()},
        )
        for squad in squads
    }
    return McpRendered(servers, snapshots, blocked, teams)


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
    mcp: McpInput | None = None,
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
    rendered_mcp = None if mcp is None else _mcp(mcp, squads, issues, warnings)
    if issues:
        raise RenderError(issues)
    if rendered_mcp is not None:
        for team in teams:
            team["object_permission"] = rendered_mcp.teams[team["team_alias"]]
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
        mcp=rendered_mcp,
    )
