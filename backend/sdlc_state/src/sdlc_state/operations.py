"""A run's operation keys (REQ-RUN-015, D-95, ADR-0014 decision 1): the `operations` of its run record, one entry
`{key, tool, at, result?}` per typed-tool call that changes something outside the run.

Each write is a state commit of the run record alone, made only while the plan runs the node under that run and its
record is running: `begin_operation` before the call goes out, `finish_operation` once it returned, `drop_operation`
when a key's call is found to have done nothing. A key that has its result is returned and never written again; one
written without a result is open, for the caller to reconcile before any call. Keys are unique within a run: a
record that repeats one is refused, never written on. Each write raises without writing when it cannot be made, so its
caller sends nothing (fail closed).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.plan_dag import ActivePlan, active_plan, iso
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.repo_files import no_link
from sdlc_state.run_records import _MAX_RECORD, _on_disk, _write, check_run_id, record_text, run_path

WHO = "the worker"
RESULT_ROOM = 1024  # the most an open key's result adds: a long branch's ref, a SHA, a number and a URL
END_ROOM = 8 * 1024  # the run's end: its status and times, agent fields, served models and spend


@dataclass(frozen=True)
class Begun:
    """What `begin_operation` found: the key's result when its call was recorded (no call is made), and whether the
    key was there without one (`open`: its call may have gone out, so it is reconciled before any call)."""

    result: dict[str, Any] | None
    open: bool = False


def _record(a: ActivePlan, node_id: str, run_id: str) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """The path, record and operations of `run_id` running `node_id`; refused unless the plan runs the node under
    that run and its record is a valid running record of that run, change and node, its keys unique."""
    check_run_id(run_id)
    n = by_id(a.plan, node_id)
    if n["status"] != "running" or (n.get("claim") or {}).get("runId") != run_id:
        raise RefusedError(f"{node_id} is not running under {run_id}: its operation keys are not written")
    path = run_path(a.change_id, run_id)
    no_link(a.root, path, WHO)
    doc = _on_disk(a, path)
    if doc is None or (doc["runId"], doc["changeId"], doc["node"]) != (run_id, a.change_id, node_id):
        raise RefusedError(f"{path} is not a valid record of {run_id} on {node_id}: its operation keys are not written")
    if doc["status"] != "running":
        raise RefusedError(f"run {run_id} is not running ({doc['status']}): it writes no operation key")
    ops = [dict(o) for o in doc.get("operations") or []]
    keys = [o["key"] for o in ops]
    if len(set(keys)) != len(keys):
        raise RefusedError(f"{path} names an operation key more than once: correct the record; nothing is written")
    return path, doc, ops


def _find(ops: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    return next((o for o in ops if o["key"] == key), None)


def _commit(a: ActivePlan, path: str, doc: dict[str, Any], ops: list[dict[str, Any]], message: str) -> Change[None]:
    undo = _write(a, path, {**doc, "operations": ops}, WHO)  # refused when the record would be invalid
    return Change(message, None, paths=[path], undo=undo, state_only=True)


def begin_operation(
    root: Path | str,
    node_id: str,
    run_id: str,
    key: str,
    tool: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    now: Callable[[], datetime] | None = None,
) -> Begun:
    """Writes `key` for a call of `tool` before the call goes out, unless the record has it: then its result, or that
    it is open, is returned and nothing is written."""
    clock = now or (lambda: datetime.now(UTC))

    def mutate(a: ActivePlan) -> Change[Begun]:
        path, doc, ops = _record(a, node_id, run_id)
        found = _find(ops, key)
        if found is not None:
            if found["tool"] != tool:
                raise RefusedError(f"operation key {key} is a {found['tool']} call's, not {tool}'s")
            result = found.get("result")
            return Change("", Begun(result, open=result is None), state_only=True)  # nothing changed: no commit
        ops.append({"key": key, "tool": tool, "at": iso(clock())})
        still_open = sum(1 for o in ops if "result" not in o)
        if len(record_text({**doc, "operations": ops}).encode()) + still_open * RESULT_ROOM + END_ROOM > _MAX_RECORD:
            raise RefusedError(
                f"run {run_id}'s record has no room for another operation key: it keeps room for the results of its "
                f"{still_open - 1} open keys and its end; nothing is sent"
            )
        c = _commit(a, path, doc, ops, f"chore(harness): {node_id} run {run_id} operation {key}")
        return Change(c.message, Begun(None), paths=c.paths, undo=c.undo, state_only=True)

    return write_plan(root, change, mutate, catalogue=catalogue)


def _open(ops: list[dict[str, Any]], key: str) -> dict[str, Any]:
    found = _find(ops, key)
    if found is None:
        raise RefusedError(f"the run record has no key {key}")
    return found


def finish_operation(
    root: Path | str,
    node_id: str,
    run_id: str,
    key: str,
    result: Mapping[str, Any],
    *,
    catalogue: Catalogue,
    change: str | None = None,
) -> None:
    """Writes the result of `key`'s call once it returned (the same result again writes nothing)."""

    def mutate(a: ActivePlan) -> Change[None]:
        path, doc, ops = _record(a, node_id, run_id)
        found = _open(ops, key)
        if "result" in found:
            if found["result"] == dict(result):
                return Change("", None, state_only=True)
            raise RefusedError(f"operation key {key} has its result: it is never written again")
        found["result"] = dict(result)
        return _commit(a, path, doc, ops, f"chore(harness): {node_id} run {run_id} operation {key} returned")

    write_plan(root, change, mutate, catalogue=catalogue)


def drop_operation(
    root: Path | str,
    node_id: str,
    run_id: str,
    key: str,
    *,
    why: str,
    catalogue: Catalogue,
    change: str | None = None,
) -> None:
    """Removes open key `key` (its call did nothing, `why`), so a call made again writes it afresh."""

    def mutate(a: ActivePlan) -> Change[None]:
        path, doc, ops = _record(a, node_id, run_id)
        found = _open(ops, key)
        if "result" in found:
            raise RefusedError(f"operation key {key} has its result: it is never dropped")
        ops.remove(found)
        return _commit(a, path, doc, ops, f"chore(harness): {node_id} run {run_id} drops operation {key}: {why}")

    write_plan(root, change, mutate, catalogue=catalogue)


def open_operations(root: Path | str, node_id: str, run_id: str, *, change: str | None = None) -> list[dict[str, Any]]:
    """The keys of `run_id`'s record without a result, in the order written (read only: no commit)."""
    _, _, ops = _record(active_plan(root, change), node_id, run_id)
    return [o for o in ops if "result" not in o]
