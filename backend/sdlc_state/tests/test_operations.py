"""A run's operation keys (REQ-RUN-015, D-95, ADR-0014 decision 1): written to its run record before the call, given
the call's result after, each in a state commit of its own; a key with a result is returned, never written again; a
key with nothing found is dropped. Only the run that holds the node writes its keys."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import git, put
from sdlc_state.errors import RefusedError
from sdlc_state.node_run import RunEnd, end_agent_run
from sdlc_state.operations import Begun, begin_operation, drop_operation, finish_operation, open_operations
from test_plan_claim import CATALOGUE, take
from test_plan_complete import commit, shown
from test_node_run import FIELDS, SERVED
from test_run_records import RUNS, at, record

pytestmark = pytest.mark.usefixtures("no_actor")

KEY = "push:feature/CHG-0001:" + "a" * 40
PUSHED = {"ref": "refs/heads/feature/CHG-0001", "sha": "b" * 40}


def running(change: Callable[..., Path]) -> Path:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0))
    return repo


def begin(repo: Path, key: str = KEY, tool: str = "push", run: str = "run-1", **kw: Any) -> Begun:
    return begin_operation(repo, "N01-clarify", run, key, tool, catalogue=CATALOGUE, now=at(1), **kw)


def finish(repo: Path, key: str = KEY, result: dict[str, Any] | None = None, run: str = "run-1") -> None:
    finish_operation(repo, "N01-clarify", run, key, PUSHED if result is None else result, catalogue=CATALOGUE)


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def test_a_key_is_written_before_the_call_in_a_commit_of_the_record_alone(change: Callable[..., Path]) -> None:
    repo = running(change)
    assert begin(repo) == Begun(None, open=False)
    assert record(repo, "run-1")["operations"] == [{"key": KEY, "tool": "push", "at": "2026-12-17T10:01:00.000Z"}]
    assert shown(repo) == [f"{RUNS}/run-1.json"]  # the plan unchanged: only the record
    assert KEY in git(repo, "log", "-1", "--format=%s")
    assert git(repo, "status", "--porcelain") == ""


def test_the_result_is_written_after_the_call_and_a_repeated_key_returns_it_writing_nothing(
    change: Callable[..., Path],
) -> None:
    repo = running(change)
    begin(repo)
    finish(repo)
    assert record(repo, "run-1")["operations"][0]["result"] == PUSHED
    assert shown(repo) == [f"{RUNS}/run-1.json"]
    before = head(repo)
    assert begin(repo) == Begun(PUSHED, open=False)
    assert head(repo) == before  # nothing written: no call is made either


def test_a_key_written_without_a_result_is_open_and_written_again_never(change: Callable[..., Path]) -> None:
    repo = running(change)
    begin(repo)
    before = head(repo)
    assert begin(repo) == Begun(None, open=True)  # the caller reconciles it before any call
    assert head(repo) == before
    assert len(record(repo, "run-1")["operations"]) == 1  # keys stay unique within a run


def test_open_operations_are_the_keys_without_a_result_in_the_order_written(change: Callable[..., Path]) -> None:
    repo = running(change)
    pr = "pr_open:feature/CHG-0001:main"
    begin(repo)
    begin(repo, pr, "pr_open")
    finish(repo)
    assert [o["key"] for o in open_operations(repo, "N01-clarify", "run-1")] == [pr]


def test_a_key_with_nothing_found_is_dropped_in_a_commit_that_says_why(change: Callable[..., Path]) -> None:
    repo = running(change)
    begin(repo)
    drop_operation(repo, "N01-clarify", "run-1", KEY, why="nothing found on GitHub", catalogue=CATALOGUE)
    assert record(repo, "run-1").get("operations") == []
    subject = git(repo, "log", "-1", "--format=%s")
    assert KEY in subject and "nothing found on GitHub" in subject
    assert begin(repo) == Begun(None, open=False)  # a call made again writes it afresh


def test_a_result_must_name_what_its_tool_returns_and_a_refused_one_writes_nothing(
    change: Callable[..., Path],
) -> None:
    repo = running(change)
    begin(repo)
    before = head(repo)
    with pytest.raises(RefusedError, match="sha"):
        finish(repo, result={"ref": "refs/heads/feature/CHG-0001"})
    assert head(repo) == before
    assert "result" not in record(repo, "run-1")["operations"][0]


def test_a_key_must_start_with_its_tool(change: Callable[..., Path]) -> None:
    repo = running(change)
    before = head(repo)
    with pytest.raises(RefusedError, match="pr_open"):
        begin(repo, KEY, "pr_open")
    assert head(repo) == before


def test_a_result_or_a_drop_needs_its_key_open(change: Callable[..., Path]) -> None:
    repo = running(change)
    with pytest.raises(RefusedError, match="no key"):
        finish(repo)
    with pytest.raises(RefusedError, match="no key"):
        drop_operation(repo, "N01-clarify", "run-1", KEY, why="x", catalogue=CATALOGUE)
    begin(repo)
    finish(repo)
    with pytest.raises(RefusedError, match="has its result"):
        finish(repo, result={"sha": "c" * 40})
    with pytest.raises(RefusedError, match="has its result"):
        drop_operation(repo, "N01-clarify", "run-1", KEY, why="x", catalogue=CATALOGUE)
    finish(repo)  # the same result again: nothing to write
    assert record(repo, "run-1")["operations"][0]["result"] == PUSHED


def test_only_the_run_that_holds_the_node_writes_its_keys(change: Callable[..., Path]) -> None:
    repo = running(change)
    before = head(repo)
    with pytest.raises(RefusedError, match="run-2"):
        begin(repo, run="run-2")
    assert head(repo) == before


def test_an_ended_run_writes_no_key(change: Callable[..., Path]) -> None:
    repo = running(change)
    end_agent_run(repo, "N01-clarify", "run-1", RunEnd("failed", "pending"), catalogue=CATALOGUE, now=at(2))
    with pytest.raises(RefusedError, match="not running"):
        begin(repo)


def test_a_record_that_repeats_a_key_is_refused_never_written_on(change: Callable[..., Path]) -> None:
    repo = running(change)
    begin(repo)
    doc = record(repo, "run-1")
    doc["operations"].append(dict(doc["operations"][0]))  # hand-edited: keys are unique within a run
    put(repo, f"{RUNS}/run-1.json", json.dumps(doc))
    commit(repo, "chore: a repeated key (fixture)")
    before = head(repo)
    with pytest.raises(RefusedError, match="more than once"):
        begin(repo, "pr_open:feature/CHG-0001:main", "pr_open")
    assert head(repo) == before


def test_a_key_is_refused_while_its_record_keeps_room_for_every_open_result_and_the_run_end(
    change: Callable[..., Path],
) -> None:
    repo = running(change)
    keys = []
    for i in range(200):  # each about 540 bytes: the reserve is reached well before 64 KiB
        key = f"push:feature/CHG-0001:{i:040x}" + "x" * 400
        try:
            begin(repo, key)
        except RefusedError as error:
            assert "room" in str(error)
            break
        keys.append(key)
    else:
        pytest.fail("keys were written past the record's reserve")
    widest = {  # the most a result names: a ref of a long branch, a SHA, a number and a URL
        "ref": "refs/heads/" + "b" * 240,
        "sha": "c" * 40,
        "number": 99999,
        "url": "https://github.com/" + "o" * 39 + "/" + "r" * 100 + "/pull/99999",
    }
    for key in keys:  # every open key still gets its result
        finish(repo, key, widest)
    served = [{**SERVED, "model": f"model-{i}"} for i in range(8)]
    end_agent_run(  # and the run still ends, with its agent fields and spend
        repo,
        "N01-clarify",
        "run-1",
        RunEnd("succeeded", "awaiting-gates", fields=FIELDS, served=served, spend_usd=2.0),
        catalogue=CATALOGUE,
        now=at(3),
    )
    assert record(repo, "run-1")["status"] == "succeeded"
