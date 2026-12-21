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

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from gate_hooks import AUTHOR, SESSIONS, record, review, started
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError
from sdlc_state.evidence import evidence_attach
from sdlc_state.gate_record import Recorded, RecordOptions, gate_record
from sdlc_state.gate_verify import gate_verify
from sdlc_state.git import git_ok
from sdlc_state.github import PullRequest, Review
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_md import plan_md
from sdlc_state.plan_write import commit_state
from sdlc_state.pr_levels import _merged_by_hand, writer_head
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    CHG,
    SPEC,
    clone_of,
    commit,
    extended,
    head,
    on_origin,
    origin_of,
    plan,
    requirements_claimed,
    save,
    take,
    three,
)

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")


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
    profile: str = "lite",
) -> Path:
    """Phases 0-2's agent nodes complete and the spec-freeze gate waiting, on GitHub, the plan recording phase 2's
    `cuts` (PR number, status, branch suffix): upstream's p2-spec PR opened by `pr open --phase 2`. A merged cut's head
    is the change branch's; an open cut's is a commit only that cut has (its node PRs merged, not yet the change
    branch's)."""
    repo = three(profile=profile)
    on_github(repo)
    p = plan(repo)
    for n in p["nodes"]:
        if n["kind"] != "human-gate":
            n["status"] = "complete"
    at = head(repo)
    p["phases"] = []
    for number, status, suffix in cuts:
        branch = f"{BRANCH}--p2-spec{suffix}"
        cut_head = at
        if status != "merged":
            put(repo, f"{SPEC}/sdd.md", f"# SDD of {branch}\n")
            commit(repo, f"Merge the spec node's PR into {branch} (fixture)")
            cut_head = head(repo)
            git(repo, "reset", "-q", "--hard", at)
        git(repo, "push", "-q", "origin", f"{cut_head}:refs/heads/{branch}")
        p["phases"].append(
            {"phase": "2", "branch": branch, "status": status, "pr": {"number": number, "head": cut_head}}
        )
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
    assert not git_ok(repo, ["merge-base", "--is-ancestor", recorded, "HEAD"])  # the cut's head is not merged yet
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


# pr-levels-edges.test.ts:470, its head half (the merge refusal: PR 8b): the architecture amended by a re-freeze is
# reviewed at the draft run's head
def test_a_refreeze_amending_the_solution_architecture_is_reviewed_at_the_draft_runs_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    s1 = f"{BRANCH}--N03-spec-s1"
    git(repo, "push", "-q", "origin", f"{head(repo)}:refs/heads/{BRANCH}--N05-solution-arch")
    put(repo, "docs/architecture/solution.md", "# Accounts\n\nThe system, amended.\n")
    commit(repo, "docs: the draft's architecture (fixture)")
    git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{s1}")
    draft_head = head(repo)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    p = plan(repo)
    claim = {"runId": "sa-2", "executor": "claude-code", "leaseUntil": "2099-01-01T00:00:00.000Z"}
    for n in p["nodes"]:
        n["status"] = "complete"
        if n["id"] == "N03-spec":
            n.update(branch=s1, claim=claim)
        if n["id"] == "N05-solution-arch":
            n.update(branch=f"{BRANCH}--N05-solution-arch", pr={"number": 3, "head": head(repo)})
    save(repo, p, "chore(harness): the re-freeze's draft run (fixture)")
    a = active_plan(repo, None)
    arch = next(n for n in a.plan["nodes"] if n["id"] == "N05-solution-arch")
    assert writer_head(a, arch) == draft_head
    spec = next(n for n in a.plan["nodes"] if n["id"] == "N03-spec")
    assert writer_head(a, spec) == draft_head  # the draft run's own node


# --- gate verify's `branching` check (SDD 02 §6 "Enforcement") -----------------------------------------------------


def github_pr(gh: FakeGitHub, number: int, branch: str, base: str, *, merge_commit: str, approved: str) -> str:
    """PR `number` merged by GitHub with `merge_commit`, @tl's approval of `approved` among its reviews."""
    url = f"https://github.com/{SLUG}/pull/{number}#pullrequestreview-{number * 10}"
    gh.prs.append(
        PullRequest(number, branch, base, "merged", False, head_repo=SLUG, author="dev", merge_commit=merge_commit)
    )
    gh.reviews_of[number] = [Review(number * 10, "tl", "APPROVED", approved, "2026-12-18T10:00:00Z", url)]
    return url


def node_merged(repo: Path, gh: FakeGitHub, node_id: str, number: int, run: Path, node_head: str) -> None:
    """`node_id`'s pushed head merged into its phase branch from `run` as merge_request will (PR 8b): a merge commit
    whose second parent is the node's head, GitHub's merge of the PR, a listed approver's approval of that head
    recorded, the node complete."""
    cut = next(c["branch"] for c in plan(repo)["phases"] if c["status"] != "merged")
    git(run, "fetch", "-q", "origin")
    git(run, "switch", "-q", cut)
    git(run, "merge", "-q", "--ff-only", f"origin/{cut}")
    git(run, "merge", "-q", "--no-ff", "-m", f"Merge pull request #{number}", node_head)
    git(run, "push", "-q", "origin", cut)
    url = github_pr(gh, number, f"{BRANCH}--{node_id}", cut, merge_commit=head(run), approved=node_head)
    p = plan(repo)
    n = next(x for x in p["nodes"] if x["id"] == node_id)
    n.update(status="complete", pr={"number": number, "head": node_head, "review": url})
    n.pop("claim", None)
    save(repo, p, f"chore(harness): merge {node_id}'s PR #{number} (fixture)")


def node_pushed(repo: Path, node_id: str, run: Path, commits: list[tuple[str, str]]) -> str:
    """`node_id` claimed and its run's `commits` (path, message) pushed on its node branch; returns its head."""
    take(repo, node_id, run_id=f"run-{node_id}")
    clone_of(repo, run)
    git(run, "switch", "-q", f"{BRANCH}--{node_id}")
    for path, message in commits:
        put(run, path, f"{message}\n")
        git(run, "add", "-A")
        git(run, "commit", "-q", "-m", message)
    git(run, "push", "-q", "origin", f"{BRANCH}--{node_id}")
    return head(run)


def merged_phase(
    repo: Path, gh: FakeGitHub, phase: str, number: int, *, record: bool = True, status: str = "merged"
) -> str:
    """Phase `phase`'s open cut merged into the change branch with a merge commit and, with `record`, recorded as
    merge_request will (PR 8b), its status `status`. Returns the phase's merged head."""
    p = plan(repo)
    cut = next(c for c in reversed(p["phases"]) if c["phase"] == phase and c["status"] != "merged")
    git(repo, "fetch", "-q", "origin", cut["branch"])
    phase_head = head(repo, "FETCH_HEAD")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", f"Merge pull request #{number}", phase_head)
    url = github_pr(gh, number, cut["branch"], BRANCH, merge_commit=head(repo), approved=phase_head)
    if record:
        p = plan(repo)
        cut = next(c for c in p["phases"] if c["branch"] == cut["branch"])
        cut.update(status=status, pr={"number": number, "head": phase_head, "review": url})
        save(repo, p, f"chore(harness): merge phase {phase}'s PR #{number} (fixture)")
    else:
        git(repo, "push", "-q", "origin", BRANCH)
    return phase_head


REQS = "# Requirements\n\n## REQ-X-001 X\n- AC-1: works\n"
TAGGED = "docs: the requirements\n\nHarness-Node: N02-requirements"


def phase0_done(three: Callable[..., Path]) -> tuple[Path, FakeGitHub]:  # noqa: F811
    repo = three()
    on_github(repo)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N01-clarify")["status"] = "complete"
    save(repo, p, "chore(harness): phase 0 done (fixture)")
    return repo, FakeGitHub()


def through_phase1(three: Callable[..., Path], where: Path) -> tuple[Path, FakeGitHub]:  # noqa: F811
    """Upstream's `throughPhase1`: phase 0 done, the requirements node's PR merged into p1-requirements and that phase's
    PR into the change branch, each recorded with its approval, on GitHub."""
    repo, gh = phase0_done(three)
    run = where / "n02"
    node_head = node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    merged_phase(repo, gh, "1", 2)
    return repo, gh


def branching(repo: Path, gh: FakeGitHub) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=gh, gate="branching")


# New (the positive control): a change whose levels were all merged as merge_request merges passes
def test_a_change_merged_through_node_and_phase_prs_passes_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    assert branching(repo, gh) == []


# pr-levels-edges.test.ts:234
def test_the_branching_check_fails_closed_when_github_cannot_be_read_and_on_a_commit_outside_the_state_paths(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    gh.unreadable = True
    assert any(re.search(r"branching: phase PR #2 .*cannot read PR #2.*502", f) for f in branching(repo, gh))
    gh.unreadable = False
    git(repo, "remote", "set-url", "origin", str(origin_of(repo)))
    assert any("origin is not on GitHub" in f for f in branching(repo, gh))
    on_github(repo)
    put(repo, "README.md", "edited on the change branch\n")
    commit(repo, "docs: straight onto the change branch")
    found = branching(repo, gh)
    assert any(re.search(r"changes README\.md: the change branch takes only merges", f) for f in found)


# pr-levels-edges.test.ts:403 (no plan create commit moves an intent here: intents are M13's)
def test_a_commit_on_the_change_branch_dressed_as_plan_creates_is_no_state_commit(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    put(repo, f"{SPEC}/intent.md", "# Intent\n")
    commit(repo, "chore(harness): plan CHG-0001 — forged")
    assert any(re.search(r"intent\.md: the change branch takes only merges", f) for f in branching(repo, gh))


# pr-levels.test.ts:394
def test_a_phase_pr_merged_outside_merge_request_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    node_head = node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    merged_phase(repo, gh, "1", 2, record=False)  # a person merged it on GitHub
    found = branching(repo, gh)
    assert any(re.search(r"branching: .*no recorded phase PR's head.*merged outside merge_request", f) for f in found)


# pr-levels.test.ts:394, upstream's own arm: the PR recorded, its merge not
def test_a_phase_pr_recorded_but_not_as_merged_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    node_head = node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    merged_phase(repo, gh, "1", 2, status="pr-open")
    found = branching(repo, gh)
    want = r"merges phase PR #2 \(.*p1-requirements\), which merge_request has not recorded as merged"
    assert any(re.search(want, f) for f in found), found


# New (upstream's nodeCommitProblems; its cases through gate verify --node: PR 8b): a node's own commits
def test_a_node_commit_without_its_line_touching_state_or_outside_its_outputs_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    commits = [
        (f"{SPEC}/requirements.md", "docs: untagged"),
        (f"{CHG}/notes.md", "chore: state\n\nHarness-Node: N02-requirements"),
        ("src/Main.java", "feat: not its output\n\nHarness-Node: N02-requirements"),
    ]
    node_head = node_pushed(repo, "N02-requirements", run, commits)
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    merged_phase(repo, gh, "1", 2)
    found = "\n".join(branching(repo, gh))
    assert re.search(r'N02-requirements: \w+ \("docs: untagged"\) carry no Harness-Node: N02-requirements', found)
    assert re.search(r'N02-requirements: \w+ \("chore: state"\) change the change\'s state', found)
    assert re.search(r'N02-requirements: \w+ \("feat: not its output"\) change paths outside its outputs', found)


# New (upstream's recordedReviewProblems, untested there): the recorded review re-read from GitHub
def test_a_recorded_review_that_github_does_not_bear_out_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    kept = gh.reviews_of[2][0]
    gh.reviews_of[2] = [Review(20, "eve", "COMMENTED", "0" * 40, kept.submitted_at, kept.url)]
    found = "\n".join(branching(repo, gh))
    assert "its recorded review is by @eve, who is not a listed approver" in found
    assert "its recorded review is COMMENTED, not an approval" in found
    assert "its recorded review covers 000000000000, not the merged head" in found
    gh.reviews_of[2] = [kept]
    pr = next(x for x in gh.prs if x.number == 1)
    gh.prs[gh.prs.index(pr)] = PullRequest(1, pr.head, pr.base, "merged", False, head_repo=SLUG, merge_commit="1" * 40)
    found = "\n".join(branching(repo, gh))
    assert "is not GitHub's merge of PR #1 (111111111111): a merge made outside merge_request" in found


# New (upstream's phaseHistoryProblems, untested there): a phase branch takes only merges of recorded node PRs
def test_a_commit_pushed_straight_onto_a_phase_branch_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    node_head = node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    node_merged(repo, gh, "N02-requirements", 1, run, node_head)
    cut = f"{BRANCH}--p1-requirements"
    put(run, f"{SPEC}/requirements.md", "edited on the phase branch\n")
    git(run, "commit", "-q", "-am", "docs: straight onto the phase branch")
    git(run, "push", "-q", "origin", cut)
    merged_phase(repo, gh, "1", 2)
    found = "\n".join(branching(repo, gh))
    assert re.search(rf"branching: \w+ on {re.escape(cut)} is no merge of a node PR", found)


def refrozen(repo: Path, draft_text: str, spec_text: str) -> str:
    """freeze's re-freeze commit (its subject, the draft removed, the spec file written, the record naming its hash)
    after a commit that brought the draft; returns the re-freeze commit's subject."""
    draft = "docs/proposals/CHG-0001/supersede-1"
    put(repo, f"{draft}/requirements.md", draft_text)
    commit(repo, "docs: the draft (fixture)")
    git(repo, "rm", "-q", "-r", draft)
    put(repo, f"{SPEC}/requirements.md", spec_text)
    digest = hashlib.sha256(spec_text.encode()).hexdigest()
    put(repo, f"{CHG}/spec-freeze.json", json.dumps({"files": {f"{SPEC}/requirements.md": digest}}))
    p = plan(repo)
    p["specFreeze"] = f"{CHG}/spec-freeze.json"
    put(repo, f"{CHG}/plan.json", json.dumps(p, indent=2) + "\n")
    subject = f"chore(harness): re-freeze CHG-0001 from {draft}"
    commit(repo, subject)
    return subject


# New (upstream's ownCommitProblem and refreezeCopyHolds, untested there): freeze's re-freeze commit is the library's
# own when its spec files are the draft's bytes, as its record hashes them
def test_a_refreeze_commit_is_the_state_librarys_own_only_when_it_copies_the_draft_byte_for_byte(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    subject = refrozen(repo, REQS + "## REQ-X-002 Y\n- AC-1: also\n", REQS + "## REQ-X-002 Y\n- AC-1: also\n")
    found = branching(repo, gh)
    assert any('("docs: the draft (fixture)")' in f for f in found)
    assert not any(subject in f for f in found)
    subject = refrozen(repo, REQS + "## REQ-X-003 Z\n", REQS + "## REQ-X-003 Z, changed on the way\n")
    assert any(subject in f and "the change branch takes only merges" in f for f in branching(repo, gh))


# New (upstream's approvalChange, untested there): a regulated approval given on a phase PR is re-read on that PR, by
# gate record and by gate verify (REQ-GOV-002)
def test_a_regulated_phase_pr_approval_is_re_read_on_the_phase_pr_it_was_given_on(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = spec_waiting(three, (8, "pr-open", "-s1"), profile="regulated")
    s1 = f"{BRANCH}--p2-spec-s1"
    recorded = plan(repo)["phases"][0]["pr"]["head"]
    gh = approval(8, 5, "po", recorded, s1)
    freeze_approval(repo, gh, pr=8)
    found = gate_verify(repo, None, catalogue=CATALOGUE, github=gh, gate="spec-freeze-approval")
    assert not [f for f in found if "PR #8" in f], found
    # the same review on a PR whose head and base are the change's is not the approval the verdict names
    the_pr = gh.prs[0]
    gh.prs[0] = PullRequest(8, BRANCH, "develop", "open", auto_merge=False, head_repo=SLUG, author="dev")
    found = gate_verify(repo, None, catalogue=CATALOGUE, github=gh, gate="spec-freeze-approval")
    assert [f for f in found if "PR #8" in f], found
    gh.prs[0] = the_pr


# New (validator m-3; upstream's commitState refusal): a path neither written nor tracked is refused, nothing committed
def test_the_state_library_refuses_to_commit_a_path_it_never_wrote(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    before = head(repo)
    with pytest.raises(RefusedError, match=rf"{CHG}/nowhere.json is not in .*: nothing of it to commit"):
        commit_state(repo, None, [f"{CHG}/nowhere.json"], "nothing")
    assert head(repo) == before


# --- review round 1 (critic F-1, F-3; SH-02 §6 "The base moves") ---------------------------------------------------


def base_moved(repo: Path, path: str = "docs/notes.md") -> str:
    """A commit on the base, on origin; returns it. The change branch is left checked out."""
    git(repo, "switch", "-q", "develop")
    put(repo, path, "the base moved\n")
    commit(repo, "docs: the base moves (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    moved = head(repo)
    git(repo, "switch", "-q", BRANCH)
    return moved


def forged_merge(repo: Path, second: str, path: str) -> str:
    """A merge of HEAD and `second` whose tree also holds `path`, made with commit-tree (an "evil merge")."""
    merging = not git_ok(repo, ["merge-base", "--is-ancestor", second, "HEAD"])
    if merging:
        git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-commit", second)
    put(repo, path, "not what either parent brought\n")
    git(repo, "add", "-A")
    tree = git(repo, "write-tree")
    c = git(repo, *IDENTITY, "commit-tree", tree, "-p", "HEAD", "-p", second, "-m", "Merge the base")
    if merging:
        git(repo, "merge", "--abort")
    git(repo, "reset", "-q", "--hard", c)
    return c


# New (critic F-3): merge_request --base's clean merge of the base passes
def test_a_clean_merge_of_the_base_passes_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    moved = base_moved(repo)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge the base", moved)
    assert branching(repo, gh) == []


# New (critic F-1, security review): a merge of the base that adds content of its own fails (SH-02 §6: the base
# reaches the change branch only through the CLI's clean merge; a conflict is resolved on a node branch)
def test_a_merge_of_the_base_with_content_of_its_own_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    moved = base_moved(repo)
    forged_merge(repo, moved, "src/Backdoor.java")
    found = branching(repo, gh)
    assert any(re.search(r"merges the base with changes of its own \(src/Backdoor\.java\)", f) for f in found), found


# New (critic F-3): an octopus merge on the change branch fails
def test_an_octopus_merge_on_the_change_branch_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    one = base_moved(repo, "docs/one.md")
    git(repo, "switch", "-q", "-c", "side", f"{one}~1")  # beside the base's new commit, so neither head is the other's
    put(repo, "docs/two.md", "two\n")
    commit(repo, "docs: two (fixture)")
    two = head(repo)
    git(repo, "switch", "-q", BRANCH)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Octopus", one, two)
    assert any("is an octopus merge: merge_request makes none" in f for f in branching(repo, gh))


# New (critic F-1, its node-branch half): a merge on a node branch may resolve what it merges, but the paths it changes
# beyond the automatic merge are the node's own, held to its outputs
def test_a_merge_on_a_node_branch_with_content_outside_its_outputs_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    fork = git(run, "merge-base", "HEAD", "origin/develop")
    forged_merge(run, fork, "src/Backdoor.java")
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    node_merged(repo, gh, "N02-requirements", 1, run, head(run))
    merged_phase(repo, gh, "1", 2)
    found = "\n".join(branching(repo, gh))
    assert re.search(
        r"N02-requirements: merge \w+ changes paths of its own outside its outputs .*src/Backdoor\.java", found
    )


# New (critic F-3): a re-freeze copy whose spec file is the draft's but not the hash its freeze record names fails
def test_a_refreeze_commit_whose_record_names_another_hash_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = through_phase1(three, tmp_path)
    text = REQS + "## REQ-X-004 W\n"
    subject = refrozen(repo, text, text)
    record = json.loads(read(repo, f"{CHG}/spec-freeze.json"))
    record["files"][f"{SPEC}/requirements.md"] = "0" * 64
    put(repo, f"{CHG}/spec-freeze.json", json.dumps(record))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
    assert any(subject in f for f in branching(repo, gh))
    record["files"] = ["not", "a", "mapping"]
    put(repo, f"{CHG}/spec-freeze.json", json.dumps(record))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
    assert any(subject in f for f in branching(repo, gh))  # a malformed record fails the check, never raises


# New (critic F-2; upstream's mainCheckoutOnly): off the change branch, a three-level state write refuses before it
# writes anything
def test_a_three_level_state_write_off_the_change_branch_writes_nothing(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    clarifications_committed(repo)
    git(repo, "switch", "-q", "--detach")
    verdict = f"{CHG}/verdicts/N01-clarify.clarified.json"
    o = RecordOptions("N01-clarify", "clarified", tool("orchestrator"))
    with pytest.raises(RefusedError, match=r"plan writes for CHG-0001 happen only on .*a detached HEAD"):
        gate_record(repo, "CHG-0001", o, catalogue=CATALOGUE, github=FakeGitHub())
    assert not (repo / verdict).exists()
    with pytest.raises(RefusedError, match=r"happen only on"):
        plan_md(repo, catalogue=CATALOGUE, change="CHG-0001", agent="orchestrator", run_id="o-1")
    put(repo, "reports/junit.xml", '<testsuite tests="1" failures="0"><testcase name="t"/></testsuite>\n')
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "test: a report (fixture)")
    with pytest.raises(RefusedError, match=r"happen only on"):
        evidence_attach(repo, "CHG-0001", kind="test-report", path="reports/junit.xml")
    assert git(repo, "status", "--porcelain") == ""


# New (validator m-9): a node branch's merge may not bring the change's state, nor be an octopus merge
def test_a_node_branch_merge_bringing_state_or_an_octopus_merge_fails_the_branching_check(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh = phase0_done(three)
    run = tmp_path / "n02"
    node_pushed(repo, "N02-requirements", run, [(f"{SPEC}/requirements.md", TAGGED)])
    fork = git(run, "merge-base", "HEAD", "origin/develop")
    forged_merge(run, fork, f"{CHG}/sneaked.json")
    tree = git(run, "rev-parse", "HEAD^{tree}")
    octopus = git(run, *IDENTITY, "commit-tree", tree, "-p", "HEAD", "-p", fork, "-p", f"{fork}~1", "-m", "Octopus")
    git(run, "reset", "-q", "--hard", octopus)
    git(run, "push", "-q", "origin", f"{BRANCH}--N02-requirements")
    node_merged(repo, gh, "N02-requirements", 1, run, head(run))
    merged_phase(repo, gh, "1", 2)
    found = "\n".join(branching(repo, gh))
    assert re.search(rf"N02-requirements: merge \w+ changes the change's state \(.*{CHG}/sneaked\.json\)", found), found
    assert re.search(r"N02-requirements: \w+ is an octopus merge on its node branch", found), found


def honest_merge(repo: Path, ours: Callable[[Path], None], theirs: Callable[[Path], None]) -> tuple[str, str, str]:
    """A repository where `ours` and `theirs` change a five-line file apart, merged with git's own default merge;
    returns (merge, first parent, second parent)."""
    git(repo, "init", "-q", "-b", "main")
    put(repo, "a.txt", "1\n2\n3\n4\n5\n")
    commit(repo, "a (fixture)")
    git(repo, "switch", "-q", "-c", "side")
    theirs(repo)
    commit(repo, "theirs (fixture)")
    git(repo, "switch", "-q", "main")
    ours(repo)
    commit(repo, "ours (fixture)")
    p1, p2 = head(repo), head(repo, "side")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge", "side")
    return head(repo), p1, p2


# New (critic F-7): the merge recompute runs no merge driver a .gitattributes names (repository content is data,
# CLAUDE.md 19) and follows none of the verifier's merge settings, so the same history gives the same answer anywhere
def test_the_merge_recompute_runs_no_merge_driver_and_ignores_the_verifiers_merge_config(tmp_path: Path) -> None:
    repo = tmp_path / "driver"
    repo.mkdir()
    c, p1, p2 = honest_merge(
        repo, lambda r: put(r, "a.txt", "1\n2\n3\n4\nfive\n"), lambda r: put(r, "a.txt", "one\n2\n3\n4\n5\n")
    )
    marker = tmp_path / "DRIVER_RAN"
    git(repo, "config", "merge.probe.driver", f"touch {marker}; cp %B %A")
    put(repo, ".gitattributes", "* merge=probe\n")
    git(repo, "config", "merge.conflictStyle", "diff3")
    assert _merged_by_hand(repo, c, p1, p2) == ([], True)
    assert not marker.exists()

    renamed = tmp_path / "renamed"
    renamed.mkdir()

    def rename(r: Path) -> None:
        git(r, "mv", "a.txt", "b.txt")

    c, p1, p2 = honest_merge(renamed, rename, lambda r: put(r, "a.txt", "one\n2\n3\n4\n5\n"))
    git(renamed, "config", "merge.renames", "false")
    git(renamed, "config", "merge.directoryRenames", "false")
    assert _merged_by_hand(renamed, c, p1, p2) == ([], True)
