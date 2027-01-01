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

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn

from pydantic import ValidationError
from sdlc_core.governance import validate_mcp_registry
from sdlc_core.load import read_data
from sdlc_core.schemas import validate_schema
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle, CompileError, compile_bundle
from sdlc_runtime.gateway import TAG_HEADERS
from sdlc_runtime.routes import model_list
from sdlc_state.catalogue import load_catalogue
from sdlc_state.platform import checkout_profile, checkout_reader, load_platform

from sdlc_worker.gateway_admin import NO_MCP, admin_api, ensure_broker_key, provision_teams, reconcile_mcp_servers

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


ADMIN_KEY_ENV = "SDLC_GATEWAY_ADMIN_KEY"
GENERATED = "GENERATED by sdlc-harness: do not edit."
NO_PLATFORM = "no platform checkout (--platform): no team is rendered, so the broker refuses every key"


class _UsageError(Exception):
    """Invalid usage: exit 2."""


class _RefusedError(Exception):
    """An input that fails its rules, or a gateway that cannot be brought to the render: exit 1."""

    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # never echo an unknown argument: it may be a key put on the command line by mistake
        raise _UsageError("unknown argument(s): see --help" if "unrecognized arguments" in message else message)


def _parser() -> _Parser:
    parser = _Parser(
        prog="python -m sdlc_worker.gateway_config",
        allow_abbrev=False,
        description="Render the gateway's litellm.yaml and teams.json; with --admin-url, bring the running gateway to "
        f"them (its MCP servers, then its teams). The admin key is read only from {ADMIN_KEY_ENV}.",
    )
    parser.add_argument("--root", default=".", help="this repository (governance/, definitions/)")
    parser.add_argument("--out", required=True, help="the folder to write litellm.yaml and teams.json to")
    parser.add_argument("--platform", help="a platform checkout: its .harness/platform.yaml lists the squads")
    parser.add_argument("--stub", action="store_true", help="add a mock model for tests")
    parser.add_argument("--mcp", action="store_true", help="render the MCP servers and each team's grants")
    parser.add_argument("--admin-url", help="the running gateway's admin API (https, or plain http on this machine)")
    parser.add_argument("--broker-key", help="with --admin-url: the file (0600) that holds the key broker's admin key")
    return parser


def _read(root: Path, name: str) -> Any:
    try:
        return read_data(root / name) if name.endswith(".yaml") else json.loads((root / name).read_text("utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise _RefusedError([f"{name} cannot be read ({type(error).__name__})"]) from None
    except ValueError as error:
        raise _RefusedError([f"{name} is invalid: {error}"]) from None


def _register(root: Path) -> Model:
    try:
        return Model.model_validate(_read(root, "governance/models.yaml"))
    except ValidationError as error:
        first = "; ".join(f"{'/'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5])
        raise _RefusedError([f"governance/models.yaml is invalid: {first}"]) from None


def _squads(root: Path, checkout: str | None, warnings: list[str]) -> list[dict[str, Any]]:
    if checkout is None:
        warnings.append(NO_PLATFORM)
        return []
    where = Path(checkout)
    if not where.is_dir():
        raise _UsageError(f"--platform {checkout}: not a directory")
    try:
        catalogue = load_catalogue(root / "definitions")
    except (OSError, ValueError) as error:
        raise _RefusedError([f"definitions/ cannot be read: {error}"]) from None
    found = load_platform(checkout_reader(where), catalogue, profile=checkout_profile(where))
    if found.platform is None or found.problems:
        raise _RefusedError([p.text for p in found.problems] or [f"{checkout}: no platform file"])
    return [s.data for s in found.squads if s.data is not None]


def _mcp_input(root: Path) -> McpInput:
    registry = _read(root, "governance/mcp-registry.yaml")
    try:
        return McpInput(registry=registry, bundle=compile_bundle(root))
    except (CompileError, OSError) as error:
        raise _RefusedError([f"the policy bundle cannot be compiled: {error}"]) from None


def _write_file(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _summary(what: str, parts: Sequence[tuple[str, Sequence[str]]]) -> str:
    said = "; ".join(f"{verb} {', '.join(sorted(names))}" for verb, names in parts if names)
    return f"the gateway's {what}: {said or 'nothing to do'}"


def _run(args: argparse.Namespace, out: Callable[[str], None], env: Mapping[str, str], transport: Any) -> int:
    root = Path(args.root)
    admin = None
    if args.broker_key is not None and args.admin_url is None:
        raise _UsageError("--broker-key needs --admin-url: the key is minted on the running gateway")
    if args.admin_url is not None:
        if not args.mcp:
            raise _UsageError("--admin-url needs --mcp: the servers it registers are the rendered ones")
        key = env.get(ADMIN_KEY_ENV, "")
        if not key:
            raise _UsageError(f"--admin-url needs the gateway's admin key in {ADMIN_KEY_ENV}")
        try:
            admin = admin_api(args.admin_url, key, transport=transport)
        except ValueError as error:
            raise _UsageError(str(error)) from None
    warnings: list[str] = []
    register, rules = _register(root), _read(root, "governance/router-rules.json")
    squads = _squads(root, args.platform, warnings)
    given = _mcp_input(root) if args.mcp else None
    try:
        rendered = render(register, rules, squads=squads, stub=args.stub, mcp=given)
    except RenderError as error:
        raise _RefusedError([f"{i.rule} {i.path}: {i.message}" for i in error.issues]) from None
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    sources = "governance/models.yaml, governance/router-rules.json"
    header = f"# {GENERATED} Source: {sources}" + ("; --stub: a mock model for tests" if args.stub else "")
    _write_file(folder / "litellm.yaml", f"{header}\n{json.dumps(rendered.litellm, indent=2)}\n")
    teams: dict[str, Any] = {
        "$comment": f"{GENERATED} Source: {sources}, the platform's squads"
        + (", governance/mcp-registry.yaml and the policy bundle" if rendered.mcp else ""),
        "teams": rendered.teams,
        "keyClasses": rendered.key_classes,
    }
    if rendered.mcp is not None:
        teams["mcp"] = {
            "servers": rendered.mcp.servers,
            "snapshots": rendered.mcp.snapshots,
            "blocked": rendered.mcp.blocked,
        }
    _write_file(folder / "teams.json", json.dumps(teams, indent=2) + "\n")
    out(f"wrote {folder / 'litellm.yaml'}")
    out(f"wrote {folder / 'teams.json'}")
    for warning in [*warnings, *rendered.warnings]:
        out(f"warning: {warning}")
    if admin is None or rendered.mcp is None:
        return 0
    servers = reconcile_mcp_servers(rendered.mcp.servers, admin)
    out(_summary("MCP servers", [("created", servers.created), ("updated", servers.updated),
                                 ("deleted", servers.deleted), ("unchanged", servers.unchanged)]))  # fmt: skip
    made = provision_teams(rendered.teams, admin)
    out(_summary("teams", [("created", made.created), ("updated", made.updated)]))
    problems = [*servers.problems, *made.problems]
    if args.broker_key is not None:
        held = ensure_broker_key(args.admin_url, key, Path(args.broker_key), now=time.time(), transport=transport)
        if held.message:
            out(held.message)
        problems.extend(held.problems)
    for problem in problems:
        out(f"error: {problem}")
    return 1 if problems else 0


def main(
    argv: Sequence[str],
    *,
    out: Callable[[str], None] = print,
    env: Mapping[str, str] | None = None,
    transport: Any = None,
) -> int:
    """The command: 0 done, 1 refused (an input fails its rules, or the gateway is not brought to the render), 2
    invalid usage. Nothing it prints holds the admin key."""
    try:
        return _run(_parser().parse_args(list(argv)), out, os.environ if env is None else env, transport)
    except _UsageError as error:
        out(f"error: {error}")
        return 2
    except _RefusedError as error:
        for problem in error.problems:
            out(f"error: {problem}")
        return 1


if __name__ == "__main__":  # pragma: no cover - the module run as a command
    sys.exit(main(sys.argv[1:]))
