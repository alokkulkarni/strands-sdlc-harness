"""A complete phase 3+ node is open again after a re-freeze (carried DEV-180, DEV-181; SDD 02 §3, §5, §7; D-45 (6);
REQ-ORC-004, REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-reopen.test.ts` 169, 234, 254, 279, 296, 311 and 501, and
`plan-dag-review.test.ts` 157. After a re-freeze a complete phase 3+ node whose verdict was recorded against an earlier
freeze, or does not pass, reads as pending, so plan next, claim, status and complete agree, with no plan.json edit.

Halves left out, and where they go:

- `gate verify`'s stale list (`staleIn`), PR 5: of 169, 234, 311 and 501;
- 501's point, a build node's later commit to a file its tests node wrote (carried DEV-196, DEV-208: a node whose
  outputs changed after its review reads as open again): DEV-208's reading comes with gate verify, PR 5; here only
  that the commit reopens nothing;
- the text output of `plan status` (the `reopened` label), PR 8 with the `sdlc` command.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import put
from sdlc_state.errors import RefusedError
from sdlc_state.plan_claim import claim
from sdlc_state.plan_complete import complete
from sdlc_state.plan_dag import plan_next, plan_status
from test_freeze import RECORD, approve, commit, frz, head, review, sha
from test_plan_claim import CATALOGUE, edit, node
from test_plan_complete import put_verdict
from test_refreeze_draft import REF, frozen

SQS = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
pytestmark = pytest.mark.usefixtures("no_actor")
_refs = iter(range(500, 1_000_000))


def phase(id_: str, p: str, depends_on: list[str], **extra: Any) -> dict[str, Any]:
    return {
        "id": id_,
        "kind": "agent",
        "agent": "spec-author",
        "phase": p,
        "inputs": [],
        "outputs": [],
        "dependsOn": depends_on,
        "gates": ["critic-verdict"],
        "status": "pending",
        **extra,
    }


def add_nodes(repo: Path, nodes: list[dict[str, Any]]) -> None:
    edit(repo, lambda p: p["nodes"].extend(nodes), "chore: later nodes (fixture)")


def verdict(repo: Path, node_id: str, run: str, agent: str = "spec-author", outcome: str = "pass") -> None:
    """The critic's review of a phase 3+ node at HEAD, against the current freeze (as gate record writes it)."""
    findings = [] if outcome == "pass" else [{"id": "F1", "severity": "major", "message": "does not follow the spec"}]
    put_verdict(
        repo,
        node_id,
        "critic-verdict",
        outcome,
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {"squadSessionId": SQS, "changeId": "CHG-0001", "agent": "critic", "agentRunId": run},
        },
        authors=[{"squadSessionId": SQS, "changeId": "CHG-0001", "agent": agent, "agentRunId": f"{agent}-1"}],
        reviewedCommit=head(repo),
        specFreezeHash=sha(repo, RECORD),
        findings=findings,
    )


def done(repo: Path, node_id: str, run: str) -> None:
    """Claims, reviews and completes a node."""
    claim(repo, node_id, catalogue=CATALOGUE, run_id=f"run-{run}")
    verdict(repo, node_id, f"c-{run}")
    complete(repo, node_id, catalogue=CATALOGUE)


def refreeze(repo: Path, n: int = 1) -> None:
    """Carried D-45: a draft of sdd.md, the critic's review of it and the approval of its commit, then the re-freeze."""
    put(repo, f"docs/proposals/CHG-0001/supersede-{n}/sdd.md", f"# S v{n + 1}\n")
    commit(repo, "docs(spec): draft\n\nHarness-Node: N03-spec")
    review(repo, "N03-spec", "spec-author", f"c-draft-{n}")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo, supersede=True)


def next_ids(repo: Path) -> list[str]:
    return plan_next(repo).nodes


def refusal(action: Callable[[], object]) -> str:
    with pytest.raises(RefusedError) as err:
        action()
    return str(err.value)


# plan-reopen.test.ts 169 (gate verify's half is PR 5's)
def test_plan_next_claim_status_and_complete_agree_its_dependants_wait_reopening_spends_no_attempt(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(
        repo,
        [
            phase("N05-design", "3", ["N04-spec-freeze"]),
            phase("N06-held", "3", ["N04-spec-freeze"], agent="drawio-architect"),
            phase("N08-after", "3", ["N04-spec-freeze"]),
            phase("N07-tests", "4", ["N05-design"]),
        ],
    )
    done(repo, "N05-design", "d")
    # another run holds N06 across the re-freeze, its review recorded before it
    claim(repo, "N06-held", catalogue=CATALOGUE, run_id="run-x")
    verdict(repo, "N06-held", "c-x", "drawio-architect")
    refreeze(repo)
    assert node(repo, "N05-design")["status"] == "complete"  # nothing is written to plan.json

    ready = next_ids(repo)
    assert "N05-design" in ready
    assert "N08-after" in ready
    assert "N07-tests" not in ready
    assert "N06-held" not in ready  # running under run-x
    shown = next(n for n in plan_status(repo).nodes if n["id"] == "N05-design")
    assert shown == {
        "id": "N05-design",
        "phase": "3",
        "status": "pending",
        "reopened": True,
        "reopenedBecause": "the re-freeze",
    }
    assert plan_status(repo).counts["pending"] >= 1
    # its dependant is refused; the node another run holds is refused to any other run
    early = refusal(lambda: claim(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t"))
    assert early.startswith("N07-tests is not ready")
    held = refusal(lambda: claim(repo, "N06-held", catalogue=CATALOGUE, run_id="run-y"))
    assert held.startswith("N06-held is held by run-x")
    # run-x cannot complete it on its stale review: refused without spending an attempt
    assert "stale" in refusal(lambda: complete(repo, "N06-held", catalogue=CATALOGUE, run_id="run-x"))
    assert node(repo, "N06-held").get("attempts", 0) == 0

    # N05 is claimed again: running, no attempt spent
    claim(repo, "N05-design", catalogue=CATALOGUE, run_id="run-e")
    assert node(repo, "N05-design")["status"] == "running"
    assert node(repo, "N05-design").get("attempts", 0) == 0
    # the re-review asks for changes: a gate failure, which counts one attempt, as any
    verdict(repo, "N05-design", "c-e1", outcome="changes-required")
    refusal(lambda: complete(repo, "N05-design", catalogue=CATALOGUE, run_id="run-e"))
    assert (node(repo, "N05-design")["status"], node(repo, "N05-design")["attempts"]) == ("running", 1)
    verdict(repo, "N05-design", "c-e2")
    complete(repo, "N05-design", catalogue=CATALOGUE, run_id="run-e")
    assert (node(repo, "N05-design")["status"], node(repo, "N05-design")["attempts"]) == ("complete", 1)
    assert "N07-tests" in next_ids(repo)


# plan-reopen.test.ts 234 (gate verify's half is PR 5's)
def test_a_current_node_stays_complete_and_a_re_freeze_that_changes_no_file_still_reopens_every_phase_3_node(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(repo, [phase("N05-design", "3", ["N04-spec-freeze"])])
    refreeze(repo)
    # N05 completed after the re-freeze: current, so complete and not offered
    done(repo, "N05-design", "d")
    assert "N05-design" not in next_ids(repo)
    assert refusal(lambda: claim(repo, "N05-design", catalogue=CATALOGUE, run_id="run-z")) == (
        "N05-design is already complete: there is nothing to claim (plan next lists the nodes ready to claim)"
    )
    # a re-freeze of the unchanged spec (no draft) makes a new record: every phase 3+ verdict before it is stale
    review(repo, "N03-spec", "spec-author", "c-same")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo, supersede=True)
    assert "N05-design" in next_ids(repo)
    claim(repo, "N05-design", catalogue=CATALOGUE, run_id="run-z")


# plan-reopen.test.ts 254
def test_a_changes_required_review_recorded_before_the_claim_keeps_a_complete_node_open(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(repo, [phase("N05-design", "3", ["N04-spec-freeze"]), phase("N07-tests", "4", ["N05-design"])])
    done(repo, "N05-design", "d")
    refreeze(repo)
    # the round-1 re-review asks for changes before anyone claims the node: current, but not passing
    verdict(repo, "N05-design", "c-r1", outcome="changes-required")
    assert "N05-design" in next_ids(repo)
    assert "N07-tests" not in next_ids(repo)
    shown = next(n for n in plan_status(repo).nodes if n["id"] == "N05-design")
    assert shown["reopenedBecause"] == "its critic-verdict verdict is changes-required"
    claim(repo, "N05-design", catalogue=CATALOGUE, run_id="run-r")
    refusal(lambda: complete(repo, "N05-design", catalogue=CATALOGUE, run_id="run-r"))
    assert (node(repo, "N05-design")["status"], node(repo, "N05-design")["attempts"]) == ("running", 1)


# plan-reopen.test.ts 279
def test_a_dependant_running_across_the_re_freeze_does_not_complete_while_its_parent_is_open_again(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(
        repo,
        [
            phase("N05-design", "3", ["N04-spec-freeze"]),
            phase("N07-tests", "4", ["N05-design"], agent="drawio-architect"),
        ],
    )
    done(repo, "N05-design", "d")
    claim(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t")
    refreeze(repo)
    verdict(repo, "N07-tests", "c-t", "drawio-architect")
    assert refusal(lambda: complete(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t")) == (
        "N07-tests cannot complete: N05-design is open again after the re-freeze; complete it first, then review "
        "N07-tests again"
    )
    assert node(repo, "N07-tests")["status"] == "running"
    assert node(repo, "N07-tests").get("attempts", 0) == 0


def test_a_parent_open_again_for_its_failed_review_is_named_with_the_reason(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    add_nodes(
        repo,
        [
            phase("N05-design", "3", ["N04-spec-freeze"]),
            phase("N06-ux", "3", ["N04-spec-freeze"]),
            phase("N07-tests", "4", ["N05-design", "N06-ux"], agent="drawio-architect"),
        ],
    )
    done(repo, "N05-design", "d")
    done(repo, "N06-ux", "u")
    claim(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t")
    verdict(repo, "N06-ux", "c-u2", outcome="changes-required")
    verdict(repo, "N07-tests", "c-t", "drawio-architect")
    refreeze(repo)
    verdict(repo, "N07-tests", "c-t2", "drawio-architect")
    assert refusal(lambda: complete(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t")) == (
        "N07-tests cannot complete: N05-design is open again after the re-freeze, N06-ux is open again (its "
        "critic-verdict verdict is changes-required); complete them first, then review N07-tests again"
    )


# plan-reopen.test.ts 296
def test_a_reopened_node_waiting_for_its_reopened_parent_is_refused_with_the_status_plan_status_shows(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(repo, [phase("N05-design", "3", ["N04-spec-freeze"]), phase("N07-tests", "4", ["N05-design"])])
    done(repo, "N05-design", "d")
    done(repo, "N07-tests", "t")
    refreeze(repo)
    assert next_ids(repo) == ["N05-design"]
    assert refusal(lambda: claim(repo, "N07-tests", catalogue=CATALOGUE, run_id="run-t2")) == (
        "N07-tests is not ready (status pending; its parents must be complete)"
    )


# plan-reopen.test.ts 311 (gate verify's half is PR 5's)
def test_a_stale_human_gate_of_phase_3_is_offered_again_a_new_approval_makes_it_done_again(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(
        repo,
        [
            {
                "id": "N05-approve",
                "kind": "human-gate",
                "phase": "7",
                "inputs": [],
                "outputs": [],
                "dependsOn": ["N04-spec-freeze"],
                "gates": ["pr-approval"],
                "approvers": ["@tl"],
                "status": "pending",
            }
        ],
    )

    def give() -> None:
        put_verdict(
            repo,
            "N05-approve",
            "pr-approval",
            reviewer={"kind": "human", "id": "@tl", "reference": "https://github.com/o/r/pull/2#pullrequestreview-9"},
            reviewedCommit=head(repo),
            specFreezeHash=sha(repo, RECORD),
        )

    give()
    complete(repo, "N05-approve", catalogue=CATALOGUE)
    refreeze(repo)
    assert "N05-approve" in next_ids(repo)
    assert "stale" in refusal(lambda: complete(repo, "N05-approve", catalogue=CATALOGUE))
    # the new approval is current: the node, complete in plan.json, is done again
    give()
    assert "N05-approve" not in next_ids(repo)
    shown = next(n for n in plan_status(repo).nodes if n["id"] == "N05-approve")
    assert shown == {"id": "N05-approve", "phase": "7", "status": "complete"}


# plan-reopen.test.ts 501 (the status half; DEV-208's outputs reading is PR 5's)
def test_a_later_commit_to_a_file_the_tests_node_wrote_leaves_it_complete_and_not_reopened(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    add_nodes(
        repo,
        [
            phase("N05-tests", "4", ["N04-spec-freeze"], outputs=["api/src/test/", "api/pom.xml"]),
            phase("N06-build", "5", ["N05-tests"], outputs=["api/"]),
        ],
    )
    claim(repo, "N05-tests", catalogue=CATALOGUE, run_id="run-t")
    put(repo, "api/pom.xml", "<project/>\n")
    put(repo, "api/src/test/java/StatementsTest.java", "class StatementsTest {}\n")
    commit(repo, "test(api): statements\n\nHarness-Node: N05-tests")
    verdict(repo, "N05-tests", "c-t")
    complete(repo, "N05-tests", catalogue=CATALOGUE)
    put(repo, "api/pom.xml", "<project><dependencies/></project>\n")
    commit(repo, "feat(api): the service's dependencies\n\nHarness-Node: N06-build")
    assert node(repo, "N05-tests")["status"] == "complete"
    shown = next(n for n in plan_status(repo).nodes if n["id"] == "N05-tests")
    assert shown == {"id": "N05-tests", "phase": "4", "status": "complete"}


# plan-dag-review.test.ts 157
def test_a_parent_without_a_passing_verdict_keeps_its_child_out_of_next(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", catalogue=CATALOGUE, run_id="r")
    put_verdict(repo, "N01-clarify", "clarified", "fail", findings=[{"id": "F1", "severity": "major", "message": "x"}])
    refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert next_ids(repo) == []
    assert refusal(lambda: claim(repo, "N02-requirements", catalogue=CATALOGUE)).startswith(
        "N02-requirements is not ready"
    )


def test_a_reopened_node_reads_pending_in_the_counts(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    add_nodes(repo, [phase("N05-design", "3", ["N04-spec-freeze"])])
    done(repo, "N05-design", "d")
    before = plan_status(repo).counts
    refreeze(repo)
    after = plan_status(repo).counts
    assert (after["complete"], after.get("pending", 0)) == (before["complete"] - 1, before.get("pending", 0) + 1)
