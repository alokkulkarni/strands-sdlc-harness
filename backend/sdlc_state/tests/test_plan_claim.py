"""Claim, heartbeat and release, the plan write and the lease clock (REQ-ORC-004, REQ-ORC-005; carried SDD 02 §3).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-dag.test.ts`, `plan-dag-edges.test.ts`,
`plan-dag-review.test.ts`, `lease-expired.test.ts`, `lease-length.test.ts`, `slots.test.ts` and `run.test.ts`: their
plan halves; and `trace-rereview.test.ts` 419. The lease is the plan's claim alone; the lease on harness-state and the
squad's role slots come with squads in M13 (owner, 2026-12-15). Claim, heartbeat and release are library functions, the
worker's from M07 (D-51 lists no `sdlc` command for them). `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, configure, git, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_claim import LEASE_MINUTES, claim, heartbeat, lease_option, literal_dir, release
from sdlc_state.plan_complete import output_pathspecs
from sdlc_state.plan_dag import next_nodes, plan_next, plan_status

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
PLAN = ".harness/changes/CHG-0001/plan.json"
BRANCH = "feature/CHG-0001-statements"
EXPIRED = "2026-01-01T10:00:00.000Z"


# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def node(repo: Path, node_id: str) -> Any:
    return next(n for n in plan(repo)["nodes"] if n["id"] == node_id)


def edit(repo: Path, change: Callable[[Any], object], message: str = "chore: edit the plan (fixture)") -> None:
    p = plan(repo)
    change(p)
    put(repo, PLAN, json.dumps(p, indent=2))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def complete(*ids: str) -> Callable[[Any], None]:
    def change(p: Any) -> None:
        for n in p["nodes"]:
            if n["id"] in ids:
                n["status"] = "complete"

    return change


def expire(node_id: str) -> Callable[[Any], None]:
    def change(p: Any) -> None:
        next(n for n in p["nodes"] if n["id"] == node_id)["claim"]["leaseUntil"] = EXPIRED

    return change


def minutes_to(iso: str) -> float:
    return (datetime.fromisoformat(iso) - datetime.now(UTC)).total_seconds() / 60


def take(repo: Path, node_id: str, **options: Any) -> Any:
    return claim(repo, node_id, catalogue=CATALOGUE, **options)


# --- plan-dag.test.ts -------------------------------------------------------------------------------------------------


def test_claim_writes_a_lease_and_commits_a_live_lease_cannot_be_taken_a_stale_one_can(
    change: Callable[..., Path],
) -> None:
    repo = change()
    taken = take(repo, "N01-clarify", executor="claude-code", run_id="run-1")
    assert taken["claim"]["runId"] == "run-1"
    n = node(repo, "N01-clarify")
    assert n["status"] == "running"
    assert n["claim"]["runId"] == "run-1"
    assert n["claim"]["executor"] == "claude-code"
    # a claim's lease is 15 minutes (the worker renews it from M07)
    assert 14 < minutes_to(n["claim"]["leaseUntil"]) <= 15
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): claim N01-clarify (run-1)"

    with pytest.raises(RefusedError, match="held by run-1"):
        take(repo, "N01-clarify", run_id="run-2")

    edit(repo, expire("N01-clarify"), "chore: expire lease")
    take(repo, "N01-clarify", run_id="run-2")
    assert node(repo, "N01-clarify")["claim"]["runId"] == "run-2"


def test_claim_creates_its_outputs_directories_inside_the_repo_only(change: Callable[..., Path]) -> None:
    repo = change()

    def outputs(p: Any) -> None:
        complete("N01-clarify", "N02-requirements", "N05-solution-arch")(p)  # the spec follows the architecture
        p["nodes"][2]["outputs"] += ["../outside/x.md", "/tmp/abs/x.md"]  # noqa: S108 - a path the claim must not make

    edit(repo, outputs, "chore: phases 0-1 (fixture)")
    take(repo, "N03-spec", run_id="run-1")
    for d in ("docs/specs/CHG-0001", "docs/specs/CHG-0001/contracts", "docs/specs/CHG-0001/adr"):
        assert (repo / d).is_dir(), d
    assert not (repo.parent / "outside").exists()
    assert git(repo, "status", "--porcelain") == ""


def test_refuses_to_claim_a_node_whose_parents_are_not_complete(change: Callable[..., Path]) -> None:
    repo = change()
    with pytest.raises(RefusedError, match="not ready"):
        take(repo, "N02-requirements", run_id="x")


# --- plan-dag-edges.test.ts -------------------------------------------------------------------------------------------


def test_an_unknown_node_is_invalid_usage(change: Callable[..., Path]) -> None:
    repo = change()
    with pytest.raises(UsageError, match="no node N99-nope in CHG-0001"):
        take(repo, "N99-nope")


def test_the_same_run_may_renew_its_own_lease(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1")
    assert take(repo, "N01-clarify", run_id="r1")["claim"]["runId"] == "r1"


def test_a_claim_without_a_run_id_gets_a_generated_one(change: Callable[..., Path]) -> None:
    repo = change()
    assert take(repo, "N01-clarify")["claim"]["runId"].startswith("run-")


# --- plan-dag-review.test.ts ------------------------------------------------------------------------------------------


def test_refuses_a_claim_from_another_branch_even_with_change_read_only_works(change: Callable[..., Path]) -> None:
    repo = change()
    git(repo, "switch", "-q", "develop")
    git(repo, "checkout", "-q", BRANCH, "--", ".harness")
    git(repo, "reset", "-q")
    with pytest.raises(RefusedError, match=f"only on {BRANCH}"):
        take(repo, "N01-clarify", change="CHG-0001")
    assert git(repo, "log", "-1", "--format=%s", "develop") == "chore: onboard sdlc-harness"
    assert plan_status(repo, "CHG-0001").change_id == "CHG-0001"


def test_commits_only_the_plan_and_its_run_record_never_other_staged_work(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "secret.txt", "staged by someone\n")
    git(repo, "add", "secret.txt")
    take(repo, "N01-clarify", run_id="r")
    # the plan and the run's record (D-52, PR 6b), never the staged work
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split("\n") == [
        PLAN,
        ".harness/changes/CHG-0001/runs/r.json",
    ]
    assert git(repo, "diff", "--cached", "--name-only") == "secret.txt"


def test_two_clones_claiming_the_same_node_exactly_one_wins_the_other_sees_the_live_lease(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = change(remote=True)
    git(repo, "push", "-q", "-u", "origin", BRANCH)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "scratch-True" / "origin.git"), str(other))
    configure(other, "Other", "other@example.invalid")
    git(other, "switch", "-q", BRANCH)

    def attempt(where: Path, run: str) -> str:
        try:
            take(where, "N01-clarify", run_id=run)
        except RefusedError as err:
            return str(err)
        return "won"

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(attempt, [repo, other], ["A", "B"]))
    assert outcomes.count("won") == 1
    lost = next(o for o in outcomes if o != "won")
    assert "held by A" in lost or "held by B" in lost
    git(repo, "fetch", "-q", "origin")
    on_origin = json.loads(git(repo, "show", f"origin/{BRANCH}:{PLAN}"))
    assert on_origin["nodes"][0]["claim"]["runId"] in ("A", "B")


def test_publishes_the_feature_branch_on_the_first_plan_write(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change(remote=True)
    take(repo, "N01-clarify", run_id="r")
    origin = tmp_path / "scratch-True" / "origin.git"
    assert git(origin, "rev-parse", BRANCH) == git(repo, "rev-parse", "HEAD")


def test_a_claims_lease_is_15_minutes_whatever_plan_lease_minutes_says(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, ".harness/config.yaml", read(repo, ".harness/config.yaml").replace("leaseMinutes: 60", "leaseMinutes: 5"))
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: short leases")
    take(repo, "N01-clarify", run_id="r")
    before = node(repo, "N01-clarify")["claim"]["leaseUntil"]
    assert 14 < minutes_to(before) <= 15
    time.sleep(0.005)
    take(repo, "N01-clarify", run_id="r")
    renewed = node(repo, "N01-clarify")["claim"]["leaseUntil"]
    assert renewed > before
    assert 14 < minutes_to(renewed) <= 15


def test_claim_refuses_a_human_gate_node_and_an_executor_the_node_is_not_pinned_to(
    change: Callable[..., Path],
) -> None:
    repo = change()

    def pinned(p: Any) -> None:
        for n in p["nodes"][:3]:
            n["status"] = "complete"
        p["nodes"][0]["executor"] = "macos-host"

    edit(repo, pinned)
    with pytest.raises(RefusedError, match="human gate"):
        take(repo, "N04-spec-freeze")
    edit(repo, lambda p: p["nodes"][0].update(status="pending"))
    with pytest.raises(RefusedError, match="pinned to macos-host"):
        take(repo, "N01-clarify", executor="claude-code")


# plan-reopen.test.ts 435 and 479 (the plan halves: the intent footprint and the role slots, 448, are M13's)
def test_a_refused_claim_writes_nothing_here_or_on_the_remote(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change(remote=True)
    edit(repo, lambda p: p["nodes"][0].update(executor="macos-host"))
    git(repo, "push", "-q", "origin", "HEAD")
    origin = tmp_path / "scratch-True" / "origin.git"
    before = (read(repo, PLAN), git(repo, "rev-parse", "HEAD"), git(origin, "rev-parse", BRANCH))
    for node_id, options, why in (
        ("N02-requirements", {}, "N02-requirements is not ready"),
        ("N01-clarify", {"executor": "claude-code"}, "pinned to macos-host"),
        ("N04-spec-freeze", {}, "human gate|not ready"),
    ):
        with pytest.raises(RefusedError, match=why):
            take(repo, node_id, run_id="run-probe", **options)
        assert (read(repo, PLAN), git(repo, "rev-parse", "HEAD"), git(origin, "rev-parse", BRANCH)) == before
        assert git(repo, "status", "--porcelain") == ""


def test_a_failed_commit_leaves_the_plan_as_it_was(change: Callable[..., Path]) -> None:
    # upstream fails the commit with a pre-commit hook; the plan write runs no hooks here (PR 1), so a held index lock
    # fails it instead
    repo = change()
    before = read(repo, PLAN)
    put(repo, ".git/index.lock", "")
    with pytest.raises(Exception, match=r"index\.lock"):
        take(repo, "N01-clarify", run_id="r")
    (repo / ".git/index.lock").unlink()
    assert read(repo, PLAN) == before


def test_blocked_and_complete_nodes_are_never_claimable(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="blocked", blockedReason="attempts-exhausted"))
    with pytest.raises(RefusedError, match="not ready"):
        take(repo, "N01-clarify")
    edit(repo, lambda p: (p["nodes"][0].update(status="complete"), p["nodes"][0].pop("blockedReason")))
    with pytest.raises(RefusedError, match="already complete"):
        take(repo, "N01-clarify")


# --- lease-expired.test.ts --------------------------------------------------------------------------------------------


def test_plan_next_names_a_node_whose_lease_expired_with_its_run_claim_takes_it_over(
    change: Callable[..., Path],
) -> None:
    repo = change()
    assert plan_next(repo).nodes == ["N01-clarify"]
    take(repo, "N01-clarify", run_id="r1")
    assert plan_next(repo).nodes == []  # a live lease: nothing ready
    edit(repo, expire("N01-clarify"), "test: r1's lease expired (fixture)")
    ready = plan_next(repo)
    assert ready.nodes == ["N01-clarify"]
    assert ready.lease_expired == [{"id": "N01-clarify", "runId": "r1", "leaseUntil": EXPIRED}]
    take(repo, "N01-clarify", run_id="r2")
    assert node(repo, "N01-clarify")["claim"]["runId"] == "r2"
    assert plan_next(repo).nodes == []


def test_plan_status_shows_it_running_with_the_lease_expired(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1")
    edit(repo, expire("N01-clarify"), "test: r1's lease expired (fixture)")
    assert plan_status(repo).nodes[0] == {
        "id": "N01-clarify",
        "phase": "0",
        "status": "running",
        "leaseExpired": True,
    }


def test_a_node_dispatched_to_the_copilot_cloud_agent_is_not_taken_over_when_its_lease_ends(
    change: Callable[..., Path],
) -> None:
    repo = change()

    def dispatched(p: Any) -> None:
        p["nodes"][0].update(
            status="running",
            claim={
                "runId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
                "executor": "copilot-cloud",
                "leaseUntil": EXPIRED,
            },
            dispatch={"issue": 12},
        )

    edit(repo, dispatched, "test: dispatched to copilot-cloud (fixture)")
    assert plan_next(repo).nodes == []
    assert "leaseExpired" not in plan_status(repo).nodes[0]
    assert next_nodes(plan(repo), datetime(2026, 1, 2, tzinfo=UTC)) == []


def test_next_nodes_takes_the_clock_ready_from_the_moment_the_lease_ends_not_before() -> None:
    running = {
        "id": "N01-clarify",
        "phase": "0",
        "kind": "agent",
        "agent": "orchestrator",
        "status": "running",
        "dependsOn": [],
        "inputs": [],
        "outputs": [],
        "gates": [],
        "claim": {"runId": "r1", "leaseUntil": EXPIRED, "claimedAt": "2026-01-01T09:45:00.000Z"},
    }
    p: dict[str, Any] = {"changeId": "CHG-0001", "specFreeze": None, "nodes": [running]}
    end = datetime(2026, 1, 1, 10, tzinfo=UTC)
    assert next_nodes(p, end - timedelta(milliseconds=1)) == []
    assert [n["id"] for n in next_nodes(p, end)] == ["N01-clarify"]
    assert [n["id"] for n in next_nodes(p, datetime(2026, 1, 1, 22, tzinfo=UTC))] == ["N01-clarify"]
    # its parents and the freeze are checked as for a pending node
    parent = {**running, "id": "N00-parent", "status": "pending"}
    del parent["claim"]
    child = {**running, "dependsOn": ["N00-parent"]}
    assert [n["id"] for n in next_nodes({**p, "nodes": [parent, child]}, end)] == ["N00-parent"]
    assert next_nodes({**p, "nodes": [{**running, "phase": "4"}]}, end) == []
    # a running node with no claim is not taken for one whose lease expired
    del running["claim"]
    assert next_nodes(p, datetime(2026, 1, 1, 22, tzinfo=UTC)) == []


# --- lease-length.test.ts ---------------------------------------------------------------------------------------------


def test_claim_lease_sets_the_plans_claim_heartbeat_renews_by_it_and_never_shortens_a_longer_one(
    change: Callable[..., Path],
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", lease_minutes=45)
    assert round(minutes_to(node(repo, "N01-clarify")["claim"]["leaseUntil"])) == 45
    heartbeat(repo, "N01-clarify", "r1", catalogue=CATALOGUE, lease_minutes=60)
    assert round(minutes_to(node(repo, "N01-clarify")["claim"]["leaseUntil"])) == 60
    commits = git(repo, "rev-list", "--count", "HEAD")
    heartbeat(repo, "N01-clarify", "r1", catalogue=CATALOGUE)
    # a plain heartbeat never shortens a longer lease, and writes nothing when nothing changes
    assert round(minutes_to(node(repo, "N01-clarify")["claim"]["leaseUntil"])) == 60
    assert git(repo, "rev-list", "--count", "HEAD") == commits


@pytest.mark.parametrize(("bound", "over", "ok"), [(30, 31, 30), (120, 121, 90)])
def test_the_bound_is_the_repositorys_plan_lease_minutes(
    change: Callable[..., Path], bound: int, over: int, ok: int
) -> None:
    repo = change()
    config = read(repo, ".harness/config.yaml").replace("leaseMinutes: 60", f"leaseMinutes: {bound}")
    put(repo, ".harness/config.yaml", config)
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: lease bound")
    with pytest.raises(UsageError, match=f"--lease takes whole minutes from 1 to {bound}"):
        take(repo, "N01-clarify", run_id="r1", lease_minutes=over)
    take(repo, "N01-clarify", run_id="r1", lease_minutes=ok)
    assert round(minutes_to(node(repo, "N01-clarify")["claim"]["leaseUntil"])) == ok


def test_refuses_a_lease_longer_than_plan_lease_minutes_or_not_whole_minutes_nothing_is_claimed(
    change: Callable[..., Path],
) -> None:
    repo = change()
    how = r"--lease takes whole minutes from 1 to 60 \(plan\.leaseMinutes in \.harness/config\.yaml\)"
    for value in ("61", "0", "-5", "1.5", "abc", "1e2"):
        with pytest.raises(UsageError, match=how):
            lease_option(repo, value)
    for minutes in (61, 0, -5):
        with pytest.raises(UsageError, match=how):
            take(repo, "N01-clarify", run_id="r1", lease_minutes=minutes)
        assert node(repo, "N01-clarify")["status"] == "pending"
    assert lease_option(repo, None) is None
    take(repo, "N01-clarify", run_id="r1")
    with pytest.raises(UsageError, match="--lease takes whole minutes from 1 to 60"):
        heartbeat(repo, "N01-clarify", "r1", catalogue=CATALOGUE, lease_minutes=90)


# --- slots.test.ts (the plan's halves) --------------------------------------------------------------------------------


def test_heartbeat_renews_the_plans_claim_a_run_that_holds_no_lease_refuses(change: Callable[..., Path]) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="r1", lease_minutes=5)
    before = node(repo, "N01-clarify")["claim"]["leaseUntil"]
    until = heartbeat(repo, "N01-clarify", "r1", catalogue=CATALOGUE)
    assert until > before
    assert node(repo, "N01-clarify")["claim"]["leaseUntil"] == until
    with pytest.raises(RefusedError, match="someone-else holds no lease on N01-clarify"):
        heartbeat(repo, "N01-clarify", "someone-else", catalogue=CATALOGUE)
    edit(repo, expire("N01-clarify"))
    with pytest.raises(RefusedError, match=r"r1 holds no lease on N01-clarify in CHG-0001 .*claim the node again"):
        heartbeat(repo, "N01-clarify", "r1", catalogue=CATALOGUE)


def test_a_claim_on_a_protected_branch_is_refused_writing_nothing(change: Callable[..., Path]) -> None:
    repo = change()
    config = read(repo, ".harness/config.yaml").replace("    - release/*\n", "    - release/*\n    - feature/*\n")
    put(repo, ".harness/config.yaml", config)
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: feature branches protected (fixture)")
    with pytest.raises(RefusedError, match=f"{BRANCH} is protected"):
        take(repo, "N01-clarify", run_id="r1")
    assert node(repo, "N01-clarify")["status"] == "pending"


# --- run.test.ts (release's plan halves) ------------------------------------------------------------------------------


def test_release_clears_a_crashed_runs_claim_only_for_that_run_another_run_claims_after(
    change: Callable[..., Path],
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="rX")
    with pytest.raises(RefusedError, match="N01-clarify is not running under rZ"):
        release(repo, "N01-clarify", "rZ", catalogue=CATALOGUE)
    released = release(repo, "N01-clarify", "rX", catalogue=CATALOGUE)
    assert released["status"] == "pending"
    n = node(repo, "N01-clarify")
    assert n["status"] == "pending"
    assert "claim" not in n
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): release N01-clarify (rX)"
    with pytest.raises(RefusedError, match="N01-clarify is not running under rX: nothing to release"):
        release(repo, "N01-clarify", "rX", catalogue=CATALOGUE)
    take(repo, "N01-clarify", run_id="rY")
    assert node(repo, "N01-clarify")["claim"]["runId"] == "rY"


# --- beyond upstream's cases: the plan write's other refusals ---------------------------------------------------------


def test_the_plan_write_refuses_a_branch_that_has_diverged_from_origin(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = change(remote=True)
    take(repo, "N01-clarify", run_id="r1")
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "scratch-True" / "origin.git"), str(other))
    configure(other, "Other", "other@example.invalid")
    git(other, "switch", "-q", BRANCH)
    put(other, "elsewhere.txt", "x\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "chore: another clone's work")
    git(other, "push", "-q", "origin", BRANCH)
    edit(repo, expire("N01-clarify"))
    with pytest.raises(RefusedError, match=f"{BRANCH} has diverged from origin; reconcile it first"):
        take(repo, "N01-clarify", run_id="r2")


# trace-rereview.test.ts:419 (a RefusedError, as every plan write refusal here since PR 3; upstream exits 2)
def test_a_hand_edited_plan_whose_node_has_no_gates_is_refused_at_the_next_plan_write_naming_the_rule(
    change: Callable[..., Path],
) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][1].update(gates=[]))
    with pytest.raises(RefusedError, match=r"refusing to write an invalid plan: .*misses"):
        take(repo, "N01-clarify", run_id="r1")


def test_the_plan_write_refuses_a_hand_edited_plan_that_breaks_a_rule(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][1]["dependsOn"].append("N99-missing"))
    with pytest.raises(RefusedError, match=r"refusing to write an invalid plan: .*N99-missing"):
        take(repo, "N01-clarify", run_id="r1")
    assert node(repo, "N01-clarify")["status"] == "pending"


def test_a_lease_without_lease_minutes_is_15_minutes() -> None:
    assert LEASE_MINUTES == 15


def test_a_lease_that_cannot_be_read_is_no_live_lease() -> None:
    # beyond upstream's cases (fails closed): a leaseUntil that is no time, or no string, holds nothing; a time without
    # a zone is read as UTC
    def running(until: object) -> dict[str, Any]:
        return {
            "id": "N01-clarify",
            "phase": "0",
            "kind": "agent",
            "status": "running",
            "dependsOn": [],
            "gates": [],
            "claim": {"runId": "r1", "executor": "claude-code", "leaseUntil": until},
        }

    now = datetime(2026, 1, 1, 10, tzinfo=UTC)
    for until in ("soon", 42):
        assert [n["id"] for n in next_nodes({"specFreeze": None, "nodes": [running(until)]}, now)] == ["N01-clarify"]
    assert next_nodes({"specFreeze": None, "nodes": [running("2026-01-01T10:00:01")]}, now) == []


# --- plan-extend-repos.test.ts: glob outputs where the plan uses outputs as paths ------------------------------------


def test_a_globs_directory_is_its_literal_prefix_a_plain_output_keeps_its_own() -> None:
    # plan-extend-repos.test.ts:451
    assert literal_dir("src/main/java/**/accounts/**") == "src/main/java/"
    assert literal_dir("services/accounts/**") == "services/accounts/"
    assert literal_dir("**/x") == ""
    assert literal_dir("src/a?c/x") == "src/"
    # only * and ? are pattern characters, as covers() reads them (owned paths have no [ ] classes)
    assert literal_dir("src/[ab]/x") == "src/[ab]/"
    assert literal_dir("tests/backend/") == "tests/backend/"
    assert literal_dir("docs/a.md") == "docs/"


def test_git_reads_a_glob_output_as_a_glob_and_a_plain_one_literally() -> None:
    # plan-extend-repos.test.ts:464 (the review's coverage check and the complete commit)
    assert output_pathspecs(["services/accounts/**", "docs/a b.md", "src/x?.java", "a[1].txt"]) == [
        ":(glob)services/accounts/**",
        ":(literal)docs/a b.md",
        ":(glob)src/x?.java",
        ":(literal)a[1].txt",
        # a glob never names the harness's own files (the plan, verdicts) in the review check or the commit
        ":(exclude,literal).harness/",
    ]
    assert output_pathspecs(["docs/a.md"]) == [":(literal)docs/a.md"]


# security review (CLAUDE.md 19 and 21, repository content is data): a committed link at plan.json, or at the change's
# folder above it, never sends the plan write outside the repository; a refused write writes nothing
@pytest.mark.parametrize("linked", [PLAN, ".harness/changes/CHG-0001"])
def test_the_plan_write_never_writes_through_a_link(change: Callable[..., Path], tmp_path: Path, linked: str) -> None:
    repo = change()
    outside = tmp_path / "outside"
    (repo / linked).rename(outside)
    (repo / linked).symlink_to(outside)
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: a link (fixture)")
    before = {p: p.read_bytes() for p in [outside, *outside.rglob("*")] if p.is_file()}
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RefusedError) as err:
        take(repo, "N01-clarify", run_id="r")
    assert str(err.value) == f"{linked} is a symbolic link; the plan write writes only regular files in the repository"
    assert {p: p.read_bytes() for p in [outside, *outside.rglob("*")] if p.is_file()} == before
    assert git(repo, "rev-parse", "HEAD") == head


# --- D-70: a plan from before the trace -------------------------------------------------------------------------------


def test_a_plan_without_a_trace_gets_the_one_derived_from_its_change_at_its_next_write(
    change: Callable[..., Path],
) -> None:
    import hashlib

    repo = change()
    edit(repo, lambda p: p.pop("trace"), "chore: a plan from before D-70 (fixture)")
    take(repo, "N01-clarify", run_id="run-1")
    assert plan(repo)["trace"] == {"traceId": hashlib.sha256(b"trace|CHG-0001").hexdigest()[:32]}


def test_a_plans_trace_is_never_changed_by_a_write(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p.update(trace={"traceId": "ab" * 16}))
    take(repo, "N01-clarify", run_id="run-1")
    assert plan(repo)["trace"] == {"traceId": "ab" * 16}


def test_the_trace_is_the_plans_else_the_one_its_backfill_writes() -> None:
    from sdlc_state.change_trace import derived_trace_id, trace_id_of

    assert trace_id_of({"trace": {"traceId": "ab" * 16}}, "CHG-0001") == "ab" * 16
    assert trace_id_of({}, "CHG-0001") == derived_trace_id("CHG-0001") != derived_trace_id("CHG-0002")
