"""pr_open's level and record (D-90, REQ-RUN-015): the PR a run opens and the plan's record of its number.

A run's PR goes from the branch the plan gives it into the branch the plan says (owner 2026-12-31; upstream
`pr-open.ts` `nodeOpen` and `changeOpen`, minimally):
- a three-level writer node running on its node branch: its node PR, into its phase's cut not yet merged, recorded as
  the node's `pr`;
- a run on the change branch (a node with no node branch, the orchestrator's included): the change PR, into the plan's
  base; in a three-level change only once a phase merged, and recorded as the plan's `pr` (three-level only, as the
  plan schema says: a two-level change PR is found on GitHub, as M04's merge finds it).

The run's node must be running under the run. A number recorded is the PR: the run returns it, and another is never
recorded in its place. GitHub is the worker's: this module only reads the plan and writes its record.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sdlc_state.branching import is_three_level
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.level_verify import phase_of_node
from sdlc_state.plan_dag import ActivePlan, active_plan
from sdlc_state.plan_write import Change, by_id, write_plan


@dataclass(frozen=True)
class PrTarget:
    """The PR a run opens: its level, head and base, the number the plan records for it (None: none yet), and whether
    the plan records it at all."""

    level: Literal["node", "change"]
    head: str
    base: str
    recorded: int | None
    records: bool = True


def _target(a: ActivePlan, node_id: str, run_id: str) -> tuple[PrTarget, dict[str, Any]]:
    """The run's PR and the plan item that records it (the node, or the plan)."""
    plan = a.plan
    node = by_id(plan, node_id)
    if node["status"] != "running" or (node.get("claim") or {}).get("runId") != run_id:
        raise RefusedError(f"{node_id} is not running under {run_id}: it opens no PR")
    branch = node.get("branch")
    if branch and branch != plan["branch"]:
        cut = phase_of_node(plan, node) if is_three_level(plan) else None
        if cut is None or cut["status"] == "merged":
            raise RefusedError(
                f"{node_id}'s phase has no open phase branch to take its PR: reopen it (plan reopen {node_id})"
            )
        return PrTarget("node", branch, cut["branch"], _number(node)), node
    three = is_three_level(plan)
    if three and not any(c["status"] == "merged" for c in plan.get("phases") or []):
        raise RefusedError(f"{a.change_id}: the change PR opens when its first phase PR merges (merge_request)")
    return PrTarget("change", plan["branch"], plan["baseBranch"], _number(plan) if three else None, three), plan


def _number(item: dict[str, Any]) -> int | None:
    n = (item.get("pr") or {}).get("number")
    return n if isinstance(n, int) else None


def pr_target(root: Path | str, node_id: str, run_id: str, *, change: str | None = None) -> PrTarget:
    """The PR `run_id`, running `node_id`, opens (see the module); refused when it opens none."""
    return _target(active_plan(root, change), node_id, run_id)[0]


def record_pr(
    root: Path | str,
    node_id: str,
    run_id: str,
    target: PrTarget,
    number: int,
    *,
    catalogue: Catalogue,
    change: str | None = None,
) -> bool:
    """Records PR `number` as `target`'s, asked again under the write. True when written; False when the plan records
    it already or records no PR at this level. Refused when it records another."""

    def mutate(a: ActivePlan) -> Change[bool]:
        now, item = _target(a, node_id, run_id)
        if (now.level, now.head, now.base) != (target.level, target.head, target.base):
            raise RefusedError(f"{node_id}'s PR is now {now.head} into {now.base}: PR #{number} is not recorded")
        if not now.records or now.recorded == number:
            return Change(f"{node_id}'s PR #{number}, recorded", False, state_only=True)
        if now.recorded is not None:
            who = node_id if now.level == "node" else a.change_id
            raise RefusedError(f"{who} records PR #{now.recorded}: PR #{number} is never recorded in its place")
        item["pr"] = {"number": number}
        what = f"{node_id}'s" if now.level == "node" else "the change"
        return Change(f"chore(harness): {what} PR #{number}", True)

    return write_plan(root, change, mutate, catalogue=catalogue)
