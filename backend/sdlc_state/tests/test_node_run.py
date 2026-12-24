"""The worker ends a node's agent run in one plan write (SDD §6.1 step 6, §6.7; owner 2026-12-23): the run record's
status and agent fields, the node's status and claim, and the run's spend on the plan; a paused run is reopened."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import git
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError
from sdlc_state.node_run import RunEnd, add_lost_spend, end_agent_run, reopen_run
from sdlc_state.plan_complete import complete
from test_plan_claim import CATALOGUE, PLAN, edit, node, plan, take
from test_plan_complete import put_verdict, shown
from test_run_records import RUNS, at, record, started

pytestmark = pytest.mark.usefixtures("no_actor")

MODEL = {"alias": "harness/reasoning", "route": "harness/reasoning"}
FIELDS = {
    "model": MODEL,
    "definitionsCommit": "a" * 40,
    "strandsVersion": "1.69.0",
    "policyBundle": "b" * 64,
    "traceId": "c" * 32,
    "spanId": "d" * 16,
}
SERVED = {
    "provider": "bedrock",
    "model": "eu.anthropic.claude-opus-5-5",
    "calls": 2,
    "inputTokens": 100,
    "outputTokens": 40,
    "costUsd": 0.25,
}


def ended(repo: Path, run_end: RunEnd, minutes: float = 10, run: str = "run-1") -> Any:
    return end_agent_run(repo, "N01-clarify", run, run_end, catalogue=CATALOGUE, now=at(minutes))


def running(change: Callable[..., Path]) -> Path:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0))
    return repo


def test_a_finished_run_ends_succeeded_with_its_agent_fields_and_its_node_awaits_its_gates(
    change: Callable[..., Path],
) -> None:
    repo = running(change)
    ended(repo, RunEnd("succeeded", "awaiting-gates", fields=FIELDS, served=(SERVED,), spend_usd=0.25))
    assert record(repo, "run-1") == started(
        repo,
        "run-1",
        executor="strands",
        status="succeeded",
        endedAt="2026-12-17T10:10:00.000Z",
        durationMs=600000,
        served=[SERVED],
        spend={"costUsd": 0.25, "source": "tally"},
        **FIELDS,
    )
    assert validate_schema("run-record", record(repo, "run-1")).ok
    n = node(repo, "N01-clarify")
    assert (n["status"], n.get("claim"), n["executor"]) == ("awaiting-gates", None, "strands")
    assert plan(repo)["spentUsd"] == 0.25
    assert sorted(shown(repo)) == sorted([PLAN, f"{RUNS}/run-1.json"])  # one commit, plan and record
    assert git(repo, "status", "--porcelain") == ""


def test_plan_complete_then_completes_the_node_and_leaves_the_run_succeeded(change: Callable[..., Path]) -> None:
    repo = running(change)
    ended(repo, RunEnd("succeeded", "awaiting-gates"))
    before = record(repo, "run-1")
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(30))
    assert node(repo, "N01-clarify")["status"] == "complete"
    assert record(repo, "run-1") == before


@pytest.mark.parametrize("status", ["failed", "aborted"])
def test_a_failed_or_aborted_run_sends_its_node_back_to_pending_without_its_claim(
    change: Callable[..., Path], status: str
) -> None:
    repo = running(change)
    ended(repo, RunEnd(status, "pending", fields=FIELDS))
    assert record(repo, "run-1")["status"] == status
    n = node(repo, "N01-clarify")
    assert (n["status"], n.get("claim")) == ("pending", None)


def test_a_hold_past_its_bound_fails_the_run_and_blocks_its_node_for_a_person(change: Callable[..., Path]) -> None:
    """The node's blockedReason is a closed list: a stop rule's hold is a person's to lift; its text is on the run's
    audit chain."""
    repo = running(change)
    ended(repo, RunEnd("failed", "blocked", reason="node N01 is still running (still held after 2 resumes)"))
    assert record(repo, "run-1")["status"] == "failed"
    n = node(repo, "N01-clarify")
    assert (n["status"], n["blockedReason"], n.get("claim")) == ("blocked", "human", None)


def test_a_run_at_its_limit_pauses_with_its_node_which_keeps_the_claim(change: Callable[..., Path]) -> None:
    repo = running(change)
    claim = node(repo, "N01-clarify")["claim"]
    ended(repo, RunEnd("paused-limit", "paused-limit", paused_reason="tool-call-limit", fields=FIELDS))
    r = record(repo, "run-1")
    assert (r["status"], r["pausedReason"], r["endedAt"]) == (
        "paused-limit",
        "tool-call-limit",
        "2026-12-17T10:10:00.000Z",
    )
    n = node(repo, "N01-clarify")
    assert (n["status"], n["pausedReason"], n["claim"]) == ("paused-limit", "tool-call-limit", claim)


def test_a_run_at_its_budget_pauses_with_its_node_which_keeps_the_claim(change: Callable[..., Path]) -> None:
    repo = running(change)
    ended(repo, RunEnd("paused-budget", "paused-budget", spend_usd=1.5))
    r = record(repo, "run-1")
    assert (r["status"], "pausedReason" in r) == ("paused-budget", False)
    n = node(repo, "N01-clarify")
    assert (n["status"], n["claim"]["runId"]) == ("paused-budget", "run-1")


def test_a_run_waiting_for_a_person_goes_on_with_its_agent_fields_and_spend_written(
    change: Callable[..., Path],
) -> None:
    repo = running(change)
    claim = node(repo, "N01-clarify")["claim"]
    ended(repo, RunEnd(None, "running", fields=FIELDS, served=(SERVED,), spend_usd=0.25))
    assert record(repo, "run-1") == started(
        repo, "run-1", executor="strands", served=[SERVED], spend={"costUsd": 0.25, "source": "tally"}, **FIELDS
    )
    n = node(repo, "N01-clarify")
    assert (n["status"], n["claim"]) == ("running", claim)
    assert plan(repo)["spentUsd"] == 0.25


def test_a_paused_run_reopens_under_its_run_and_its_served_models_and_spend_add_up(change: Callable[..., Path]) -> None:
    """Owner 2026-12-23: raising the limits reopens the same run, its record running again."""
    repo = running(change)
    ended(repo, RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit", served=(SERVED,), spend_usd=0.25))
    edit(repo, lambda p: p["nodes"][0].update(limits={"maxTurns": 200}))  # a person raises the node's limits
    reopen_run(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(60))
    r = record(repo, "run-1")
    assert (r["status"], "endedAt" in r, "durationMs" in r, "pausedReason" in r) == ("running", False, False, False)
    n = node(repo, "N01-clarify")
    assert (n["status"], "pausedReason" in n, n["claim"]["runId"]) == ("running", False, "run-1")
    assert n["claim"]["leaseUntil"] > "2026-12-17T11:00:00.000Z"  # renewed from the reopening
    other = {**SERVED, "model": "eu.anthropic.claude-sonnet-4-6", "calls": 1, "costUsd": 0.05}
    ended(repo, RunEnd("succeeded", "awaiting-gates", served=(SERVED, other), spend_usd=0.3), minutes=70)
    r = record(repo, "run-1")
    assert r["served"] == [
        {**SERVED, "calls": 4, "inputTokens": 200, "outputTokens": 80, "costUsd": 0.5},
        other,
    ]
    assert r["spend"] == {"costUsd": 0.55, "source": "tally"}
    assert (r["status"], r["durationMs"]) == ("succeeded", 70 * 60000)
    assert plan(repo)["spentUsd"] == 0.55


def test_a_run_reaching_the_plans_budget_pauses_the_plan_in_the_same_write(change: Callable[..., Path]) -> None:
    repo = running(change)
    edit(repo, lambda p: p.update(budgetUsd=1.0))
    ended(repo, RunEnd("paused-budget", "paused-budget", spend_usd=1.0))
    p = plan(repo)
    assert (p["spentUsd"], p["status"], p["pausedReason"]) == (1.0, "paused-budget", "plan")


def test_a_run_whose_node_another_run_holds_cannot_end_there_and_writes_nothing(change: Callable[..., Path]) -> None:
    repo = running(change)
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RefusedError, match="not running under run-2"):
        ended(repo, RunEnd("succeeded", "awaiting-gates", spend_usd=0.25), run="run-2")
    assert git(repo, "rev-parse", "HEAD") == head
    assert "spentUsd" not in plan(repo)


def test_only_a_paused_run_reopens(change: Callable[..., Path]) -> None:
    repo = running(change)
    with pytest.raises(RefusedError, match="not paused under run-1"):
        reopen_run(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(5))


def test_a_node_status_the_worker_never_sets_is_refused(change: Callable[..., Path]) -> None:
    repo = running(change)
    with pytest.raises(ValueError, match="complete"):
        ended(repo, RunEnd("succeeded", "complete"))


def test_a_missing_record_is_written_again_from_the_claim_with_the_agent_fields(change: Callable[..., Path]) -> None:
    repo = running(change)
    (repo / RUNS / "run-1.json").unlink()
    git(repo, "commit", "-qam", "chore: lose the record (fixture)")
    ended(repo, RunEnd(None, "running", fields=FIELDS))
    assert record(repo, "run-1") == started(repo, "run-1", executor="strands", **FIELDS)


def test_a_paused_record_is_never_noted_as_running(change: Callable[..., Path]) -> None:
    repo = running(change)
    ended(repo, RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit"))
    edit(repo, lambda p: (p["nodes"][0].update(status="running"), p["nodes"][0].pop("pausedReason")))  # by hand
    with pytest.raises(RefusedError, match="run-1 is paused-limit, not running"):
        ended(repo, RunEnd(None, "running"))


def test_another_runs_record_under_the_run_id_is_never_reopened(change: Callable[..., Path]) -> None:
    repo = running(change)
    ended(repo, RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit"))
    other = {**record(repo, "run-1"), "node": "N02-requirements"}
    (repo / RUNS / "run-1.json").write_text(json.dumps(other))
    git(repo, "commit", "-qam", "chore: another node's record (fixture)")
    with pytest.raises(RefusedError, match="never overwritten"):
        reopen_run(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(60))


def test_a_claim_with_no_start_time_ends_or_reopens_without_a_record(change: Callable[..., Path]) -> None:
    repo = running(change)
    (repo / RUNS / "run-1.json").unlink()
    git(repo, "commit", "-qam", "chore: lose the record (fixture)")
    edit(repo, lambda p: p["nodes"][0]["claim"].pop("claimedAt"))
    ended(repo, RunEnd(None, "running", spend_usd=0.1))
    ended(repo, RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit"))
    reopen_run(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(60))
    assert not (repo / RUNS / "run-1.json").exists()
    assert node(repo, "N01-clarify")["status"] == "running"


@pytest.mark.parametrize("status", ["paused-limit", "paused-budget"])
def test_a_paused_node_is_never_taken_over_once_its_lease_has_run_out(change: Callable[..., Path], status: str) -> None:
    """Owner 2026-12-23: a paused run reopens under its own run, so its node is not ready for another, however old its
    lease (lease expiry and plan next read only running nodes)."""
    repo = running(change)
    reason = "turn-limit" if status == "paused-limit" else None
    ended(repo, RunEnd(status, status, paused_reason=reason))
    with pytest.raises(RefusedError, match=f"not ready \\(status {status}"):
        take(repo, "N01-clarify", run_id="run-2", now=at(24 * 60))
    assert node(repo, "N01-clarify")["claim"]["runId"] == "run-1"


@pytest.mark.parametrize("status", ["paused-limit", "paused-budget"])
def test_plan_release_gives_up_a_paused_run_and_its_node_goes_back_to_pending(
    change: Callable[..., Path], status: str
) -> None:
    """Owner 2026-12-23: for a person who would start the node again rather than raise its limits or budget."""
    from sdlc_state.plan_claim import release

    repo = running(change)
    reason = "turn-limit" if status == "paused-limit" else None
    ended(repo, RunEnd(status, status, paused_reason=reason, fields=FIELDS))
    release(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(90))
    r = record(repo, "run-1")
    assert (r["status"], "pausedReason" in r, r["endedAt"], r["model"]) == (
        "released",
        False,
        "2026-12-17T11:30:00.000Z",
        MODEL,
    )
    assert validate_schema("run-record", r).ok
    n = node(repo, "N01-clarify")
    assert (n["status"], "claim" in n, "pausedReason" in n) == ("pending", False, False)


# --- the start record's agent fields (SDD §6.1 step 2, REQ-RUN-002): a run that dies mid-turn still names them -------


def test_a_claim_with_agent_fields_starts_the_record_with_them(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0), fields=FIELDS)
    assert record(repo, "run-1") == started(repo, "run-1", executor="strands", **FIELDS)
    assert validate_schema("run-record", record(repo, "run-1")).ok


@pytest.mark.parametrize("field", ["status", "spend", "served", "runId", "pausedReason"])
def test_a_claim_takes_only_the_agent_fields_and_writes_nothing_else(change: Callable[..., Path], field: str) -> None:
    repo = change()
    with pytest.raises(ValueError, match=field):
        take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0), fields={**FIELDS, field: "x"})
    assert node(repo, "N01-clarify")["status"] == "pending"
    assert git(repo, "status", "--porcelain") == ""


# --- a lost claim's spend (owner 2026-12-24): on the ended record, as a late addition, and on the plan --------------


def test_a_lost_runs_spend_goes_on_its_ended_record_and_the_plan_in_one_write(change: Callable[..., Path]) -> None:
    from sdlc_state.plan_claim import release

    repo = running(change)
    release(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(5))
    before = record(repo, "run-1")
    add_lost_spend(repo, "run-1", (SERVED,), 0.25, catalogue=CATALOGUE)
    assert record(repo, "run-1") == {**before, "served": [SERVED], "spend": {"costUsd": 0.25, "source": "tally"}}
    assert validate_schema("run-record", record(repo, "run-1")).ok
    assert plan(repo)["spentUsd"] == 0.25
    assert sorted(shown(repo)) == sorted([PLAN, f"{RUNS}/run-1.json"])
    assert git(repo, "status", "--porcelain") == ""


def test_a_running_or_missing_record_takes_no_late_spend(change: Callable[..., Path]) -> None:
    repo = running(change)
    with pytest.raises(RefusedError, match="run-1 is running"):
        add_lost_spend(repo, "run-1", (SERVED,), 0.25, catalogue=CATALOGUE)
    with pytest.raises(RefusedError, match="no record of run run-9"):
        add_lost_spend(repo, "run-9", (SERVED,), 0.25, catalogue=CATALOGUE)
    assert plan(repo).get("spentUsd", 0) == 0


# --- a resumable record (security review 2026-12-24) ------------------------------------------------------------------


def test_a_resumable_record_is_the_valid_record_of_the_run_on_its_node_and_change(change: Callable[..., Path]) -> None:
    from sdlc_state.plan_dag import active_plan
    from sdlc_state.run_records import resumable_record

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0), fields=FIELDS)
    doc = resumable_record(active_plan(repo), "N01-clarify", "run-1", statuses=("running",))
    assert doc == record(repo, "run-1")


@pytest.mark.parametrize(
    ("broken", "why"),
    [
        (lambda doc: {**doc, "node": "N02-requirements"}, "not N01-clarify's"),
        (lambda doc: {**doc, "changeId": "CHG-0002"}, "not N01-clarify's"),
        (lambda doc: {**doc, "runId": "run-2"}, "not N01-clarify's"),
        (lambda doc: {**doc, "status": "succeeded"}, "is succeeded"),
        (lambda doc: {k: v for k, v in doc.items() if k != "model"}, "names no model"),
        (lambda doc: {**doc, "spend": {"costUsd": float("inf"), "source": "tally"}}, "no valid record"),
        (lambda doc: {**doc, "attempt": 0}, "no valid record"),
    ],
)
def test_a_record_that_is_not_the_runs_valid_one_does_not_resume(
    change: Callable[..., Path], broken: Callable[[dict[str, Any]], dict[str, Any]], why: str
) -> None:
    from sdlc_state.plan_dag import active_plan
    from sdlc_state.run_records import resumable_record

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0), fields=FIELDS)
    path = repo / RUNS / "run-1.json"
    path.write_text(json.dumps(broken(record(repo, "run-1"))))
    with pytest.raises(RefusedError, match=why):
        resumable_record(active_plan(repo), "N01-clarify", "run-1", statuses=("running",))


def test_a_linked_or_missing_record_does_not_resume_and_a_run_id_never_leaves_runs(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    from sdlc_state.errors import UsageError
    from sdlc_state.plan_dag import active_plan
    from sdlc_state.run_records import resumable_record

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", now=at(0), fields=FIELDS)
    path = repo / RUNS / "run-1.json"
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(path.read_text())
    path.unlink()
    with pytest.raises(RefusedError, match="no valid record"):
        resumable_record(active_plan(repo), "N01-clarify", "run-1", statuses=("running",))
    path.symlink_to(elsewhere)
    with pytest.raises(RefusedError, match="no valid record"):
        resumable_record(active_plan(repo), "N01-clarify", "run-1", statuses=("running",))
    with pytest.raises(UsageError, match="one path segment"):
        resumable_record(active_plan(repo), "N01-clarify", "../run-1", statuses=("running",))
