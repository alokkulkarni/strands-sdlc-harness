"""A complete phase 3+ node open again after a re-freeze (carried DEV-180, SDD 02 §5, §7; D-45 (6); REQ-ORC-004,
REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`reopened`, `reopenReason`, `readiness`). A complete
phase 3+ node with a gate verdict recorded against an earlier freeze (the rule `stale_issue` applies), or one that does
not pass (a re-review recorded before the node was claimed again), is open again: its gates are recorded again. Nothing
is written: plan next, claim, status and complete read the plan through `readiness`, and the node is done again once
its verdicts pass under the current freeze.

Carried DEV-208 too: a complete phase 3+ node whose outputs changed after its passing review (`output_changes`) is
open again, and gate verify calls the review stale (`output_stale_issue`).

Not carried yet: the views of a merged change (D-56), which come with branching and merge.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping
from typing import Any

from sdlc_state.git import GitError
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.verdicts import read_verdict, stale_issue

REFREEZE = "the re-freeze"
_GLOB = re.compile(r"[*?]")
# the most changed paths a message names; the rest are counted
_SHOWN = 10


def reopen_reason(a: ActivePlan, node: Mapping[str, Any]) -> str | None:
    """Why a complete phase 3+ node is open again, its first gate's reason: `the re-freeze` or `its <gate> verdict is
    <verdict>`; None when it is not."""
    if node["status"] != "complete" or not re.fullmatch(r"[3-8]", node["phase"]):
        return None
    for gate in node["gates"]:
        v = read_verdict(a.root, f"{CHANGES}/{a.change_id}/verdicts/{node['id']}.{gate}.json")
        if v is None:
            continue
        if v["verdict"] != "pass":
            return f"its {gate} verdict is {v['verdict']}"
        if stale_issue(a, node, v) is not None:
            return REFREEZE
        moved = output_changes(a, node, v)
        if isinstance(moved, list):
            return f"its outputs changed after the {gate} review ({shown_paths(moved)})"
        if moved is not None:
            return f"its {gate} review is stale: {moved}"
    return None


def output_changes(a: ActivePlan, node: Mapping[str, Any] | None, v: Mapping[str, Any]) -> list[str] | str | None:
    """Carried DEV-208 (SDD 02 §3, §5): the outputs of a complete phase 3+ node that changed after its passing review's
    commit; a problem when that commit cannot be read (fails closed); None when the review still covers the node.

    Not counted: the harness's own files (`.harness/`), the conformance register, a diagram folder's export manifest,
    and a path that a node depending on this one also owns, which is that node's to answer for. Reviews only
    (`reviewer.kind` agent): an attestation names its own commit."""
    from sdlc_state.plan_claim import in_repo
    from sdlc_state.plan_complete import MANIFEST_EXCLUDE, output_pathspecs, register_paths
    from sdlc_state.plan_extend import root_output
    from sdlc_state.plan_reopen import dependants_of
    from sdlc_state.solution_arch import _raw

    if (
        not node
        or node["status"] != "complete"
        or not re.fullmatch(r"[3-8]", node["phase"])
        or v["reviewer"]["kind"] != "agent"
        or v["verdict"] != "pass"
        or not v.get("reviewedCommit")
    ):
        return None
    register = register_paths(a.change_id)

    def real(o: str) -> bool:
        n = posixpath.normpath(o) if o else ""
        return (
            bool(o)
            and in_repo(a.root, o)
            and not root_output(o)
            and n != ".harness"
            and not n.startswith(".harness/")
            and n not in register
        )

    outputs = [o for o in node.get("outputs") or [] if real(o)]
    if not outputs:
        return None
    owned = [o for d in dependants_of(a.plan, node["id"]) for o in d.get("outputs") or [] if real(o)]
    exclude = [f":(exclude,glob){o}" if _GLOB.search(o) else f":(exclude,literal){o}" for o in owned]
    commit = v["reviewedCommit"]
    diff = ["diff", "--name-only", "-z", "--no-renames", "--no-relative", "--ignore-submodules=none", commit, "HEAD"]
    try:
        raw = _raw(
            a.root, [*diff, "--", *output_pathspecs(outputs), ":(exclude,literal).harness/", MANIFEST_EXCLUDE, *exclude]
        )
    except GitError:
        return f"its reviewed commit {commit[:12]} cannot be read here"
    return [p for p in raw.split("\0") if p] or None


def output_stale_issue(a: ActivePlan, node: Mapping[str, Any] | None, v: Mapping[str, Any]) -> str | None:
    """gate verify's reading of `output_changes`: why the review no longer covers its node, or None."""
    moved = output_changes(a, node, v)
    if moved is None:
        return None
    if isinstance(moved, str):
        return f"stale: {moved}: fetch it, or record the review again"
    return (
        f"stale: its node's outputs changed after the review ({shown_paths(moved)}): record the review again "
        f"(claim {v['node']}, then its reviewer)"
    )


def shown_paths(changed: list[str]) -> str:
    more = f" and {len(changed) - _SHOWN} more" if len(changed) > _SHOWN else ""
    return ", ".join(changed[:_SHOWN]) + more


def readiness(a: ActivePlan) -> dict[str, Any]:
    """The plan as plan next, claim, status and complete read it: each reopened node pending. A copy; plan.json is not
    changed."""
    return {**a.plan, "nodes": [{**n, "status": "pending"} if reopen_reason(a, n) else n for n in a.plan["nodes"]]}
