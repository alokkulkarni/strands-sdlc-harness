"""Three-level branching, PRs 7a and 7b (carried D-48, SH-ADR-0018, SDD 02 §3, §6, §7; REQ-ORC-014, REQ-ORC-003,
REQ-ORC-005; REQ-OBS-002 for the run records): the plan model, the claim's phase and node branches, phase waits,
awaiting-merge, the write lock, plan md's claimed node and abandon's branches (7a); plan reopen's three-level forms,
`-r<k>`, `--conflict` and `--refreeze`, node history and their run records (7b).

Ported from sdlc-harness `21adf8c` `packages/cli/test/branches.test.ts` (the plan model, claim, awaiting-merge,
round-1 and three-level reopen cases) and `plan complete and a node branch's commit with no Harness-Node line`. Owner,
2026-12-18: a claim or reopen cuts, pushes and records the branches only; the worker prepares a node's worktree in its
run's own git directory (M07), so `plan worktree`, its turn file and lock, `state commit` and the cases run from a node
worktree are not ported here. Three-level is plan create's `branching` option until PR 8 makes it the greenfield
default. Gate record on node and phase PRs and gate verify's branching check are test_gate_levels.py's; node and
phase merges are merge_request's (PR 8), so these tests record a merged phase by hand, as upstream's fixtures do.
`plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from itertools import count
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from github_fake import FakeGitHub
from scratch import IDENTITY, configure, git, onboarded, put, read
from sdlc_core.plan import is_writer_node
from sdlc_state import branching, plan_reopen
from sdlc_state.attestation import attestation_problems
from sdlc_state.branching import as_three_level, check_branch, node_checkout, phase_branch_name, with_write_lock
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError
from sdlc_state.plan_abandon import abandon
from sdlc_state.plan_claim import claim, release
from sdlc_state.plan_complete import complete
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import active_plan, check_plan, plan_next, plan_status
from sdlc_state.plan_extend import extend
from sdlc_state.plan_md import build_node_problems, plan_md
from sdlc_state.plan_reopen import reopen
from test_plan_complete import AUTHOR, put_verdict, refusal, shown
from test_plan_extend import PLUGINS, ROOTS, SDD, add_developers, set_config

CATALOGUE = load_catalogue(Path(__file__).resolve().parents[3] / "definitions")
CHG = ".harness/changes/CHG-0001"
PLAN = f"{CHG}/plan.json"
SPEC = "docs/specs/CHG-0001"
FREEZE = f"{CHG}/spec-freeze.json"
BRANCH = "feature/CHG-0001-statements"

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def node(repo: Path, node_id: str) -> Any:
    return next(n for n in plan(repo)["nodes"] if n["id"] == node_id)


def ids(repo: Path, keep: Callable[[Any], bool]) -> list[str]:
    return [n["id"] for n in plan(repo)["nodes"] if keep(n)]


def writers_of_phase4(repo: Path) -> list[str]:
    return ids(repo, lambda n: n["phase"] == "4")


def builds_of(repo: Path) -> list[str]:
    return ids(repo, lambda n: n["phase"] == "5")


def head(repo: Path, ref: str = "HEAD") -> str:
    return git(repo, "rev-parse", ref)


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def save(repo: Path, p: Any, message: str, *, push: bool = True) -> None:
    put(repo, PLAN, json.dumps(p, indent=2) + "\n")
    commit(repo, message)
    if push and (repo.parent / "origin.git").exists():
        git(repo, "push", "-q", "origin", BRANCH)


def origin_of(repo: Path) -> Path:
    return repo.parent / "origin.git"


def on_origin(origin: Path, ref: str) -> str:
    """The branch's tip on origin, "" when it has none."""
    try:
        return git(origin, "rev-parse", "--verify", "--quiet", f"refs/heads/{ref}")
    except subprocess.CalledProcessError:
        return ""


def branches(origin: Path) -> list[str]:
    return sorted(git(origin, "for-each-ref", "--format=%(refname:short)", "refs/heads/").split())


def take(repo: Path, node_id: str, **options: Any) -> Any:
    return claim(repo, node_id, catalogue=CATALOGUE, **options)


def clone_of(repo: Path, where: Path) -> Path:
    git(where.parent, "clone", "-q", str(origin_of(repo)), str(where))
    configure(where, "Other", "other@example.invalid")
    return where


@pytest.fixture
def three(tmp_path: Path) -> Callable[..., Path]:
    """Upstream's `change`: an onboarded repository with two stacks and the design plugin, so the plan has a
    solution-arch node (phase 2) and a UX design node (phase 3), planned by @dev with `branching` (three-level unless
    None), its change branch on origin; with `base`, a release branch cut from develop (and pushed) it starts from."""
    n = count()

    def make(
        *,
        remote: bool = True,
        branching: str | None = "three-level",
        profile: str = "lite",
        requester: str = "@dev",
        plugins: str = PLUGINS,
        base: str | None = None,
    ) -> Path:
        repo, _ = onboarded(tmp_path / f"scratch-{next(n)}", remote=remote, profile=profile)
        set_config(repo, stacks=["java", "react"], plugins=plugins)
        add_developers(repo)
        put(repo, ".gitignore", ".harness/tmp/\n")  # as init writes it: the session cache is never committed
        commit(repo, "chore: stacks and plugins (fixture)")
        if remote:
            git(repo, "push", "-q", "origin", "develop")
        if base is not None:
            git(repo, "branch", base, "develop")
            if remote:
                git(repo, "push", "-q", "origin", base)
        # in the regulated profile the requester is the person running it (GITHUB_ACTOR), never an option
        regulated = profile == "regulated"
        options = PlanCreateOptions(
            title="Statements", requested_by=None if regulated else requester, branching=branching, base=base
        )
        with mock.patch.dict(os.environ, {"GITHUB_ACTOR": "dev"} if regulated else {}):
            plan_create(repo, options, catalogue=CATALOGUE)
        if remote:
            git(repo, "push", "-q", "-u", "origin", BRANCH)
        return repo

    return make


@pytest.fixture
def extended(three: Callable[..., Path]) -> Callable[..., Path]:
    """Upstream's `extended`: phases 0-2 done and the spec frozen by hand, the plan extended, then the UX design node
    (phase 3) done and, in a three-level plan, its phase merged into the change branch (as merge_request records it,
    PR 8), so the tests nodes are ready."""

    def make(*, remote: bool = True, earlier: bool = False) -> Path:
        repo = three(remote=remote, branching=None if earlier else "three-level")
        p = plan(repo)
        for x in p["nodes"]:
            x["status"] = "complete"
        p["specFreeze"] = FREEZE
        put(repo, f"{SPEC}/requirements.md", "# Requirements\n\n## REQ-X-001 X\n- AC-1: works\n")
        put(repo, f"{SPEC}/sdd.md", SDD)
        put(repo, FREEZE, json.dumps({"schemaVersion": 1, "changeId": "CHG-0001", "files": {}}) + "\n")
        save(repo, p, "chore: phases 0-2 and the freeze (fixture)")
        extend(repo, catalogue=CATALOGUE, roots=ROOTS)
        q = plan(repo)
        for x in q["nodes"]:
            if x["phase"] == "3":
                x["status"] = "complete"
        if not earlier:
            q["phases"] = [
                {
                    "phase": "3",
                    "branch": f"{BRANCH}--p3-design",
                    "status": "merged",
                    "pr": {"number": 1, "head": head(repo)},
                }
            ]
        save(repo, q, "chore: the design phase merged (fixture)")
        return repo

    return make


# --- the plan model --------------------------------------------------------------------------------------------------


def test_plan_create_with_branching_writes_three_level_and_gives_every_writer_node_isolation_worktree(
    three: Callable[..., Path],
) -> None:
    repo = three()
    p = plan(repo)
    assert p["branching"] == "three-level"
    # the clarify node writes only the change's state; the freeze is a human gate: neither is a writer
    assert {n["id"]: n.get("isolation") for n in p["nodes"]} == {
        "N01-clarify": "none",
        "N02-requirements": "worktree",
        "N03-spec": "worktree",
        "N04-spec-freeze": None,
        "N05-solution-arch": "worktree",
    }
    assert check_plan(p, CATALOGUE) == []


def test_without_branching_a_greenfield_plan_keeps_the_earlier_model_until_pr_8(three: Callable[..., Path]) -> None:
    p = plan(three(branching=None))
    assert "branching" not in p
    assert {n.get("isolation") for n in p["nodes"]} <= {"none", None}


def test_plan_validate_rejects_a_three_level_writer_node_without_isolation_worktree(
    three: Callable[..., Path],
) -> None:
    repo = three()
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N03-spec")["isolation"] = "none"
    issues = check_plan(p, CATALOGUE)
    assert [i.rule for i in issues] == ["writer-isolation"]
    assert "N03-spec writes" in issues[0].message
    assert f"{SPEC}/sdd.md" in issues[0].message
    assert "isolation worktree" in issues[0].message
    del p["branching"]
    assert check_plan(p, CATALOGUE) == []


def test_plan_extend_gives_a_three_level_plans_writer_nodes_isolation_worktree_and_docs_before_verify(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    p = plan(repo)
    assert check_plan(p, CATALOGUE) == []
    docs = ids(repo, lambda n: n["phase"] == "8")
    verify = ids(repo, lambda n: n["phase"] == "6")
    assert docs
    assert sorted(node(repo, docs[0])["dependsOn"]) == sorted(builds_of(repo))
    for v in verify:
        assert node(repo, v)["dependsOn"] == [docs[-1]]
    order = [n["phase"] for n in p["nodes"][5:]]
    assert order.index("8") < order.index("6")
    # the register's rendering is the change's state, like .harness/changes/<id>/ (carried D-52 (2))
    register = f"{SPEC}/conformance.md"
    for n in p["nodes"][5:]:
        writer = n["kind"] == "agent" and any(not o.startswith(f"{CHG}/") and o != register for o in n["outputs"])
        assert n.get("isolation", "none") == ("worktree" if writer else "none"), n["id"]
    validator = next(n for n in p["nodes"] if n.get("agent") == "validator")
    assert validator["outputs"] == [f"{CHG}/traceability.json", f"{CHG}/conformance.json", register]
    assert validator.get("isolation", "none") == "none"
    # conformance.test.ts 1619: a three-level validator stays a node with no branch; any other output outside the
    # change's state still makes a writer node
    assert not is_writer_node(p, validator)
    assert next(n for n in as_three_level(p)["nodes"] if n["id"] == validator["id"]).get("isolation") != "worktree"
    assert is_writer_node(p, {"kind": "agent", "outputs": [f"{SPEC}/conformance-notes.md"]})


# --- plan claim cuts and pushes the phase and node branches ----------------------------------------------------------


def test_claims_alone_cut_and_push_a_two_node_changes_phase_and_node_branches(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    origin = origin_of(repo)
    a, b = writers_of_phase4(repo)
    fork = head(repo)
    take(repo, a, run_id="run-a")
    phase = f"{BRANCH}--p4-tests"
    # the phase cut from the change branch's head, the node from the phase's tip, both pushed
    assert on_origin(origin, phase) == fork
    assert on_origin(origin, f"{BRANCH}--{a}") == fork
    assert node(repo, a)["status"] == "running"
    assert node(repo, a)["branch"] == f"{BRANCH}--{a}"
    assert plan(repo)["phases"][1:] == [{"phase": "4", "branch": phase, "status": "open"}]
    # the claim is a commit on the change branch, pushed; nothing on the phase or node branch
    assert on_origin(origin, BRANCH) == head(repo)
    assert git(repo, "log", "-1", "--format=%s") == f"chore(harness): claim {a} (run-a)"

    take(repo, b, run_id="run-b")
    # the phase is cut once: the second claim branches from its tip, not from the change branch's new head
    assert on_origin(origin, phase) == fork
    assert on_origin(origin, f"{BRANCH}--{b}") == fork
    assert plan(repo)["phases"][1:] == [{"phase": "4", "branch": phase, "status": "open"}]
    assert branches(origin) == sorted(
        ["develop", "harness-state", "main", BRANCH, phase, f"{BRANCH}--{a}", f"{BRANCH}--{b}"]
    )
    # the worker prepares a node's worktree in its run's own git directory (M07): the checkout stays as it was
    assert git(repo, "status", "--porcelain") == ""
    assert not (repo / ".harness/worktrees").exists()


def test_claims_racing_from_two_clones_cut_the_phase_once_and_record_both_nodes(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    repo = extended()
    origin = origin_of(repo)
    a, b = writers_of_phase4(repo)
    other = clone_of(repo, tmp_path / "other")
    git(other, "switch", "-q", BRANCH)
    errors: list[BaseException] = []

    def run(at: Path, node_id: str, run_id: str) -> None:
        try:
            take(at, node_id, run_id=run_id)
        except BaseException as err:
            errors.append(err)

    threads = [threading.Thread(target=run, args=args) for args in ((repo, a, "run-a"), (other, b, "run-b"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    phase = f"{BRANCH}--p4-tests"
    tip = on_origin(origin, phase)
    assert on_origin(origin, f"{BRANCH}--{a}") == tip
    assert on_origin(origin, f"{BRANCH}--{b}") == tip
    git(repo, "pull", "-q", "--ff-only", "origin", BRANCH)
    assert plan(repo)["phases"][1:] == [{"phase": "4", "branch": phase, "status": "open"}]
    assert node(repo, a)["status"] == node(repo, b)["status"] == "running"


def test_a_claim_whose_plan_write_lost_a_race_reuses_the_branches_it_pushed(extended: Callable[..., Path]) -> None:
    repo = extended()
    origin = origin_of(repo)
    (a, _) = writers_of_phase4(repo)
    phase = f"{BRANCH}--p4-tests"
    # a first attempt pushed the branches, then its plan write failed: the branches are on origin, the plan has none
    was = head(repo)
    git(repo, "push", "-q", "origin", f"{was}:refs/heads/{phase}", f"{was}:refs/heads/{BRANCH}--{a}")
    put(repo, "notes.md", "moved on\n")
    commit(repo, "docs: the change branch moves on (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    take(repo, a, run_id="run-a")
    assert on_origin(origin, phase) == was
    assert on_origin(origin, f"{BRANCH}--{a}") == was
    assert plan(repo)["phases"][1:] == [{"phase": "4", "branch": phase, "status": "open"}]


def merge_the_tests_into_their_phase(repo: Path) -> None:
    """Both tests nodes merged into p4-tests (their PRs, merge_request in PR 8), p4's PR not merged yet; then plan md
    writes the build nodes' plan files, committed and pushed by the state library (PR 7c)."""
    a, b = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    take(repo, b, run_id="run-b")
    p = plan(repo)
    for n in p["nodes"]:
        if n["phase"] == "4":
            n["status"] = "complete"
            n.pop("claim", None)
    save(repo, p, "chore: tests nodes merged into their phase (fixture)")
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")


def merge_phase(repo: Path, index: int, number: int) -> str:
    """The phase PR at `phases[index]` merged into the change branch with a merge commit, recorded (merge_request,
    PR 8); returns the merged head."""
    p = plan(repo)
    branch = p["phases"][index]["branch"]
    git(repo, "fetch", "-q", "origin", branch)
    merged = head(repo, "FETCH_HEAD")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", f"Merge pull request #{number} (fixture)", merged)
    p = plan(repo)
    p["phases"][index] = {
        **p["phases"][index],
        "status": "merged",
        "pr": {"number": number, "head": merged, "review": f"https://github.com/o/r/pull/{number}#pullrequestreview-1"},
    }
    save(repo, p, f"chore(harness): {branch} merged (fixture)")
    return merged


def test_a_node_waits_for_a_cross_phase_writer_parents_phase_pr_then_its_phase_is_cut_after_that_merge(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    origin = origin_of(repo)
    merge_the_tests_into_their_phase(repo)
    assert git(repo, "status", "--porcelain") == ""
    assert plan_next(repo).nodes == []
    build = builds_of(repo)[0]
    early = refusal(lambda: take(repo, build, run_id="run-c"))
    parents = [d for d in node(repo, build)["dependsOn"] if node(repo, d)["phase"] == "4"]
    assert str(early) == (
        f"{build} is not ready: it waits for phase 4 to merge into {BRANCH} ({', '.join(parents)}): its phase PR first"
    )
    merge_phase(repo, 1, 7)
    assert sorted(plan_next(repo).nodes) == sorted(builds_of(repo))
    cut = head(repo)
    take(repo, build, run_id="run-c")
    assert on_origin(origin, f"{BRANCH}--p5-build") == cut
    assert [(x["phase"], x["status"]) for x in plan(repo)["phases"]] == [
        ("3", "merged"),
        ("4", "merged"),
        ("5", "open"),
    ]


def p5_cut_before_p4_merged(repo: Path, *, recorded: bool = True) -> tuple[str, str, str]:
    """p5-build cut from the change branch before p4-tests merged (recorded in the plan, or only on origin as a claim
    that lost its plan write left it); p4 merged later. Returns the cut's commit and the two branches."""
    old = head(repo)
    p4, p5 = f"{BRANCH}--p4-tests", f"{BRANCH}--p5-build"
    git(repo, "push", "-q", "origin", f"{old}:refs/heads/{p5}", f"{old}:refs/heads/{p4}")
    put(repo, "api/src/test/X.java", "class X {}\n")
    commit(repo, "test: on the phase (fixture)")
    p4head = head(repo)
    git(repo, "push", "-q", "-f", "origin", f"HEAD:refs/heads/{p4}")
    git(repo, "reset", "-q", "--hard", old)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge pull request #7 (fixture)", p4head)
    p = plan(repo)
    for n in p["nodes"]:
        if n["phase"] == "4":
            n["status"] = "complete"
    p["phases"] = [
        {"phase": "4", "branch": p4, "status": "merged", "pr": {"number": 7, "head": p4head}},
        *([{"phase": "5", "branch": p5, "status": "open"}] if recorded else []),
    ]
    save(repo, p, "chore(harness): p4 merged, p5 cut before it (fixture)")
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")  # committed by the state library (PR 7c)
    return old, p4, p5


def test_a_node_whose_phase_was_cut_before_a_parents_phase_merged_is_claimed_from_the_phase_tip_and_told_to_merge(
    extended: Callable[..., Path],
) -> None:
    """Carried D-51 (4): its node branch from the phase's tip; its agent first merges the change branch into it, so its
    own PR brings that merge."""
    repo = extended()
    origin = origin_of(repo)
    old, p4, p5 = p5_cut_before_p4_merged(repo)
    build = builds_of(repo)[0]
    notes: list[str] = []
    take(repo, build, run_id="run-c", notes=notes)
    assert on_origin(origin, f"{BRANCH}--{build}") == old
    assert notes == [
        f"{p5} was cut before {p4} merged: {build}'s agent first merges {BRANCH} into {BRANCH}--{build}, so its PR "
        "brings that merge"
    ]


def test_a_paused_nodes_reopen_checks_its_fork_again_and_tells_its_agent_what_a_claim_would(
    extended: Callable[..., Path],
) -> None:
    """Owner 2026-12-24: a reopen runs the claim's fork check (carried D-51 (4)), so a parent phase that merged while
    the run was paused still reaches its agent; its node branch is the one it had."""
    from sdlc_state.node_run import RunEnd, end_agent_run, reopen_run

    repo = extended()
    origin = origin_of(repo)
    old, p4, p5 = p5_cut_before_p4_merged(repo)
    build = builds_of(repo)[0]
    take(repo, build, run_id="run-c", executor="strands")
    end_agent_run(
        repo, build, "run-c", RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit"), catalogue=CATALOGUE
    )
    notes: list[str] = []
    reopen_run(repo, build, "run-c", catalogue=CATALOGUE, notes=notes)
    assert on_origin(origin, f"{BRANCH}--{build}") == old
    assert notes == [
        f"{p5} was cut before {p4} merged: {build}'s agent first merges {BRANCH} into {BRANCH}--{build}, so its PR "
        "brings that merge"
    ]


def test_a_parent_of_the_nodes_own_phase_must_be_merged_into_the_phase_branch_with_its_head_recorded(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    merge_the_tests_into_their_phase(repo)
    merge_phase(repo, 1, 7)
    first, second = builds_of(repo)
    p = plan(repo)
    later = next(n for n in p["nodes"] if n["id"] == second)
    later["dependsOn"] = [*later["dependsOn"], first]
    save(repo, p, "chore: the second build node after the first (fixture)")
    take(repo, first, run_id="run-c")
    p = plan(repo)
    done = next(n for n in p["nodes"] if n["id"] == first)
    done["status"] = "complete"
    done.pop("claim")
    save(repo, p, "chore: the first build node merged, no head recorded (fixture)")
    unknown = refusal(lambda: take(repo, second, run_id="run-d"))
    assert str(unknown) == (
        f"{second} cannot be claimed: {first}'s PR has no merged head recorded (merge_request records it), so "
        f"{first}'s work cannot be found"
    )
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == first)["pr"] = {"number": 9, "head": head(repo)}
    save(repo, p, "chore: a head not on the phase branch (fixture)")
    apart = refusal(lambda: take(repo, second, run_id="run-d"))
    assert str(apart) == (
        f"{second} cannot be claimed: {first}'s PR ({first}) is not merged into {BRANCH}--p5-build; merge it first "
        "(merge_request)"
    )


def test_a_cross_phase_merge_recorded_but_not_on_the_change_branch_is_refused(extended: Callable[..., Path]) -> None:
    repo = extended()
    merge_the_tests_into_their_phase(repo)
    build = builds_of(repo)[0]
    parent = next(d for d in node(repo, build)["dependsOn"] if node(repo, d)["phase"] == "4")
    # p4 recorded as merged at a commit that no branch has
    nowhere = git(repo, "commit-tree", "-p", head(repo), "-m", "a commit nowhere (fixture)", "HEAD^{tree}")
    p = plan(repo)
    p["phases"][1] = {**p["phases"][1], "status": "merged", "pr": {"number": 7, "head": nowhere}}
    save(repo, p, "chore: p4 recorded merged, never merged (fixture)")
    err = refusal(lambda: take(repo, build, run_id="run-c"))
    assert str(err) == (
        f"{build} cannot be claimed: {BRANCH}--p4-tests ({parent}) is recorded as merged but its head is not on "
        f"{BRANCH}"
    )


def test_reads_only_the_exact_branch_on_origin_a_ref_ending_in_the_same_path_is_no_phase_branch(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    origin = origin_of(repo)
    (a, _) = writers_of_phase4(repo)
    phase = f"{BRANCH}--p4-tests"
    git(repo, "push", "-q", "origin", f"{head(repo, 'HEAD~1')}:refs/heads/x/refs/heads/{phase}")
    now = head(repo)
    take(repo, a, run_id="run-a")
    assert on_origin(origin, phase) == now
    assert on_origin(origin, f"{BRANCH}--{a}") == now


def test_a_plan_without_branching_keeps_the_earlier_model_no_branches(extended: Callable[..., Path]) -> None:
    repo = extended(earlier=True)
    (a, _) = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    assert branches(origin_of(repo)) == sorted(["develop", "harness-state", "main", BRANCH])
    assert "branch" not in node(repo, a)
    assert "phases" not in plan(repo)


def test_without_a_remote_the_branches_are_cut_locally(extended: Callable[..., Path]) -> None:
    repo = extended(remote=False)
    (a, _) = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    assert head(repo, f"refs/heads/{BRANCH}--p4-tests") == head(repo, f"refs/heads/{BRANCH}--{a}")
    assert node(repo, a)["branch"] == f"{BRANCH}--{a}"


def test_a_recorded_phase_branch_gone_from_origin_is_refused_never_cut_again(extended: Callable[..., Path]) -> None:
    repo = extended()
    origin = origin_of(repo)
    a, b = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    git(origin, "update-ref", "-d", f"refs/heads/{BRANCH}--p4-tests")
    err = refusal(lambda: take(repo, b, run_id="run-b"))
    assert str(err).startswith(f"{BRANCH}--p4-tests is recorded in the plan but not on origin: push it back")
    assert on_origin(origin, f"{BRANCH}--{b}") == ""


# branches.test.ts:1238 dropped (owner, 2026-12-18; D-01): a copilot-cloud claim is cut a node branch like any other
def test_a_copilot_cloud_claim_gets_its_node_branch_like_any_other(extended: Callable[..., Path]) -> None:
    repo = extended()
    (a, _) = writers_of_phase4(repo)
    take(repo, a, run_id="run-a", executor="copilot-cloud")
    assert on_origin(origin_of(repo), f"{BRANCH}--{a}") != ""
    assert node(repo, a)["branch"] == f"{BRANCH}--{a}"


def test_a_node_waits_when_a_human_gate_parents_writer_parents_phase_has_not_merged(
    extended: Callable[..., Path],
) -> None:
    """Carried D-51 (5): a migration's cutover after the parallel-run approval."""
    repo = extended()
    p = plan(repo)
    p["nodes"] += [
        {
            "id": "N90-run-plan", "kind": "agent", "agent": "characterisation-tester", "phase": "6", "inputs": [],
            "outputs": ["docs/migration/plan.md"], "dependsOn": ["N04-spec-freeze"], "gates": ["critic-verdict"],
            "executor": "any", "isolation": "worktree", "status": "complete",
        },
        {
            "id": "N91-approval", "kind": "human-gate", "phase": "6", "inputs": [], "outputs": [],
            "approvers": ["@sme"], "dependsOn": ["N90-run-plan"], "gates": ["parallel-run-approval"],
            "status": "complete",
        },
        {
            "id": "N92-cutover", "kind": "agent", "agent": "validator", "phase": "7", "inputs": [],
            "outputs": [f"{CHG}/evidence/x/"], "dependsOn": ["N91-approval"], "gates": ["critic-verdict"],
            "executor": "any", "isolation": "none", "status": "pending",
        },
    ]  # fmt: skip
    p["phases"].append({"phase": "6", "branch": f"{BRANCH}--p6-verify", "status": "pr-open", "pr": {"number": 9}})
    save(repo, p, "chore: a migration's cutover (fixture)")
    assert "N92-cutover" not in plan_next(repo).nodes
    q = plan(repo)
    q["phases"][-1]["status"] = "merged"
    q["phases"][-1]["pr"]["head"] = head(repo)
    save(repo, q, "chore: p6 merged (fixture)")
    assert "N92-cutover" in plan_next(repo).nodes


def test_a_phase_without_a_phase_branch_is_refused_naming_the_fix() -> None:
    with pytest.raises(RefusedError, match=r"phase 7 has no phase branch \(phases 0, 7 and B4 have none\)"):
        phase_branch_name({"branch": BRANCH}, "7")
    assert phase_branch_name({"branch": BRANCH}, "B6", "-r2") == f"{BRANCH}--pB6-migration-plan-r2"


# --- awaiting-merge --------------------------------------------------------------------------------------------------


def requirements_claimed(three: Callable[..., Path], where: Path) -> tuple[Path, Path]:
    """Phase 0 done and N02 (requirements, phase 1) claimed; its run committed its output with its Harness-Node line on
    its node branch and pushed it (a clone stands in for the run's own git directory, M07)."""
    repo = three()
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N01-clarify")["status"] = "complete"
    save(repo, p, "chore: phase 0 done (fixture)")
    take(repo, "N02-requirements", run_id="r-1")
    run = clone_of(repo, where)
    git(run, "switch", "-q", f"{BRANCH}--N02-requirements")
    put(run, f"{SPEC}/requirements.md", "# Requirements\n\n## REQ-X-001 X\n- AC-1: works\n")
    git(run, "add", "-A")
    git(run, "commit", "-q", "-m", "docs: the requirements\n\nHarness-Node: N02-requirements")
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    return repo, run


def reviewed(repo: Path, commit_: str) -> None:
    """The critic's passing review of the node branch's head, recorded on the change branch (its file as gate record
    writes it; gate record on node PRs is test_gate_levels.py's)."""
    put_verdict(
        repo,
        "N02-requirements",
        "critic-verdict",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": "c-1"},
        },
        authors=[AUTHOR],
        reviewedCommit=commit_,
    )
    commit(repo, "chore(harness): N02-requirements critic-verdict (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)


def test_a_writer_node_the_worker_ended_completes_to_awaiting_merge_and_leaves_its_run_succeeded(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    """M06's exit path (owner 2026-12-23): the worker ends the writer's run succeeded and the node awaits its gates;
    plan complete then takes it to awaiting-merge without ending the run again."""
    from sdlc_state.node_run import RunEnd, end_agent_run

    repo, run = requirements_claimed(three, tmp_path / "run")
    end_agent_run(
        repo, "N02-requirements", "r-1", RunEnd("succeeded", "awaiting-gates", spend_usd=0.1), catalogue=CATALOGUE
    )
    ended = json.loads(read(repo, f"{CHG}/runs/r-1.json"))
    assert ended["status"] == "succeeded"
    reviewed(repo, head(run))
    assert complete(repo, "N02-requirements", catalogue=CATALOGUE)["status"] == "awaiting-merge"
    assert json.loads(read(repo, f"{CHG}/runs/r-1.json")) == ended
    assert shown(repo) == [PLAN]


def test_a_writer_node_whose_gates_pass_awaits_its_prs_merge_holding_no_lease_and_its_dependants_wait(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    repo, run = requirements_claimed(three, tmp_path / "run")
    reviewed(repo, head(run))
    done = complete(repo, "N02-requirements", catalogue=CATALOGUE)
    assert done["status"] == "awaiting-merge"
    n = node(repo, "N02-requirements")
    assert (n["status"], n["attempts"], "claim" in n, n["executor"]) == ("awaiting-merge", 0, False, "claude-code")
    assert git(repo, "log", "-1", "--format=%s") == (
        "chore(harness): N02-requirements gates passed, awaiting its PR's merge"
    )
    # its outputs are on its node branch: the completion commits the plan and its run's record only
    assert shown(repo) == [PLAN, f"{CHG}/runs/r-1.json"]
    assert json.loads(read(repo, f"{CHG}/runs/r-1.json"))["status"] == "succeeded"
    assert not (repo / f"{SPEC}/requirements.md").exists()
    assert "N03-spec" not in plan_next(repo).nodes
    assert plan_status(repo).counts["awaiting-merge"] == 1


def test_complete_refuses_a_node_branch_commit_with_no_harness_node_line_naming_it(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    repo, run = requirements_claimed(three, tmp_path / "run")
    put(run, "README.md", "# no trailer\n")
    git(run, "add", "README.md")
    git(run, "commit", "-q", "-m", "docs: no trailer")
    bad = git(run, "rev-parse", "--short=7", "HEAD")
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    reviewed(repo, head(run))
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert str(err) == (
        f'N02-requirements: commit {bad} ("docs: no trailer") has no Harness-Node line and changes README.md: it stays '
        "on the pushed node branch, and merge_request refuses the node's PR for it too (every commit of a node branch "
        "carries the line): report it to a person; an agent never rewrites a pushed branch"
    )
    assert node(repo, "N02-requirements")["status"] == "running"


def test_complete_reads_the_node_branch_a_review_of_an_earlier_head_does_not_cover_later_outputs(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    repo, run = requirements_claimed(three, tmp_path / "run")
    reviewed(repo, head(run))
    put(run, f"{SPEC}/requirements.md", "# Requirements\n\nchanged after the review\n")
    git(run, "commit", "-q", "-am", "docs: after the review\n\nHarness-Node: N02-requirements")
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert "critic-verdict: the node's outputs changed after the review" in str(err)
    assert node(repo, "N02-requirements")["status"] == "running"


def test_complete_refuses_a_writer_node_whose_node_branch_is_not_on_origin(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    repo, run = requirements_claimed(three, tmp_path / "run")
    reviewed(repo, head(run))
    git(origin_of(repo), "update-ref", "-d", f"refs/heads/{BRANCH}--N02-requirements")
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert str(err) == (
        f"N02-requirements's node branch {BRANCH}--N02-requirements is not on origin: its run commits and pushes its "
        "outputs there, then complete it"
    )
    assert node(repo, "N02-requirements")["status"] == "running"


# --- one state writer at a time per checkout -------------------------------------------------------------------------


def test_plan_writes_racing_in_one_checkout_all_land(extended: Callable[..., Path]) -> None:
    repo = extended()
    a, b = writers_of_phase4(repo)
    errors: list[BaseException] = []

    def run(node_id: str, run_id: str) -> None:
        try:
            take(repo, node_id, run_id=run_id)
        except BaseException as err:
            errors.append(err)

    threads = [threading.Thread(target=run, args=args) for args in ((a, "run-a"), (b, "run-b"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert node(repo, a)["status"] == node(repo, b)["status"] == "running"


def dead_pid() -> int:
    """The pid of a process that has ended."""
    child = subprocess.Popen([sys.executable, "-c", "0"])
    child.wait()
    return child.pid


def test_a_stale_write_lock_its_pid_gone_is_taken_over_by_one_writer(three: Callable[..., Path]) -> None:
    repo = three(remote=False)
    lock = repo / ".git/harness-state-write.lock"
    put(repo, ".git/harness-state-write.lock/owner", f"{dead_pid()}\n")
    ran: list[int] = []
    threads = [threading.Thread(target=with_write_lock, args=(repo, lambda: ran.append(1))) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert ran == [1, 1]
    assert not lock.exists()


def test_a_live_write_lock_of_another_process_is_waited_for_then_refused_naming_it(three: Callable[..., Path]) -> None:
    repo = three(remote=False)
    lock = repo / ".git/harness-state-write.lock"
    put(repo, ".git/harness-state-write.lock/owner", f"{os.getppid()}\n")
    with pytest.raises(RefusedError) as err:
        with_write_lock(repo, lambda: None, wait_seconds=0.2)
    assert str(err.value) == (
        f"another sdlc command is writing this change's state ({lock}, pid {os.getppid()}): wait for it, or remove the "
        "lock when no sdlc command runs"
    )
    assert lock.exists()


# --- plan md and plan abandon ----------------------------------------------------------------------------------------


def test_plan_md_never_rewrites_a_claimed_nodes_plan_file_on_the_change_branch(extended: Callable[..., Path]) -> None:
    repo = extended()
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")  # committed by the state library (PR 7c)
    assert git(repo, "status", "--porcelain") == ""
    b, c = builds_of(repo)
    p = plan(repo)
    for n in p["nodes"]:
        if n["phase"] == "4":
            n["status"] = "complete"
    claimed = next(n for n in p["nodes"] if n["id"] == b)
    claimed.update(
        status="running",
        branch=f"{BRANCH}--{b}",
        claim={"runId": "r", "executor": "claude-code", "leaseUntil": "2099-01-01T00:00:00.000Z"},
    )
    put(repo, PLAN, json.dumps(p, indent=2) + "\n")
    # both plan files gone from the change branch: plan md writes the unclaimed node's again, never the claimed one's
    git(repo, "rm", "-q", f"{SPEC}/plan/{b}.md", f"{SPEC}/plan/{c}.md")
    commit(repo, "chore: a claimed build node (fixture)")
    written = plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-2")
    assert not (repo / f"{SPEC}/plan/{b}.md").exists()
    assert (repo / f"{SPEC}/plan/{c}.md").exists()
    assert written.written == [f"{SPEC}/plan/{c}.md"]


def test_abandon_lists_the_phase_and_node_branches_left_for_a_person(extended: Callable[..., Path]) -> None:
    repo = extended()
    a, _ = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    p = plan(repo)
    p["nodes"] = [{**n, "status": "pending"} if n["id"] == a else n for n in p["nodes"]]
    next(n for n in p["nodes"] if n["id"] == a).pop("claim")
    save(repo, p, "chore: the run gave its node back (fixture)")
    done = abandon(repo, "the wrong vehicle", github=FakeGitHub(), catalogue=CATALOGUE)
    for b in (f"{BRANCH}--p4-tests", f"{BRANCH}--{a}"):
        assert f"the branch {b} on origin: git push origin --delete {b}" in done.left


# --- review round 1 (critic F-1 to F-7) ------------------------------------------------------------------------------


def test_a_build_nodes_window_is_its_node_branchs_own_commits_its_plan_file_read_there(
    three: Callable[..., Path],
) -> None:
    # pr-levels-edges.test.ts:536 (read in a checkout at the node branch's head)
    repo = three(remote=False)
    file = f"{SPEC}/plan/N09-build.md"
    filled = (
        "# N09-build\n\n## Files\n- `src/a.ts`\n\n## Order\nx\n\n## Risks\nx\n\n## Proof\nx\n\n## Departures\nnone\n"
    )
    git(repo, "switch", "-q", "-c", "phase")
    fork = head(repo)

    def node_branch(name: str, *commits: tuple[str, str, str]) -> list[str]:
        git(repo, "switch", "-q", "-c", name, fork)
        for path, text, subject in commits:
            put(repo, path, text)
            git(repo, "add", "-A")
            git(repo, *IDENTITY, "commit", "-q", "-m", f"{subject}\n\nHarness-Node: N09-build")
        return build_node_problems(repo, "CHG-0001", "N09-build", "develop", ["N09-build"], not_=[fork])

    code, doc = ("src/a.ts", "export {};\n", "feat: code first"), (file, filled, "docs: the plan")
    assert re.search(
        r"first code commit [0-9a-f]{7} precedes the commit that filled its plan file",
        "; ".join(node_branch("a", code, doc)),
    )
    assert node_branch("b", doc, code) == []


def test_a_red_commit_is_read_on_the_node_branch(three: Callable[..., Path], tmp_path: Path) -> None:
    # pr-levels-edges.test.ts:413 (its gate verify --node half is PR 8's, with merge_request)
    repo, run = requirements_claimed(three, tmp_path / "run")
    node_head = head(run)
    git(repo, "fetch", "-q", "origin", f"{BRANCH}--N02-requirements")
    a = active_plan(repo)

    def red(commit_: str) -> list[str]:
        v = {"node": "N02-requirements", "gate": "tests-red-first", "reviewedCommit": commit_}
        return attestation_problems(a, v, catalogue=CATALOGUE, head=node_head)

    assert f"N02-requirements.tests-red-first: red commit {head(repo)[:7]} is not in the node branch" in red(head(repo))
    assert not any("is not in" in p for p in red(node_head))


def test_writers_taking_over_a_stale_lock_never_overlap(three: Callable[..., Path]) -> None:
    repo = three(remote=False)
    put(repo, ".git/harness-state-write.lock/owner", f"{dead_pid()}\n")
    guard = threading.Lock()
    active, most = [0], [0]

    def work() -> None:
        with guard:
            active[0] += 1
            most[0] = max(most[0], active[0])
        time.sleep(0.05)
        with guard:
            active[0] -= 1

    threads = [threading.Thread(target=with_write_lock, args=(repo, work)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert most == [1]


def test_the_write_lock_is_re_entrant_within_one_writer(three: Callable[..., Path]) -> None:
    repo = three(remote=False)
    assert with_write_lock(repo, lambda: with_write_lock(repo, lambda: 7, wait_seconds=0.1)) == 7
    assert not (repo / ".git/harness-state-write.lock").exists()


@pytest.mark.parametrize("owner", ["", "99999999999999999999999\n"])
def test_a_lock_with_no_readable_pid_is_waited_for_then_taken_over_once_it_is_old(
    three: Callable[..., Path], owner: str
) -> None:
    repo = three(remote=False)
    lock = repo / ".git/harness-state-write.lock"
    put(repo, ".git/harness-state-write.lock/owner", owner)
    with pytest.raises(RefusedError, match=r"pid unknown\): wait for it"):
        with_write_lock(repo, lambda: None, wait_seconds=0.2)
    old = time.time() - 10
    os.utime(lock, (old, old))
    assert with_write_lock(repo, lambda: 1, wait_seconds=0.2) == 1
    assert not lock.exists()


def test_a_lock_held_by_another_users_live_process_is_not_stale(three: Callable[..., Path]) -> None:
    repo = three(remote=False)
    put(repo, ".git/harness-state-write.lock/owner", "1\n")  # init: signalling it is refused, but it lives
    with pytest.raises(RefusedError, match=r"pid 1\): wait for it"):
        with_write_lock(repo, lambda: None, wait_seconds=0.2)


def test_a_recorded_node_branch_gone_from_origin_is_refused_never_cut_again(extended: Callable[..., Path]) -> None:
    repo = extended()
    a, _ = writers_of_phase4(repo)
    take(repo, a, run_id="run-a")
    git(origin_of(repo), "update-ref", "-d", f"refs/heads/{BRANCH}--{a}")
    err = refusal(lambda: take(repo, a, run_id="run-a"))
    assert str(err).startswith(f"{BRANCH}--{a} is recorded in the plan but not on origin: push it back")
    assert on_origin(origin_of(repo), f"{BRANCH}--{a}") == ""


def test_a_push_origin_refuses_for_another_reason_is_raised_and_the_claim_writes_nothing(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    origin = origin_of(repo)
    # a ref under the phase branch's name as a folder: origin refuses the branch itself (no lost race)
    git(origin, "update-ref", f"refs/heads/{BRANCH}--p4-tests/x", head(repo))
    a, _ = writers_of_phase4(repo)
    before = plan(repo)
    with pytest.raises(GitError):
        take(repo, a, run_id="run-a")
    assert plan(repo) == before
    assert on_origin(origin, f"{BRANCH}--{a}") == ""


def test_a_name_git_would_not_take_as_a_branch_is_refused() -> None:
    with pytest.raises(RefusedError, match="is not a valid branch name"):
        check_branch(Path.cwd(), f"{BRANCH}..x")
    with pytest.raises(RefusedError, match="is not a valid branch name"):
        check_branch(Path.cwd(), "-x")


def test_node_checkout_refuses_a_three_level_writer_node_with_no_node_branch_recorded(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    p = plan(repo)
    writer = next(n for n in p["nodes"] if n["id"] == writers_of_phase4(repo)[0])
    with pytest.raises(RefusedError, match="has no node branch recorded"), node_checkout(repo, p, writer):
        pass


def test_a_claim_that_lost_the_phase_cut_is_told_to_merge_when_the_winners_cut_is_behind(
    extended: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Critic F-5: the cut another claim pushed first, from a head before p4 merged, is the node's fork."""
    repo = extended()
    old, p4, p5 = p5_cut_before_p4_merged(repo, recorded=False)
    real = branching.tip_of
    hidden = [p5]  # this claim's first look sees no p5-build: the other claim pushes it just after

    def tip_of(root: Path | str, branch: str, remote: bool) -> str:
        if branch in hidden:
            hidden.remove(branch)
            return ""
        return real(root, branch, remote)

    monkeypatch.setattr(branching, "tip_of", tip_of)
    build = builds_of(repo)[0]
    notes: list[str] = []
    take(repo, build, run_id="run-c", notes=notes)
    assert on_origin(origin_of(repo), f"{BRANCH}--{build}") == old
    assert notes == [
        f"{p5} was cut before {p4} merged: {build}'s agent first merges {BRANCH} into {BRANCH}--{build}, so its PR "
        "brings that merge"
    ]


def test_complete_reads_a_build_nodes_window_on_its_node_branch_code_before_its_plan_is_refused(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    """Critic F-1, validator M3: a three-level build node's window is its node branch's own commits, read through plan
    complete; its fork from p5-build stands for the claim commit."""
    repo = extended()
    merge_the_tests_into_their_phase(repo)
    merge_phase(repo, 1, 7)
    build = builds_of(repo)[0]
    take(repo, build, run_id="run-c")
    run = clone_of(repo, tmp_path / "run")
    git(run, "switch", "-q", f"{BRANCH}--{build}")
    path = f"{SPEC}/plan/{build}.md"
    text = read(run, path)
    front = text[: text.index("\n---\n") + 5]
    body = (
        f"{front}\n# {build}\n\n## Files\n- `api/src/main/java/A.java`\n\n## Order\nx\n\n## Risks\nx\n\n## Proof\nx\n"
    )
    for file, content, subject in (
        ("api/src/main/java/A.java", "class A {}\n", "feat: code first"),
        (path, f"{body}\n## Departures\nnone\n", "docs: the plan after"),
    ):
        put(run, file, content)
        git(run, "add", "-A")
        git(run, "commit", "-q", "-m", f"{subject}\n\nHarness-Node: {build}")
    git(run, "push", "-q", "origin", f"{BRANCH}--{build}")
    err = refusal(lambda: complete(repo, build, catalogue=CATALOGUE))
    assert re.search(
        rf"{build}: first code commit [0-9a-f]{{7}} precedes the commit that filled its plan file", str(err)
    )
    assert node(repo, build)["status"] == "running"


def test_claim_and_node_checkout_run_none_of_the_checkouts_hooks_or_its_fsmonitor(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:1292's claim half (validator M1); its reopen half is test_reopen_runs_none_of_the_checkouts_hooks
    repo = three()
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N01-clarify")["status"] = "complete"
    save(repo, p, "chore: phase 0 done (fixture)")
    hooks, marker = tmp_path / "hooks", tmp_path / "ran"
    hooks.mkdir()
    for name in ("reference-transaction", "pre-push", "post-checkout", "fsmonitor"):
        (hooks / name).write_text(f'#!/bin/sh\necho {name} >> "{marker}"\n')
        (hooks / name).chmod(0o755)
    git(repo, "config", "core.hooksPath", str(hooks))
    git(repo, "config", "core.fsmonitor", str(hooks / "fsmonitor"))
    take(repo, "N02-requirements", run_id="r-1")
    with node_checkout(repo, plan(repo), node(repo, "N02-requirements")) as on:
        assert on is not None and (on.path / PLAN).is_file()
    assert not marker.exists()
    assert node(repo, "N02-requirements")["branch"] == f"{BRANCH}--N02-requirements"
    git(repo, "update-ref", "refs/heads/control", "HEAD")  # positive control: plain git runs the planted hook
    assert marker.exists()


# --- PR 7b: plan reopen in a three-level change ----------------------------------------------------------------------


def awaiting_requirements(three: Callable[..., Path], where: Path) -> tuple[Path, Path]:
    """Upstream's `awaitingRequirements`: N02 (requirements) committed and pushed on its node branch, reviewed and
    completed, so it awaits its PR's merge."""
    repo, run = requirements_claimed(three, where)
    reviewed(repo, head(run))
    complete(repo, "N02-requirements", catalogue=CATALOGUE)
    return repo, run


def a_tests_node_merged(repo: Path, where: Path, *, merged: bool) -> tuple[str, str, str, str]:
    """Upstream's `testsMerged`: a tests node's PR merged into p4-tests and, with `merged`, p4-tests into the change
    branch, by hand (merge_request, PR 8). Returns the node, the phase branch, its tip and the node's first gate."""
    a = writers_of_phase4(repo)[0]
    take(repo, a, run_id="run-a")
    run = clone_of(repo, where / "run")
    git(run, "switch", "-q", f"{BRANCH}--{a}")
    put(run, "api/src/test/ATest.java", "class ATest {}\n")
    git(run, "add", "-A")
    git(run, "commit", "-q", "-m", f"test: a\n\nHarness-Node: {a}")
    git(run, "push", "-q", "origin", f"{BRANCH}--{a}")
    node_head = head(run)
    release(repo, a, "run-a", catalogue=CATALOGUE)  # its run gives its lease back (merge_request completes it, PR 8)
    p4 = f"{BRANCH}--p4-tests"
    side = clone_of(repo, where / "side")
    git(side, "switch", "-q", p4)
    git(side, "merge", "-q", "--no-ff", "-m", "Merge pull request #5", f"origin/{BRANCH}--{a}")
    git(side, "push", "-q", "origin", p4)
    p4head = head(side)
    p = plan(repo)
    n = next(x for x in p["nodes"] if x["id"] == a)
    n["status"] = "complete"
    n.pop("claim", None)
    n["pr"] = {"number": 5, "head": node_head}
    gate = n["gates"][0]
    put(repo, f"{CHG}/verdicts/{a}.{gate}.json", "{}\n")
    entry = next(x for x in p["phases"] if x["phase"] == "4")
    if merged:
        git(repo, "fetch", "-q", "origin", p4)
        git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge pull request #6", "FETCH_HEAD")
        entry.update(status="merged", pr={"number": 6, "head": p4head})
    else:
        entry.update(status="pr-open", pr={"number": 6})
    save(repo, p, "chore(harness): node and phase PRs merged (fixture)")
    return a, p4, p4head, gate


def runs_of(repo: Path) -> list[str]:
    return sorted(f.name for f in (repo / CHG / "runs").glob("*.json"))


def run_record(repo: Path, run: str) -> Any:
    return json.loads(read(repo, f"{CHG}/runs/{run}.json"))


def test_an_awaiting_merge_node_goes_back_to_running_on_its_own_branch_attempts_kept(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:801 (that the orchestrator runs it, not a person, is the CLI's, PR 8)
    repo, _ = awaiting_requirements(three, tmp_path / "run")
    r = reopen(repo, "N02-requirements", catalogue=CATALOGUE, run_id="r-2")
    n = node(repo, "N02-requirements")
    assert (n["status"], n["attempts"], n["branch"], n["claim"]["runId"]) == (
        "running",
        0,
        f"{BRANCH}--N02-requirements",
        "r-2",
    )
    # its verdicts stay: its gates are reviewed again (round 2, delta)
    assert r.superseded == []
    assert (repo / f"{CHG}/verdicts/N02-requirements.critic-verdict.json").is_file()
    assert (
        git(repo, "log", "-1", "--format=%s")
        == f"chore(harness): reopen N02-requirements on {BRANCH}--N02-requirements"
    )
    # its run starts, at the attempt the node is on: no attempt is spent (SH-02 §6)
    assert (run_record(repo, "r-2")["status"], run_record(repo, "r-2")["attempt"]) == ("running", 1)
    assert f"{CHG}/runs/r-2.json" in shown(repo)
    with pytest.raises(RefusedError, match="N02-requirements is running"):
        reopen(repo, "N02-requirements", catalogue=CATALOGUE)


def test_a_node_whose_pr_merged_works_on_r2_node_and_phase_branches_cut_from_the_change_branchs_head(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:875 (its worktree half is the worker's, M07)
    repo = extended()
    a, p4, _, gate = a_tests_node_merged(repo, tmp_path, merged=True)
    start, origin = head(repo), origin_of(repo)
    r = reopen(repo, a, catalogue=CATALOGUE, run_id="run-a2")
    assert on_origin(origin, f"{p4}-r2") == start
    assert on_origin(origin, f"{BRANCH}--{a}-r2") == start
    n = node(repo, a)
    assert (n["status"], n["branch"], n["claim"]["runId"], "pr" in n) == (
        "running",
        f"{BRANCH}--{a}-r2",
        "run-a2",
        False,
    )
    # the merged node PR stays on record, never deleted (Q2): the branching check reads it
    assert len(n["history"]) == 1
    assert n["history"][0]["branch"] == f"{BRANCH}--{a}"
    assert n["history"][0]["pr"]["number"] == 5 and re.fullmatch(r"[0-9a-f]{40}", n["history"][0]["pr"]["head"])
    assert [(x["branch"], x["status"]) for x in plan(repo)["phases"] if x["phase"] == "4"] == [
        (p4, "merged"),
        (f"{p4}-r2", "open"),
    ]
    # its verdicts are archived as superseded, never deleted
    archived = f"{CHG}/verdicts/history/{a}.{gate}.superseded-1.json"
    assert not (repo / f"{CHG}/verdicts/{a}.{gate}.json").exists()
    assert (repo / archived).is_file() and r.superseded == [archived]
    moved = git(repo, "show", "--no-renames", "--name-only", "--format=", "HEAD").split("\n")
    assert {archived, f"{CHG}/verdicts/{a}.{gate}.json", f"{CHG}/runs/run-a2.json"} <= set(moved)
    assert run_record(repo, "run-a2")["status"] == "running"


@pytest.mark.parametrize(
    "cut", [{"status": "pr-open", "pr": {"number": 6}}, {"status": "open"}], ids=["its-pr-open", "no-pr-yet"]
)
def test_conflict_cuts_the_r2_node_branch_from_the_nodes_original_phase_branch_while_it_is_not_merged(
    extended: Callable[..., Path], tmp_path: Path, cut: dict[str, Any]
) -> None:
    # branches.test.ts:913; delivery-levels.test.ts:124's reopen half (D-57: a cut not merged with no PR yet; its
    # delivery node's half is M10's)
    repo = extended()
    a, p4, p4head, gate = a_tests_node_merged(repo, tmp_path, merged=False)
    if "pr" not in cut:
        p = plan(repo)
        entry = next(x for x in p["phases"] if x["phase"] == "4")
        entry["status"] = "open"
        entry.pop("pr")
        save(repo, p, "chore: p4-tests has no PR yet (fixture)")
    origin = origin_of(repo)
    reopen(repo, a, "api image does not build", catalogue=CATALOGUE, conflict=True, run_id="run-a2")
    assert on_origin(origin, f"{BRANCH}--{a}-r2") == p4head
    assert on_origin(origin, f"{p4}-r2") == ""
    n = node(repo, a)
    assert (n["status"], n["branch"]) == ("running", f"{BRANCH}--{a}-r2")
    assert [h["branch"] for h in n["history"]] == [f"{BRANCH}--{a}"]
    assert [x for x in plan(repo)["phases"] if x["phase"] == "4"] == [{"phase": "4", "branch": p4, **cut}]
    assert git(repo, "log", "-1", "--format=%s") == (
        f"chore(harness): reopen {a} on {BRANCH}--{a}-r2: api image does not build"
    )
    assert (repo / f"{CHG}/verdicts/history/{a}.{gate}.superseded-1.json").is_file()
    assert run_record(repo, "run-a2")["status"] == "running"


def test_a_plain_reopen_is_refused_while_the_nodes_phase_pr_is_open_naming_conflict(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:931 (Q3); a refused reopen pushes, archives and records nothing
    repo = extended()
    a, p4, _, gate = a_tests_node_merged(repo, tmp_path, merged=False)
    before, runs = head(repo), runs_of(repo)
    with pytest.raises(
        RefusedError, match=rf"phase has a cut not merged yet \({re.escape(p4)}\): reopen {a} with --conflict"
    ):
        reopen(repo, a, catalogue=CATALOGUE)
    assert (head(repo), runs_of(repo)) == (before, runs)
    assert on_origin(origin_of(repo), f"{BRANCH}--{a}-r2") == ""
    assert (repo / f"{CHG}/verdicts/{a}.{gate}.json").is_file()
    assert git(repo, "status", "--porcelain") == ""


def test_conflict_needs_the_nodes_merged_work_on_the_open_phase_branch(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:940
    repo = extended()
    a, p4, _, _ = a_tests_node_merged(repo, tmp_path, merged=False)
    p = plan(repo)
    next(x for x in p["nodes"] if x["id"] == a)["pr"]["head"] = head(repo)  # after the phase was cut, so not on it
    save(repo, p, "chore: a PR head not on the phase branch (fixture)")
    with pytest.raises(RefusedError, match=rf"{a}'s merged PR head is not on {re.escape(p4)}"):
        reopen(repo, a, catalogue=CATALOGUE, conflict=True)


def test_conflict_is_refused_once_the_phase_has_merged_and_a_pending_node_is_refused(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:952
    repo = extended()
    a, *_ = a_tests_node_merged(repo, tmp_path, merged=True)
    with pytest.raises(
        RefusedError, match="--conflict reopens a node on its phase branch while that phase's PR is open"
    ):
        reopen(repo, a, catalogue=CATALOGUE, conflict=True)
    pending = builds_of(repo)[0]
    with pytest.raises(RefusedError, match=f"{pending} is pending"):
        reopen(repo, pending, catalogue=CATALOGUE)


def test_a_complete_writer_node_whose_prs_merge_is_not_recorded_is_refused(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # upstream's reopenRefusal, with no upstream test: no merged PR's head, nothing to reopen on new branches
    repo, _ = awaiting_requirements(three, tmp_path / "run")
    p = plan(repo)
    next(x for x in p["nodes"] if x["id"] == "N02-requirements")["status"] = "complete"
    save(repo, p, "chore: completed without a recorded merge (fixture)")
    with pytest.raises(RefusedError, match="its PR's merge is not recorded"):
        reopen(repo, "N02-requirements", catalogue=CATALOGUE)


def test_refreeze_cuts_the_spec_nodes_s1_phase_and_node_branches_and_the_spec_node_stays_complete(
    extended: Callable[..., Path],
) -> None:
    # branches.test.ts:965 (its worktree half is the worker's, M07)
    repo = extended()
    start, origin = head(repo), origin_of(repo)
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    assert on_origin(origin, f"{BRANCH}--p2-spec-s1") == start
    assert on_origin(origin, f"{BRANCH}--N03-spec-s1") == start
    n = node(repo, "N03-spec")
    assert (n["status"], n["branch"], n["claim"]["runId"]) == ("complete", f"{BRANCH}--N03-spec-s1", "draft-1")
    assert plan(repo)["phases"][-1] == {"phase": "2", "branch": f"{BRANCH}--p2-spec-s1", "status": "open"}
    assert run_record(repo, "draft-1")["status"] == "running"
    with pytest.raises(RefusedError, match="--refreeze reopens the spec node N03-spec"):
        reopen(repo, "N02-requirements", catalogue=CATALOGUE, refreeze=True)
    # a phase 0-2 node under the freeze changes by a re-freeze, not a reopen
    with pytest.raises(RefusedError, match=r"under the spec freeze: .*--refreeze"):
        reopen(repo, "N02-requirements", catalogue=CATALOGUE)


def test_a_live_draft_run_refuses_another_a_released_or_lapsed_one_is_taken_again_on_the_same_s1_branches(
    extended: Callable[..., Path],
) -> None:
    # branches.test.ts:996 (Q1; its plan worktree turns are the worker's, M07): plan release clears a draft run
    repo = extended()
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    with pytest.raises(RefusedError, match=r"already holds a draft run \(draft-1"):
        reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-2")
    # released: the claim goes, the node stays complete and its run ends as released
    release(repo, "N03-spec", "draft-1", catalogue=CATALOGUE)
    n = node(repo, "N03-spec")
    assert (n["status"], n["branch"], "claim" in n) == ("complete", f"{BRANCH}--N03-spec-s1", False)
    assert run_record(repo, "draft-1")["status"] == "released"
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-2")
    assert (node(repo, "N03-spec")["branch"], node(repo, "N03-spec")["claim"]["runId"]) == (
        f"{BRANCH}--N03-spec-s1",
        "draft-2",
    )
    assert len([x for x in plan(repo)["phases"] if x["branch"].endswith("-s1")]) == 1
    # a lapsed draft claim is released the same way
    p = plan(repo)
    next(x for x in p["nodes"] if x["id"] == "N03-spec")["claim"]["leaseUntil"] = "2020-01-01T00:00:00.000Z"
    save(repo, p, "chore: the draft claim lapsed (fixture)")
    release(repo, "N03-spec", "draft-2", catalogue=CATALOGUE)
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-3")
    assert node(repo, "N03-spec")["claim"]["runId"] == "draft-3"


def test_a_lapsed_draft_claim_taken_over_by_refreeze_ends_its_run_as_expired(extended: Callable[..., Path]) -> None:
    # new (M04 PR 6's rule: every path that drops a claim ends its run); upstream overwrote the lapsed claim
    repo = extended()
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    p = plan(repo)
    next(x for x in p["nodes"] if x["id"] == "N03-spec")["claim"]["leaseUntil"] = "2020-01-01T00:00:00.000Z"
    save(repo, p, "chore: the draft claim lapsed (fixture)")
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-2")
    assert node(repo, "N03-spec")["claim"]["runId"] == "draft-2"
    assert (run_record(repo, "draft-1")["status"], run_record(repo, "draft-2")["status"]) == ("expired", "running")
    assert {f"{CHG}/runs/draft-1.json", f"{CHG}/runs/draft-2.json"} <= set(shown(repo))


def test_refreeze_moves_the_spec_nodes_merged_pr_to_its_history_once(extended: Callable[..., Path]) -> None:
    # new (SH-02's `history`: reopen appends the node's branch and PR before it moves it to an -s<n> branch)
    repo = extended()
    p = plan(repo)
    spec = next(x for x in p["nodes"] if x["id"] == "N03-spec")
    merged = head(repo)
    spec["branch"], spec["pr"] = f"{BRANCH}--N03-spec", {"number": 3, "head": merged}
    save(repo, p, "chore: the spec node's PR merged (fixture)")
    earlier = [{"branch": f"{BRANCH}--N03-spec", "pr": {"number": 3, "head": merged}}]
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    assert (node(repo, "N03-spec")["history"], "pr" in node(repo, "N03-spec")) == (earlier, False)
    release(repo, "N03-spec", "draft-1", catalogue=CATALOGUE)
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-2")  # joins -s1: nothing moves again
    assert node(repo, "N03-spec")["history"] == earlier


def test_an_open_refreeze_cut_makes_the_specs_dependants_of_another_phase_wait(extended: Callable[..., Path]) -> None:
    # new: upstream's phaseWaits reads every cut of the parent's phase, a re-freeze's -s<n> too
    repo = extended()
    p = plan(repo)
    p["phases"].insert(
        0, {"phase": "2", "branch": f"{BRANCH}--p2-spec", "status": "merged", "pr": {"number": 2, "head": head(repo)}}
    )
    design = next(x for x in p["nodes"] if x["phase"] == "3")
    design["status"] = "pending"  # as a re-freeze reopens it (carried DEV-180)
    save(repo, p, "chore: p2-spec merged, the design node pending (fixture)")
    assert design["id"] in plan_next(repo).nodes
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    assert design["id"] not in plan_next(repo).nodes


def test_refreeze_before_the_freeze_is_refused(three: Callable[..., Path]) -> None:
    # branches.test.ts:1038
    repo = three()
    with pytest.raises(RefusedError, match="not frozen yet"):
        reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True)


def test_reopening_a_three_level_change_marked_complete_opens_it_again(extended: Callable[..., Path]) -> None:
    # pr-levels.test.ts:345's reopen half (its merge half is merge_request's, PR 8)
    repo = extended()
    p = plan(repo)
    p["status"] = "complete"
    save(repo, p, "chore: the change PR marked ready (fixture)")
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="sa-2")
    assert plan(repo)["status"] == "active"


def test_a_node_that_is_no_writer_keeps_the_persons_form_with_a_reason(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # branches.test.ts:1045 (refused in an agent's run: the CLI's person-only check, PR 8)
    repo, _ = awaiting_requirements(three, tmp_path / "run")
    with pytest.raises(UsageError, match="--reason says why the node is reopened"):
        reopen(repo, "N01-clarify", catalogue=CATALOGUE)
    reopen(repo, "N01-clarify", "a follow-up question", catalogue=CATALOGUE)
    assert node(repo, "N01-clarify")["status"] == "pending"
    with pytest.raises(RefusedError, match="N01-clarify is not a writer node"):
        reopen(repo, "N01-clarify", "x", catalogue=CATALOGUE, conflict=True)


def test_a_plan_without_branching_still_needs_a_reason_and_refuses_conflict_and_refreeze(
    extended: Callable[..., Path],
) -> None:
    # branches.test.ts:1059
    repo = extended(earlier=True)
    with pytest.raises(UsageError, match="--reason says why the node is reopened"):
        reopen(repo, "N03-spec", catalogue=CATALOGUE)
    for conflict in (True, False):
        with pytest.raises(RefusedError, match="not a three-level change"):
            reopen(repo, "N03-spec", "x", catalogue=CATALOGUE, conflict=conflict, refreeze=not conflict)
    with pytest.raises(UsageError, match="--conflict or --refreeze"):
        reopen(repo, "N03-spec", "x", catalogue=CATALOGUE, conflict=True, refreeze=True)


def test_a_node_reopened_after_its_phase_merged_completes_again_from_its_r2_branch(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # new: complete reads the -r2 node branch's own commits (its window starts at the -r2 phase cut)
    repo, run = awaiting_requirements(three, tmp_path / "run")
    p1, mine = f"{BRANCH}--p1-requirements", f"{BRANCH}--N02-requirements"
    git(run, "switch", "-q", p1)
    git(run, "merge", "-q", "--no-ff", "-m", "Merge pull request #7", mine)
    git(run, "push", "-q", "origin", p1)
    p = plan(repo)
    n = next(x for x in p["nodes"] if x["id"] == "N02-requirements")
    n["status"], n["pr"] = "complete", {"number": 7, "head": head(run, mine)}
    save(repo, p, "chore(harness): N02's PR merged (fixture)")
    merge_phase(repo, 0, 8)
    reopen(repo, "N02-requirements", "the review asks for AC-2", catalogue=CATALOGUE, run_id="r-3")
    assert node(repo, "N02-requirements")["branch"] == f"{mine}-r2"
    git(run, "fetch", "-q", "origin")
    git(run, "switch", "-q", f"{mine}-r2")
    put(run, f"{SPEC}/requirements.md", "# Requirements\n\n## REQ-X-001 X\n- AC-1: works\n- AC-2: also\n")
    git(run, "add", "-A")
    git(run, "commit", "-q", "-m", "docs: AC-2\n\nHarness-Node: N02-requirements")
    git(run, "push", "-q", "origin", f"{mine}-r2")
    reviewed(repo, head(run))
    assert complete(repo, "N02-requirements", catalogue=CATALOGUE)["status"] == "awaiting-merge"
    assert run_record(repo, "r-3")["status"] == "succeeded"


def test_reopen_runs_none_of_the_checkouts_hooks(extended: Callable[..., Path], tmp_path: Path) -> None:
    # branches.test.ts:1292's reopen half (its --refreeze, and the after-merge cut too), with the 7a half's control
    repo = extended()
    a, *_ = a_tests_node_merged(repo, tmp_path, merged=True)
    hooks, marker = tmp_path / "hooks", tmp_path / "ran"
    hooks.mkdir()
    for name in ("pre-commit", "post-commit", "reference-transaction", "pre-push", "post-checkout", "fsmonitor"):
        (hooks / name).write_text(f'#!/bin/sh\necho {name} >> "{marker}"\n')
        (hooks / name).chmod(0o755)
    git(repo, "config", "core.hooksPath", str(hooks))
    git(repo, "config", "core.fsmonitor", str(hooks / "fsmonitor"))
    reopen(repo, a, catalogue=CATALOGUE, run_id="run-a2")
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    assert (node(repo, a)["branch"], node(repo, "N03-spec")["branch"]) == (
        f"{BRANCH}--{a}-r2",
        f"{BRANCH}--N03-spec-s1",
    )
    assert not marker.exists()
    git(repo, "update-ref", "refs/heads/control", "HEAD")  # positive control: plain git runs the planted hook
    assert marker.exists()


# --- PR 7b review round 1 --------------------------------------------------------------------------------------------


def test_abandon_is_refused_while_a_draft_run_holds_the_spec_node(extended: Callable[..., Path]) -> None:
    # critic F-1: a re-freeze's draft run is a live claim on a complete node, and abandon fails closed on it
    repo = extended()
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    with pytest.raises(RefusedError, match="N03-spec is running under draft-1"):
        abandon(repo, "the wrong vehicle", github=FakeGitHub(), catalogue=CATALOGUE)


def test_a_verdict_history_that_is_no_folder_refuses_the_reopen_before_anything_is_written(
    extended: Callable[..., Path], tmp_path: Path
) -> None:
    # critic F-2: the archive's folder is checked before the run's record is written or a branch is pushed
    repo = extended()
    a, _, _, gate = a_tests_node_merged(repo, tmp_path, merged=True)
    put(repo, f"{CHG}/verdicts/history", "not a folder\n")
    commit(repo, "chore: a file where the verdict history goes (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    before, runs = head(repo), runs_of(repo)
    with pytest.raises(RefusedError, match="verdicts/history is not a folder"):
        reopen(repo, a, catalogue=CATALOGUE, run_id="run-a2")
    assert (head(repo), runs_of(repo), git(repo, "status", "--porcelain")) == (before, runs, "")
    assert (repo / f"{CHG}/verdicts/{a}.{gate}.json").is_file()
    assert on_origin(origin_of(repo), f"{BRANCH}--{a}-r2") == ""
    earlier = extended(earlier=True)  # the person's form too
    design = ids(earlier, lambda x: x["phase"] == "3")[0]
    put(earlier, f"{CHG}/verdicts/history", "not a folder\n")
    commit(earlier, "chore: a file where the verdict history goes (fixture)")
    with pytest.raises(RefusedError, match="verdicts/history is not a folder"):
        reopen(earlier, design, "fix", catalogue=CATALOGUE)


def test_a_reopen_whose_plan_write_lost_a_race_reuses_its_cut_and_moves_nothing_twice(
    extended: Callable[..., Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # critic F-4 (as 7a's claim that lost its plan write): another writer's commit lands during the first attempt
    repo = extended()
    a, p4, _, gate = a_tests_node_merged(repo, tmp_path, merged=True)
    other = clone_of(repo, tmp_path / "other")
    git(other, "switch", "-q", BRANCH)
    real, cuts = branching.cut_for_reopen, count(1)

    def racing(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        if next(cuts) == 1:
            put(other, "notes.md", "another writer\n")
            commit(other, "docs: another writer (fixture)")
            git(other, "push", "-q", "origin", BRANCH)

    monkeypatch.setattr(plan_reopen, "cut_for_reopen", racing)
    reopen(repo, a, catalogue=CATALOGUE, run_id="run-a2")
    assert next(cuts) == 3  # cut twice: the plan write ran again
    n = node(repo, a)
    assert (n["branch"], len(n["history"])) == (f"{BRANCH}--{a}-r2", 1)
    assert [x["branch"] for x in plan(repo)["phases"] if x["phase"] == "4"] == [p4, f"{p4}-r2"]
    assert sorted(f.name for f in (repo / CHG / "verdicts/history").iterdir()) == [f"{a}.{gate}.superseded-1.json"]
    assert run_record(repo, "run-a2")["status"] == "running"
    assert (repo / "notes.md").is_file()  # on top of the other writer's commit
    # critic R2-1: the first attempt's moves and run record were put back, so the commit carries them, not the tree
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "ls-files", f"{CHG}/verdicts", f"{CHG}/runs/run-a2.json").split() == [
        f"{CHG}/runs/run-a2.json",
        f"{CHG}/verdicts/history/{a}.{gate}.superseded-1.json",
    ]


def test_three_level_reopen_refuses_conflict_on_an_awaiting_merge_node(
    three: Callable[..., Path], tmp_path: Path
) -> None:
    # validator V-4: upstream's reopenRefusal, untested upstream
    repo, _ = awaiting_requirements(three, tmp_path / "run")
    with pytest.raises(RefusedError, match="is awaiting-merge: reopen it without --conflict"):
        reopen(repo, "N02-requirements", catalogue=CATALOGUE, conflict=True)


def test_refreeze_refuses_a_spec_node_that_is_not_complete_and_a_draft_whose_s1_merged(
    extended: Callable[..., Path],
) -> None:
    # validator V-4: upstream's reopenRefusal and cutForReopen, untested upstream
    repo = extended()
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    release(repo, "N03-spec", "draft-1", catalogue=CATALOGUE)
    p = plan(repo)
    p["phases"][-1]["status"] = "merged"
    save(repo, p, "chore: p2-spec-s1 merged (fixture)")
    with pytest.raises(RefusedError, match=r"p2-spec-s1 has merged: run freeze with supersede"):
        reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-2")
    p = plan(repo)
    next(x for x in p["nodes"] if x["id"] == "N03-spec")["status"] = "pending"
    save(repo, p, "chore: the spec node pending (fixture)")
    with pytest.raises(RefusedError, match="N03-spec is pending: a re-freeze drafts a complete spec node's spec"):
        reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True)


def test_conflict_refuses_an_open_cut_gone_from_origin(extended: Callable[..., Path], tmp_path: Path) -> None:
    # validator V-4: the open phase branch is never cut again
    repo = extended()
    a, p4, _, _ = a_tests_node_merged(repo, tmp_path, merged=False)
    git(repo, "push", "-q", "origin", "--delete", p4)
    with pytest.raises(RefusedError, match=rf"{re.escape(p4)} is recorded in the plan but not on origin"):
        reopen(repo, a, catalogue=CATALOGUE, conflict=True)


# pr-levels-edges.test.ts:254: a node whose PR merged into a phase not yet merged reads complete, never reopened (its
# merge recorded as merge_request records it: the node's PR, head and review)
def test_a_node_merged_into_a_phase_not_yet_merged_is_not_read_as_reopened(extended: Callable[..., Path]) -> None:
    repo = extended()
    merge_the_tests_into_their_phase(repo)
    a, b = writers_of_phase4(repo)
    p = plan(repo)
    for number, n in enumerate((x for x in p["nodes"] if x["id"] in (a, b)), start=11):
        n["pr"] = {"number": number, "head": head(repo), "review": f"https://github.com/o/r/pull/{number}#r-1"}
    save(repo, p, "chore(harness): the tests nodes' PRs merged into p4-tests (fixture)")
    assert next(c for c in plan(repo)["phases"] if c["phase"] == "4")["status"] == "open"
    shown = {n["id"]: n for n in plan_status(repo).nodes}
    for node_id in (a, b):
        assert shown[node_id]["status"] == "complete"
        assert "reopened" not in shown[node_id]
