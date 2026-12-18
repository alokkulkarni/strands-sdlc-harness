"""A person's approval is bound to its gate node, by content and commit, never by time (carried DEV-099; REQ-GOV-002,
REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gate-binding.ts` (`bindingProblems`, `waitingAt`, `approvalKey`,
`referenceIndex`). `gate record` applies it before writing a person's approval; `gate verify` and `plan complete`
apply it to committed ones. Rule A for a gate given on a phase PR (`waitingOnPhase`, carried D-48) reads the change
branch's plan. Not ported: `checkCommit: false` (`gate verify --release` and `smeReview`, which come with them).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json

from sdlc_state.git import GitError, safe_git
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.pr_levels import gate_cuts, recorded_heads
from sdlc_state.repo_files import linked_folder
from sdlc_state.verdicts import read_verdict

# the largest plan.json read at a reviewed commit (a plan is kilobytes)
MAX_PLAN_BYTES = 2 * 1024 * 1024
_SHA = re.compile(r"[0-9a-f]{40}")
ASK = "ask for a new review of the current head"
_GITHUB = re.compile(
    r"https://github\.com/([^/\s]+)/([^/\s]+)/(?:pull/\d+#pullrequest(review)-|actions/(runs)/)(\d+)",
    re.IGNORECASE | re.ASCII,
)
JIRA = re.compile(
    r"https://([^/\s?]+)/browse/([a-z][a-z0-9]*-\d+)\?(focusedTransitionId|focusedCommentId)=([a-z0-9_-]+)",
    re.IGNORECASE | re.ASCII,
)


def _id(s: str) -> str:
    """A numeric ID without its zero padding; any other ID as written."""
    return (s.lstrip("0") or "0") if s.isascii() and s.isdigit() else s


def approval_key(raw: str) -> str:
    """An approval's identity, whatever case or zero padding its URL is written with: a GitHub review or run by
    repository and ID (the PR number is not needed), a Jira item by site, key, kind and ID; anything else as its
    lower-cased text."""
    ref = raw.strip()
    g = _GITHUB.fullmatch(ref)
    if g:
        return f"github:{g[1]}/{g[2]}:{g[3] or g[4]}:".lower() + _id(g[5])
    j = JIRA.fullmatch(ref)
    if j:
        return f"jira:{j[1]}:{j[2]}:{j[3]}:".lower() + _id(j[4])
    return ref.lower()


@dataclass
class ReferenceIndex:
    """Every human verdict's approval of the change (current and history) by key, and what could not be read."""

    nodes: dict[str, set[str]] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)


def reference_index(root: Path, change_id: str) -> ReferenceIndex:
    """The change's human verdicts (current and history) by approval key: one pass over the verdict files. A folder
    reached through a link is unreadable (never read through)."""
    out = ReferenceIndex()
    top = f"{CHANGES}/{change_id}/verdicts"
    for sub in (top, f"{top}/history"):
        # a folder that is there but cannot be listed is unreadable, never read as empty (fails closed); absent is empty
        if (root / sub).is_symlink() or linked_folder(root, root / sub):
            out.unreadable.append(sub)
            continue
        try:
            names = sorted(os.listdir(root / sub))
        except FileNotFoundError:
            continue
        except OSError:
            out.unreadable.append(sub)
            continue
        for name in (n for n in names if n.endswith(".json")):
            v = read_verdict(root, f"{sub}/{name}")
            if v is None:
                out.unreadable.append(f"{sub}/{name}")
            elif v["reviewer"]["kind"] == "human" and v["reviewer"].get("reference"):
                out.nodes.setdefault(approval_key(v["reviewer"]["reference"]), set()).add(v["node"])
    return out


def _waiting_at(a: ActivePlan, node: Mapping[str, Any], commit: str) -> str | None:
    """Rule A: at the reviewed commit, in this branch, the committed plan has the gate node and every node it depends
    on is complete."""
    short = commit[:7]
    try:
        safe_git(a.root, ["merge-base", "--is-ancestor", commit, "HEAD"])
    except GitError:
        return (
            f"the reviewed commit {short} is not in this branch: fetch the branch (git fetch origin) if it is there, "
            f"else {ASK}"
        )
    at = f"{commit}:{a.path}"
    try:
        size = int(safe_git(a.root, ["cat-file", "-s", at]))
        raw = safe_git(a.root, ["cat-file", "blob", at]) if size <= MAX_PLAN_BYTES else None
    except (GitError, ValueError, UnicodeDecodeError):
        raw = None
    if raw is None:
        return f"{short} has no readable {a.path}: {ASK}"
    try:
        plan = parse_json(raw)
    except DataError:
        return f"{a.path} at {short} is not JSON: {ASK}"
    nodes = [n for n in (plan.get("nodes") if isinstance(plan, dict) else None) or [] if isinstance(n, dict)]
    if not any(n.get("id") == node["id"] and n.get("kind") == "human-gate" for n in nodes):
        return f"{node['id']} did not exist at the reviewed commit {short}: the approval predates it; {ASK}"
    status = {n.get("id"): n.get("status") for n in nodes}
    waiting = [d for d in node.get("dependsOn") or [] if status.get(d) != "complete"]
    if waiting:
        return (
            f"at the reviewed commit {short}, {node['id']} was not yet waiting ({', '.join(waiting)} not complete): "
            f"{ASK}"
        )
    return None


def _waiting_on_phase(
    plan: Mapping[str, Any], node: Mapping[str, Any], commit: str, cuts: list[dict[str, Any]]
) -> str | None:
    """Rule A for a human gate given on a phase PR (carried D-48 and D-53 (3), SDD 02 §6): the review is of the head the
    plan records for that phase's PR (a phase branch's own plan.json is a stale copy, never read), and in the change
    branch's plan the gate node exists with every parent complete. The latest cut with a recorded head binds; an older
    or superseded cut's review no longer does."""
    latest = next((c for c in reversed(cuts) if (c.get("pr") or {}).get("head")), None)
    if latest is None or latest["pr"]["head"] != commit:
        return (
            f"the reviewed commit {commit[:7]} is not the head the plan records for {node['id']}'s phase PR "
            f"({recorded_heads(cuts)}): {ASK}"
        )
    here = next((n for n in plan["nodes"] if n["id"] == node["id"]), None)
    if here is None or here.get("kind") != "human-gate":
        return f"{node['id']} is not in the change branch's plan: {ASK}"
    status = {n["id"]: n.get("status") for n in plan["nodes"]}
    waiting = [d for d in here.get("dependsOn") or [] if status.get(d) != "complete"]
    return f"{node['id']} is not yet waiting ({', '.join(waiting)} not complete): {ASK}" if waiting else None


def binding_problems(
    a: ActivePlan, node: Mapping[str, Any] | None, v: Mapping[str, Any], index: ReferenceIndex | None = None
) -> list[str]:
    """A person's approval is bound to its gate node (carried DEV-099):

    - A: the commit the person reviewed is in this branch, and there the committed plan has the gate node with every
      node it depends on complete: the gate was waiting on them. A review given before the gate existed, or before its
      parents completed, does not count.
    - B: one approval satisfies one gate node: its reference (as a canonical key) recorded on another node of the
      change (current verdicts or their history) refuses it, and so does a verdict file that cannot be read.

    Human verdicts on human-gate nodes only; anything else has no problem. `index` is the change's reference index when
    the caller read it once (gate verify, which reports what it could not read itself)."""
    if not node or node.get("kind") != "human-gate" or v["reviewer"]["kind"] != "human":
        return []
    out: list[str] = []
    commit = v.get("reviewedCommit") or ""
    cuts = gate_cuts(a.plan, v["gate"])
    why = (
        "the approval names no reviewed commit (a 40-hex commit id)"
        if not _SHA.fullmatch(commit)
        else _waiting_on_phase(a.plan, node, commit, cuts)
        if cuts
        else _waiting_at(a, node, commit)
    )
    if why:
        out.append(why)
    index = index or reference_index(a.root, a.change_id)
    out += [f"{f} cannot be read: one approval, one gate cannot be checked" for f in index.unreadable]
    ref = v["reviewer"].get("reference")
    if ref:
        others = sorted(n for n in index.nodes.get(approval_key(ref), set()) if n != node["id"])
        if others:
            out.append(
                f"the approval {ref} is already recorded for {', '.join(others)}: one approval satisfies one gate "
                f"node; {ASK}"
            )
    return out
