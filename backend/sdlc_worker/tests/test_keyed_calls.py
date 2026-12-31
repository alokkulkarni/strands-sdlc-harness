"""The run's keyed calls (REQ-RUN-015, D-95, ADR-0014 decision 1): a typed tool that changes something outside the run
writes its key, then calls, then writes the call's result; a key with a result returns it and makes no call. A call
that fails is reconciled at once: its effect, if found, is its result, else its key is dropped (audited) and the error
stands. Before a resumed run's first turn every key without a result is reconciled; nothing found drops it. An error
writing or reconciling a key sends nothing. The kill between a call and its record never repeats the call."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from sdlc_state.errors import RefusedError
from sdlc_state.node_run import RunEnd, end_agent_run
from sdlc_tools import ToolError
from sdlc_worker.operations import RunOperations
from test_plan_claim import CATALOGUE, take
from test_run_records import at, record

pytestmark = pytest.mark.usefixtures("no_actor")

KEY = "pr_open:feature/CHG-0001--N01-clarify:feature/CHG-0001"
OPENED = {"number": 7, "url": "https://github.com/org/app/pull/7"}


class Killed(BaseException):
    """The worker dies: no handler tidies anything up."""


class GitHub:
    """What the calls change: PRs opened, counted, and found again by reconciling."""

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.fail_open: Exception | None = None
        self.fail_read: Exception | None = None

    def open(self, key: str) -> Mapping[str, Any]:
        if self.fail_open is not None:
            raise self.fail_open
        self.opened.append(key)
        return OPENED

    def find(self, key: str) -> Mapping[str, Any] | None:
        if self.fail_read is not None:
            raise self.fail_read
        return OPENED if key in self.opened else None


def running(change: Callable[..., Path]) -> Path:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0))
    return repo


def operations(repo: Path, audit: list[dict[str, Any]] | None = None, run: str = "run-1") -> RunOperations:
    seen = audit if audit is not None else []
    return RunOperations(repo, "N01-clarify", run, catalogue=CATALOGUE, audit=seen.append)


def call(ops: RunOperations, gh: GitHub, key: str = KEY) -> Mapping[str, Any]:
    return ops.call("pr_open", key, lambda: gh.open(key), lambda: gh.find(key))


def keys(repo: Path) -> list[dict[str, Any]]:
    return list(record(repo, "run-1").get("operations") or [])


def test_the_key_is_written_before_the_call_and_its_result_after(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    during: list[list[dict[str, Any]]] = []

    def send() -> Mapping[str, Any]:
        during.append(keys(repo))
        return gh.open(KEY)

    assert operations(repo).call("pr_open", KEY, send, lambda: gh.find(KEY)) == OPENED
    assert [(o["key"], "result" in o) for o in during[0]] == [(KEY, False)]  # written before the call went out
    assert keys(repo)[0]["result"] == OPENED


def test_a_repeated_key_returns_its_first_result_and_makes_no_call(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    ops = operations(repo)
    assert call(ops, gh) == OPENED
    assert call(ops, gh) == OPENED and call(operations(repo), gh) == OPENED
    assert gh.opened == [KEY]


def test_a_key_that_cannot_be_written_sends_nothing(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    with pytest.raises(ToolError, match="did not pr_open: its operation key could not be written"):
        call(operations(repo, run="run-2"), gh)  # the node is not running under run-2
    assert gh.opened == []


def test_a_failed_call_whose_effect_is_found_returns_it(change: Callable[..., Path]) -> None:
    """The call went out but its answer was lost (a timeout after GitHub acted): its effect is its result."""
    repo, gh = running(change), GitHub()

    def send() -> Mapping[str, Any]:
        gh.opened.append(KEY)
        raise TimeoutError("no answer from GitHub")

    assert operations(repo).call("pr_open", KEY, send, lambda: gh.find(KEY)) == OPENED
    assert keys(repo)[0]["result"] == OPENED


def test_a_failed_call_that_did_nothing_drops_its_key_audited_and_its_error_stands(change: Callable[..., Path]) -> None:
    repo, gh, audit = running(change), GitHub(), list[dict[str, Any]]()
    gh.fail_open = ToolError("GitHub refused: a branch has no commits")
    with pytest.raises(ToolError, match="no commits"):
        call(operations(repo, audit), gh)
    assert keys(repo) == []
    assert audit == [{"event": "operation-dropped", "tool": "pr_open", "key": KEY, "why": "the call did nothing"}]
    gh.fail_open = None
    assert call(operations(repo, audit), gh) == OPENED  # a call made again writes its key afresh
    assert [o["key"] for o in keys(repo)] == [KEY]


def test_a_failed_call_that_cannot_be_reconciled_keeps_its_key_open_for_the_resume(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    gh.fail_open, gh.fail_read = TimeoutError("no answer"), OSError("GitHub cannot be read")
    with pytest.raises(TimeoutError):
        call(operations(repo), gh)
    assert [(o["key"], "result" in o) for o in keys(repo)] == [(KEY, False)]


def test_a_result_that_cannot_be_written_says_the_call_went_out(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()

    def send() -> Mapping[str, Any]:
        end_agent_run(repo, "N01-clarify", "run-1", RunEnd("failed", "pending"), catalogue=CATALOGUE, now=at(2))
        return gh.open(KEY)

    with pytest.raises(ToolError, match="pr_open went out, but its result could not be written"):
        operations(repo).call("pr_open", KEY, send, lambda: gh.find(KEY))
    assert gh.opened == [KEY]


def test_an_open_key_met_again_is_reconciled_before_any_call(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    gh.fail_open, gh.fail_read = TimeoutError("no answer"), OSError("unreadable")
    with pytest.raises(TimeoutError):
        call(operations(repo), gh)
    gh.fail_read = None
    gh.opened.append(KEY)  # GitHub had acted after all
    gh.fail_open = AssertionError("never called again")
    assert call(operations(repo), gh) == OPENED
    assert keys(repo)[0]["result"] == OPENED


def test_an_open_key_with_nothing_found_is_dropped_and_written_afresh_before_its_call(
    change: Callable[..., Path],
) -> None:
    repo, gh, audit = running(change), GitHub(), list[dict[str, Any]]()
    gh.fail_open, gh.fail_read = TimeoutError("no answer"), OSError("unreadable")
    with pytest.raises(TimeoutError):
        call(operations(repo, audit), gh)
    gh.fail_open = gh.fail_read = None
    assert call(operations(repo, audit), gh) == OPENED
    assert gh.opened == [KEY] and [o["key"] for o in keys(repo)] == [KEY]
    assert [a["why"] for a in audit] == ["nothing found"]


# --- the resume ------------------------------------------------------------------------------------------------------


def test_the_resume_reconciles_every_open_key_by_its_tool_before_the_first_turn(change: Callable[..., Path]) -> None:
    repo, gh, audit = running(change), GitHub(), list[dict[str, Any]]()
    other = "pr_open:feature/CHG-0001--N01-clarify:main"
    for key in (KEY, other):
        with pytest.raises(Killed):
            operations(repo).call("pr_open", key, partial(_killed_after, gh, key), partial(gh.find, key))
    gh.opened.remove(other)  # that one never reached GitHub
    operations(repo, audit).reconcile({"pr_open": gh.find})
    assert [(o["key"], o.get("result")) for o in keys(repo)] == [(KEY, OPENED)]
    assert [a["key"] for a in audit] == [other]


def _killed_after(gh: GitHub, key: str) -> Mapping[str, Any]:
    gh.open(key)
    raise Killed  # between the call and its record


def test_a_kill_between_the_call_and_its_record_never_repeats_the_call(change: Callable[..., Path]) -> None:
    """REQ-RUN-015's check: killed after the call, the resumed run finds the effect and calls nothing again."""
    repo, gh = running(change), GitHub()
    with pytest.raises(Killed):
        operations(repo).call("pr_open", KEY, lambda: _killed_after(gh, KEY), lambda: gh.find(KEY))
    resumed = operations(repo)  # a new worker: everything read again from the checkout
    resumed.reconcile({"pr_open": gh.find})
    assert call(resumed, gh) == OPENED
    assert gh.opened == [KEY]  # one PR opened, ever


def test_a_kill_between_the_key_and_the_call_lets_the_resumed_call_go_out_once(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()

    def killed() -> Mapping[str, Any]:
        raise Killed  # the key written, nothing sent

    with pytest.raises(Killed):
        operations(repo).call("pr_open", KEY, killed, lambda: gh.find(KEY))
    resumed = operations(repo)
    resumed.reconcile({"pr_open": gh.find})
    assert keys(repo) == []  # nothing found: dropped
    assert call(resumed, gh) == OPENED and gh.opened == [KEY]


def test_a_key_the_resume_cannot_reconcile_fails_it_closed_and_keeps_the_key(change: Callable[..., Path]) -> None:
    repo, gh = running(change), GitHub()
    with pytest.raises(Killed):
        operations(repo).call("pr_open", KEY, lambda: _killed_after(gh, KEY), lambda: gh.find(KEY))
    with pytest.raises(RefusedError, match="no way to reconcile"):
        operations(repo).reconcile({})  # no reconciler for its tool
    gh.fail_read = OSError("GitHub cannot be read")
    with pytest.raises(OSError):
        operations(repo).reconcile({"pr_open": gh.find})
    assert [(o["key"], "result" in o) for o in keys(repo)] == [(KEY, False)]


def test_the_audit_record_holds_the_key_and_why_never_a_result(change: Callable[..., Path]) -> None:
    repo, gh, audit = running(change), GitHub(), list[dict[str, Any]]()

    def killed() -> Mapping[str, Any]:
        raise Killed

    with pytest.raises(Killed):
        operations(repo).call("pr_open", KEY, killed, lambda: gh.find(KEY))
    operations(repo, audit).reconcile({"pr_open": gh.find})
    assert json.dumps(audit) == json.dumps(
        [{"event": "operation-dropped", "tool": "pr_open", "key": KEY, "why": "nothing found"}]
    )
