"""Governance validators: the model register (version 2) and the MCP registry and access policy (SDD §5).

Ported from sdlc-harness `packages/core/src/models.ts`, `mcp.ts`, `mcp-governance.ts` (`unpinned`) and
`placeholders.ts` (21adf8c). Register version 2 (D-41) binds each alias to one Strands route, so SDD 04 §2
rules 1, 2 and 6 (Claude Code models, Copilot-hosted controls, executor bindings) go with the per-tool bindings,
and rule 3 (Regions) moves to the route chains. Rules 4 and 5, the placeholder rule and the alias check stay.
"""

import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, cast

from sdlc_core.issues import Issue, Result
from sdlc_core.schemas import validate_schema

DEFAULT_THRESHOLD = 0.8

# <…> placeholders: values the platform team fills in later. The scan is textual, so free text containing `<x>`
# also counts; definition files keep `<` and `>` for placeholders only.
PLACEHOLDER = re.compile(r"<[^<>]+>")

# Exact pins (REQ-MCP-001): a version or an image digest. `snapshot` is the schema's pin for remote SaaS servers.
EXACT_VERSION = re.compile(r"v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]{1,64})?(?:\+[0-9A-Za-z.-]{1,64})?", re.ASCII)
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def ptr(key: str) -> str:
    """A JSON pointer segment (RFC 6901): `~` first, then `/` (alias names contain "/")."""
    return key.replace("~", "~0").replace("/", "~1")


def placeholders_in(value: object, path: str, found: list[str]) -> list[str]:
    """Appends the JSON pointer of every string under `value` that contains a placeholder."""
    if isinstance(value, str):
        if PLACEHOLDER.search(value):
            found.append(path)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            placeholders_in(item, f"{path}/{i}", found)
    elif isinstance(value, dict):
        for key, item in value.items():
            placeholders_in(item, f"{path}/{ptr(key)}", found)
    return found


# ---- model register --------------------------------------------------------------------------------------------


def validate_model_register(
    data: object,
    *,
    today: date,
    strict: bool = False,
    agents: Sequence[Mapping[str, Any]] | None = None,
) -> Result:
    """The model-register schema, then rule 4 (reviewBy after today), rule 5 (the role's eval score meets the
    threshold; strict only), every agent's alias is in the register (REQ-MDL-001), and with strict no
    placeholders (the register has no `proposed` status)."""
    schema = validate_schema("model-register", data)
    if not schema.ok:
        return schema
    register = cast("dict[str, Any]", data)  # the schema says so
    issues: list[Issue] = []
    aliases: dict[str, Any] = register["aliases"]
    threshold = register.get("defaults", {}).get("evalThreshold", DEFAULT_THRESHOLD)
    for name, alias in aliases.items():
        path = f"/aliases/{ptr(name)}"
        governance = alias["governance"]
        if governance["reviewBy"] <= today.isoformat():
            issues.append(
                Issue("review-date", f"{path}/governance/reviewBy", f"{name}: review was due {governance['reviewBy']}")
            )
        score = governance.get("evalScores", {}).get(alias["role"])
        if strict and (score is None or score < threshold):
            issues.append(
                Issue(
                    "eval-score",
                    f"{path}/governance/evalScores",
                    f"{name}: {alias['role']} score {'missing' if score is None else score} is below {threshold}",
                )
            )
    for agent in agents or []:  # loaders hand over unvalidated definitions
        model = agent.get("model")
        if not isinstance(model, str) or model not in aliases:
            issues.append(
                Issue(
                    "alias",
                    f"/aliases/{ptr(str(model))}",
                    f"{agent.get('id')} uses alias {model}, which is not in the register",
                )
            )
    if strict:
        issues += [Issue("placeholder", p, f"placeholder value at {p}") for p in placeholders_in(register, "", [])]
    return Result(issues)


# ---- MCP registry and access policy ----------------------------------------------------------------------------


def unpinned(registry: Mapping[str, Any]) -> list[Issue]:
    """`unpinned` issues for a registry that passed its schema; placeholders belong to the strict rule."""
    issues: list[Issue] = []
    for server_id, server in registry["servers"].items():
        base = f"/servers/{ptr(server_id)}"
        versions = [
            (f"{base}/pin", server["pin"], True),
            (f"{base}/serverJson/version", server["serverJson"]["version"], False),
        ]
        for i, package in enumerate(server["serverJson"].get("packages", [])):
            versions.append((f"{base}/serverJson/packages/{i}/version", package["version"], False))
        for path, value, snapshot in versions:
            if PLACEHOLDER.search(value):
                continue
            if not (EXACT_VERSION.fullmatch(value) or DIGEST.fullmatch(value) or (snapshot and value == "snapshot")):
                issues.append(Issue("unpinned", path, f"{server_id}: {value} is not an exact version or digest"))
    return issues


def _inside(base: Path, path: Path) -> bool:
    return path != base and path.is_relative_to(base)


def _snapshot_hash(root: Path, file: str) -> str | tuple[str]:
    """The snapshot's `sha256:…`, or (why it cannot be hashed,). Only regular files inside `root`, after resolving
    links, are read: a registry entry must never make the validator read, or print the hash of, a file outside."""
    if not file:
        return ("is not set",)
    base = root.resolve()
    path = Path(os.path.normpath(base / file))  # lexical, as node's path.resolve; an absolute `file` replaces base
    if not _inside(base, path):
        return ("is outside the repository",)
    if not path.exists():
        return ("does not exist",)
    real = path.resolve()
    if not _inside(base, real):
        return ("links outside the repository",)
    if not real.is_file():
        return ("is not a file",)
    return "sha256:" + hashlib.sha256(real.read_bytes()).hexdigest()


def validate_mcp_registry(data: object, *, strict: bool = False, root: Path | None = None) -> Result:
    """The mcp-registry schema and exact pins; with `root`, every approved entry's tool snapshot matches its
    recorded hash; with `strict`, placeholders are allowed only inside `proposed` entries (REQ-MCP-001)."""
    schema = validate_schema("mcp-registry", data)
    if not schema.ok:
        return schema
    registry = cast("dict[str, Any]", data)  # the schema says so
    issues = unpinned(registry)
    servers: dict[str, Any] = registry["servers"]
    if root is not None:
        for server_id, server in servers.items():
            if server["status"] != "approved":
                continue
            file = server.get("definitionsFile", "")
            snap = _snapshot_hash(root, file)
            path = f"/servers/{ptr(server_id)}"
            if isinstance(snap, tuple):
                issues.append(
                    Issue("snapshot-hash", f"{path}/definitionsFile", f"{server_id}: snapshot {file} {snap[0]}")
                )
            elif snap != server.get("definitionsHash"):
                issues.append(
                    Issue(
                        "snapshot-hash",
                        f"{path}/definitionsHash",
                        f"{server_id}: snapshot {file} is {snap}, the registry records {server.get('definitionsHash')}",
                    )
                )
    if strict:
        found = placeholders_in({k: v for k, v in registry.items() if k != "servers"}, "", [])
        for server_id, server in servers.items():
            if server["status"] != "proposed":
                placeholders_in(server, f"/servers/{ptr(server_id)}", found)
        issues += [Issue("placeholder", p, f"placeholder outside a proposed entry: {p}") for p in found]
    return Result(issues)


def validate_mcp_access(
    data: object,
    *,
    registry: object,
    agents: Sequence[Mapping[str, Any]],
    strict: bool = False,
    root: Path | None = None,
) -> Result:
    """The mcp-access schema checked against the registry and the agents (REQ-MCP-002): grants name registered
    servers, real tools and real agents; no destructive tool is granted; every server an agent lists is
    registered; a grant's `ask` names only tools the grant gives (D-59). A registry that fails its own checks is
    reported under `registry`."""
    schema = validate_schema("mcp-access", data)
    if not schema.ok:
        return schema
    access = cast("dict[str, Any]", data)  # the schema says so
    checked = validate_mcp_registry(registry, strict=strict, root=root)
    if not checked.ok:
        return Result([Issue(i.rule, f"registry{i.path}", i.message) for i in checked.issues])
    servers: dict[str, Any] = cast("dict[str, Any]", registry)["servers"]
    agent_ids = {agent["id"] for agent in agents}
    issues: list[Issue] = []
    for i, grant in enumerate(access["grants"]):
        path = f"/grants/{i}"
        if grant.get("agent") and grant["agent"] not in agent_ids:
            issues.append(Issue("unknown-agent", f"{path}/agent", f"grant names unknown agent {grant['agent']}"))
        server = servers.get(grant["server"])
        if server is None:
            issues.append(
                Issue("unknown-server", f"{path}/server", f"grant names unregistered server {grant['server']}")
            )
            continue
        if isinstance(grant.get("ask"), list):  # D-59: ask names only tools this grant gives
            given = (
                set(grant["tools"])
                if isinstance(grant["tools"], list)
                else {tool["name"] for tool in server["tools"] if tool["risk"] == "read"}
            )
            issues.extend(
                Issue("ask-not-granted", f"{path}/ask", f"the {grant['server']} grant gives no {name} to ask about")
                for name in grant["ask"]
                if name not in given
            )
        if not isinstance(grant["tools"], list):  # "all-read": every read tool of the server
            continue
        names = {tool["name"] for tool in server["tools"]}
        # A name listed twice is destructive if either entry is: fail closed.
        destructive = {tool["name"] for tool in server["tools"] if tool["risk"] == "destructive"}
        for name in grant["tools"]:
            if name not in names:
                issues.append(Issue("unknown-tool", f"{path}/tools", f"{grant['server']} has no tool {name}"))
            elif name in destructive:
                issues.append(
                    Issue(
                        "destructive-grant",
                        f"{path}/tools",
                        f"{grant['server']}.{name} is destructive and is never granted (v1)",
                    )
                )
    for agent in agents:
        for server_id in [*(agent.get("mcp") or []), *(agent.get("mcpOptional") or [])]:
            if server_id not in servers:
                issues.append(
                    Issue(
                        "agent-mcp",
                        f"/agents/{agent['id']}",
                        f"{agent['id']} lists unregistered MCP server {server_id}",
                    )
                )
    return Result(issues)
