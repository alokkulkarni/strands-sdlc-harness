"""`plan reopen` (carried SDD 02 §3, §6, §7, DEV-209, D-48, D-51; REQ-ORC-004, REQ-ORC-014, REQ-OBS-002 for its run
records): a complete node reopened
for a follow-up fix, or, in a three-level change, a writer node sent back onto its branches.

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`reopen`, `dependantsOf`, `reopenBranches`,
`reopenRefusal`, `supersededMoves`) and the routing of `cli.ts`'s `plan reopen`, which the one typed tool `plan_reopen`
does here (the command map).

The person's form: the node's verdicts move to `verdicts/history/<node>.<gate>.superseded-<n>.json` (archived, never
deleted; numbered on), it is pending again with its attempts kept, and the plan's commit records the reason on one line,
so no trailer is ever written. Refused: a node that is not complete, a human gate (approved again, never reopened) and a
phase 0-2 node once the spec is frozen. The nodes depending on it that are complete stay complete: they are returned,
so the person reopens them too when they reviewed its earlier work.

A writer node of a three-level plan is reopened onto its branches (the orchestrator's form, also a person's): an
awaiting-merge node goes back to running on its own branch, its verdicts kept for the next round; a complete one whose
PR merged works on `-r<k>` branches (`conflict`: from its phase's open cut), its verdicts archived; `refreeze` holds a
claim on the spec node for the re-freeze's draft run on `-s<n>` branches, the node staying complete. Each takes the
node's claim and starts its run's record; the node's merged branch and PR move to its `history`. A lapsed draft claim it
takes over ends its run as expired.

`sdlc plan reopen` checks that a person runs the person's form (PR 8). The worker prepares the node's worktree (M07);
pausing a build node's delivery node comes with delivery nodes (M10).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sdlc_state.branching import branched_node, cut_for_reopen, is_three_level
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_claim import _minutes, _run_id
from sdlc_state.plan_dag import CHANGES, ActivePlan, active_plan, instant, iso, live_until
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.refreeze_draft import next_supersede
from sdlc_state.repo_files import no_link
from sdlc_state.run_records import RunWrites, check_run_id, end_run, start_run, together

# the longest reason `plan reopen` records: one line of the plan's history
REOPEN_REASON_MAX = 200


@dataclass(frozen=True)
class Reopened:
    node: dict[str, Any]
    # where its verdicts went
    superseded: list[str]
    # the complete nodes that depend on it, directly or through others
    dependants: list[str]
    reason: str
    # the run a three-level reopen started, its claim's
    run_id: str | None = None


def reason_line(reason: str) -> str:
    """One line of history: control characters become spaces, and runs of white space one space."""
    plain = "".join(" " if unicodedata.category(ch) == "Cc" else ch for ch in reason)
    return re.sub(r"\s+", " ", plain).strip()


def dependants_of(plan: Mapping[str, Any], node_id: str) -> list[Mapping[str, Any]]:
    """The nodes that depend on `node_id`, directly or through others."""
    out: dict[str, Mapping[str, Any]] = {}

    def walk(parent: str) -> None:
        for n in plan["nodes"]:
            if n["id"] not in out and parent in (n.get("dependsOn") or []):
                out[n["id"]] = n
                walk(n["id"])

    walk(node_id)
    return list(out.values())


def _next_number(history: Path, prefix: str) -> int:
    taken = [
        int(m.group(1))
        for f in (history.iterdir() if history.is_dir() else ())
        if (m := re.fullmatch(rf"{re.escape(prefix)}([0-9]+)\.json", f.name))
    ]
    return max(taken, default=0) + 1


def _superseded_moves(a: ActivePlan, node: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The node's verdicts to `verdicts/history/<node>.<gate>.superseded-<n>.json`, numbered on; refused, before
    anything moves, when a destination is a link."""
    verdicts = f"{CHANGES}/{a.change_id}/verdicts"
    history = a.root / verdicts / "history"
    if not history.is_symlink() and history.exists() and not history.is_dir():  # a link is no_link's to refuse
        raise RefusedError(f"{verdicts}/history is not a folder: plan reopen archives the node's verdicts there")
    moves = []
    for gate in node["gates"]:
        src = f"{verdicts}/{node['id']}.{gate}.json"
        if (a.root / src).is_file():
            prefix = f"{node['id']}.{gate}.superseded-"
            moves.append((src, f"{verdicts}/history/{prefix}{_next_number(history, prefix)}.json"))
    for _, dst in moves:
        no_link(a.root, dst, "plan reopen")
    return moves


def _move(a: ActivePlan, moves: list[tuple[str, str]]) -> Callable[[], None]:
    """Moves the verdicts; returns their undo. A move that fails puts back the ones before it."""
    done: list[tuple[str, str]] = []

    def undo() -> None:
        for src, dst in reversed(done):
            (a.root / dst).replace(a.root / src)

    try:
        if moves:
            (a.root / moves[0][1]).parent.mkdir(parents=True, exist_ok=True)
        for src, dst in moves:
            (a.root / src).replace(a.root / dst)
            done.append((src, dst))
    except BaseException:
        undo()
        raise
    return undo


def _line(reason: str | None, *, required: bool) -> str:
    line = reason_line(reason or "")
    if required and not line:
        raise UsageError("--reason says why the node is reopened, in one line: the follow-up fix")
    if len(line) > REOPEN_REASON_MAX:
        raise UsageError(
            f"--reason is {len(line)} characters; keep it to {REOPEN_REASON_MAX}, one line (the detail goes in the "
            "fix's commits or its PR)"
        )
    return line


def reopen(
    root: Path | str,
    node_id: str,
    reason: str | None = None,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    conflict: bool = False,
    refreeze: bool = False,
    run_id: str | None = None,
    executor: str | None = None,
    lease_minutes: int | None = None,
    now: Callable[[], datetime] | None = None,
) -> Reopened:
    """Reopens `node_id`: a writer node of a three-level plan onto its branches (`conflict` on its phase's open cut,
    `refreeze` the spec node's re-freeze draft run), any other complete node for the follow-up fix `reason`."""
    if conflict and refreeze:
        raise UsageError("give --conflict or --refreeze, not both: they are two forms of the reopen")
    first = active_plan(root, change)
    if branched_node(first.plan, by_id(first.plan, node_id)):
        return _on_branches(
            first,
            node_id,
            "refreeze" if refreeze else "conflict" if conflict else "plain",
            _line(reason, required=False),
            catalogue=catalogue,
            change=change,
            run_id=run_id,
            executor=executor,
            lease_minutes=lease_minutes,
            now=now,
        )
    if conflict or refreeze:
        if not is_three_level(first.plan):
            raise RefusedError(
                f"{first.change_id} is not a three-level change (it was planned before node and phase branches): "
                "--conflict and --refreeze reopen a writer node onto its branches; reopen with --reason only"
            )
        raise RefusedError(
            f"{node_id} is not a writer node: it has no branches; reopen it with --reason (a person's form)"
        )
    line = _line(reason, required=True)

    def mutate(a: ActivePlan) -> Change[Reopened]:
        node = by_id(a.plan, node_id)
        if node.get("kind") == "human-gate":
            raise RefusedError(f"{node_id} is a human gate: it is approved again, never reopened")
        if node["status"] != "complete":
            raise RefusedError(
                f"{node_id} is {node['status']}: only a complete node is reopened (a running one is fixed in its run)"
            )
        if a.plan.get("specFreeze") and node["phase"] in ("0", "1", "2"):
            raise RefusedError(
                f"{node_id} is phase {node['phase']}, under the spec freeze: the frozen spec changes by a re-freeze (a "
                f"draft in docs/proposals/{a.change_id}/, reviewed and approved), not by reopening its node"
            )
        moves = _superseded_moves(a, node)  # before the first move: a refused reopen moves nothing
        undo = _move(a, moves)
        node["status"] = "pending"
        node.pop("claim", None)
        node.pop("blockedReason", None)
        dependants = [d["id"] for d in dependants_of(a.plan, node_id) if d["status"] == "complete"]
        return Change(
            f"chore(harness): reopen {node_id}: {line}",
            Reopened(node, [dst for _, dst in moves], dependants, line),
            paths=[p for move in moves for p in move],
            undo=undo,
        )

    return write_plan(first.root, change, mutate, catalogue=catalogue)


def spec_node_id(plan: Mapping[str, Any]) -> str | None:
    """The spec node: the one the spec freeze's human gate depends on."""
    gate = next((n for n in plan["nodes"] if "spec-freeze-approval" in (n.get("gates") or [])), None)
    found = (gate.get("dependsOn") or [None])[0] if gate else None
    return found if isinstance(found, str) else None


def _branch_refusal(a: ActivePlan, node: Mapping[str, Any], mode: str, at: datetime) -> RefusedError | None:
    """Why `node` cannot be reopened in `mode` on this three-level plan, if so (asked again under the plan write)."""
    if mode == "refreeze":
        spec = spec_node_id(a.plan)
        if spec != node["id"]:
            return RefusedError(
                f"--refreeze reopens the spec node {spec or '(none in this plan)'} for a re-freeze's draft run, not "
                f"{node['id']}"
            )
        if not a.plan.get("specFreeze"):
            return RefusedError(
                f"{a.change_id}'s spec is not frozen yet: change it in its phase-2 nodes, no re-freeze needed"
            )
        if node["status"] != "complete":
            return RefusedError(f"{node['id']} is {node['status']}: a re-freeze drafts a complete spec node's spec")
        if live_until(node, at):
            c = node["claim"]
            return RefusedError(
                f"{node['id']} already holds a draft run ({c['runId']}, until {c['leaseUntil']}) on "
                f"{node.get('branch')}"
            )
        return None
    if node["status"] == "awaiting-merge":
        if mode == "conflict":
            return RefusedError(
                f"{node['id']} is awaiting-merge: reopen it without --conflict (it goes back to running on its own "
                "branch, where its agent merges its phase branch)"
            )
        return None
    if node["status"] != "complete":
        return RefusedError(
            f"{node['id']} is {node['status']}: only an awaiting-merge node or a complete one whose PR merged is "
            "reopened (a running one is fixed in its run)"
        )
    if a.plan.get("specFreeze") and node["phase"] in ("0", "1", "2"):
        return RefusedError(
            f"{node['id']} is phase {node['phase']}, under the spec freeze: the frozen spec changes by a re-freeze "
            f"(plan reopen {spec_node_id(a.plan) or '<spec node>'} --refreeze), not by reopening its node"
        )
    if not (node.get("pr") or {}).get("head"):
        return RefusedError(
            f"{node['id']} is complete but its PR's merge is not recorded (merge_request records it): nothing to "
            "reopen on new branches"
        )
    return None


def _on_branches(
    first: ActivePlan,
    node_id: str,
    mode: str,
    line: str,
    *,
    catalogue: Catalogue,
    change: str | None,
    run_id: str | None,
    executor: str | None,
    lease_minutes: int | None,
    now: Callable[[], datetime] | None,
) -> Reopened:
    clock = now or (lambda: datetime.now(UTC))
    at = clock()
    run = run_id if run_id is not None else _run_id(at)
    check_run_id(run)  # the run's record is named by it
    minutes = _minutes(first.root, lease_minutes)
    target = by_id(first.plan, node_id)
    refused = _branch_refusal(first, target, mode, at)
    if refused:
        raise refused
    pinned = target.get("executor") if target.get("executor") not in (None, "any") else None
    runs_on = executor or pinned or "claude-code"

    def mutate(a: ActivePlan) -> Change[Reopened]:
        t = clock()
        node = by_id(a.plan, node_id)
        again = _branch_refusal(a, node, mode, t)  # on the plan as written
        if again:
            raise again
        cut = mode == "refreeze" or node["status"] == "complete"
        moves = _superseded_moves(a, node) if cut and mode != "refreeze" else []
        claim = {
            "runId": run,
            "executor": runs_on,
            "leaseUntil": iso(t + timedelta(minutes=minutes)),
            "claimedAt": iso(t),
        }
        earlier = (node.get("branch"), node.get("pr"))
        # the run records first, then the cut: a run that cannot start pushes nothing
        writes: list[RunWrites] = []
        old = node.get("claim")
        try:
            if old and old.get("runId") != run:  # a lapsed draft claim (a live one is refused above)
                lease = instant(old.get("leaseUntil"))
                stopped = lease if lease is not None and lease < t else t
                writes.append(
                    end_run(a, node, old, "expired", at=stopped, who="plan reopen", what="lapsed draft claim")
                )
            writes.append(start_run(a, node, claim, who="plan reopen"))
            if mode == "refreeze":
                cut_for_reopen(a.root, a.plan, node, "refreeze", next_supersede(a.root, a.change_id))
            elif cut:
                cut_for_reopen(a.root, a.plan, node, "conflict" if mode == "conflict" else "after-merge")
            moved = _move(a, moves)
        except BaseException:
            together(writes).undo()
            raise
        runs = together(writes)
        # the merged node PR goes to the node's history, never deleted: the branching check reads every merged PR
        if earlier[0] and earlier[1] and node["branch"] != earlier[0]:
            node["history"] = [*(node.get("history") or []), {"branch": earlier[0], "pr": earlier[1]}]
            node.pop("pr")
        if mode != "refreeze":
            node["status"] = "running"
        # carried D-48: a change marked complete for its change PR is open again until that runs again on the fixed head
        if a.plan.get("status") == "complete":
            a.plan["status"] = "active"
        node.pop("blockedReason", None)
        node["claim"] = claim
        dependants = [d["id"] for d in dependants_of(a.plan, node_id) if d["status"] == "complete"]

        def undo() -> None:
            moved()
            runs.undo()

        return Change(
            f"chore(harness): reopen {node_id} on {node['branch']}{f': {line}' if line else ''}",
            Reopened(node, [dst for _, dst in moves], dependants, line, run),
            paths=[*(p for move in moves for p in move), *runs.paths],
            undo=undo,
        )

    return write_plan(first.root, change, mutate, catalogue=catalogue)
