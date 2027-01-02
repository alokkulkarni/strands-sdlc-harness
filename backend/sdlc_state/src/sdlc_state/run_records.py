"""Run records (REQ-OBS-002; D-52; owner, 2026-12-17): `.harness/changes/<id>/runs/<run-id>.json`, one per node run,
run-record version 2, written by the plan write that starts or ends the run and committed with it.

Built from the carried design, as sdlc-harness `21adf8c` has no run-record writer: a claim starts the run (SDD §8's
start fields), and so does a three-level reopen (PR 7b); complete, release and the next claim after an expired lease end
it (carried SH-10 §9.2, SH-02 §2), as do a failed review that blocks the node (owner, 2026-12-17) and the reopen that
takes over a lapsed re-freeze draft run. A record on disk is repository content: one that is
valid and names this change, node and running run is carried on; a valid one that does not is never overwritten; one
that is not valid is written again from the claim. M06 adds the agent runs, models, tokens and cost (REQ-OBS-002; the
run-record change of spec PR #22).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sdlc_core.schemas import validate_schema
from sdlc_core.schemas.run_record import RUN_ID as RUN_ID_PATTERN

from sdlc_state.change_trace import span_id
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, ActivePlan, instant, iso
from sdlc_state.platform import mapping
from sdlc_state.repo_files import no_link, read_regular

RUN_ID = re.compile(RUN_ID_PATTERN)  # used with fullmatch: no trailing newline gets through
_MAX_RECORD = 64 * 1024  # a record is a few hundred bytes: a larger file is not one


@dataclass
class RunWrites:
    """The records a plan write changed: the paths its commit takes, and how to put them back if it never lands."""

    paths: list[str]
    undo: Callable[[], None]


@dataclass(frozen=True)
class AgentRun:
    """What the worker adds to a record when an agent run's turn ends (M06, SDD §6.1 step 6): the record's agent
    fields (`model`, `definitionsCommit`, `strandsVersion`, `policyBundle`, `traceId`, `spanId`), the models served
    in the turn and their spend, and the limit that paused it. A paused run reopens under its record, so the served
    models and the spend add up across its turns."""

    fields: Mapping[str, Any] = field(default_factory=dict)
    served: Sequence[Mapping[str, Any]] = ()
    spend_usd: float = 0.0
    paused_reason: str | None = None


AGENT_FIELDS = frozenset({"model", "definitionsCommit", "strandsVersion", "policyBundle", "traceId", "spanId"})
PAUSED = ("paused-budget", "paused-limit")
_SUMMED = ("calls", "inputTokens", "outputTokens", "cacheReadTokens")


def _traced(fields: Mapping[str, Any], run_id: str) -> dict[str, Any]:
    """The agent fields, with the record's span ID when they name the change's trace and no span of their own: the
    agent-run span, hashed from the run ID (carried SH-10 §9.2), which the worker learns only from the claim."""
    trace = fields.get("traceId")
    if not trace or fields.get("spanId"):
        return dict(fields)
    return {**fields, "spanId": span_id(trace, "agent-run", run_id)}


def _with_agent(doc: dict[str, Any], agent: AgentRun) -> dict[str, Any]:
    out = {**doc, **_traced(agent.fields, doc["runId"])}
    served = [dict(s) for s in doc.get("served") or []]
    for turn in agent.served:
        same = next((s for s in served if (s["provider"], s["model"]) == (turn["provider"], turn["model"])), None)
        if same is None:
            served.append(dict(turn))
            continue
        for key in _SUMMED:
            if key in same or key in turn:
                same[key] = same.get(key, 0) + turn.get(key, 0)
        same["costUsd"] = round(same["costUsd"] + turn["costUsd"], 6)
    if served:
        out["served"] = served
    if agent.spend_usd or "spend" in doc:
        spent = doc.get("spend", {}).get("costUsd", 0.0)
        out["spend"] = {"costUsd": round(spent + agent.spend_usd, 6), "source": "tally"}
    if agent.paused_reason is not None:
        out["pausedReason"] = agent.paused_reason
    return out


def check_run_id(run_id: str) -> None:
    """A new run's ID names its record's file: one path segment, never a way out of `runs/`."""
    if not RUN_ID.fullmatch(run_id):
        raise UsageError(
            f"run ID {run_id!r} is not one path segment: letters, digits, '.', '_' and '-', starting with a letter or "
            "digit, at most 128 characters"
        )


def run_path(change_id: str, run_id: str) -> str:
    return f"{CHANGES}/{change_id}/runs/{run_id}.json"


def _on_disk(a: ActivePlan, path: str) -> dict[str, Any] | None:
    """The record at `path` when it is a valid version 2 record; None when it is absent or anything else."""
    try:
        data = read_regular(a.root / path, _MAX_RECORD, root=a.root)
        doc = json.loads(data) if data is not None else None
    except (OSError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) and validate_schema("run-record", doc).ok else None


def _from_claim(a: ActivePlan, node: dict[str, Any], claim: dict[str, Any], attempt: int) -> dict[str, Any]:
    """The record a claim starts, running since the claim's start time."""
    doc: dict[str, Any] = {
        "schemaVersion": 2,
        "runId": claim["runId"],
        "changeId": a.change_id,
        "node": node["id"],
        "agent": node.get("agent"),
        "attempt": attempt,
        "status": "running",
        "startedAt": claim["claimedAt"],
    }
    profile = mapping(load_config(a.root)).get("profile")
    if profile is not None:
        doc["profile"] = profile
    doc["executor"] = claim["executor"]
    return doc


def _not_ours(path: str, old: dict[str, Any], run: str) -> RefusedError:
    return RefusedError(
        f"{path} records run {old['runId']} on {old['node']} ({old['status']}), not this claim's run {run}: a run "
        "record is never overwritten; correct or remove it"
    )


def record_text(doc: Mapping[str, Any]) -> str:
    """A record as its file holds it."""
    return f"{json.dumps(doc, indent=2, ensure_ascii=False)}\n"


def _write(a: ActivePlan, path: str, doc: dict[str, Any], who: str) -> Callable[[], None]:
    """Writes the record and returns how to put back what was there (and the folders it made)."""
    check = validate_schema("run-record", doc)
    if not check.ok:
        raise RefusedError(
            f"the run record {path} would be invalid: {'; '.join(f'{i.path} {i.message}' for i in check.issues)}"
        )
    text = record_text(doc)
    if len(text.encode()) > _MAX_RECORD:  # a larger file reads as no record (`_on_disk`): its keys would be lost
        raise RefusedError(f"the run record {path} would hold more than 64 KiB; {who} writes no more to it")
    file = a.root / path
    before = None
    if file.exists():  # no link: no_link refused one
        try:
            before = read_regular(file, _MAX_RECORD, root=a.root)
        except OSError:
            raise RefusedError(f"{path} is not a regular file; {who} writes a run record only as one") from None
        if before is None:
            raise RefusedError(f"{path} holds more than 64 KiB, so it is no run record; {who} never overwrites it")
    made = []
    folder = file.parent
    while not folder.exists():
        made.append(folder)
        folder = folder.parent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")

    def undo() -> None:
        if before is None:
            file.unlink(missing_ok=True)
        else:
            file.write_bytes(before)
        for d in made:  # deepest first
            with suppress(OSError):
                d.rmdir()

    return undo


def check_agent_fields(fields: Mapping[str, Any]) -> None:
    other = sorted(set(fields) - AGENT_FIELDS)
    if other:
        raise ValueError(f"only an agent run's fields start a record ({', '.join(sorted(AGENT_FIELDS))}), not {other}")


def start_run(
    a: ActivePlan, node: dict[str, Any], claim: dict[str, Any], *, who: str, fields: Mapping[str, Any] | None = None
) -> RunWrites:
    """The run `claim` names starts on `node`: running, its attempt the node's attempts so far plus one, with the agent
    run's `fields` (SDD §6.1 step 2). The same run claiming again goes on under its record; a run that has ended never
    claims again."""
    check_agent_fields(fields or {})
    run = claim["runId"]
    path = run_path(a.change_id, run)
    no_link(a.root, path, who)
    old = _on_disk(a, path)
    if old is None:
        doc = {**_from_claim(a, node, claim, node.get("attempts", 0) + 1), **_traced(fields or {}, run)}
        return RunWrites([path], _write(a, path, doc, who))
    if old["runId"] != run:
        raise _not_ours(path, old, run)
    if old["status"] != "running":
        raise RefusedError(f"run {run} has ended ({old['status']}): claim {node['id']} under a new run ID")
    if (old["changeId"], old["node"]) != (a.change_id, node["id"]):
        raise RefusedError(f"run {run} is running {old['node']}: claim {node['id']} under a new run ID")
    return RunWrites([], lambda: None)


def end_run(
    a: ActivePlan,
    node: dict[str, Any],
    claim: dict[str, Any],
    status: str,
    *,
    at: datetime,
    who: str,
    attempt: int | None = None,
    what: str = "claim",
    agent: AgentRun | None = None,
) -> RunWrites:
    """The run `claim` names ends on `node` with `status` at `at`, with the agent run's fields when the worker ends it.
    Its record carries on when it is valid and this run's, running on this node; another valid record refuses; a
    missing or invalid one is written again from the claim (its attempt `attempt`, or the node's attempts plus one),
    or not at all when the claim has no start time."""
    run = claim.get("runId")
    if not isinstance(run, str) or not RUN_ID.fullmatch(run):
        raise RefusedError(
            f"{node['id']}'s {what} names run {run!r}, which is not one path segment, so its run record cannot be "
            "written: correct the claim in plan.json"
        )
    path = run_path(a.change_id, run)
    no_link(a.root, path, who)
    base = _on_disk(a, path) or {}
    # a paused run is still its run's: release gives it up (owner 2026-12-23)
    going = ("running", *PAUSED) if status == "released" else ("running",)
    if base and (
        (base["runId"], base["changeId"], base["node"]) != (run, a.change_id, node["id"])
        or (base["status"] not in going)
    ):
        raise _not_ours(path, base, run)
    base = {k: v for k, v in base.items() if k != "pausedReason"}
    start = instant(base["startedAt"]) if base else None
    if start is None:  # no record, or a start time the schema's format takes and Python cannot read
        start = instant(claim.get("claimedAt"))
        if start is None:  # a claim taken before run records: there is no start to record
            return RunWrites([], lambda: None)
        base = _from_claim(a, node, claim, attempt or node.get("attempts", 0) + 1)
    end = max(at, start)  # a clock behind the claim's never gives a negative duration
    doc = {**base, "status": status, "endedAt": iso(end), "durationMs": (end - start) // timedelta(milliseconds=1)}
    return RunWrites([path], _write(a, path, doc if agent is None else _with_agent(doc, agent), who))


def _running_or_paused(a: ActivePlan, node: dict[str, Any], claim: dict[str, Any], statuses: tuple[str, ...]) -> Any:
    """The record of the claim's run on `node` when its status is one of `statuses`; None when there is none (or it is
    invalid); refused when it is another run's, or this run's in another status."""
    run = claim["runId"]
    path = run_path(a.change_id, run)
    base = _on_disk(a, path)
    if base and (base["runId"], base["changeId"], base["node"]) != (run, a.change_id, node["id"]):
        raise _not_ours(path, base, run)
    if base and base["status"] not in statuses:
        raise RefusedError(f"run {run} is {base['status']}, not {' or '.join(statuses)}: {path} stays as it is")
    return base


def _again(a: ActivePlan, node: dict[str, Any], claim: dict[str, Any]) -> dict[str, Any] | None:
    """A missing or invalid record, written again from the claim; None when the claim has no start time."""
    if instant(claim.get("claimedAt")) is None:
        return None
    return _from_claim(a, node, claim, node.get("attempts", 0) + 1)


def note_run(a: ActivePlan, node: dict[str, Any], claim: dict[str, Any], agent: AgentRun, *, who: str) -> RunWrites:
    """A running run's turn ended and the run goes on (a pending ask, §6.1 5a): its record gets the agent fields, and
    stays running. A missing or invalid record is written again from the claim."""
    path = run_path(a.change_id, claim["runId"])
    no_link(a.root, path, who)
    base = _running_or_paused(a, node, claim, ("running",)) or _again(a, node, claim)
    if base is None:  # a claim taken before run records: there is no start to record
        return RunWrites([], lambda: None)
    return RunWrites([path], _write(a, path, _with_agent(base, agent), who))


def late_spend(a: ActivePlan, run_id: str, agent: AgentRun, *, who: str) -> RunWrites:
    """An ended run's spend that came after its end (owner 2026-12-24: a run that lost its claim mid-turn): its record
    gets the served models and spend, its status and end unchanged."""
    check_run_id(run_id)
    path = run_path(a.change_id, run_id)
    no_link(a.root, path, who)
    old = _on_disk(a, path)
    if old is None:
        raise RefusedError(f"no record of run {run_id} at {path}: its spend has nowhere to go")
    if old["status"] == "running":
        raise RefusedError(f"run {run_id} is running: its spend goes on with its end")
    return RunWrites(
        [path], _write(a, path, _with_agent(old, AgentRun(served=agent.served, spend_usd=agent.spend_usd)), who)
    )


def resumable_record(a: ActivePlan, node_id: str, run_id: str, *, statuses: Sequence[str]) -> dict[str, Any]:
    """The record a resume of `run_id` on `node_id` starts from (fail closed): a regular file in the repository, valid
    by its schema, the run's on this node and change, in one of `statuses`, naming its model and a finite spend."""
    check_run_id(run_id)
    path = run_path(a.change_id, run_id)
    doc = _on_disk(a, path)
    if doc is None:
        raise RefusedError(f"run {run_id} has no valid record at {path}: it cannot resume")
    if (doc["runId"], doc["changeId"], doc["node"]) != (run_id, a.change_id, node_id):
        raise RefusedError(f"{path} is not {node_id}'s record of run {run_id} in {a.change_id}: it cannot resume")
    if doc["status"] not in statuses:
        raise RefusedError(f"run {run_id} is {doc['status']}: only a {' or '.join(statuses)} run resumes")
    if not isinstance(doc.get("model"), dict):
        raise RefusedError(f"run {run_id}'s record names no model: a running node keeps its model (D-55)")
    return doc


def reopen_run_record(a: ActivePlan, node: dict[str, Any], claim: dict[str, Any], *, who: str) -> RunWrites:
    """A paused run runs again under its run ID (owner, 2026-12-23): its record is running again, without its end and
    the limit that paused it. A missing or invalid record is written again from the claim."""
    path = run_path(a.change_id, claim["runId"])
    no_link(a.root, path, who)
    base = _running_or_paused(a, node, claim, PAUSED) or _again(a, node, claim)
    if base is None:  # a claim taken before run records: there is no start to record
        return RunWrites([], lambda: None)
    doc = {k: v for k, v in base.items() if k not in ("endedAt", "durationMs", "pausedReason")}
    return RunWrites([path], _write(a, path, {**doc, "status": "running"}, who))


def together(writes: Sequence[RunWrites]) -> RunWrites:
    """Several writes as one, undone last first."""

    def all_undone() -> None:
        for w in reversed(writes):
            w.undo()

    return RunWrites([p for w in writes for p in w.paths], all_undone)
