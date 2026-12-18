"""The levels of a three-level change (carried D-48, SH-ADR-0018, SDD 02 §6; REQ-ORC-014, REQ-GOV-002, REQ-GOV-005,
REQ-GOV-006): which PR the plan records at each level, the head a writer node's review covers, and the PR a human
gate is given on.

Ported from sdlc-harness `21adf8c` `packages/cli/src/pr-levels.ts` (`GATE_PHASE`, `gateCuts`, `draftRun`) and
`packages/cli/src/gates.ts` (`writerHead`, `gatePr`, `approvalChange`). A plan without branching never reaches the
level rules: `gate_cuts` is empty and `writer_head` None for it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sdlc_state.branching import branched_node, is_refreeze_branch, is_three_level, tip_of
from sdlc_state.errors import RefusedError
from sdlc_state.git import has_remote
from sdlc_state.plan_dag import ActivePlan
from sdlc_state.solution_arch import solution_arch_node

# Human gates given on the PR of the phase whose output they approve (SDD 02 §6 "Human gates on the PR of what they
# approve"); every other human gate is given on the change PR, as before D-48.
GATE_PHASE: Mapping[str, str] = {
    "spec-freeze-approval": "2",
    "sme-rule-confirmation": "B3",
    "sme-plan-approval": "B6",
    "parallel-run-approval": "6",
}
_PULL = re.compile(r"/pull/(\d+)#")


def gate_cuts(plan: Mapping[str, Any], gate: str) -> list[dict[str, Any]]:
    """The phase cuts a human gate is given on, oldest first; empty when the gate goes on the change PR."""
    phase = GATE_PHASE.get(gate)
    if not is_three_level(plan) or phase is None:
        return []
    return [p for p in plan.get("phases") or [] if p.get("phase") == phase]


def draft_run(node: Mapping[str, Any]) -> bool:
    """A spec node's re-freeze draft run: complete, holding a claim on its `-s<n>` branch (SDD 02 §7; D-51 (1))."""
    return node.get("status") == "complete" and is_refreeze_branch(node.get("branch") or "")


def writer_head(a: ActivePlan, node: Mapping[str, Any]) -> str | None:
    """The tip of a three-level writer node's branch on origin (fetched), or None for any other node. A re-freeze
    amending the solution architecture has its document reviewed on the draft run's `-s<n>` branch (SDD 02 §7)."""
    if not branched_node(a.plan, node) or not node.get("branch"):
        return None
    draft = next((n for n in a.plan["nodes"] if n["id"] != node["id"] and draft_run(n) and n.get("claim")), None)
    arch = solution_arch_node(a.plan)
    amended = draft is not None and arch is not None and arch["id"] == node["id"] and (node.get("pr") or {}).get("head")
    branch: str = draft["branch"] if amended and draft else node["branch"]
    tip = tip_of(a.root, branch, has_remote(a.root))
    if not tip:
        raise RefusedError(f"{branch} is not on origin: push the node's work first")
    return tip


def gate_pr(a: ActivePlan, gate: str, pr: int) -> dict[str, Any] | None:
    """The phase cut a human gate is given on and whose PR `pr` must be (SDD 02 §6): None for a gate given on the
    change PR. Refused when the plan records another PR for it, or none is open."""
    cuts = gate_cuts(a.plan, gate)
    if not cuts:
        change_pr = (a.plan.get("pr") or {}).get("number")
        if is_three_level(a.plan) and change_pr is not None and change_pr != pr:
            raise RefusedError(
                f"PR #{pr} is not {a.change_id}'s change PR #{change_pr}, where {gate} is given: record it with "
                f"--pr {change_pr}"
            )
        return None
    cut: dict[str, Any] | None = next(
        (c for c in reversed(cuts) if c.get("status") == "pr-open" and (c.get("pr") or {}).get("head")), None
    )
    if cut is None:
        raise RefusedError(f"{gate} is given on phase {cuts[0]['phase']}'s PR, and none is open with its head recorded")
    number = cut["pr"]["number"]
    if number != pr:
        raise RefusedError(
            f"PR #{pr} is not the PR the plan records for {gate}: PR #{number} ({cut['branch']}); record the approval "
            f"given there (--pr {number})"
        )
    return cut


def approval_change(plan: Mapping[str, Any], v: Mapping[str, Any]) -> tuple[str, str]:
    """The branch and base whose PR a regulated approval is re-read on: a phase-PR gate's cut (D-48), else the
    change's."""
    m = _PULL.search(v["reviewer"].get("reference") or "")
    cut = next(
        (c for c in gate_cuts(plan, v["gate"]) if m and str((c.get("pr") or {}).get("number")) == m[1]),
        None,
    )
    return (cut["branch"], plan["branch"]) if cut else (plan["branch"], plan["baseBranch"])


def recorded_heads(cuts: Sequence[Mapping[str, Any]]) -> str:
    """The cuts and the heads their PRs record, for a message."""
    return ", ".join(f"{c['branch']}: {((c.get('pr') or {}).get('head') or 'none')[:7]}" for c in cuts)
