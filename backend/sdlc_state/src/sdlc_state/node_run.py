"""The worker ends a node's agent run (SDD §6.1 step 6, §6.7; owner 2026-12-23), in one plan write: the run record's
status and agent fields, the node's status and claim, and the run's spend on the plan (`add_run_spend`).

| Node | Run | The claim |
|------|-----|-----------|
| `awaiting-gates` | `succeeded` | dropped, the executor kept: `plan complete` completes the node, its run ended |
| `pending` | `failed` or `aborted` | dropped, as `plan release` drops it: the orchestrator dispatches the node again |
| `blocked` | `failed` | dropped; `blockedReason: human`, the hold's text on the run's audit chain |
| `paused-limit`, `paused-budget` | the same | kept: raising the limits or budget reopens the same run (`reopen_run`) |
| `running` | goes on (a pending ask, §6.1 5a) | kept; its lease is M07's (owner 2026-12-23) |
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sdlc_state.branching import branched_node, cut_for_claim
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.plan_claim import LEASE_MINUTES, lease_option
from sdlc_state.plan_dag import ActivePlan, iso
from sdlc_state.plan_spend import add_run_spend
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.run_records import PAUSED, AgentRun, end_run, late_spend, note_run, reopen_run_record

WHO = "the worker"
NODE_STATUSES = ("awaiting-gates", "pending", "running", "blocked", *PAUSED)
_DROPS_CLAIM = ("awaiting-gates", "pending", "blocked")


@dataclass(frozen=True)
class RunEnd:
    """How the turn ended the run (None: it goes on) and its node, with the limit that paused it, why, and what the
    agent run adds to its record and the plan."""

    run: str | None
    node: str
    paused_reason: str | None = None
    reason: str | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)
    served: Sequence[Mapping[str, Any]] = ()
    spend_usd: float = 0.0


def end_agent_run(
    root: Path | str,
    node_id: str,
    run_id: str,
    end: RunEnd,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Ends `run_id`'s turn on `node_id` as `end` says, only while the plan runs the node under that run."""
    if end.node not in NODE_STATUSES:
        raise ValueError(f"the worker never sets a node {end.node}: only {', '.join(NODE_STATUSES)}")
    clock = now or (lambda: datetime.now(UTC))

    def mutate(a: ActivePlan) -> Change[dict[str, Any]]:
        n = by_id(a.plan, node_id)
        claim = n.get("claim") or {}
        if n["status"] != "running" or claim.get("runId") != run_id:
            raise RefusedError(
                f"{node_id} is not running under {run_id}: its run cannot end there (another run holds it once its "
                "lease expired, or it has ended)"
            )
        agent = AgentRun(end.fields, end.served, end.spend_usd, end.paused_reason)
        if end.run is None:
            writes = note_run(a, n, claim, agent, who=WHO)
        else:
            writes = end_run(a, n, claim, end.run, at=clock(), who=WHO, agent=agent)
        if end.node in _DROPS_CLAIM:
            n.pop("claim")
        if end.node == "awaiting-gates":
            n["executor"] = claim["executor"]  # kept for the evidence, as plan complete keeps it
        if end.node == "blocked":
            n["blockedReason"] = "human"
        if end.paused_reason is not None:
            n["pausedReason"] = end.paused_reason
        n["status"] = end.node
        add_run_spend(a.plan, end.spend_usd)
        what = end.run or "goes on"
        return Change(f"chore(harness): {node_id} run {run_id} {what}", n, paths=writes.paths, undo=writes.undo)

    return write_plan(root, change, mutate, catalogue=catalogue)


def add_lost_spend(
    root: Path | str,
    run_id: str,
    served: Sequence[Mapping[str, Any]],
    usd: float,
    *,
    catalogue: Catalogue,
    change: str | None = None,
) -> str:
    """What a run spent after it lost its claim (owner 2026-12-24): on its ended record and the plan, in one write."""

    def mutate(a: ActivePlan) -> Change[str]:
        writes = late_spend(a, run_id, AgentRun(served=served, spend_usd=usd), who=WHO)
        add_run_spend(a.plan, usd)
        return Change(f"chore(harness): run {run_id} spend after its end", run_id, paths=writes.paths, undo=writes.undo)

    return write_plan(root, change, mutate, catalogue=catalogue)


def reopen_run(
    root: Path | str,
    node_id: str,
    run_id: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    now: Callable[[], datetime] | None = None,
    lease: int | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """A node paused under `run_id` runs again under it (owner 2026-12-23), once a person has raised its limits or the
    budget: the node is running with its lease renewed, the record running again. A limit not raised pauses the run
    again at its next model call, as the policy plugin counts on from the session. A three-level writer node's fork is
    checked as a claim checks it (carried D-51 (4), owner 2026-12-24): `notes` receives what its agent must do first."""
    told: list[str] = []  # the reopen's notes, handed out once it is written
    clock = now or (lambda: datetime.now(UTC))
    chosen = lease_option(root, None if lease is None else str(lease))
    minutes = LEASE_MINUTES if chosen is None else chosen

    def mutate(a: ActivePlan) -> Change[dict[str, Any]]:
        n = by_id(a.plan, node_id)
        claim = n.get("claim") or {}
        if n["status"] not in PAUSED or claim.get("runId") != run_id:
            raise RefusedError(f"{node_id} is not paused under {run_id}: nothing to reopen")
        if branched_node(a.plan, n):
            told[:] = cut_for_claim(a.root, a.plan, n)
        writes = reopen_run_record(a, n, claim, who=WHO)
        n["status"] = "running"
        n.pop("pausedReason", None)
        n["claim"] = {**claim, "leaseUntil": iso(clock() + timedelta(minutes=minutes))}
        return Change(f"chore(harness): reopen {node_id} ({run_id})", n, paths=writes.paths, undo=writes.undo)

    reopened = write_plan(root, change, mutate, catalogue=catalogue)
    if notes is not None:
        notes[:] = told  # only once the reopen is written
    return reopened
