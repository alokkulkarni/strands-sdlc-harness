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

from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.evidence import evidence_attach
from sdlc_state.gate_record import RecordOptions, gate_record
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
