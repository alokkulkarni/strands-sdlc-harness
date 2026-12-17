"""Run records (REQ-OBS-002; D-52; owner, 2026-12-17): `.harness/changes/<id>/runs/<run-id>.json`, one per node run,
run-record version 2, committed with the plan write that starts or ends the run.

Built from the carried design, as sdlc-harness `21adf8c` has no run-record writer: a claim starts the run (SDD §8's
start fields); complete, release and the next claim after an expired lease end it (carried SH-10 §9.2, SH-02 §2), as
does a failed review that blocks the node (owner, 2026-12-17). M06 adds the agent runs, models, tokens and cost (D-55,
D-56).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scratch import git, put, read
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_claim import release
from sdlc_state.plan_complete import complete
from test_plan_claim import CATALOGUE, PLAN, edit, node, take
from test_plan_complete import commit, put_verdict, refusal, shown

pytestmark = pytest.mark.usefixtures("no_actor")

RUNS = ".harness/changes/CHG-0001/runs"
T0 = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)


def at(minutes: float) -> Callable[[], datetime]:
    return lambda: T0 + timedelta(minutes=minutes)


def record(repo: Path, run: str) -> Any:
    return json.loads(read(repo, f"{RUNS}/{run}.json"))


def started(repo: Path, run: str, **fields: Any) -> dict[str, Any]:
    """The record a claim of N01-clarify at T0 writes, with `fields` changed."""
    return {
        "schemaVersion": 2,
        "runId": run,
        "changeId": "CHG-0001",
        "node": "N01-clarify",
        "agent": node(repo, "N01-clarify")["agent"],
        "attempt": 1,
        "status": "running",
        "startedAt": "2026-12-17T10:00:00.000Z",
        "profile": "lite",
        "executor": "claude-code",
        **fields,
    }


def test_a_claim_writes_its_runs_record_in_the_claims_commit(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="claude-code", now=at(0))
    assert record(repo, "run-1") == started(repo, "run-1")
    assert validate_schema("run-record", record(repo, "run-1")).ok
    assert sorted(shown(repo)) == sorted([PLAN, f"{RUNS}/run-1.json"])
    assert git(repo, "status", "--porcelain") == ""


def test_the_same_run_claiming_again_keeps_its_record(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", now=at(0))
    take(repo, "N01-clarify", run_id="run-1", now=at(5))  # a renewal through claim
    take(repo, "N01-clarify", run_id="run-1", now=at(30))  # its own lease had expired: the same run goes on
    assert record(repo, "run-1") == started(repo, "run-1")
    assert [p.name for p in (repo / RUNS).iterdir()] == ["run-1.json"]


def test_complete_ends_the_run_as_succeeded_in_the_completes_commit(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", now=at(0))
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", run_id="run-1", catalogue=CATALOGUE, now=at(12.5))
    assert record(repo, "run-1") == started(
        repo, "run-1", status="succeeded", endedAt="2026-12-17T10:12:30.000Z", durationMs=750000
    )
    assert f"{RUNS}/run-1.json" in shown(repo)
    assert git(repo, "status", "--porcelain") == ""


def test_complete_without_a_run_id_ends_the_run_its_claim_names(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", now=at(0))
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(1))
    assert record(repo, "run-1")["status"] == "succeeded"


def test_a_node_completed_without_a_claim_writes_no_record(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="awaiting-gates"))
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE)
    assert not (repo / RUNS).exists()


def test_release_ends_the_run_as_released_in_the_releases_commit(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", now=at(0))
    release(repo, "N01-clarify", "run-1", catalogue=CATALOGUE, now=at(2))
    assert record(repo, "run-1") == started(
        repo, "run-1", status="released", endedAt="2026-12-17T10:02:00.000Z", durationMs=120000
    )
    assert f"{RUNS}/run-1.json" in shown(repo)


def test_the_claim_after_an_expired_lease_ends_the_old_run_as_expired_when_its_lease_ran_out(
    change: Callable[..., Path],
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    take(repo, "N01-clarify", run_id="r2", now=at(20))
    assert record(repo, "r1") == started(
        repo, "r1", status="expired", endedAt="2026-12-17T10:15:00.000Z", durationMs=900000
    )
    assert record(repo, "r2") == started(repo, "r2", startedAt="2026-12-17T10:20:00.000Z")
    assert sorted(shown(repo)) == sorted([PLAN, f"{RUNS}/r1.json", f"{RUNS}/r2.json"])


def test_a_failed_review_leaves_the_run_going_and_the_last_one_ends_it_as_failed(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r", now=at(0))
    for minutes in (10, 20):
        put_verdict(repo, "N01-clarify", "clarified", "changes-required")
        refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(minutes)))  # noqa: B023
        assert record(repo, "r") == started(repo, "r")
    put_verdict(repo, "N01-clarify", "clarified", "changes-required")
    assert "blocked after 3 attempts" in str(
        refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(30)))
    )
    assert record(repo, "r") == started(
        repo, "r", status="failed", endedAt="2026-12-17T10:30:00.000Z", durationMs=1800000
    )
    assert f"{RUNS}/r.json" in shown(repo)


def test_a_runs_attempt_is_the_nodes_attempts_when_it_claimed_plus_one(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    put_verdict(repo, "N01-clarify", "clarified", "changes-required")
    refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(1)))
    release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(2))
    assert record(repo, "r1")["attempt"] == 1
    take(repo, "N01-clarify", run_id="r2", now=at(3))
    assert record(repo, "r2")["attempt"] == 2


@pytest.mark.parametrize("run", ["../x", "a/b", "", ".hidden", "r" * 129, "run 1", "run-1\n"])
def test_a_run_id_that_is_not_one_path_segment_is_refused_writing_nothing(
    change: Callable[..., Path], run: str
) -> None:
    repo = change()
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(UsageError, match="is not one path segment"):
        take(repo, "N01-clarify", run_id=run)
    assert git(repo, "rev-parse", "HEAD") == head
    assert not (repo / RUNS).exists()


def test_an_expired_claim_whose_run_id_is_not_one_path_segment_refuses_the_next_claim(
    change: Callable[..., Path],
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    edit(repo, lambda p: p["nodes"][0]["claim"].update(runId="../../escape"), "chore: a bad hand edit")
    head = git(repo, "rev-parse", "HEAD")
    err = refusal(lambda: take(repo, "N01-clarify", run_id="r2", now=at(20)))
    assert str(err) == (
        "N01-clarify's expired claim names run '../../escape', which is not one path segment, so its run record "
        "cannot be written: correct the claim in plan.json"
    )
    assert git(repo, "rev-parse", "HEAD") == head
    assert not (repo / f"{RUNS}/r2.json").exists()


def test_a_run_that_has_ended_cannot_claim_again(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(1))
    err = refusal(lambda: take(repo, "N01-clarify", run_id="r1", now=at(2)))
    assert str(err) == "run r1 has ended (released): claim N01-clarify under a new run ID"
    assert record(repo, "r1")["status"] == "released"


def test_a_record_is_never_written_through_a_linked_runs_folder(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / RUNS).symlink_to(outside)
    commit(repo, "chore: a link (fixture)")
    head = git(repo, "rev-parse", "HEAD")
    err = refusal(lambda: take(repo, "N01-clarify", run_id="r1"))
    assert str(err) == f"{RUNS} is a symbolic link; plan claim writes only regular files in the repository"
    assert list(outside.iterdir()) == []
    assert git(repo, "rev-parse", "HEAD") == head


def test_an_unreadable_record_is_written_again_from_the_claim(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    put(repo, f"{RUNS}/r1.json", '{"schemaVersion": 2, "status": "succeeded"}\n')
    commit(repo, "chore: a bad hand edit")
    release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(5))
    assert record(repo, "r1") == started(
        repo, "r1", status="released", endedAt="2026-12-17T10:05:00.000Z", durationMs=300000
    )


def test_a_claim_with_no_record_and_no_start_time_ends_without_one(change: Callable[..., Path]) -> None:
    repo = change()
    claim = {"runId": "r0", "executor": "claude-code", "leaseUntil": "2026-12-17T10:15:00.000Z"}
    edit(repo, lambda p: p["nodes"][0].update(status="running", claim=claim), "chore: a claim before run records")
    release(repo, "N01-clarify", "r0", catalogue=CATALOGUE, now=at(5))
    assert node(repo, "N01-clarify")["status"] == "pending"
    assert not (repo / RUNS).exists()


def test_a_refused_plan_write_leaves_the_record_as_it_was(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    before = read(repo, f"{RUNS}/r1.json")
    # a hand edit that breaks a plan rule: a node that depends on itself
    edit(repo, lambda p: p["nodes"][1]["dependsOn"].append("N02-requirements"), "chore: a bad hand edit")
    put_verdict(repo, "N01-clarify", "clarified")
    assert str(refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE, now=at(5)))).startswith(
        "refusing to write an invalid plan: "
    )
    assert read(repo, f"{RUNS}/r1.json") == before
    assert str(refusal(lambda: release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(6)))).startswith(
        "refusing to write an invalid plan: "
    )
    assert read(repo, f"{RUNS}/r1.json") == before


def test_a_refused_claim_writes_no_record(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][1]["dependsOn"].append("N02-requirements"), "chore: a bad hand edit")
    assert str(refusal(lambda: take(repo, "N01-clarify", run_id="r1"))).startswith(
        "refusing to write an invalid plan: "
    )
    assert not (repo / RUNS).exists()


def test_a_run_id_running_another_node_cannot_claim(change: Callable[..., Path]) -> None:
    repo = change()
    other = {**started(repo, "r1"), "node": "N05-solution-arch", "agent": "solution-architect"}
    put(repo, f"{RUNS}/r1.json", f"{json.dumps(other)}\n")
    commit(repo, "chore: another node's run (fixture)")
    err = refusal(lambda: take(repo, "N01-clarify", run_id="r1"))
    assert str(err) == "run r1 is running N05-solution-arch: claim N01-clarify under a new run ID"


def test_a_start_time_the_schema_takes_but_python_cannot_read_is_written_again_from_the_claim(
    change: Callable[..., Path],
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    # Ajv's date-time takes a lowercase `z`; datetime.fromisoformat does not
    put(repo, f"{RUNS}/r1.json", f"{json.dumps(started(repo, 'r1', startedAt='2026-12-17T09:00:00.000z'))}\n")
    commit(repo, "chore: a hand edit")
    release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(1))
    assert record(repo, "r1") == started(
        repo, "r1", status="released", endedAt="2026-12-17T10:01:00.000Z", durationMs=60000
    )


def test_a_clock_behind_the_claim_never_gives_a_negative_duration(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", now=at(0))
    release(repo, "N01-clarify", "r1", catalogue=CATALOGUE, now=at(-3))
    assert (record(repo, "r1")["endedAt"], record(repo, "r1")["durationMs"]) == ("2026-12-17T10:00:00.000Z", 0)


def test_a_record_that_would_be_invalid_is_never_written(change: Callable[..., Path]) -> None:
    from sdlc_state.plan_dag import active_plan
    from sdlc_state.run_records import start_run

    repo = change()
    a = active_plan(repo)
    claim = {"runId": "r1", "executor": "claude-code", "leaseUntil": "2026-12-17T10:15:00.000Z"}
    with pytest.raises(RefusedError, match=r"^the run record .*/runs/r1\.json would be invalid: /agent "):
        start_run(a, {"id": "N01-clarify"}, {**claim, "claimedAt": "2026-12-17T10:00:00.000Z"}, who="plan claim")
    assert not (repo / RUNS).exists()
