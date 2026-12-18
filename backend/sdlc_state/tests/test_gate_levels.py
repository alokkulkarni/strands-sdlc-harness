"""Three-level branching, PR 7c (carried D-48, SH-ADR-0018, SDD 02 §6; REQ-ORC-014, REQ-GOV-002, REQ-GOV-005,
REQ-GOV-006, REQ-STA-001): the state library's own commit of a three-level change's state, gate record on node and
phase pull requests with binding rule A, and gate verify's `branching` check.

Ported from sdlc-harness `21adf8c` `packages/cli/test/branches.test.ts`, `pr-levels.test.ts` and
`pr-levels-edges.test.ts`, each case citing its upstream line. Upstream drives the levels through `harness pr open`
(M06, `pr_open`) and `harness merge` (merge_request, PR 8b); here the fixtures push a node's commits from a clone (the
run's own git directory, M07), merge node and phase PRs by hand as merge_request will (a merge commit whose second
parent is the head the plan records, GitHub's merge of the PR, the approving review recorded) and keep the PRs on a
fake GitHub (D-50).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from gate_hooks import AUTHOR, SESSIONS, record, review, started
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError
from sdlc_state.evidence import evidence_attach
from sdlc_state.gate_record import Recorded, RecordOptions, gate_record
from sdlc_state.github import PullRequest, Review
from sdlc_state.plan_md import plan_md
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    CHG,
    SPEC,
    commit,
    extended,
    head,
    on_origin,
    origin_of,
    plan,
    requirements_claimed,
    save,
    three,
)


def tool(agent: str) -> str:
    return json.dumps({"verdict": "pass", "reviewer": {"kind": "tool", "id": agent}, "findings": []})


def clarifications_committed(repo: Path) -> None:
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\n## Q1. Scope?\n\n**Answer:** As written.\n")
    commit(repo, "chore(harness): clarifications (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)


def last_commit_paths(repo: Path) -> list[str]:
    return sorted(git(repo, "show", "--name-only", "--no-renames", "--format=", "HEAD").split())


# --- the state library's own commit (SDD 02 §6 "State lives on the change branch") ----------------------------------


# branches.test.ts:638
def test_a_gate_verdict_a_three_level_change_records_is_committed_and_pushed(three: Callable[..., Path]) -> None:  # noqa: F811
    repo = three()
    clarifications_committed(repo)
    gate_record(
        repo,
        None,
        RecordOptions("N01-clarify", "clarified", tool("orchestrator")),
        catalogue=CATALOGUE,
        github=FakeGitHub(),
    )
    assert git(repo, "status", "--porcelain") == ""
    assert last_commit_paths(repo) == [f"{CHG}/verdicts/N01-clarify.clarified.json"]
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): record N01-clarify.clarified"
    assert on_origin(origin_of(repo), BRANCH) == head(repo)


# branches.test.ts:382 and 681, their commit of plan md's files (7a's fixtures committed them by hand)
def test_plan_md_commits_and_pushes_its_files_in_a_three_level_change_and_a_rerun_commits_nothing(
    extended: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = extended()
    written = plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")
    assert git(repo, "status", "--porcelain") == ""
    assert last_commit_paths(repo) == sorted([written.index, *written.written])
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): plan files"
    assert on_origin(origin_of(repo), BRANCH) == head(repo)
    before = head(repo)
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")  # the same run: the same files
    assert (head(repo), git(repo, "status", "--porcelain")) == (before, "")


# branches.test.ts:1158 and 1174, the commit on the change branch (from a node worktree: M07)
def test_evidence_attach_commits_and_pushes_its_copy_and_record_in_a_three_level_change(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    put(repo, "reports/junit.xml", "<testsuite tests='1' failures='0'/>\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "test: a report (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    entry = evidence_attach(repo, None, kind="test-report", path="reports/junit.xml")
    assert git(repo, "status", "--porcelain") == ""
    assert last_commit_paths(repo) == sorted([entry["path"], f"{CHG}/evidence/attachments.json"])
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): attach junit.xml"
    assert on_origin(origin_of(repo), BRANCH) == head(repo)


# New (owner decision 2026-12-18): a plan without branching keeps the earlier model, its state committed by the caller
def test_a_plan_without_branching_leaves_the_state_it_writes_for_its_caller_to_commit(
    extended: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = extended(earlier=True)
    before = head(repo)
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o-1")
    assert head(repo) == before
    assert f"{SPEC}/plan.md" in git(repo, "status", "--porcelain", "--untracked-files=all")
    assert read(repo, f"{SPEC}/plan.md")


# --- gate record on node and phase pull requests (SDD 02 §6 "Human gates on the PR of what they approve") ----------

SLUG = "acme/shop"
URL = f"https://github.com/{SLUG}.git"


def on_github(repo: Path) -> None:
    """origin on GitHub at acme/shop, served from the fixture's bare repository (as gate_hooks.github_origin)."""
    git(repo, "remote", "set-url", "origin", URL)
    git(repo, "config", f"url.{origin_of(repo)}.insteadOf", URL)


def authored(repo: Path, agent: str, run: str, before: str, after: str) -> None:
    """The hook's records of a run that made the commits before..after (in its own git directory, M07): its session
    and its HEAD move, kept in the main checkout as a worktree agent's are."""
    started(repo, agent, run)
    move = {"changeId": "CHG-0001", "agent": agent, "agentRunId": run, "from": before, "to": after, "at": "x"}
    put(repo, f"{SESSIONS}/commits/CHG-0001/{run}.jsonl", f"{json.dumps(move)}\n")


def requirements_reviewable(three: Callable[..., Path], where: Path) -> tuple[Path, str]:  # noqa: F811
    """N02's run committed its output on its node branch (upstream's `nodeAwaiting` before the review), the hook's
    records of that run kept. Returns the change's checkout and the node branch's head."""
    repo, run = requirements_claimed(three, where)
    node_head = head(run)
    authored(repo, "requirements-analyst", "a1", head(run, "HEAD~1"), node_head)
    return repo, node_head


# pr-levels-edges.test.ts:97
def test_a_review_of_a_writer_node_covers_its_node_branchs_head_never_another_commit(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, node_head = requirements_reviewable(three, tmp_path / "run")
    with pytest.raises(RefusedError, match=r"a review of N02-requirements covers its node branch's head"):
        record(repo, "N02-requirements", "critic-verdict", review(reviewedCommit=head(repo)))
    r = record(repo, "N02-requirements", "critic-verdict", review())
    assert r.verdict["reviewedCommit"] == node_head
    assert r.verdict["authors"] == [AUTHOR]
    assert last_commit_paths(repo) == [f"{CHG}/verdicts/N02-requirements.critic-verdict.json"]


# New (upstream's writerHead refusal, untested there): a node branch gone from origin has no head to review
def test_a_review_of_a_writer_node_whose_branch_is_not_on_origin_is_refused(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_reviewable(three, tmp_path / "run")
    git(repo, "push", "-q", "origin", "--delete", f"{BRANCH}--N02-requirements")
    with pytest.raises(RefusedError, match=rf"{BRANCH}--N02-requirements is not on origin: push the node's work"):
        record(repo, "N02-requirements", "critic-verdict", review())


def spec_waiting(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    *cuts: tuple[int, str, str],
) -> Path:
    """Phases 0-2's agent nodes complete and the spec-freeze gate waiting, on GitHub, the plan recording phase 2's
    `cuts` (PR number, status, branch suffix), each pushed and recorded at the change branch's head: upstream's p2-spec
    PR opened by `pr open --phase 2`."""
    repo = three()
    on_github(repo)
    p = plan(repo)
    for n in p["nodes"]:
        if n["kind"] != "human-gate":
            n["status"] = "complete"
    at = head(repo)
    p["phases"] = []
    for number, status, suffix in cuts:
        branch = f"{BRANCH}--p2-spec{suffix}"
        git(repo, "push", "-q", "origin", f"{at}:refs/heads/{branch}")
        p["phases"].append({"phase": "2", "branch": branch, "status": status, "pr": {"number": number, "head": at}})
    save(repo, p, "chore(harness): phase 2's nodes merged, its PR open (fixture)")
    return repo


def approval(number: int, review_id: int, login: str, commit_: str, branch: str) -> FakeGitHub:
    url = f"https://github.com/{SLUG}/pull/{number}#pullrequestreview-{review_id}"
    the_pr = PullRequest(number, branch, BRANCH, "open", auto_merge=False, head_repo=SLUG, author="dev")
    return FakeGitHub(
        prs=[the_pr],
        reviews_of={number: [Review(review_id, login, "APPROVED", commit_, "2026-12-18T10:00:00Z", url)]},
    )


def freeze_approval(repo: Path, gh: FakeGitHub, *, pr: int | None = None, ref: str | None = None) -> Recorded:
    verdict = {"verdict": "pass", "reviewer": {"id": "@po"}, "reviewedCommit": head(repo), "findings": []}
    return record(repo, "N04-spec-freeze", "spec-freeze-approval", verdict, human=True, pr=pr, ref=ref, github=gh)


# pr-levels-edges.test.ts:307 (its `approvals list` half: M06 and M13)
def test_a_gate_given_on_a_phase_pr_is_recorded_from_that_pr_only_never_a_ref(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = spec_waiting(three, (7, "pr-open", ""))
    ref = f"https://github.com/{SLUG}/pull/7#pullrequestreview-9"
    with pytest.raises(
        RefusedError, match=r"spec-freeze-approval is given on its phase's PR in CHG-0001: .*--human --pr"
    ):
        freeze_approval(repo, FakeGitHub(), ref=ref)


# pr-levels.test.ts:479, its approval half (the re-freeze's merges: PR 8b): bound to the head the plan records
def test_a_phase_pr_gate_is_read_from_the_pr_the_plan_records_and_bound_to_its_recorded_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    s1 = f"{BRANCH}--p2-spec-s1"
    repo = spec_waiting(three, (6, "merged", ""), (8, "pr-open", "-s1"))
    recorded = plan(repo)["phases"][1]["pr"]["head"]
    # the earlier p2-spec PR is not the one the plan records for the gate now
    with pytest.raises(RefusedError, match=r"PR #6 is not the PR the plan records for spec-freeze-approval: PR #8"):
        freeze_approval(repo, approval(6, 3, "po", recorded, f"{BRANCH}--p2-spec"), pr=6)
    # an approval of another commit than the recorded head counts for nothing
    with pytest.raises(RefusedError, match=r"no approving review by @po, @tl on PR #8 of its recorded head"):
        freeze_approval(repo, approval(8, 4, "po", head(repo), s1), pr=8)
    r = freeze_approval(repo, approval(8, 5, "po", recorded, s1), pr=8)
    assert r.verdict["reviewedCommit"] == recorded
    assert r.verdict["reviewer"]["reference"] == f"https://github.com/{SLUG}/pull/8#pullrequestreview-5"
    assert last_commit_paths(repo) == [f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json"]


# New (upstream's gatePr, untested there): no open PR for the gate's phase
def test_a_phase_pr_gate_with_no_open_pr_of_its_phase_is_refused(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = spec_waiting(three, (6, "merged", ""))
    with pytest.raises(RefusedError, match=r"spec-freeze-approval is given on phase 2's PR, and none is open"):
        freeze_approval(repo, FakeGitHub(), pr=6)


# gate-binding rule A on a phase PR (D-48; upstream waitingOnPhase, its cases in pr-levels.test.ts:479's set-up)
def test_a_phase_pr_approval_binds_only_while_the_gate_waits_on_the_change_branchs_plan(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = spec_waiting(three, (7, "pr-open", ""))
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N03-spec")["status"] = "running"
    save(repo, p, "chore(harness): the spec reopened (fixture)")
    recorded = plan(repo)["phases"][0]["pr"]["head"]
    with pytest.raises(RefusedError, match=r"N04-spec-freeze is not yet waiting \(N03-spec not complete\)"):
        freeze_approval(repo, approval(7, 5, "po", recorded, f"{BRANCH}--p2-spec"), pr=7)
