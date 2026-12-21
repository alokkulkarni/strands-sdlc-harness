"""Plan complete: every gate needs a passing verdict that counts; a failing review spends an attempt (REQ-ORC-004,
REQ-GOV-006; carried SDD 02 §3, §5).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-dag.test.ts` 255, 280, 294, 311, `plan-dag-edges.test.ts`
188, 195, `plan-dag-review.test.ts` 122, 130, `run-integrity.test.ts` 498 (the plan half), `gates-review.test.ts` 181
(complete's half) and `gates.test.ts` 469 (complete's half), 664, 697, 748, 771. Verdicts are written as files: gate
record comes in PR 4. `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, git, put, read
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_claim import LEASE_MINUTES, claim
from sdlc_state.plan_complete import complete, gate_problems, node_outputs
from sdlc_state.plan_dag import ActivePlan, plan_next
from test_plan_claim import CATALOGUE, edit, node
from test_plan_claim import complete as done

CHG = ".harness/changes/CHG-0001"
SPEC = "docs/specs/CHG-0001"
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
AUTHOR = {
    "squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
    "changeId": "CHG-0001",
    "agent": "requirements-analyst",
    "agentRunId": "a1",
}


def put_verdict(repo: Path, node_id: str, gate: str, outcome: str = "pass", **extra: Any) -> dict[str, Any]:
    """A verdict file as gate record writes it (upstream's `verdict` helper): the orchestrator's attestation unless
    `extra` names another reviewer."""
    v = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": node_id,
        "gate": gate,
        "verdict": outcome,
        "reviewer": {"kind": "tool", "id": "orchestrator"},
        "createdAt": "2026-10-24T12:00:00Z",
        "findings": [],
        **extra,
    }
    assert validate_schema("gate-verdict", v).ok
    put(repo, f"{CHG}/verdicts/{node_id}.{gate}.json", f"{json.dumps(v)}\n")
    return v


def put_review(repo: Path, node_id: str = "N02-requirements", run: str = "c1", **extra: Any) -> None:
    """The critic's review of the node at HEAD."""
    put_verdict(
        repo,
        node_id,
        "critic-verdict",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": run},
        },
        authors=[AUTHOR],
        reviewedCommit=git(repo, "rev-parse", "HEAD"),
        **extra,
    )


def commit(repo: Path, message: str, *paths: str) -> None:
    git(repo, "add", "-A", "--", *paths) if paths else git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def shown(repo: Path) -> list[str]:
    return git(repo, "show", "--name-only", "--format=", "HEAD").split("\n")


def refusal(run: Callable[[], object]) -> RefusedError:
    with pytest.raises(RefusedError) as err:
        run()
    return err.value


# plan-dag.test.ts 255
def test_complete_needs_a_passing_verdict_for_every_gate_each_failing_review_counts_then_the_node_blocks(
    change: Callable[..., Path],
) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    missing = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(missing) == "N01-clarify cannot complete: clarified: missing"
    assert node(repo, "N01-clarify")["status"] == "running"
    assert node(repo, "N01-clarify")["attempts"] == 0
    for attempt in (1, 2):
        put_verdict(repo, "N01-clarify", "clarified", "changes-required")
        assert "clarified: changes-required" in str(refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE)))
        assert node(repo, "N01-clarify")["status"] == "running"
        assert node(repo, "N01-clarify")["attempts"] == attempt
    put_verdict(repo, "N01-clarify", "clarified", "changes-required")
    last = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(last).startswith("N01-clarify cannot complete: clarified: changes-required — blocked after 3 attempts")
    n = node(repo, "N01-clarify")
    assert (n["status"], n["blockedReason"], n["attempts"], "claim" in n) == ("blocked", "attempts-exhausted", 3, False)


# plan-dag.test.ts 280
def test_complete_passes_with_passing_verdicts_drops_the_claim_and_unlocks_the_next_node(
    change: Callable[..., Path],
) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(repo, "N01-clarify", "clarified")
    done_node = complete(repo, "N01-clarify", catalogue=CATALOGUE)
    assert done_node["status"] == "complete"
    n = node(repo, "N01-clarify")
    assert n["status"] == "complete"
    assert "claim" not in n
    # trace-rereview.test.ts:263 (its plan complete half): the executor it ran on stays, for the evidence
    assert n["executor"] == "claude-code"
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): complete N01-clarify"
    assert plan_next(repo).nodes == ["N02-requirements"]


# plan-dag.test.ts 294
def test_complete_commits_the_nodes_outputs_with_its_verdicts_inside_the_repo_only(
    change: Callable[..., Path],
) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0]["outputs"].append("../outside/x.md"), "chore: an output outside the repo")
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put(repo, f"{CHG}/clarifications.md", "# Clarifications — CHG-0001\n")
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE)
    assert git(repo, "status", "--porcelain") == ""
    assert f"{CHG}/clarifications.md" in shown(repo)
    assert f"{CHG}/verdicts/N01-clarify.clarified.json" in shown(repo)
    assert not (repo.parent / "outside").exists()


def test_complete_never_commits_an_operating_systems_stray_files(change: Callable[..., Path]) -> None:
    repo = change()

    def setup(p: Any) -> None:
        done("N01-clarify")(p)
        next(n for n in p["nodes"] if n["id"] == "N02-requirements")["outputs"] = [f"{SPEC}/"]

    edit(repo, setup, "chore: phase 0, a folder output (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    put_review(repo)
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n")
    for junk in (".DS_Store", "Thumbs.db", "desktop.ini"):
        put(repo, f"{SPEC}/{junk}", "x")
    complete(repo, "N02-requirements", catalogue=CATALOGUE)
    assert f"{SPEC}/requirements.md" in shown(repo)
    assert not [f for f in shown(repo) if f.endswith((".DS_Store", "Thumbs.db", "desktop.ini"))]


def test_complete_commits_only_the_plan_verdicts_and_outputs_never_other_staged_work(
    change: Callable[..., Path],
) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put(repo, "notes.md", "staged, not the node's\n")
    git(repo, "add", "notes.md")
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE)
    assert "notes.md" not in shown(repo)
    assert git(repo, "status", "--porcelain") == "A  notes.md"


# plan-dag.test.ts 311
def test_a_verdict_for_another_change_does_not_count(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(repo, "N01-clarify", "clarified", changeId="CHG-0002")
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert "clarified: invalid (recorded for CHG-0002)" in str(err)
    assert node(repo, "N01-clarify")["attempts"] == 0


# plan-dag-edges.test.ts 188
def test_complete_refuses_a_node_that_is_not_running(change: Callable[..., Path]) -> None:
    repo = change()
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(err) == "N01-clarify is pending; only a running node can complete"
    edit(repo, lambda p: p["nodes"][0].update(status="blocked", blockedReason="attempts-exhausted"))
    assert "is blocked; only a running node" in str(refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE)))
    with pytest.raises(UsageError, match="no node N99-nope in CHG-0001"):
        complete(repo, "N99-nope", catalogue=CATALOGUE)


def test_a_node_awaiting_its_gates_completes(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(status="awaiting-gates"))
    put_verdict(repo, "N01-clarify", "clarified")
    assert complete(repo, "N01-clarify", catalogue=CATALOGUE)["status"] == "complete"


# plan-dag-edges.test.ts 195
def test_reports_unreadable_schema_invalid_and_misdirected_verdicts(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    file = f"{CHG}/verdicts/N01-clarify.clarified.json"
    for text, expected in (
        ("{ not json", "clarified: invalid (not JSON)"),
        ("[1, 2]", "clarified: invalid ("),
        (json.dumps({"verdict": "pass"}), "clarified: invalid ("),
    ):
        put(repo, file, text)
        assert expected in str(refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE)))
    (repo / file).write_bytes(b"\xff\xfe{}")
    assert "clarified: invalid (not JSON)" in str(refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE)))
    put_verdict(repo, "N02-requirements", "clarified", reviewer={"kind": "tool", "id": "x"})
    (repo / file).write_text(read(repo, f"{CHG}/verdicts/N02-requirements.clarified.json"), encoding="utf-8")
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert "holds a verdict for N02-requirements.clarified" in str(err)
    assert node(repo, "N01-clarify")["attempts"] == 0  # no review failed


# plan-dag-review.test.ts 122
def test_a_missing_verdict_refuses_without_spending_an_attempt(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    for _ in range(4):
        refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert (node(repo, "N01-clarify")["status"], node(repo, "N01-clarify")["attempts"]) == ("running", 0)


# plan-dag-review.test.ts 130
def test_a_failing_verdict_counts_once_is_archived_and_its_findings_are_shown(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(
        repo,
        "N01-clarify",
        "clarified",
        "changes-required",
        findings=[{"id": "F1", "severity": "major", "message": "Q3 unanswered"}],
    )
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert err.details == {
        "findings": [{"gate": "clarified", "id": "F1", "severity": "major", "message": "Q3 unanswered"}],
        "attempts": 1,
        "status": "running",
    }
    assert str(err).endswith("\n  clarified major F1: Q3 unanswered")
    assert node(repo, "N01-clarify")["attempts"] == 1
    assert not (repo / f"{CHG}/verdicts/N01-clarify.clarified.json").exists()
    history = f"{CHG}/verdicts/history/N01-clarify.clarified.attempt-1.json"
    assert (repo / history).is_file()
    assert history in shown(repo)
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): N01-clarify gates not passed (attempt 1)"
    refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert node(repo, "N01-clarify")["attempts"] == 1  # the archived review is not counted twice


def test_a_failed_review_is_not_lost_when_the_plan_cannot_be_written(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    # a hand edit that breaks a plan rule: a node that depends on itself
    edit(repo, lambda p: p["nodes"][1]["dependsOn"].append("N02-requirements"), "chore: a bad hand edit")
    put_verdict(repo, "N01-clarify", "clarified", "changes-required")
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(err).startswith("refusing to write an invalid plan: ")
    assert (repo / f"{CHG}/verdicts/N01-clarify.clarified.json").is_file()
    assert not (repo / f"{CHG}/verdicts/history").exists()
    assert node(repo, "N01-clarify")["attempts"] == 0


# security review (CLAUDE.md 19 and 21, repository content is data): a committed `verdicts/history` link never sends a
# failed review outside the repository (its name there is fixed, so a file outside would be overwritten); a verdict
# that is a link is never read, so it never counts
def test_a_failed_review_is_never_archived_through_a_linked_history_folder(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "N01-clarify.clarified.attempt-1.json").write_text("theirs\n")
    (repo / f"{CHG}/verdicts").mkdir(parents=True, exist_ok=True)
    (repo / f"{CHG}/verdicts/history").symlink_to(outside)
    commit(repo, "chore: a link (fixture)")
    put_verdict(repo, "N01-clarify", "clarified", "changes-required")
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(err) == (
        f"{CHG}/verdicts/history is a symbolic link; plan complete writes only regular files in the repository"
    )
    assert [f.name for f in outside.iterdir()] == ["N01-clarify.clarified.attempt-1.json"]
    assert (outside / "N01-clarify.clarified.attempt-1.json").read_text() == "theirs\n"
    assert (repo / f"{CHG}/verdicts/N01-clarify.clarified.json").is_file()
    assert node(repo, "N01-clarify")["attempts"] == 0


def test_a_verdict_that_is_a_link_is_never_read(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(repo, "N01-clarify", "clarified")  # a passing verdict, moved outside and linked
    file = repo / f"{CHG}/verdicts/N01-clarify.clarified.json"
    file.rename(tmp_path / "verdict.json")
    file.symlink_to(tmp_path / "verdict.json")
    commit(repo, "chore: a link (fixture)")
    err = refusal(lambda: complete(repo, "N01-clarify", catalogue=CATALOGUE))
    assert str(err) == "N01-clarify cannot complete: clarified: invalid (not JSON)"
    assert node(repo, "N01-clarify")["status"] == "running"


# run-integrity.test.ts 498 (the plan half: the harness-state lease is M13's)
def test_complete_refuses_the_run_whose_expired_lease_another_run_reclaimed(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, done("N01-clarify"), "chore: phase 0 (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    later = datetime.now(UTC) + timedelta(minutes=LEASE_MINUTES + 5)
    claim(repo, "N02-requirements", run_id="r2", catalogue=CATALOGUE, now=lambda: later)
    assert node(repo, "N02-requirements")["claim"]["runId"] == "r2"
    put_review(repo)
    stale = refusal(lambda: complete(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE))
    assert str(stale).startswith(
        "N02-requirements is running under r2, not r1: another run claimed it after r1's lease expired (or r1 never "
        "held it); stop and report, never complete a node another run holds"
    )
    assert complete(repo, "N02-requirements", run_id="r2", catalogue=CATALOGUE)["status"] == "complete"


def through_spec(repo: Path) -> None:
    edit(repo, done("N01-clarify", "N02-requirements", "N05-solution-arch", "N03-spec"), "chore: phases 0-2 (fixture)")


# gates-review.test.ts 181 (complete's half)
def test_complete_rejects_an_agent_verdict_on_the_freeze_node(change: Callable[..., Path]) -> None:
    repo = change()
    through_spec(repo)
    put_verdict(
        repo,
        "N04-spec-freeze",
        "spec-freeze-approval",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": "x"},
        },
        authors=[AUTHOR],
    )
    err = refusal(lambda: complete(repo, "N04-spec-freeze", catalogue=CATALOGUE))
    assert "spec-freeze-approval: invalid (spec-freeze-approval needs a person's approval)" in str(err)


# gates.test.ts 469 (complete's half): a human gate completes from its approval, without a claim
def test_a_human_gate_completes_from_a_listed_approvers_approval_without_a_claim(change: Callable[..., Path]) -> None:
    repo = change()
    approval = {"kind": "human", "id": "@po", "reference": REF}
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", reviewer=approval)
    # not ready: its parents are not complete
    assert "is pending; only a running node" in str(
        refusal(lambda: complete(repo, "N04-spec-freeze", catalogue=CATALOGUE))
    )
    through_spec(repo)
    at = git(repo, "rev-parse", "HEAD")  # the commit the person reviewed, the gate waiting there (carried DEV-099)
    put_verdict(
        repo, "N04-spec-freeze", "spec-freeze-approval", reviewer={**approval, "id": "@mallory"}, reviewedCommit=at
    )
    err = refusal(lambda: complete(repo, "N04-spec-freeze", catalogue=CATALOGUE))
    assert "@mallory is not an approver of N04-spec-freeze on develop" in str(err)
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", reviewer=approval, reviewedCommit=at)
    assert complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)["status"] == "complete"
    assert "executor" not in node(repo, "N04-spec-freeze")


# gates.test.ts 664
def test_complete_refuses_a_node_whose_outputs_changed_after_its_review(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, done("N01-clarify"), "chore: phase 0 (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    put_review(repo)
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n\nREQ-X-001, edited after the review\n")
    # carried owner decision 142: the node's agent commits with its Harness-Node line (an untagged commit is refused on
    # its own)
    commit(
        repo, "docs(spec): an edit the critic did not see\n\nHarness-Node: N02-requirements", f"{SPEC}/requirements.md"
    )
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert str(err) == (
        "N02-requirements cannot complete: critic-verdict: the node's outputs changed after the review "
        f"({SPEC}/requirements.md): record a new review"
    )
    assert node(repo, "N02-requirements")["attempts"] == 0
    put_review(repo)
    assert complete(repo, "N02-requirements", catalogue=CATALOGUE)["status"] == "complete"


# gates.test.ts 697
def test_complete_reads_glob_outputs_as_globs_whatever_git_pathspecs_say(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = change()

    def setup(p: Any) -> None:
        done("N01-clarify")(p)
        next(n for n in p["nodes"] if n["id"] == "N02-requirements")["outputs"] = [f"{SPEC}/*.md"]

    edit(repo, setup, "chore: phase 0, a glob output (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    put_review(repo)
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n\nREQ-X-001, edited after the review\n")
    # carried owner decision 142: the node's agent commits with its Harness-Node line (an untagged commit is refused on
    # its own)
    commit(
        repo, "docs(spec): an edit the critic did not see\n\nHarness-Node: N02-requirements", f"{SPEC}/requirements.md"
    )
    for k in ("GIT_LITERAL_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"):
        with monkeypatch.context() as m:
            m.setenv(k, "1")
            err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
            assert f"changed after the review ({SPEC}/requirements.md)" in str(err), k
    put_review(repo)
    # a plan write after the review (another node's) is not this node's output change
    edit(repo, lambda p: p["nodes"][2].update(description="edited after the review"), "chore(harness): another write")
    put(repo, f"{SPEC}/notes.md", "an output the glob names, not committed yet\n")
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
    complete(repo, "N02-requirements", catalogue=CATALOGUE)
    assert f"{SPEC}/notes.md" in shown(repo)


# gates.test.ts 748
def test_a_glob_output_that_would_match_the_plans_own_files_leaves_them_out(change: Callable[..., Path]) -> None:
    repo = change()

    def setup(p: Any) -> None:
        done("N01-clarify")(p)
        next(n for n in p["nodes"] if n["id"] == "N02-requirements")["outputs"] = ["**"]

    edit(repo, setup, "chore: phase 0, an output of everything (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    put_review(repo)
    edit(repo, lambda p: p["nodes"][2].update(description="edited after the review"), "chore(harness): another write")
    put(repo, f"{CHG}/scratch.txt", "not an output of N02\n")
    complete(repo, "N02-requirements", catalogue=CATALOGUE)
    assert f"{CHG}/scratch.txt" not in shown(repo)


# gates.test.ts 771
def test_complete_refuses_a_verdict_whose_commit_is_not_in_the_branch(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, done("N01-clarify"), "chore: phase 0 (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    claimed = git(repo, "rev-parse", "HEAD")
    put(repo, "notes.md", "a commit the branch will lose\n")
    commit(repo, "docs: node work (to be cherry-picked)", "notes.md")
    put_review(repo)
    lost = git(repo, "rev-parse", "--short=7", "HEAD")
    git(repo, "reset", "-q", "--hard", claimed)  # the verdict file is untracked and survives
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert (
        f"critic-verdict: the verdict's commit {lost} is not in this branch: merge the node's branch with git merge "
        "--no-ff (a cherry-pick copies the commits, so the verdict no longer names one of them)" in str(err)
    )
    # a commit git does not have is not in the branch either (fails closed)
    v = json.loads(read(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json"))
    put(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json", json.dumps({**v, "reviewedCommit": "f" * 40}))
    assert "the verdict's commit fffffff is not in this branch" in str(
        refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    )


def test_an_attestation_names_its_own_commit_and_is_not_held_to_the_outputs(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(repo, "N01-clarify", "clarified", reviewedCommit=git(repo, "rev-parse", "HEAD"))
    put(repo, f"{CHG}/clarifications.md", "## Q1. Scope?\n**Answer:** as written\n")
    commit(repo, "docs: clarifications after the attestation", f"{CHG}/clarifications.md")
    assert complete(repo, "N01-clarify", catalogue=CATALOGUE)["status"] == "complete"


def test_a_node_without_outputs_in_the_repository_commits_only_its_verdicts(change: Callable[..., Path]) -> None:
    repo = change()
    edit(repo, lambda p: p["nodes"][0].update(outputs=["../outside/x.md"]), "chore: outputs outside (fixture)")
    claim(repo, "N01-clarify", run_id="r", catalogue=CATALOGUE)
    put_verdict(repo, "N01-clarify", "clarified")
    complete(repo, "N01-clarify", catalogue=CATALOGUE)
    # and the run's record (D-52, PR 6b)
    assert sorted(f for f in shown(repo) if f) == [
        f"{CHG}/plan.json",
        f"{CHG}/runs/r.json",
        f"{CHG}/verdicts/N01-clarify.clarified.json",
    ]


def test_a_phase_3_verdict_recorded_against_an_earlier_freeze_is_invalid(tmp_path: Path) -> None:
    record = f"{CHG}/spec-freeze.json"
    put(tmp_path, record, "{}\n")
    design = {
        "id": "N06-design",
        "kind": "agent",
        "agent": "drawio-architect",
        "phase": "3",
        "gates": ["critic-verdict"],
    }
    a = ActivePlan(
        tmp_path, "CHG-0001", f"{CHG}/plan.json", {"changeId": "CHG-0001", "nodes": [design], "specFreeze": record}
    )
    v = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": "N06-design",
        "gate": "critic-verdict",
        "verdict": "pass",
        "reviewer": {
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": "c1"},
        },
        "authors": [{**AUTHOR, "agent": "drawio-architect"}],
        "createdAt": "2026-10-24T12:00:00Z",
        "findings": [],
    }
    put(tmp_path, f"{CHG}/verdicts/N06-design.critic-verdict.json", json.dumps(v))
    [problem] = gate_problems(a, None, design, CATALOGUE)
    assert (problem.kind, problem.detail) == ("invalid", "invalid (stale: recorded against no freeze)")


def test_the_validator_nodes_outputs_include_the_conformance_register() -> None:
    validator = {"id": "N12-validate", "agent": "validator", "phase": "6", "outputs": [f"{CHG}/conformance.json"]}
    other = {"id": "N13-docs", "agent": "okf-documenter", "phase": "8", "outputs": ["docs/"]}
    plan = {"changeId": "CHG-0001", "nodes": [validator, other]}
    assert node_outputs(plan, validator) == [f"{CHG}/conformance.json", f"{SPEC}/conformance.md"]
    assert node_outputs(plan, other) == ["docs/"]
    assert node_outputs({"changeId": "CHG-0001", "nodes": [other]}, other) == ["docs/"]


def test_a_review_that_names_no_reviewed_commit_does_not_count(change: Callable[..., Path]) -> None:
    """Fails closed (rule 21): gate record always names it; upstream skipped the coverage check without it."""
    repo = change()
    edit(repo, done("N01-clarify"), "chore: phase 0 (fixture)")
    claim(repo, "N02-requirements", run_id="r1", catalogue=CATALOGUE)
    put_review(repo)
    file = f"{CHG}/verdicts/N02-requirements.critic-verdict.json"
    v = json.loads(read(repo, file))
    del v["reviewedCommit"]
    put(repo, file, json.dumps(v))
    err = refusal(lambda: complete(repo, "N02-requirements", catalogue=CATALOGUE))
    assert str(err) == (
        "N02-requirements cannot complete: critic-verdict: a review names the commit it reviewed (reviewedCommit)"
    )
