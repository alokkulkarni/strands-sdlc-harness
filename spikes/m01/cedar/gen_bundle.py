"""Scratch generator for the S-07 representative Cedar bundle (not committed).

Reads sdlc-harness at 21adf8c (agents, mcp-access, mcp-registry) and this repo's command map; writes
spikes/m01/cedar/bundle.cedar and schema.json.
"""

from __future__ import annotations

import json
import re
import os
import subprocess
from pathlib import Path

import yaml

HARNESS = Path(os.environ.get("SDLC_HARNESS_CLONE", Path.home() / "Documents/Development/harness"))
REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "spikes/m01/cedar"
REV = "21adf8c"


def show(path: str) -> str:
    return subprocess.run(["git", "-C", str(HARNESS), "show", f"{REV}:{path}"], check=True, capture_output=True, text=True).stdout


def ls(prefix: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(HARNESS), "ls-tree", "-r", "--name-only", REV, prefix], check=True, capture_output=True, text=True).stdout
    return [p for p in out.split() if p.endswith(".md") and not p.endswith("_contract.md")]


agents = []
for p in ls("definitions/agents"):
    front = show(p).split("---")[1]
    agents.append(yaml.safe_load(front))
agents.sort(key=lambda a: (a["plugin"], a["id"]))

access = yaml.safe_load(show("governance/mcp-access.yaml"))["grants"]
registry = yaml.safe_load(show("governance/mcp-registry.yaml"))["servers"]
risk = {(s, t["name"]): t["risk"] for s, v in registry.items() for t in v["tools"]}

# command map: sdlc-harness command -> (kind, here)
cmap: dict[str, tuple[str, str]] = {}
for line in (REPO / "docs/sdd/command-map.md").read_text().splitlines():
    m = re.match(r"^\| `([^`]+)` \| ([^|]+) \| ([^|]+) \|", line)
    if m:
        cmap[m.group(1)] = (m.group(2).strip(), m.group(3).strip())

TOOL_MAP = {"Read": "read", "Grep": "read", "Glob": "read", "Edit": "edit", "Write": "write", "Task": "subagent",
            "WebFetch": "web_fetch", "Bash": None, "TodoWrite": None}
TYPED_OVERRIDE = {
    "harness gate record": ["record_gate", "record_verdict"],
    "harness mcp": ["mcp_registry"],
    "gh workflow run": ["ci_dispatch"],
    "harness plan reopen": ["plan_reopen"],
    "harness feature start": ["feature_start"],
    "harness feature sync": ["feature_sync"],
    "harness run watch": ["ci_status"],
    "gh run watch": ["ci_status"],
    "harness delivery verify": ["delivery_verify"],
}
MACOS = {"xcodebuild", "xcrun", "swift", "pod"}


def lookup(entry: str) -> tuple[str, str, str]:
    """(key, kind, here) for a bashAllow entry: the longest command-map key that prefixes it."""
    e = entry.strip()
    best = None
    for key in cmap:
        k = "git" if key == "git (other)" else key
        if e == k or e.startswith(k + " "):
            if best is None or len(k) > len(best[0]):
                best = (k, key)
    assert best, entry
    kind, here = cmap[best[1]]
    return best[1], kind, here


def typed_names(key: str, here: str) -> list[str]:
    if key in TYPED_OVERRIDE:
        return TYPED_OVERRIDE[key]
    return re.findall(r"`([a-z_]+)`", here)[:1]


def q(s: str) -> str:
    return json.dumps(s)


def cmd_cond(prefix: str) -> str:
    """Word-boundary prefix match on context.command."""
    p = prefix.rstrip()
    return f"(context.command == {q(p)} || context.command like {q(p + ' *')})"


policies: list[str] = []
counts: dict[str, int] = {}


def add(family: str, pid: str, text: str) -> None:
    counts[family] = counts.get(family, 0) + 1
    policies.append(f'@id({q(pid)})\n{text}')


src = {"tools": 0, "bashAllow": 0, "mcp_entries": 0}
withdrawn: list[str] = []
delivery: list[str] = []

for a in agents:
    principal = f'Agent::{q(a["plugin"] + "/" + a["id"])}'
    who = f'{a["plugin"]}/{a["id"]}'
    # 1. built-in tool grants (Bash is granted per command below)
    seen: set[str] = set()
    for t in a["tools"]:
        src["tools"] += 1
        name = TOOL_MAP[t]
        if name and name not in seen:
            seen.add(name)
            add("tool-grant", f"grant/{who}/tool/{name}",
                f'permit(principal == {principal}, action == Action::{q(name)}, resource);')
    # 2. shell command grants and typed tools
    typed: set[str] = set()
    for entry in a.get("bashAllow", []):
        src["bashAllow"] += 1
        key, kind, here = lookup(entry)
        if kind == "withdrawn":
            withdrawn.append(f"{who}: {entry.strip()}")
            continue
        if kind.startswith("delivery sandbox"):
            delivery.append(f"{who}: {entry.strip()}")
            typed.add("delivery_verify") if key.startswith("harness") else None
            continue
        if key == "git (other)":  # commit and push become typed tools; reads stay in the sandbox shell
            typed.update(["commit", "push"])
        elif kind == "typed tool":
            typed.update(typed_names(key, here))
            continue
        command = entry.replace("harness ", "sdlc ", 1) if entry.startswith("harness ") else entry
        first = command.split()[0]
        sandbox = "macos-ssh" if first in MACOS else "run"
        add("shell-grant", f"grant/{who}/shell/{command.strip()}",
            f'@grant("shell") @agent({q(who)}) @command({q(command)}) @sandbox({q(sandbox)})\n'
            f'permit(principal == {principal}, action == Action::"shell", resource)\n'
            f'  when {{ context.sandbox == {q(sandbox)} && {cmd_cond(command)} }};')
    for t in sorted(typed):
        add("typed-grant", f"grant/{who}/typed/{t}",
            f'@grant("typed") @agent({q(who)}) @tool({q(t)})\n'
            f'permit(principal == {principal}, action == Action::{q(t)}, resource);')
    # 3. MCP grants: (role or agent grant) ∩ agent.mcp ∪ mcpOptional, never destructive
    servers = list(a.get("mcp", [])) + list(a.get("mcpOptional", []))
    for server in servers:
        tools: dict[str, tuple[str, ...]] = {}
        for g in access:
            if g["server"] != server or not (g.get("role") == a["role"] or g.get("agent") == a["id"]):
                continue
            src["mcp_entries"] += 1
            names = ([n for (s, n), r in risk.items() if s == server and r == "read"]
                     if g["tools"] == "all-read" else g["tools"])
            for n in names:
                if risk.get((server, n)) != "destructive":
                    tools[n] = tuple(g["environments"])
        by_env: dict[tuple[str, ...], list[str]] = {}
        for n, envs in tools.items():
            by_env.setdefault(envs, []).append(n)
        for envs, names in sorted(by_env.items()):
            acts = ", ".join(f'Action::{q(f"mcp:{server}:{n}")}' for n in sorted(names))
            envset = "[" + ", ".join(q(e) for e in envs) + "]"
            add("mcp-grant", f"grant/{who}/mcp/{server}/{'+'.join(envs)}",
                f'@grant("mcp") @agent({q(who)}) @server({q(server)}) @environments({q(",".join(envs))})\n'
                f'permit(principal == {principal}, action in [{acts}], resource)\n'
                f'  when {{ {envset}.contains(context.environment) }};')

# 4. harness defaults (D-13)
add("defaults", "grant/harness-defaults",
    'permit(principal, action in Action::"harness-defaults", resource);')

# 5. forbids — shell (SDD §9.2)
GIT_FORBID = ["commit", "push", "merge", "cherry-pick", "revert", "am", "rebase", "pull", "send-pack", "subtree",
              "history", "tag", "update-ref", "symbolic-ref", "filter-branch", "replace", "notes", "config",
              "credential", "remote", "worktree", "-c", "-C", "--git-dir", "--work-tree", "--namespace",
              "--exec-path", "--config-env"]
for sub in GIT_FORBID:
    add("forbid-shell-git", f"forbid/shell/git {sub}",
        f'forbid(principal, action == Action::"shell", resource) when {{ {cmd_cond("git " + sub)} }};')
for prog in ["gh", "hub", "docker", "podman"]:
    add("forbid-shell-prog", f"forbid/shell/{prog}",
        f'forbid(principal, action == Action::"shell", resource) when {{ {cmd_cond(prog)} }};')
state_changing = sorted({k.replace("harness ", "sdlc ", 1) for k, (kind, _) in cmap.items()
                         if k.startswith("harness ") and kind in ("typed tool", "withdrawn")
                         or k.startswith("harness delivery")})
for c in state_changing:
    add("forbid-shell-sdlc", f"forbid/shell/{c}",
        f'forbid(principal, action == Action::"shell", resource) when {{ {cmd_cond(c)} }};')

# 6. forbids — paths (checkout-scope, .git, memory, credentials)
add("forbid-path", "forbid/path/outside-worktree",
    'forbid(principal, action in Action::"path-tools", resource)\n'
    '  when { !["/workspace", "/tmp"].containsAll(context.pathRoots) };')
add("forbid-path", "forbid/path/git-dir",
    'forbid(principal, action in Action::"path-writers", resource)\n'
    '  when { context.pathSegments.contains(".git") };')
add("forbid-path", "forbid/path/memory-folder",
    'forbid(principal, action in Action::"path-writers", resource)\n'
    '  when { context.pathAncestors.contains("/memory") };')
CRED_SEGMENTS = [".ssh", ".aws", ".gnupg", ".netrc", ".git-credentials", ".docker", ".kube", ".azure"]
CRED_DIRS = ["/run/secrets", "/var/run/secrets", "/proc/self/environ", "/home/harness/.config/gh"]
add("forbid-path", "forbid/path/credential-names",
    'forbid(principal, action in Action::"path-tools", resource)\n'
    f'  when {{ context.pathSegments.containsAny([{", ".join(q(s) for s in CRED_SEGMENTS)}]) }};')
add("forbid-path", "forbid/path/credential-dirs",
    'forbid(principal, action in Action::"path-tools", resource)\n'
    f'  when {{ context.pathAncestors.containsAny([{", ".join(q(s) for s in CRED_DIRS)}]) }};')

# 7. read-only agents (REQ-AGT-003)
add("forbid-readonly", "forbid/read-only/file-writes",
    'forbid(principal, action in [Action::"write", Action::"edit", Action::"commit", Action::"push"], resource)\n'
    '  when { principal.readOnly };')

# 8. MCP forbids (mcp-access, deny-agent-approval, deny-direct-merge)
add("forbid-mcp", "forbid/mcp/destructive",
    'forbid(principal, action in Action::"mcp", resource) when { context.risk == "destructive" };')
add("forbid-mcp", "forbid/mcp/production",
    'forbid(principal, action in Action::"mcp", resource) when { context.environment == "prod" };')
for n in ["merge_pull_request", "create_pull_request_review", "create_pending_pull_request_review",
          "submit_pending_pull_request_review", "delete_pending_pull_request_review",
          "create_and_submit_pull_request_review", "pull_request_review_write"]:
    add("forbid-mcp", f"forbid/mcp/github/{n}",
        f'forbid(principal, action == Action::{q("mcp:github:" + n)}, resource);')

# 9. profile rules (what lite and regulated actually differ on for a tool call)
add("profile", "forbid/profile/regulated/mcp-review-date",
    'forbid(principal, action in Action::"mcp", resource)\n'
    '  when { principal.profile == "regulated" && context.mcpReviewExpired };')
add("profile", "forbid/profile/regulated/model-review-date",
    'forbid(principal, action in Action::"mcp:model-tasks", resource)\n'
    '  when { principal.profile == "regulated" && context.modelReviewExpired };')

# --- write the bundle ---
n_policies = len(policies)
n_agents = len(agents)
header = f"""// S-07 representative policy bundle (M01 spike). NOT the M05 compiler's output.
//
// Derived from sdlc-harness {REV}: definitions/agents/*/*.md ({n_agents} agents: tools, bashAllow, mcp,
// mcpOptional, readOnly), governance/mcp-access.yaml ({len(access)} grants), governance/mcp-registry.yaml
// (risk classes), definitions/profiles/{{lite,regulated}}.yaml, the hooks in definitions/hooks/hooks.yaml
// that SDD §9.2 makes static, and docs/sdd/command-map.md (this repo). Shapes follow SDD §9.2:
//   principal Agent::"<plugin>/<agent>" {{squad, role, profile, readOnly}}; action Action::"<tool>" or
//   Action::"mcp:<server>:<tool>"; context {{command, sandbox, paths, pathRoots, pathAncestors, pathSegments,
//   branch, risk, environment, destination, mcpReviewExpired, modelReviewExpired, run, change, node, arguments}}.
// schema.json types every context attribute except `arguments`: cedarpy 4.12.2 rejects an open record
// (`additionalAttributes`), so no policy reads `arguments` and a request validated against the schema omits it.
// The adapter normalises paths (Cedar has no `like` over a set and no string concatenation), so path
// rules read pathRoots / pathAncestors / pathSegments, not the raw paths.
//
// Rule count: {n_policies} policies. Carried source items: {src['tools']} agent `tools` entries,
// {src['bashAllow']} `bashAllow` entries, {src['mcp_entries']} (agent x mcp-access grant) matches, plus the
// deny patterns of deny-default-branch, bash-allowlist, deny-direct-merge, deny-agent-approval,
// checkout-scope and mcp-allowlist. Each carried grant becomes one policy (Read/Grep/Glob fold into `read`;
// Bash becomes per-command grants; typed-tool commands become one grant per tool), each deny pattern one
// forbid. Families: {json.dumps(counts)}.
// Not compiled: {len(withdrawn)} withdrawn commands, {len(delivery)} delivery-sandbox commands (docker), and the
// stateful rules of SDD §9.3 (spec-integrity, deny-secrets content, cost-guard, branch rules, stop rules),
// which run in Python after Cedar.
// Profile rules: regulated blocks MCP calls past their review date (mcpReviewDates/modelReviewDates:
// blocking); lite and smart are advisory, and smart otherwise equals lite (D-20), so it has no Cedar rule.

"""
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "bundle.cedar").write_text(header + "\n\n".join(policies) + "\n")

# --- schema (JSON) ---
actions: dict[str, dict] = {}
groups = {"harness-defaults": [], "path-tools": [], "path-writers": [], "mcp": []}
for g in groups:
    actions[g] = {}


def act(name: str, parents: list[str], principal_types=("Agent",)) -> None:
    actions.setdefault(name, {"appliesTo": {"principalTypes": list(principal_types), "resourceTypes": ["Resource"],
                                             "context": {"type": "Context"}}, "memberOf": []})
    for p in parents:
        ref = {"id": p}
        if ref not in actions[name]["memberOf"]:
            actions[name]["memberOf"].append(ref)


for t in ["subagent", "programmatic_tool_caller", "manage_background_task", "web_search", "web_fetch",
          "retrieve_context", "search_memory"]:
    act(t, ["harness-defaults"])
act("read", ["path-tools"])
act("write", ["path-tools", "path-writers"])
act("edit", ["path-tools", "path-writers"])
act("shell", ["path-tools", "path-writers"])
for pol in policies:
    for name in re.findall(r'Action::"([a-z_]+)"', pol):
        if name not in actions:
            act(name, [])
for server, v in registry.items():
    actions.setdefault(f"mcp:{server}", {"memberOf": [{"id": "mcp"}]})
    for t in v["tools"]:
        act(f"mcp:{server}:{t['name']}", [f"mcp:{server}"])
for n in ["create_pull_request_review", "create_pending_pull_request_review", "submit_pending_pull_request_review",
          "delete_pending_pull_request_review", "create_and_submit_pull_request_review", "pull_request_review_write"]:
    act(f"mcp:github:{n}", ["mcp:github"])

STR = {"type": "String"}
SETSTR = {"type": "Set", "element": STR}
schema = {"": {
    "entityTypes": {
        "Agent": {"shape": {"type": "Record", "attributes": {
            "squad": STR, "role": STR, "profile": STR, "readOnly": {"type": "Boolean"},
            "plugin": STR, "isolation": STR}}},
        "Resource": {},
    },
    "commonTypes": {"Context": {"type": "Record", "attributes": {
        "run": STR, "change": STR, "node": STR, "command": STR, "sandbox": STR,
        "paths": SETSTR, "pathRoots": SETSTR, "pathAncestors": SETSTR, "pathSegments": SETSTR,
        "branch": STR, "risk": STR, "environment": STR, "destination": STR,
        "mcpReviewExpired": {"type": "Boolean"}, "modelReviewExpired": {"type": "Boolean"},
    }}},
    "actions": actions,
}}
(OUT / "schema.json").write_text(json.dumps(schema, indent=1) + "\n")

print(n_policies, counts, src, len(withdrawn), len(delivery))
print("agents:", [(a["plugin"], a["id"], a["role"], bool(a.get("readOnly")), a.get("isolation")) for a in agents])
