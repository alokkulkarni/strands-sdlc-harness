"""A complete phase 3+ node open again after a re-freeze (carried DEV-180, SDD 02 §5, §7; D-45 (6); REQ-ORC-004,
REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`reopened`, `reopenReason`, `readiness`). A complete
phase 3+ node with a gate verdict recorded against an earlier freeze (the rule `stale_issue` applies), or one that does
not pass (a re-review recorded before the node was claimed again), is open again: its gates are recorded again. Nothing
is written: plan next, claim, status and complete read the plan through `readiness`, and the node is done again once
its verdicts pass under the current freeze.

Not carried yet: a node whose outputs changed after its review (carried DEV-208), which comes with gate verify (PR 5),
and the views of a merged change (D-56), which come with branching and merge.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.verdicts import read_verdict, stale_issue

REFREEZE = "the re-freeze"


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
    return None


def readiness(a: ActivePlan) -> dict[str, Any]:
    """The plan as plan next, claim, status and complete read it: each reopened node pending. A copy; plan.json is not
    changed."""
    return {**a.plan, "nodes": [{**n, "status": "pending"} if reopen_reason(a, n) else n for n in a.plan["nodes"]]}
