"""Write docs/sdd/command-map.md: every shell command sdlc-harness agents may run, and what replaces it here.

Usage: python3 tools/spec/command_map.py <path to an sdlc-harness clone> <source commit> > docs/sdd/command-map.md
Reads each agent definition's `bashAllow` at that commit. Fails on a command with no mapping below.
"""
from __future__ import annotations

import subprocess
import sys
from collections import defaultdict

import yaml

TT, SB, SH, NO = "typed tool", "sandbox shell", "sandbox shell (read-only git)", "withdrawn"
DS, MAC = "delivery sandbox (P-06)", "macOS SSH sandbox (later, Q-05)"

# `harness <a> <b>` → (kind, replacement)
HARNESS: dict[str, tuple[str, str]] = {
    "chain stamp": (TT, "`chain_stamp`"),
    "characterise diff": (SB, "`sdlc characterise diff`"),
    "characterise run": (SB, "`sdlc characterise run`"),
    "conformance build": (TT, "`conformance_build`"),
    "conformance verify": (SB, "`sdlc conformance verify` (read-only)"),
    "delivery verify": (DS, "`delivery_verify`"),
    "docs": (SB, "`sdlc docs …` (writes only in the worktree)"),
    "docs diagram": (SB, "`sdlc docs diagram …`"),
    "docs render": (TT, "`docs_render`"),
    "doctor": (NO, "the worker checks its own health"),
    "evidence attach": (TT, "`evidence_attach`"),
    "evidence build": (TT, "`evidence_build`"),
    "feature overlaps": (TT, "`feature_overlaps`"),
    "feature start": (TT, "`feature_start` (Jira through the gateway)"),
    "feature status": (TT, "`feature_status`"),
    "feature sync": (TT, "`feature_sync` (Jira through the gateway)"),
    "freeze": (TT, "`freeze`"),
    "gate record": (TT, "`record_gate` / `record_verdict`"),
    "gate verify": (TT, "`gate_verify`"),
    "mcp": (TT, "`mcp_*` registry tools (platform-admin approval on GitHub)"),
    "merge": (TT, "`merge_request`"),
    "plan claim": (NO, "the worker claims the node (SDD §6.1)"),
    "plan complete": (TT, "`node_complete`"),
    "plan create": (TT, "`plan_create`"),
    "plan dispatch": (TT, "`dispatch_node`"),
    "plan extend": (TT, "`plan_extend`"),
    "plan heartbeat": (NO, "the worker renews the lease"),
    "plan md": (TT, "`plan_md`"),
    "plan next": (TT, "`plan_next`"),
    "plan release": (NO, "the worker releases the lease"),
    "plan reopen": (TT, "`plan_reopen` (person-only rules carried)"),
    "plan status": (TT, "`plan_status`"),
    "plan validate": (TT, "`plan_validate`"),
    "plan worktree": (NO, "the worker prepares the worktree"),
    "pr open": (TT, "`pr_open`"),
    "re citations": (SB, "`sdlc re citations`"),
    "re cite": (SB, "`sdlc re cite`"),
    "re coverage": (SB, "`sdlc re coverage`"),
    "re deps": (SB, "`sdlc re deps`"),
    "re extract": (SB, "`sdlc re extract`"),
    "re history": (SB, "`sdlc re history`"),
    "re inventory": (SB, "`sdlc re inventory`"),
    "re rules": (TT, "`rules_register` (register is shared state)"),
    "re ui": (SB, "`sdlc re ui`"),
    "re update": (SB, "`sdlc re update`"),
    "release assemble": (TT, "`release_assemble`"),
    "release record": (TT, "`release_record`"),
    "release status": (TT, "`release_status`"),
    "squad status": (TT, "`squad_status`"),
    "state commit": (NO, "the state library commits; the worker pushes"),
    "trace build": (TT, "`trace_build`"),
    "upgrade recipe": (SB, "`sdlc upgrade recipe`"),
}
GH: dict[str, tuple[str, str]] = {
    "auth status": (NO, "no credential in the sandbox"),
    "issue comment": (TT, "`issue_comment`"),
    "issue create": (TT, "`issue_create`"),
    "issue view": (TT, "`issue_view`"),
    "pr checks": (TT, "`pr_status`"),
    "pr comment": (TT, "`pr_comment`"),
    "pr create": (TT, "`pr_open`"),
    "pr edit": (TT, "`pr_edit`"),
    "pr list": (TT, "`pr_status`"),
    "pr ready": (TT, "`pr_ready`"),
    "pr view": (TT, "`pr_status`"),
    "release view": (TT, "`release_status`"),
    "run list": (TT, "`ci_status`"),
    "run view": (TT, "`ci_status`"),
    "run watch": (TT, "`ci_status` (waits)"),
    "workflow run": (TT, "`ci_dispatch` (release-manager only)"),
}
GIT_READ = {"diff", "log", "show", "ls-files", "shortlog", "status", "blame"}
OTHER: dict[str, tuple[str, str]] = {
    "docker": (DS, "container work runs in the delivery sandbox; no Docker socket in the run sandbox"),
    "xcodebuild": (MAC, "`xcodebuild`"), "xcrun": (MAC, "`xcrun`"), "pod": (MAC, "`pod`"), "swift": (MAC, "`swift`"),
}


def classify(cmd: str) -> tuple[str, str, str]:
    t = cmd.split()
    if t[0] == "harness":
        for n in (2, 1):
            k = " ".join(t[1:1 + n])
            if k in HARNESS:
                return (f"harness {k}",) + HARNESS[k]
        sys.exit(f"no mapping for {cmd!r}")
    if t[0] == "gh":
        k = " ".join(t[1:3])
        if k in GH:
            return (f"gh {k}",) + GH[k]
        sys.exit(f"no mapping for {cmd!r}")
    if t[0] == "git":
        if len(t) > 1 and t[1] in GIT_READ:
            return (f"git {t[1]}", SH, f"`git {t[1]}`")
        return ("git (other)", TT, "reads in the sandbox; `commit` and `push` typed tools for writes")
    if t[0] in OTHER:
        return (t[0],) + OTHER[t[0]]
    return (t[0], SB, f"`{t[0]}` (Cedar command grant per agent)")


def main() -> None:
    repo, commit = sys.argv[1], sys.argv[2]
    files = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", commit, "definitions/agents"],
                           check=True, capture_output=True, text=True).stdout.split()
    rows: dict[str, tuple[str, str, set[str]]] = {}
    users: dict[str, set[str]] = defaultdict(set)
    for f in files:
        if not f.endswith(".md") or f.endswith("_contract.md"):
            continue
        text = subprocess.run(["git", "-C", repo, "show", f"{commit}:{f}"], check=True, capture_output=True,
                              text=True).stdout
        fm = yaml.safe_load(text.split("---", 2)[1])
        for cmd in fm.get("bashAllow") or []:
            key, kind, repl = classify(cmd)
            rows[key] = (kind, repl, set())
            users[key].add(fm["id"])
    out = [
        "---",
        "title: Command map — sdlc-harness agent shell commands and their replacements",
        "status: Draft v0.1 — not frozen (freeze in M02)",
        f"source: sdlc-harness definitions/agents at commit {commit[:7]} (`bashAllow`)",
        "generator: tools/spec/command_map.py",
        "---",
        "",
        "# Command map",
        "",
        "Every shell command an sdlc-harness agent may run, and what an agent here uses instead (ADR-0006, SDD §7).",
        "",
        "- **typed tool**: run by the worker outside the sandbox, with credentials only the worker holds.",
        "- **sandbox shell**: allowed in the run sandbox by the agent's Cedar command grant; no credentials there.",
        "- **delivery sandbox (P-06)**: container work, in a separate per-check sandbox.",
        "- **macOS SSH sandbox**: Swift and iOS tools, on a registered build host (later, Q-05).",
        "- **withdrawn**: the worker does it, or it has no use without a person's host.",
        "",
        "Carried agent prompts are rewritten to use these (REQ-RUN-014).",
        "",
        "| sdlc-harness command | Kind | Here | Agents |",
        "|----------------------|------|------|--------|",
    ]
    for key in sorted(rows):
        kind, repl, _ = rows[key]
        out.append(f"| `{key}` | {kind} | {repl} | {', '.join(sorted(users[key]))} |")
    out.append("")
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
