"""Claim, heartbeat and release (REQ-ORC-004, REQ-ORC-005; carried SDD 02 §3, SDD §6.1).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`claim`, `claimRefusal`, `claimInPlan`, `heartbeat`,
`release`, `leaseOption`, `outputDirs`) and `slots.ts` (`LEASE_MINUTES`, the renewal rules). The lease is the plan's
claim (SDD §6.1). Not carried here (owner, 2026-12-15): the lease on harness-state and the squad's role slots (squads,
M13), overlap footprints and the budget refusal (M13), Host mode for the delivery node (M10), a node of another
repository (M16). In a three-level plan a writer node's claim cuts, pushes and records its phase and node branches
(`branching.cut_for_claim`, carried D-48); its worktree is the worker's, in its run's own git directory (M07, owner
2026-12-18). The worker calls these from M07. A claim starts its run's record, and ends an expired claim's; release
ends it (`run_records`, D-52). A merged three-level change is claimed no more: it has no post-merge path (owner,
2026-12-22).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sdlc_state.branching import branched_node, cut_for_claim, is_three_level, phase_waits
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import (
    ActivePlan,
    active_plan,
    change_record,
    instant,
    iso,
    live_until,
    next_nodes,
    phase4_waits,
)
from sdlc_state.plan_md import plan_file_problem
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.platform import mapping
from sdlc_state.run_records import PAUSED, check_agent_fields, check_run_id, end_run, start_run, together

LEASE_MINUTES = 15
_GLOB = re.compile(r"[*?]")


def lease_minutes(root: Path) -> int:
    """The longest lease the repository allows: `plan.leaseMinutes` in `.harness/config.yaml` (default 60)."""
    value = mapping(load_config(root).get("plan")).get("leaseMinutes", 60)
    return value if isinstance(value, int) else 60


def lease_option(root: Path | str, value: str | None) -> int | None:
    """A lease of `value` minutes: whole minutes from 1 to the repository's `plan.leaseMinutes`, so a run that waits
    long on a subagent or a person keeps its node; None when not given (LEASE_MINUTES)."""
    if value is None:
        return None
    bound = lease_minutes(Path(root))
    if not re.fullmatch(r"[1-9][0-9]*", value) or int(value) > bound:
        raise UsageError(
            f"--lease takes whole minutes from 1 to {bound} (plan.leaseMinutes in .harness/config.yaml), not {value}"
        )
    return int(value)


def _minutes(root: Path, given: int | None) -> int:
    chosen = lease_option(root, None if given is None else str(given))
    return LEASE_MINUTES if chosen is None else chosen


def _run_id(at: datetime) -> str:
    """`run-` and the time in milliseconds in base 36, as upstream's generated run IDs."""
    n, digits = int(at.timestamp() * 1000), ""
    while n:
        n, r = divmod(n, 36)
        digits = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + digits
    return f"run-{digits or '0'}"


def _merged_problem(a: ActivePlan) -> str | None:
    """Why no node of a three-level change may be claimed once its change PR has merged, or None: it runs nothing
    after the merge (owner, 2026-12-22). An entry it cannot read is write_plan's to refuse."""
    if not is_three_level(a.plan):
        return None
    state_branch, entry = change_record(a.root, a.change_id)
    status = (entry or {}).get("status")
    if status not in ("merged", "ready-for-release", "released"):
        return None
    return (
        f"{a.change_id}'s change PR has merged (features/{a.change_id}.json on {state_branch} says {status}): a "
        "three-level change runs no node after its merge; its remaining work goes in a new change"
    )


def claim_refusal(
    a: ActivePlan, node_id: str, *, run_id: str, executor: str | None, now: datetime
) -> RefusedError | None:
    """Why `node_id` may not be claimed by `run_id`, if so: a human gate, a pinned executor, held by another run, not
    ready, or a build node waiting for phase 4. Asked before the write and again under it, for a claim that raced."""
    node = by_id(a.plan, node_id)
    if node["kind"] == "human-gate":
        return RefusedError(f"{node_id} is a human gate; it completes from a recorded approval, not a claim")
    pinned = node.get("executor") if node.get("executor") not in (None, "any") else None
    if pinned and executor and executor != pinned:
        return RefusedError(f"{node_id} is pinned to {pinned}")
    from sdlc_state.readiness import readiness  # readiness reads verdicts, which read this module

    view = readiness(a)  # carried DEV-180: a node a re-freeze reopened reads as pending
    seen = by_id(view, node_id)
    claim = node.get("claim") or {}
    live = node["status"] == "running" and live_until(node, now)
    if live and claim.get("runId") != run_id:
        return RefusedError(f"{node_id} is held by {claim.get('runId')} until {claim.get('leaseUntil')}")
    stale = node["status"] == "running" and not live
    done = {n["id"] for n in view["nodes"] if n["status"] == "complete"}
    parents_done = all(d in done for d in node.get("dependsOn") or [])
    waits = [] if live else phase4_waits(view, node)
    waits_only = seen["status"] in ("pending", "ready") and parents_done and bool(waits)
    if seen["status"] == "complete":
        return RefusedError(
            f"{node_id} is already complete: there is nothing to claim (plan next lists the nodes ready to claim)"
        )
    if not live and not stale and not waits_only and node_id not in {n["id"] for n in next_nodes(view, now)}:
        phases = phase_waits(view, node)
        if phases and parents_done:
            names = ", ".join(dict.fromkeys(f"phase {phase}" for _, phase in phases))
            return RefusedError(
                f"{node_id} is not ready: it waits for {names} to merge into {a.plan['branch']} "
                f"({', '.join(parent for parent, _ in phases)}): its phase PR first"
            )
        return RefusedError(f"{node_id} is not ready (status {seen['status']}; its parents must be complete)")
    if waits:
        held = ", ".join(f"{n['id']} is {n['status']}" for n in waits)
        return RefusedError(
            f"{node_id} waits for every phase 4 node to complete (carried DEV-118): {held}; complete them (or "
            "release a stale claim and dispatch again) before claiming a build node, so their merges stay out of "
            "its carried D-32 window"
        )
    return None


def in_repo(root: Path, path: str) -> bool:
    """A path inside the repository, never the repository itself (`.`, `./`)."""
    top = root.resolve()
    return (top / path).resolve().is_relative_to(top) and (top / path).resolve() != top


def literal_dir(output: str) -> str:
    """The directory an output names: its own for `dir/`, its parent for a file, and for a glob the literal segments
    before the first pattern; "" when there is none."""
    if output.endswith("/") and not _GLOB.search(output):
        return output
    segments = output.split("/")
    at = next((i for i, s in enumerate(segments) if _GLOB.search(s)), -1)
    kept = segments[:-1] if at < 0 else segments[:at]
    return f"{'/'.join(kept)}/" if kept else ""


def _output_dirs(root: Path, outputs: list[str]) -> None:
    """Creates the directories a node's outputs go in, inside the repository only (an agent's create tool may refuse a
    missing parent)."""
    for o in outputs:
        d = literal_dir(o)
        if d and in_repo(root, d):
            (root / d).mkdir(parents=True, exist_ok=True)


def claim(
    root: Path | str,
    node_id: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    run_id: str | None = None,
    executor: str | None = None,
    lease_minutes: int | None = None,
    now: Callable[[], datetime] | None = None,
    notes: list[str] | None = None,
    fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Claims `node_id` for a run: running, under a lease of `lease_minutes` (default LEASE_MINUTES) in the plan's
    claim, committed and pushed. A stale lease is taken over; the same run renews its own. A refused claim writes
    nothing. A worker's claim gives the record its agent run's `fields` (`run_records.AGENT_FIELDS`). In a
    three-level plan a writer node's phase and node branches are cut and pushed first; `notes` receives
    what its agent must do first (merge the change branch into its node branch, carried D-51 (4))."""
    clock = now or (lambda: datetime.now(UTC))
    at = clock()
    first = active_plan(root, change)
    minutes = _minutes(first.root, lease_minutes)
    run = run_id if run_id is not None else _run_id(at)
    check_run_id(run)  # the run's record is named by it
    check_agent_fields(fields or {})
    by_id(first.plan, node_id)
    merged = _merged_problem(first)
    if merged:
        raise RefusedError(merged)
    refused = claim_refusal(first, node_id, run_id=run, executor=executor, now=at)
    if refused:
        raise refused
    # a build node's plan file is there before any coder starts (carried DEV-142), before anything is written
    unplanned = plan_file_problem(first.root, first.change_id, by_id(first.plan, node_id))
    if unplanned:
        raise RefusedError(unplanned)

    told: list[str] = []  # the claim's notes, handed out once it is written

    def mutate(a: ActivePlan) -> Change[dict[str, Any]]:
        t = clock()
        again = claim_refusal(a, node_id, run_id=run, executor=executor, now=t)  # on the plan as written
        if again:
            raise again
        node = by_id(a.plan, node_id)
        pinned = node.get("executor") if node.get("executor") not in (None, "any") else None
        runs_on = pinned or executor or "claude-code"
        # carried D-48: a writer node's branches are cut and pushed before its claim is written; a claim that loses its
        # plan write reuses them on its retry
        if branched_node(a.plan, node):
            told[:] = cut_for_claim(a.root, a.plan, node)
        old = node.get("claim") or {}
        ended = []
        # a stale lease, taken over (refused if live); a running node can hold no claim after a failed review
        if node["status"] == "running" and "runId" in old and old["runId"] != run:
            lease = instant(old.get("leaseUntil"))
            stopped = lease if lease is not None and lease < t else t  # the run stopped when its lease ran out
            ended.append(end_run(a, node, old, "expired", at=stopped, who="plan claim", what="expired claim"))
        node["status"] = "running"
        node.pop("blockedReason", None)
        node["claim"] = {
            "runId": run,
            "executor": runs_on,
            "leaseUntil": iso(t + timedelta(minutes=minutes)),
            "claimedAt": iso(t),
        }
        try:
            started = start_run(a, node, node["claim"], who="plan claim", fields=fields)
        except BaseException:
            together(ended).undo()
            raise
        runs = together([*ended, started])
        return Change(f"chore(harness): claim {node_id} ({run})", node, paths=runs.paths, undo=runs.undo)

    claimed = write_plan(first.root, change, mutate, catalogue=catalogue)
    if notes is not None:
        notes[:] = told  # only once the claim is written
    # a writer node of a three-level plan works on its node branch, never in this checkout
    if not branched_node(first.plan, claimed):
        _output_dirs(first.root, claimed.get("outputs") or [])
    return claimed


def heartbeat(
    root: Path | str,
    node_id: str,
    run_id: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    lease_minutes: int | None = None,
    now: Callable[[], datetime] | None = None,
) -> str:
    """Renews `run_id`'s live lease on `node_id` for `lease_minutes` (default LEASE_MINUTES) and returns its end. A
    renewal never shortens a longer lease, and writes nothing when the lease is unchanged."""
    a = active_plan(root, change)
    minutes = _minutes(a.root, lease_minutes)
    at = (now or (lambda: datetime.now(UTC)))()
    n0 = by_id(a.plan, node_id)

    def holds(n: dict[str, Any]) -> bool:
        return bool(n["status"] == "running" and (n.get("claim") or {}).get("runId") == run_id)

    if not holds(n0):
        raise RefusedError(f"{run_id} holds no lease on {node_id}: it is not running under that run")
    if not live_until(n0, at):
        raise RefusedError(
            f"{run_id} holds no lease on {node_id} in {a.change_id} (it expired or was never taken): claim the node "
            "again"
        )
    current = n0["claim"]["leaseUntil"]
    wanted = at + timedelta(minutes=minutes)
    held = instant(current)
    if held is not None and held >= wanted:
        return str(current)
    until = iso(wanted)

    def mutate(p: ActivePlan) -> Change[str]:
        n = by_id(p.plan, node_id)
        if not holds(n):
            raise RefusedError(f"{run_id} holds no lease on {node_id}: it is not running under that run")
        n["claim"] = {**n["claim"], "leaseUntil": until}
        return Change(f"chore(harness): heartbeat {node_id} ({run_id})", until)

    return write_plan(a.root, change, mutate, catalogue=catalogue)


def release(
    root: Path | str,
    node_id: str,
    run_id: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """A run that stopped gives its node back: pending again, its claim dropped, only when the plan runs the node
    under that run. A complete node's claim is a re-freeze's draft run (carried D-48, D-51 Q1): released, the node
    stays complete. A paused node's run is given up, the node pending again (owner 2026-12-23). The run's record ends
    as released."""
    clock = now or (lambda: datetime.now(UTC))
    a = active_plan(root, change)

    def runs(n: dict[str, Any]) -> bool:
        return bool(n["status"] in ("running", "complete", *PAUSED) and (n.get("claim") or {}).get("runId") == run_id)

    if not runs(by_id(a.plan, node_id)):
        raise RefusedError(f"{node_id} is not running under {run_id}: nothing to release")

    def mutate(p: ActivePlan) -> Change[dict[str, Any]]:
        n = by_id(p.plan, node_id)
        if not runs(n):
            raise RefusedError(f"{node_id} is not running under {run_id}: nothing to release")
        ended = end_run(p, n, n["claim"], "released", at=clock(), who="plan release")
        if n["status"] != "complete":
            n["status"] = "pending"
        n.pop("claim", None)
        n.pop("pausedReason", None)
        return Change(f"chore(harness): release {node_id} ({run_id})", n, paths=ended.paths, undo=ended.undo)

    return write_plan(a.root, change, mutate, catalogue=catalogue)
