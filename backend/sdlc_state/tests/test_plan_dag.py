"""plan validate, next and status (REQ-ORC-003, REQ-ORC-004; carried SDD 02 §2, §3).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-dag.test.ts`, `plan-dag-edges.test.ts` and
`plan-dag-review.test.ts`: the cases of the active change, plan validate, next and status. Upstream sets node states
with `plan claim`, `plan extend` and `plan complete` (PR 3 of M04); here the case writes them into plan.json, as
upstream's own fixture edits do. `sdlc plan status` and `plan validate` print what these return in the last M04 PR
(D-51). `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, STATE, git, onboarded, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import UsageError
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import plan_next, plan_status, plan_validate

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
PLAN = ".harness/changes/CHG-0001/plan.json"
BRANCH = "feature/CHG-0001-statements"
FROZEN = "docs/specs/CHG-0001/spec-freeze.json"


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    yield


@pytest.fixture
def change(tmp_path: Path) -> Callable[[], Path]:
    """An onboarded repository with a bare origin and CHG-0001 "Statements" planned by @dev (upstream's `change`)."""

    def make() -> Path:
        repo, _ = onboarded(tmp_path / "scratch")
        plan_create(repo, PlanCreateOptions(title="Statements", requested_by="@dev"), catalogue=CATALOGUE)
        return repo

    return make


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def edit(repo: Path, change: Callable[[Any], object]) -> None:
    p = plan(repo)
    change(p)
    put(repo, PLAN, json.dumps(p, indent=2))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: edit the plan (fixture)")


def node(node_id: str, phase: str, after: str) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": "agent",
        "agent": "ux-designer",
        "phase": phase,
        "description": "fixture",
        "inputs": [],
        "outputs": [],
        "dependsOn": [after],
        "gates": [],
        "status": "pending",
    }


def frozen(*added: dict[str, Any]) -> Callable[[Any], None]:
    """Phases 0 to 2 complete and the spec frozen, as `plan complete` on the freeze node leaves them (PR 3, PR 4), and
    `added` appended, as `plan extend` adds the later phases (PR 3)."""

    def change(p: Any) -> None:
        for n in p["nodes"]:
            n["status"] = "complete"
        p["specFreeze"] = FROZEN
        p["nodes"].extend(added)

    return change


# --- plan-dag.test.ts: plan validate ----------------------------------------------------------------------------------


def test_validate_passes_on_a_created_plan_and_reports_rule_violations(change: Callable[[], Path]) -> None:
    repo = change()
    r = plan_validate(repo, catalogue=CATALOGUE)
    assert (r.ok, r.change_id, r.issues) == (True, "CHG-0001", [])
    edit(repo, lambda p: p["nodes"][1].update(gates=[]))
    r = plan_validate(repo, catalogue=CATALOGUE)
    assert not r.ok
    assert [i.rule for i in r.issues] == ["missing-gate"]


def test_finds_the_active_change_from_the_branch_or_from_change(change: Callable[[], Path], tmp_path: Path) -> None:
    repo = change()
    git(repo, "switch", "-q", "develop")
    with pytest.raises(UsageError, match=r"no active change on develop") as err:
        plan_status(repo)
    # the hint says what works: a change's plan is committed on its own branch (SDD 02 §2)
    assert re.search(
        r"switch to the change's feature branch \(git switch feature/<change>-…\), where its plan is committed",
        str(err.value),
    )
    # --change from develop: the plan is not in this checkout; harness-state's record names its branch
    with pytest.raises(
        UsageError,
        match=r"no plan for CHG-0001 in this checkout: its plan is committed on its branch; "
        r"git switch feature/CHG-0001-statements first",
    ):
        plan_status(repo, "CHG-0001")
    # a change harness-state does not know: no branch to name
    with pytest.raises(
        UsageError,
        match=r"no plan for CHG-0999 in this checkout: its plan is committed on its branch; "
        r"switch to that branch first",
    ):
        plan_status(repo, "CHG-0999")
    # harness-state's record is outsider-writable text: only a feature/ or bugfix/ branch name is printed
    wt = tmp_path / "state-wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt), f"refs/remotes/origin/{STATE}")
    for bad in ["feature/x;id", "main", "--force", "feature/../x", "feature/x y"]:
        record = json.loads(read(wt, "features/CHG-0001.json"))
        record["links"]["branch"] = bad
        put(wt, "features/CHG-0001.json", json.dumps(record))
        git(wt, *IDENTITY, "commit", "-q", "-am", "test: a hostile branch")
        git(repo, "update-ref", f"refs/remotes/origin/{STATE}", git(wt, "rev-parse", "HEAD"))
        with pytest.raises(UsageError, match=r"its plan is committed on its branch; switch to that branch first") as e:
            plan_status(repo, "CHG-0001")
        assert "git switch" not in str(e.value), bad
    put(wt, "features/CHG-0001.json", "not json")
    git(wt, *IDENTITY, "commit", "-q", "-am", "test: an unreadable record")
    git(repo, "update-ref", f"refs/remotes/origin/{STATE}", git(wt, "rev-parse", "HEAD"))
    with pytest.raises(UsageError, match=r"switch to that branch first"):
        plan_status(repo, "CHG-0001")
    # a --change that is no change id: no lookup
    with pytest.raises(
        UsageError,
        match=r"no plan for not-a-change in this checkout: its plan is committed on its branch; "
        r"switch to that branch first",
    ):
        plan_status(repo, "not-a-change")
    git(repo, "switch", "-q", BRANCH)
    assert plan_status(repo, "CHG-0001").change_id == "CHG-0001"


# --- plan-dag.test.ts: plan next and status ---------------------------------------------------------------------------


def test_next_returns_only_nodes_whose_parents_are_complete(change: Callable[[], Path]) -> None:
    repo = change()
    r = plan_next(repo)
    assert (r.change_id, r.nodes) == ("CHG-0001", ["N01-clarify"])


def test_next_never_offers_a_phase_3_node_while_spec_freeze_is_null(change: Callable[[], Path]) -> None:
    repo = change()
    edit(repo, frozen(node("N06-design-ux", "3", "N04-spec-freeze")))
    assert plan_next(repo).nodes == ["N06-design-ux"]
    edit(repo, lambda p: p.update(specFreeze=None))
    assert plan_next(repo).nodes == []


def test_status_summarises_nodes_by_status(change: Callable[[], Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="running"))
    r = plan_status(repo)
    assert (r.change_id, r.branch, r.status, r.spec_freeze) == ("CHG-0001", BRANCH, "active", None)
    assert r.counts == {"running": 1, "pending": 4}
    assert r.nodes[0] == {"id": "N01-clarify", "phase": "0", "status": "running"}
    assert [n["id"] for n in r.nodes] == [n["id"] for n in plan(repo)["nodes"]]


def test_a_detached_head_has_no_active_change_and_an_invalid_plan_is_refused_naming_the_file(
    change: Callable[[], Path],
) -> None:
    repo = change()
    git(repo, "switch", "-q", "--detach", BRANCH)
    with pytest.raises(UsageError, match=r"no active change on this checkout"):
        plan_status(repo)
    git(repo, "switch", "-q", BRANCH)
    put(repo, PLAN, json.dumps({"schemaVersion": 1, "changeId": "CHG-0001", "branch": BRANCH}))
    with pytest.raises(UsageError, match=r"plan\.json is invalid"):
        plan_status(repo)


# --- plan-dag-edges.test.ts -------------------------------------------------------------------------------------------


def test_an_unknown_change_is_invalid_usage(change: Callable[[], Path]) -> None:
    repo = change()
    with pytest.raises(UsageError, match=r"no plan for CHG-0042 in this checkout"):
        plan_status(repo, "CHG-0042")


def test_next_is_empty_when_nothing_is_ready(change: Callable[[], Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="running"))
    assert plan_next(repo).nodes == []


# --- plan-dag-review.test.ts ------------------------------------------------------------------------------------------


def test_refuses_a_plan_whose_change_id_does_not_match_its_directory(change: Callable[[], Path]) -> None:
    repo = change()
    edit(repo, lambda p: p.update(changeId="CHG-0009"))
    with pytest.raises(
        UsageError, match=r"CHG-0001/plan\.json is invalid: changeId CHG-0009 in the CHG-0001 directory"
    ):
        plan_status(repo)


def test_blocked_and_complete_nodes_are_never_offered(change: Callable[[], Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="blocked", blockedReason="attempts-exhausted"))
    assert plan_next(repo).nodes == []


# --- beyond upstream's cases ------------------------------------------------------------------------------------------


def test_a_build_node_waits_for_every_phase_4_node_whatever_its_depends_on_says(change: Callable[[], Path]) -> None:
    # upstream's phase4Waits (its DEV-118) has no case of its own: a phase-5 node that is not a human gate waits for
    # each phase-4 node not complete
    repo = change()
    edit(repo, frozen(node("N06-contract", "4", "N04-spec-freeze"), node("N07-build", "5", "N04-spec-freeze")))
    assert plan_next(repo).nodes == ["N06-contract"]
    edit(repo, lambda p: p["nodes"][5].update(status="complete"))
    assert plan_next(repo).nodes == ["N07-build"]


def test_a_plan_that_is_not_utf8_or_not_an_object_is_refused_as_invalid(change: Callable[[], Path]) -> None:
    repo = change()
    (repo / PLAN).write_bytes(b'{"changeId": "\xff"}')
    with pytest.raises(UsageError, match=r"CHG-0001/plan\.json is invalid: not JSON"):
        plan_status(repo, "CHG-0001")
    put(repo, PLAN, "[]")
    with pytest.raises(UsageError, match=r"CHG-0001/plan\.json is invalid"):
        plan_status(repo, "CHG-0001")


def test_another_changes_unreadable_plan_does_not_break_this_one(change: Callable[[], Path]) -> None:
    repo = change()
    # folders read before CHG-0001's
    put(repo, ".harness/changes/BAD-0001/plan.json", "{")
    (repo / ".harness/changes/BAD-0002").mkdir()
    (repo / ".harness/changes/BAD-0002/plan.json").write_bytes(b"\xff")
    put(repo, ".harness/changes/BAD-0003/plan.json", '["not", "a plan"]')
    assert plan_status(repo).change_id == "CHG-0001"


def test_outside_a_repository_there_is_no_active_change(tmp_path: Path) -> None:
    put(tmp_path, ".harness/changes/CHG-0001/plan.json", "{}")
    with pytest.raises(UsageError, match=r"no active change on this checkout"):
        plan_status(tmp_path)


def test_a_state_record_or_a_config_that_is_not_utf8_gives_the_plain_hint(
    change: Callable[[], Path], tmp_path: Path
) -> None:
    # upstream's switchHint catches everything: a message never fails on outsider-writable text
    repo = change()
    git(repo, "switch", "-q", "develop")
    wt = tmp_path / "state-wt"
    git(repo, "worktree", "add", "-q", "--detach", str(wt), f"refs/remotes/origin/{STATE}")
    (wt / "features/CHG-0001.json").write_bytes(b'{"links": {"branch": "feature/\xff"}}')
    git(wt, *IDENTITY, "commit", "-q", "-am", "test: a record that is not UTF-8")
    git(repo, "update-ref", f"refs/remotes/origin/{STATE}", git(wt, "rev-parse", "HEAD"))
    with pytest.raises(UsageError, match=r"its plan is committed on its branch; switch to that branch first"):
        plan_status(repo, "CHG-0001")
    (repo / ".harness/config.yaml").write_bytes(b"profile: \xff\n")
    with pytest.raises(UsageError, match=r"no plan for CHG-0999 in this checkout: .*switch to that branch first"):
        plan_status(repo, "CHG-0999")
