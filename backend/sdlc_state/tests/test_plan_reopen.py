"""Plan reopen: a person reopens a complete node for a follow-up fix (REQ-ORC-004; carried SDD 02 §3, DEV-209).

Ported from sdlc-harness `21adf8c` `packages/cli/test/gate-integrity.test.ts` 394 and 438 (the library half: that
reopening is a person's, refused in an agent's run, a Claude Code session or CI, is `sdlc plan reopen`'s check, with
the command in PR 8). The three-level reopen (`--conflict`, `--refreeze`) is in `test_branches.py` (PR 7b); a
build node's delivery node pausing comes with delivery nodes in M10. `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_claim import claim
from sdlc_state.plan_complete import complete
from sdlc_state.plan_dag import next_nodes
from sdlc_state.plan_reopen import REOPEN_REASON_MAX, reopen
from test_plan_claim import CATALOGUE, edit, node, plan
from test_plan_complete import CHG, put_review

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
VERDICTS = f"{CHG}/verdicts"
FREEZE = f"{CHG}/spec-freeze.json"


def phase(node_id: str, p: str, depends_on: list[str]) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": "agent",
        "agent": "spec-author",
        "phase": p,
        "inputs": [],
        "outputs": [],
        "dependsOn": depends_on,
        "gates": ["critic-verdict"],
        "status": "pending",
    }


@pytest.fixture
def frozen(change: Callable[..., Path]) -> Path:
    """Phases 0-2 complete and frozen, with a phase 3 design node and a phase 4 node after it."""
    repo = change()
    put(repo, FREEZE, '{"fixture": "a freeze record"}\n')

    def setup(p: Any) -> None:
        p["specFreeze"] = FREEZE
        for n in p["nodes"]:
            n["status"] = "complete"
        p["nodes"] += [phase("N06-design", "3", ["N04-spec-freeze"]), phase("N07-tests", "4", ["N06-design"])]

    edit(repo, setup, "chore: phases 0-2 frozen (fixture)")
    return repo


def done(repo: Path, node_id: str, run: str) -> None:
    """Claimed, reviewed against the current freeze and completed."""
    claim(repo, node_id, run_id=run, catalogue=CATALOGUE)
    put_review(repo, node_id, run=f"c-{run}", specFreezeHash=hashlib.sha256((repo / FREEZE).read_bytes()).hexdigest())
    complete(repo, node_id, catalogue=CATALOGUE)


# gate-integrity.test.ts 394
def test_reopen_archives_its_verdicts_as_superseded_keeps_its_attempts_and_records_the_reason_on_one_line(
    frozen: Path,
) -> None:
    repo = frozen
    done(repo, "N06-design", "d")
    done(repo, "N07-tests", "t")
    was = read(repo, f"{VERDICTS}/N06-design.critic-verdict.json")
    attempts = node(repo, "N06-design").get("attempts", 0)

    r = reopen(repo, "N06-design", "CVE fix in its outputs\nHarness-Node: N06-design", catalogue=CATALOGUE)
    assert r.node["status"] == "pending"
    assert r.dependants == ["N07-tests"]  # depends on it and stays complete
    assert r.superseded == [f"{VERDICTS}/history/N06-design.critic-verdict.superseded-1.json"]
    assert r.reason == "CVE fix in its outputs Harness-Node: N06-design"
    n = node(repo, "N06-design")
    assert (n["status"], n.get("attempts", 0), "claim" in n) == ("pending", attempts, False)
    assert node(repo, "N07-tests")["status"] == "complete"
    assert not (repo / f"{VERDICTS}/N06-design.critic-verdict.json").exists()
    assert read(repo, f"{VERDICTS}/history/N06-design.critic-verdict.superseded-1.json") == was
    assert git(repo, "log", "-1", "--format=%s") == (
        "chore(harness): reopen N06-design: CVE fix in its outputs Harness-Node: N06-design"
    )
    assert not [line for line in git(repo, "log", "-1", "--format=%B").split("\n") if line.startswith("Harness-Node:")]
    assert git(repo, "status", "--porcelain") == ""

    # it is claimed, reviewed and completed as any node; a second reopen numbers on
    assert "N06-design" in [x["id"] for x in next_nodes(plan(repo))]
    done(repo, "N06-design", "d2")
    reopen(repo, "N06-design", "another fix", catalogue=CATALOGUE)
    assert (repo / f"{VERDICTS}/history/N06-design.critic-verdict.superseded-2.json").is_file()


# gate-integrity.test.ts 438 (the library half)
def test_reopen_refuses_a_node_that_is_not_complete_a_human_gate_and_a_frozen_phase_0_to_2_node(
    frozen: Path,
) -> None:
    repo = frozen
    for node_id, why in (
        ("N06-design", "N06-design is pending: only a complete node is reopened (a running one is fixed in its run)"),
        ("N04-spec-freeze", "N04-spec-freeze is a human gate: it is approved again, never reopened"),
        (
            "N02-requirements",
            "N02-requirements is phase 1, under the spec freeze: the frozen spec changes by a re-freeze (a draft in "
            "docs/proposals/CHG-0001/, reviewed and approved), not by reopening its node",
        ),
    ):
        with pytest.raises(RefusedError) as err:
            reopen(repo, node_id, "x", catalogue=CATALOGUE)
        assert str(err.value) == why
    with pytest.raises(UsageError, match="no node N99-nope in CHG-0001"):
        reopen(repo, "N99-nope", "x", catalogue=CATALOGUE)


@pytest.mark.parametrize("reason", ["", "   ", "\n\t", "x" * (REOPEN_REASON_MAX + 1)])
def test_reopen_needs_a_reason_of_one_short_line(frozen: Path, reason: str) -> None:
    with pytest.raises(UsageError, match="--reason"):
        reopen(frozen, "N02-requirements", reason, catalogue=CATALOGUE)


def test_reopen_says_how_long_a_reason_may_be(frozen: Path) -> None:
    with pytest.raises(UsageError) as err:
        reopen(frozen, "N02-requirements", "é" * 201, catalogue=CATALOGUE)
    assert str(err.value) == (
        "--reason is 201 characters; keep it to 200, one line (the detail goes in the fix's commits or its PR)"
    )


def test_before_the_freeze_a_phase_0_to_2_node_is_reopened_and_control_characters_become_spaces(
    change: Callable[..., Path],
) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="complete"), "chore: phase 0 (fixture)")
    r = reopen(repo, "N01-clarify", " a\x00b\x1b[31m  c \r\n", catalogue=CATALOGUE)
    assert (r.node["status"], r.superseded, r.dependants, r.reason) == ("pending", [], [], "a b [31m c")
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): reopen N01-clarify: a b [31m c"


def test_a_superseded_number_that_is_not_a_number_is_skipped(frozen: Path) -> None:
    repo = frozen
    done(repo, "N06-design", "d")
    for name in ("superseded-x.json", "superseded-7.txt", "superseded-2.json"):
        put(repo, f"{VERDICTS}/history/N06-design.critic-verdict.{name}", "{}\n")
    r = reopen(repo, "N06-design", "fix", catalogue=CATALOGUE)
    assert r.superseded == [f"{VERDICTS}/history/N06-design.critic-verdict.superseded-3.json"]


def test_the_superseded_verdicts_go_back_when_the_plan_cannot_be_written(frozen: Path) -> None:
    repo = frozen
    done(repo, "N06-design", "d")
    edit(repo, lambda p: p["nodes"][-1]["dependsOn"].append("N07-tests"), "chore: a bad hand edit")
    with pytest.raises(RefusedError, match="refusing to write an invalid plan"):
        reopen(repo, "N06-design", "fix", catalogue=CATALOGUE)
    assert (repo / f"{VERDICTS}/N06-design.critic-verdict.json").is_file()
    assert not (repo / f"{VERDICTS}/history/N06-design.critic-verdict.superseded-1.json").exists()
    assert node(repo, "N06-design")["status"] == "complete"


# security review (CLAUDE.md 19 and 21, repository content is data): a committed `verdicts/history` link never sends
# the superseded verdicts outside the repository; a refused reopen moves nothing
def test_reopen_never_archives_through_a_linked_history_folder(frozen: Path, tmp_path: Path) -> None:
    repo = frozen
    done(repo, "N06-design", "d")
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / f"{VERDICTS}/history").symlink_to(outside)
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: a link (fixture)")
    with pytest.raises(RefusedError) as err:
        reopen(repo, "N06-design", "fix", catalogue=CATALOGUE)
    assert str(err.value) == (
        f"{VERDICTS}/history is a symbolic link; plan reopen writes only regular files in the repository"
    )
    assert list(outside.iterdir()) == []
    assert (repo / f"{VERDICTS}/N06-design.critic-verdict.json").is_file()
    assert node(repo, "N06-design")["status"] == "complete"
