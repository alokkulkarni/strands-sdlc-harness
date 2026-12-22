"""merge_request on a node's and a phase's PR in a three-level change (D-48, D-51, SDD 02 §6 "Merging at each level";
REQ-ORC-008, REQ-GOV-005, REQ-GOV-006, REQ-GOV-008): the PR's level from the plan's record of its head branch, refused
unless open, ready, mergeable and at origin's head, the level's verify passing on that head and a listed approver's
approval of it; GitHub merges it bound to that head, and the plan records it. A merge interrupted before its record is
finished by a re-run only when the merge it names still holds.

Ported from sdlc-harness `21adf8c` `packages/cli/test/pr-levels.test.ts` (45, 202, 251, 313; 236 as its inverse, the
lite author's "Approved" comment being withdrawn by REQ-GOV-005) and `pr-levels-edges.test.ts` (141, 175, 349, 374).
GitHub is `FakeGitHub`, its merges made on the fixture's bare origin.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import record
from gate_hooks import review as critic
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.freeze import freeze
from sdlc_state.gate_verify import gate_verify
from sdlc_state.git import git_ok
from sdlc_state.github import Check, PullRequest, Review
from sdlc_state.merge_request import BaseMerge, LevelMerge, _squad_files, merge_base, merge_request
from sdlc_state.plan_complete import complete
from sdlc_state.plan_dag import change_record, plan_status
from sdlc_state.plan_reopen import reopen
from sdlc_state.pr_levels import _merged_by_hand
from sdlc_state.state import abandon_change
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    CHG,
    SPEC,
    awaiting_requirements,
    clone_of,
    commit,
    extended,
    head,
    origin_of,
    plan,
    requirements_claimed,
    run_record,
    save,
    take,
    three,
)
from test_gate_levels import SLUG, authored, base_moved, clarifications_committed, freeze_approval, on_github, tool
from test_merge_levels import ARCH, verdict, verify

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

NODE = "N02-requirements"
NODE_BRANCH = f"{BRANCH}--{NODE}"
P1 = f"{BRANCH}--p1-requirements"
TMP = ".harness/tmp"


def merge(repo: Path, gh: FakeGitHub, number: int) -> LevelMerge:
    return merge_request(repo, number, catalogue=CATALOGUE, github=gh)


def url(number: int, review_id: int) -> str:
    return f"https://github.com/{SLUG}/pull/{number}#pullrequestreview-{review_id}"


def review(gh: FakeGitHub, number: int, login: str, state: str, commit_: str, *, body: str = "") -> None:
    """`login`'s review of PR `number` at `commit_`, after the PR's earlier ones."""
    reviews = gh.reviews_of.setdefault(number, [])
    rid = number * 100 + len(reviews) + 1
    at = f"2026-12-18T10:{len(reviews):02d}:00Z"
    reviews.append(Review(rid, login, state, commit_, at, url(number, rid), body))


def opened(repo: Path, gh: FakeGitHub, number: int, branch: str, base: str, **pull: Any) -> str:
    """PR `number` from `branch` into `base` on GitHub, open, ready and mergeable at origin's tip (pr_open, M06, records
    its number: the tests write it). Returns that tip."""
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{branch}")
    pr = PullRequest(number, branch, base, "open", False, head_repo=SLUG, author="dev", head_sha=tip, mergeable=True)
    gh.prs.append(replace(pr, **pull))
    gh.origin = origin_of(repo)
    return tip


def node_pr(repo: Path, gh: FakeGitHub, number: int = 1, **pull: Any) -> str:
    """N02's PR open into its phase branch, the plan recording its number. Returns its head."""
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == NODE)["pr"] = {"number": number}
    save(repo, p, f"chore(harness): {NODE}'s PR #{number} (fixture)")
    return opened(repo, gh, number, NODE_BRANCH, P1, **pull)


def phase_pr(repo: Path, gh: FakeGitHub, number: int = 2) -> str:
    """Phase 1's PR open into the change branch at its branch's tip, the plan recording its number and head."""
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{P1}")
    p = plan(repo)
    cut = next(c for c in p["phases"] if c["branch"] == P1)
    cut.update(status="pr-open", pr={"number": number, "head": tip})
    save(repo, p, f"chore(harness): phase 1's PR #{number} (fixture)")
    return opened(repo, gh, number, P1, BRANCH)


def awaiting(three: Callable[..., Path], where: Path, **options: object) -> tuple[Path, FakeGitHub, str]:  # noqa: F811
    """N02 reviewed and complete, awaiting its PR's merge, its PR open on GitHub. Returns its head too."""
    repo, _ = awaiting_requirements(lambda **o: three(**{**o, **options}), where)
    on_github(repo)
    gh = FakeGitHub()
    return repo, gh, node_pr(repo, gh)


def node_of(repo: Path) -> dict[str, object]:
    return next(n for n in plan(repo)["nodes"] if n["id"] == NODE)


def gone(repo: Path, ref: str) -> bool:
    return git(repo, "for-each-ref", "--format=%(refname)", ref) == ""


# pr-levels.test.ts:45 (the node half) and :202
def test_a_node_pr_merges_into_its_phase_branch_only_with_a_listed_approvers_approval_of_its_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    with pytest.raises(
        RefusedError,
        match=rf"PR #1 needs an approving review of {node_head[:12]} by @po, @tl \(not the requester @dev\)",
    ):
        merge(repo, gh, 1)
    review(gh, 1, "tl", "APPROVED", head(origin_of(repo), f"{NODE_BRANCH}~1"))
    with pytest.raises(RefusedError, match=rf"approving review of {node_head[:12]}"):
        merge(repo, gh, 1)
    assert gh.merges == []
    review(gh, 1, "tl", "APPROVED", node_head)
    git(repo, "update-ref", f"refs/heads/{NODE_BRANCH}", node_head)  # a local node branch GitHub's merge holds all of
    r = merge(repo, gh, 1)
    assert (r.level, r.base, r.already) == ("node", P1, False)
    assert gh.merges == [1]
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{P1}")
    assert r.merge_commit == tip
    assert git(origin_of(repo), "rev-parse", f"{tip}^2") == node_head
    n = node_of(repo)
    assert (n["status"], "claim" in n) == ("complete", False)
    assert n["pr"] == {"number": 1, "head": node_head, "review": url(1, 102)}
    assert not (repo / TMP / "merging-1.json").exists()
    assert gone(repo, f"refs/heads/{NODE_BRANCH}")
    assert git(repo, "status", "--porcelain") == ""
    # the merge is one the branching check accepts, and a re-run says it is done
    assert verify(repo, gh, node=NODE) == []
    again = merge(repo, gh, 1)
    assert (again.already, gh.merges) == (True, [1])


# pr-levels.test.ts:45 (the phase half) and :270 (checks are advisory on node and phase PRs: failed ones hold neither)
def test_a_phase_pr_merges_into_the_change_branch_once_its_nodes_merged_and_its_head_is_approved(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    gh.checks_of |= {1: [Check("ci", "failed")], 2: [Check("ci", "failed")]}
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    phase_head = phase_pr(repo, gh)
    review(gh, 2, "po", "APPROVED", phase_head)
    r = merge(repo, gh, 2)
    assert (r.level, r.base) == ("phase", BRANCH)
    change_tip = git(origin_of(repo), "rev-parse", f"refs/heads/{BRANCH}")
    assert git(origin_of(repo), "rev-parse", f"{r.merge_commit}^2") == phase_head
    cut = next(c for c in plan(repo)["phases"] if c["branch"] == P1)
    assert (cut["status"], cut["pr"]) == ("merged", {"number": 2, "head": phase_head, "review": url(2, 201)})
    # the record lands on the change branch after GitHub's merge, so the checkout is origin's
    assert head(repo) == change_tip
    assert verify(repo, gh, phase="1") == []
    assert verify(repo, gh, node=NODE) == []


# pr-levels-edges.test.ts:141
def test_a_draft_conflicting_not_yet_computed_closed_or_unready_node_pr_is_refused_naming_the_next_step(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_claimed(three, tmp_path / "run")
    on_github(repo)
    gh = FakeGitHub()
    node_head = node_pr(repo, gh, draft=True)
    review(gh, 1, "tl", "APPROVED", node_head)
    for change, message in (
        ({}, r"PR #1 is a draft: its gates come first"),
        ({"draft": False, "mergeable": False}, rf"PR #1 conflicts with {P1}: plan reopen {NODE}"),
        ({"mergeable": None}, r"GitHub has not yet worked out whether PR #1 merges cleanly"),
        ({"mergeable": True}, rf"{NODE} is running: a node PR merges once its gates pass"),
        ({"state": "closed"}, r"PR #1 is closed: reopen it on GitHub"),
    ):
        gh.prs[0] = replace(gh.prs[0], **change)
        with pytest.raises(RefusedError, match=message):
            merge(repo, gh, 1)
    assert gh.merges == []
    with pytest.raises(UsageError, match="a PR number"):
        merge_request(repo, 0, catalogue=CATALOGUE, github=gh)


# pr-levels.test.ts:356 (a PR whose base is not its recorded level's, one the plan records nowhere), and new (upstream's
# own refusals, untested there): a PR from a fork, a head GitHub has not caught up with, an unready checkout
def test_a_node_pr_is_refused_from_a_fork_unrecorded_behind_origin_or_from_an_unready_checkout(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    pr = gh.prs[0]
    gh.prs[0] = replace(pr, head_repo="mallory/shop")
    with pytest.raises(RefusedError, match=r"PR #1 is from mallory/shop, not acme/shop"):
        merge(repo, gh, 1)
    gh.prs[0] = replace(pr, head_sha="0" * 40)
    with pytest.raises(RefusedError, match=rf"PR #1's head 000000000000 is not origin's {NODE_BRANCH}"):
        merge(repo, gh, 1)
    gh.prs[0] = pr
    gh.prs.append(PullRequest(9, "feature/elsewhere", P1, "open", False, head_repo=SLUG, mergeable=True))
    with pytest.raises(RefusedError, match=r"PR #9 \(feature/elsewhere into .*\) is no node, phase or change PR"):
        merge(repo, gh, 9)
    gh.prs[0] = replace(pr, base=BRANCH)
    with pytest.raises(RefusedError, match=rf"PR #1 goes from {NODE_BRANCH} into {BRANCH}, not {P1}"):
        merge(repo, gh, 1)
    gh.prs[0] = pr
    put(repo, "notes.txt", "work in progress\n")
    with pytest.raises(RefusedError, match="the checkout has uncommitted changes"):
        merge(repo, gh, 1)
    (repo / "notes.txt").unlink()
    git(repo, "switch", "-q", "-c", "elsewhere")
    with pytest.raises(RefusedError, match=rf"run merge_request in the checkout on {BRANCH} \(it is on elsewhere\)"):
        merge_request(repo, 1, catalogue=CATALOGUE, github=gh, change="CHG-0001")
    git(repo, "switch", "-q", BRANCH)
    assert gh.merges == []
    assert merge(repo, gh, 1).level == "node"


# PR 8b's critic minor (not upstream's): a node or phase PR merges only from a checkout at origin's change branch, so
# its verify never reads a plan another checkout has moved past
def test_a_node_pr_merges_only_from_a_checkout_at_origins_change_branch(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    mine = head(repo)

    def refused(local: str, theirs: str) -> None:
        with pytest.raises(RefusedError) as err:
            merge(repo, gh, 1)
        assert str(err.value) == (
            f"the checkout's {BRANCH} ({local[:12]}) is not origin's ({theirs[:12]}): bring it to origin's (git pull "
            "--ff-only, or reconcile it with origin), then run merge_request again"
        )

    # a commit here not pushed
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "chore: local only")
    refused(head(repo), mine)
    git(repo, "reset", "-q", "--hard", mine)
    # another checkout reopened N02 and pushed: this one still reads it awaiting-merge
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == NODE)["status"] = "running"
    save(repo, p, f"chore(harness): reopen {NODE} (another checkout)")
    theirs = head(repo)
    git(repo, "reset", "-q", "--hard", mine)
    refused(mine, theirs)
    assert gh.merges == []
    # brought up to date, it reads the reopen
    git(repo, "merge", "-q", "--ff-only", f"origin/{BRANCH}")
    with pytest.raises(RefusedError, match=rf"{NODE} is running: a node PR merges once its gates pass"):
        merge(repo, gh, 1)
    # a change branch origin no longer has refuses (fails closed)
    git(origin_of(repo), "update-ref", "-d", f"refs/heads/{BRANCH}")
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 1)
    assert str(err.value) == (
        f"cannot fetch {BRANCH} from origin: a node or phase PR merges from a checkout at origin's change branch; "
        "run merge_request again once origin has it"
    )
    assert gh.merges == []


def test_a_checkout_behind_a_pr_origins_plan_records_is_told_to_pull_not_to_revert(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    behind = (
        f"PR #1 is recorded on origin's {BRANCH} but not in this checkout, which is behind: git pull --ff-only, then "
        "run merge_request again"
    )
    # pr_open recorded the PR from another checkout: this one does not know it
    recorded = head(repo)
    git(repo, "reset", "-q", "--hard", f"{recorded}~1")
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 1)
    assert str(err.value) == behind
    git(repo, "reset", "-q", "--hard", recorded)
    # another checkout merged and recorded it: this one is not told to revert a good merge
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    git(repo, "reset", "-q", "--hard", recorded)
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 1)
    assert str(err.value) == behind
    git(repo, "merge", "-q", "--ff-only", f"origin/{BRANCH}")
    assert merge(repo, gh, 1).already
    assert gh.merges == [1]


def test_a_phase_pr_merges_only_from_a_checkout_at_origins_change_branch(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    phase_head = phase_pr(repo, gh)
    review(gh, 2, "po", "APPROVED", phase_head)
    mine = head(repo)
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "chore: local only")
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 2)
    assert str(err.value) == (
        f"the checkout's {BRANCH} ({head(repo)[:12]}) is not origin's ({mine[:12]}): bring it to origin's (git pull "
        "--ff-only, or reconcile it with origin), then run merge_request again"
    )
    assert gh.merges == [1]
    git(repo, "reset", "-q", "--hard", mine)
    assert merge(repo, gh, 2).level == "phase"


# pr-levels.test.ts:313
def test_another_listed_approvers_outstanding_changes_requested_holds_the_pr(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "po", "CHANGES_REQUESTED", node_head)
    review(gh, 1, "tl", "APPROVED", node_head)
    with pytest.raises(RefusedError, match=r"@po's requested changes resolved and then an approving review"):
        merge(repo, gh, 1)
    review(gh, 1, "po", "APPROVED", node_head)
    assert merge(repo, gh, 1).level == "node"


# pr-levels.test.ts:251 in harness-fallback mode (ADR-0004: never the requester), and :236 inverted (REQ-GOV-005
# withdrew the lite author's "Approved" comment: only an APPROVED review counts)
def test_the_requesters_approval_and_an_authors_approved_comment_do_not_count(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run", requester="@tl")
    review(gh, 1, "po", "COMMENTED", node_head, body="Approved")
    with pytest.raises(RefusedError, match=r"needs an approving review"):
        merge(repo, gh, 1)
    review(gh, 1, "tl", "APPROVED", node_head)
    with pytest.raises(RefusedError, match=r"not the requester @tl"):
        merge(repo, gh, 1)
    review(gh, 1, "po", "APPROVED", node_head)
    assert merge(repo, gh, 1).level == "node"


def marker(repo: Path, number: int, head_: str, level: str) -> None:
    """merge_request's record of a merge it started (DEV-234), as it writes it before GitHub's merge."""
    put(repo, f"{TMP}/merging-{number}.json", json.dumps({"pr": number, "head": head_, "review": "x", "level": level}))


# pr-levels-edges.test.ts:175
def test_after_a_crash_between_githubs_merge_and_the_record_a_rerun_finishes_only_its_own_merge(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    marker(repo, 1, node_head, "node")
    gh.merge(repo, 1, head=node_head, branch=NODE_BRANCH, squash=False)
    r = merge(repo, gh, 1)
    assert (r.level, r.already) == ("node", False)
    assert node_of(repo)["pr"] == {"number": 1, "head": node_head, "review": url(1, 101)}
    assert node_of(repo)["status"] == "complete"
    assert not (repo / TMP / "merging-1.json").exists()
    assert verify(repo, gh, node=NODE) == []


# pr-levels-edges.test.ts:349
def test_a_phase_prs_merge_interrupted_before_its_record_is_finished_by_a_rerun(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    phase_head = phase_pr(repo, gh)
    review(gh, 2, "tl", "APPROVED", phase_head)
    marker(repo, 2, phase_head, "phase")
    gh.merge(repo, 2, head=phase_head, branch=P1, squash=False)
    merge(repo, gh, 2)
    cut = next(c for c in plan(repo)["phases"] if c["branch"] == P1)
    assert (cut["status"], cut["pr"]["head"]) == ("merged", phase_head)
    assert verify(repo, gh, phase="1") == []


# pr-levels-edges.test.ts:374, and a merge with no record of merge_request's at all
def test_a_merge_outside_merge_request_is_never_recorded_even_with_a_forged_record(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_claimed(three, tmp_path / "run")
    on_github(repo)
    gh = FakeGitHub()
    node_head = node_pr(repo, gh)
    review(gh, 1, "tl", "APPROVED", node_head)
    gh.merge(repo, 1, head=node_head, branch=NODE_BRANCH, squash=False)
    with pytest.raises(RefusedError, match=r"PR #1 was merged outside merge_request: it is not recorded"):
        merge(repo, gh, 1)
    # the node never passed its gates: a record naming the merge is not trusted alone
    marker(repo, 1, node_head, "node")
    with pytest.raises(RefusedError, match=r"merged outside merge_request.*its verify does not hold"):
        merge(repo, gh, 1)
    assert node_of(repo)["status"] == "running"


# New: a merge GitHub refuses leaves no record behind, and nothing in the plan
def test_a_merge_github_refuses_leaves_no_record(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    git(repo, "update-ref", f"refs/heads/{NODE_BRANCH}", node_head)
    gh.refuse_merge = "Base branch was modified. Review and try the merge again. (HTTP 405)"
    with pytest.raises(RefusedError, match=r"GitHub did not merge PR #1: Base branch was modified"):
        merge(repo, gh, 1)
    assert not (repo / TMP / "merging-1.json").exists()
    assert node_of(repo)["status"] == "awaiting-merge"
    # nor anything here: the local node branch is kept
    assert not gone(repo, f"refs/heads/{NODE_BRANCH}")


# New (validator of 8b): the local node branch goes only once GitHub merged, and only when the merged head holds all of
# it: a commit on it that was never pushed is kept
def test_a_local_node_branch_with_work_never_pushed_is_kept_after_the_merge(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    tree = git(repo, "rev-parse", f"{node_head}^{{tree}}")
    unpushed = git(repo, *IDENTITY, "commit-tree", tree, "-p", node_head, "-m", "wip: not pushed (fixture)")
    git(repo, "update-ref", f"refs/heads/{NODE_BRANCH}", unpushed)
    review(gh, 1, "tl", "APPROVED", node_head)
    assert merge(repo, gh, 1).level == "node"
    assert git(repo, "rev-parse", f"refs/heads/{NODE_BRANCH}") == unpushed


# New (recover's second-parent check, untested upstream): a record naming the approved head does not cover a merge of a
# later push, whose head nobody verified or approved
def test_a_record_of_one_head_does_not_cover_githubs_merge_of_another(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    marker(repo, 1, node_head, "node")
    side = clone_of(repo, tmp_path / "side")
    git(side, "switch", "-q", NODE_BRANCH)
    put(side, f"{SPEC}/requirements.md", "# Requirements\n\nUnreviewed.\n")
    git(side, *IDENTITY, "commit", "-q", "-am", f"docs: later\n\nHarness-Node: {NODE}")
    git(side, "push", "-q", "origin", NODE_BRANCH)
    gh.merge(repo, 1, head=head(side), branch=NODE_BRANCH, squash=False)
    with pytest.raises(RefusedError, match=r"PR #1 was merged outside merge_request"):
        merge(repo, gh, 1)
    assert node_of(repo)["status"] == "awaiting-merge"


# Owner decision 2026-12-21 (critic of 8b): a lite change planned without a login (its requester the git email) has
# no requester to keep from approving in harness-fallback mode, so its PRs do not merge
def test_a_fallback_change_whose_requester_is_an_email_merges_nothing(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    feature = json.loads((repo / CHG / "feature.json").read_text())
    put(repo, f"{CHG}/feature.json", json.dumps({**feature, "requestedBy": "tl@corp.com"}))
    commit(repo, "chore(harness): planned without a login (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    review(gh, 1, "tl", "APPROVED", node_head)
    with pytest.raises(RefusedError, match=r"approver ≠ requester cannot be checked: tl@corp\.com is not a GitHub"):
        merge(repo, gh, 1)
    assert gh.merges == []


# Owner decision 2026-12-21: the phase's verify and the change's branching check, which read the PRs' approvals, fail
# the same way
def test_a_fallback_changes_phase_verify_fails_when_its_requester_is_an_email(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    phase_pr(repo, gh)
    feature = json.loads((repo / CHG / "feature.json").read_text())
    put(repo, f"{CHG}/feature.json", json.dumps({**feature, "requestedBy": "tl@corp.com"}))
    commit(repo, "chore(harness): planned without a login (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    assert "approver ≠ requester cannot be checked: tl@corp.com is not a GitHub login (ADR-0004)" in verify(
        repo, gh, phase="1"
    )
    # and the change's branching check, which reads the merged phases' approvals again
    assert "branching: approver ≠ requester cannot be checked: tl@corp.com is not a GitHub login (ADR-0004)" in (
        gate_verify(repo, None, catalogue=CATALOGUE, github=gh)
    )


# New (critic of 8b): a merge call that fails after GitHub merged another head (a push and a merge in the web
# interface in between) is recovered as any merge found merged is: the merge's second parent must be the head approved
def test_a_failed_merge_call_does_not_record_githubs_merge_of_another_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    side = clone_of(repo, tmp_path / "side")
    git(side, "switch", "-q", NODE_BRANCH)
    put(side, f"{SPEC}/requirements.md", "# Requirements\n\nUnreviewed.\n")
    git(side, *IDENTITY, "commit", "-q", "-am", f"docs: later\n\nHarness-Node: {NODE}")
    real = gh.merge

    def raced(root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        git(side, "push", "-q", "origin", NODE_BRANCH)
        real(root, number, head=git(side, "rev-parse", "HEAD"), branch=branch, squash=squash)
        raise RuntimeError("Head branch was modified. Review and try the merge again. (HTTP 409)")

    monkeypatch.setattr(gh, "merge", raced)
    with pytest.raises(RefusedError, match=r"PR #1 was merged outside merge_request"):
        merge(repo, gh, 1)
    assert node_of(repo)["status"] == "awaiting-merge"


# Carried SH-02 §6 (critic of 8b): an abandoned change's PRs never merge, and its level verify fails, before GitHub is
# asked to merge anything
def test_an_abandoned_changes_node_pr_is_refused_before_githubs_merge_and_fails_its_verify(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    abandon_change(repo, change_record(repo, "CHG-0001")[0], "CHG-0001", "the wrong vehicle (fixture)")
    with pytest.raises(RefusedError, match=r"CHG-0001 is abandoned"):
        merge(repo, gh, 1)
    assert 1 not in gh.merges
    assert not (repo / TMP / "merging-1.json").exists()
    assert [f for f in verify(repo, gh, node=NODE) if "is abandoned" in f]


# pr-levels.test.ts:479, the draft run's node PR (its freeze half needs freeze --supersede's copy: the exit fixture's,
# PR 8c): a re-freeze's spec node holds its claim until its PR merges into its -s1 cut, so the merge ends its run
def test_a_refreeze_draft_runs_node_pr_merges_into_its_s1_cut_and_ends_its_run(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo = three()
    on_github(repo)
    s1n, s1p = f"{BRANCH}--N03-spec-s1", f"{BRANCH}--p2-spec-s1"
    git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{s1p}")
    run = clone_of(repo, tmp_path / "run")
    git(run, "switch", "-q", "-c", s1n, f"origin/{BRANCH}")
    put(run, "docs/proposals/CHG-0001/supersede-1/sdd.md", "# SDD\n\nAmended.\n")
    git(run, "add", "-A")
    git(run, *IDENTITY, "commit", "-q", "-m", "docs: the draft\n\nHarness-Node: N03-spec")
    git(run, "push", "-q", "origin", s1n)
    draft = head(run)
    p = plan(repo)
    claim = {
        "runId": "sa-2",
        "executor": "claude-code",
        "claimedAt": "2026-12-18T09:00:00.000Z",
        "leaseUntil": "2099-01-01T00:00:00.000Z",
    }
    for n in p["nodes"]:
        n["status"] = "complete"
        if n["id"] == "N03-spec":
            n.update(branch=s1n, claim=claim, pr={"number": 5})
    p["phases"] = [{"phase": "2", "branch": s1p, "status": "open"}]
    save(repo, p, "chore(harness): the re-freeze's draft run (fixture)")
    put(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json", verdict("N03-spec", "critic-verdict", draft))
    commit(repo, "chore(harness): record N03-spec.critic-verdict (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    gh = FakeGitHub()
    opened(repo, gh, 5, s1n, s1p)
    review(gh, 5, "tl", "APPROVED", draft)
    r = merge(repo, gh, 5)
    assert (r.level, r.base) == ("node", s1p)
    n3 = next(n for n in plan(repo)["nodes"] if n["id"] == "N03-spec")
    assert (n3["status"], "claim" in n3, n3["pr"]) == (
        "complete",
        False,
        {"number": 5, "head": draft, "review": url(5, 501)},
    )
    assert run_record(repo, "sa-2")["status"] == "succeeded"


# pr-levels-edges.test.ts:470, its merge refusal: a re-freeze's draft amending the architecture merges into its -s1
# cut only once the architecture's critic reviewed the draft run's head (its verify half: test_merge_levels.py)
def test_a_refreeze_draft_amending_the_architecture_merges_only_after_its_critics_review_of_the_draft_head(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo = three()
    on_github(repo)
    s1n, s1p = f"{BRANCH}--N03-spec-s1", f"{BRANCH}--p2-spec-s1"
    git(repo, "push", "-q", "origin", f"HEAD:refs/heads/{s1p}")
    run = clone_of(repo, tmp_path / "run")
    git(run, "switch", "-q", "-c", s1n, f"origin/{BRANCH}")
    put(run, "docs/proposals/CHG-0001/supersede-1/sdd.md", "# SDD\n\nAmended.\n")
    put(run, ARCH, "# Accounts\n\nThe system, amended.\n")
    git(run, "add", "-A")
    git(run, *IDENTITY, "commit", "-q", "-m", "docs: the draft, the architecture amended\n\nHarness-Node: N03-spec")
    git(run, "push", "-q", "origin", s1n)
    draft = head(run)
    p = plan(repo)
    claim = {"runId": "sa-2", "executor": "claude-code", "leaseUntil": "2099-01-01T00:00:00.000Z"}
    for n in p["nodes"]:
        n["status"] = "complete"
        if n["id"] == "N03-spec":
            n.update(branch=s1n, claim=claim, pr={"number": 5})
    p["phases"] = [{"phase": "2", "branch": s1p, "status": "open"}]
    save(repo, p, "chore(harness): the re-freeze's draft run (fixture)")
    put(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json", verdict("N03-spec", "critic-verdict", draft))
    commit(repo, "chore(harness): record N03-spec.critic-verdict (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    gh = FakeGitHub()
    opened(repo, gh, 5, s1n, s1p)
    review(gh, 5, "tl", "APPROVED", draft)
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 5)
    assert (
        f"the re-freeze amends {ARCH}: N05-solution-arch's critic-verdict must review the re-freeze's head "
        "(its critic records it again before the spec node's PR merges)"
    ) in str(err.value)
    assert gh.merges == []
    put(
        repo,
        f"{CHG}/verdicts/N05-solution-arch.critic-verdict.json",
        verdict("N05-solution-arch", "critic-verdict", draft),
    )
    commit(repo, "chore(harness): record N05-solution-arch.critic-verdict (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    r = merge(repo, gh, 5)
    assert (r.level, r.base, gh.merges) == ("node", s1p, [5])


# pr-levels.test.ts:394
def test_a_phase_pr_merged_on_github_fails_the_branching_check_and_merge_request_never_records_it(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    phase_head = phase_pr(repo, gh)
    gh.merge(repo, 2, head=phase_head, branch=P1, squash=False)
    git(repo, "pull", "-q", "--ff-only")
    assert any("PR #2" in p for p in verify(repo, gh, node=NODE))
    with pytest.raises(RefusedError, match=r"PR #2 was merged outside merge_request"):
        merge(repo, gh, 2)


# --- merge_base: the base moves (SDD 02 §6 "The base moves") ------------------------------------------------------


def branching(repo: Path, gh: FakeGitHub | None = None) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=gh or FakeGitHub(), gate="branching")


# pr-levels.test.ts:375
def test_merge_base_merges_the_base_into_the_change_branch_as_the_clean_merge_the_branching_check_recomputes(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    on_github(repo)
    assert merge_base(repo, catalogue=CATALOGUE) == BaseMerge("develop", BRANCH, merged=False)
    moved = base_moved(repo)
    r = merge_base(repo, catalogue=CATALOGUE)
    assert r == BaseMerge("develop", BRANCH, merged=True)
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{BRANCH}")
    assert head(repo) == tip
    assert git(repo, "rev-parse", f"{tip}^2") == moved
    assert git(repo, "log", "-1", "--format=%s", tip) == f"chore(harness): merge develop into {BRANCH}"
    assert git(repo, "status", "--porcelain") == ""
    assert branching(repo) == []
    assert merge_base(repo, catalogue=CATALOGUE).merged is False


# pr-levels-edges.test.ts:449
def test_merge_base_refuses_a_base_that_does_not_merge_cleanly_and_keeps_nothing(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    put(repo, "README.md", "the change's README\n")
    commit(repo, "docs: README on the change (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    base_moved(repo, "README.md")
    before = head(repo)
    with pytest.raises(RefusedError, match=r"develop does not merge cleanly into .*: plan a coder node"):
        merge_base(repo, catalogue=CATALOGUE)
    assert head(repo) == before
    assert git(origin_of(repo), "rev-parse", f"refs/heads/{BRANCH}") == before
    assert git(repo, "status", "--porcelain") == ""


# New (7c's critic F-7 the other way round): the merge merge_base writes runs no merge driver the repository names and
# follows none of this checkout's merge settings, so it is the merge the branching check recomputes anywhere. A driver
# named by the repository's own info/attributes, or as merge.default in its config or the person's, runs neither
@pytest.mark.parametrize("named", ["committed", "info-attributes", "merge-default", "global-merge-default"])
def test_merge_base_runs_no_merge_driver_and_ignores_the_checkouts_merge_config(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    named: str,
) -> None:
    repo = three()
    put(repo, "a.txt", "1\n2\n3\n4\n5\n")
    if named == "committed":
        put(repo, ".gitattributes", "* merge=probe\n")
    else:
        put(repo, "keep.txt", "the commit below needs a change\n")
    commit(repo, "chore: a file both sides change (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    git(repo, "switch", "-q", "develop")
    git(repo, "merge", "-q", "--ff-only", BRANCH)
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", BRANCH)
    put(repo, "a.txt", "1\n2\n3\n4\nfive\n")
    commit(repo, "chore: ours (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    base_moved(repo, "b.txt")
    git(repo, "switch", "-q", "develop")
    put(repo, "a.txt", "one\n2\n3\n4\n5\n")
    commit(repo, "chore: theirs (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", BRANCH)
    ran = tmp_path / "DRIVER_RAN"
    git(repo, "config", "merge.probe.driver", f"touch {ran}; cp %B %A")
    git(repo, "config", "merge.conflictStyle", "diff3")
    if named == "info-attributes":
        (repo / ".git" / "info").mkdir(exist_ok=True)
        (repo / ".git" / "info" / "attributes").write_text("* merge=probe\n")
    elif named == "merge-default":
        git(repo, "config", "merge.default", "probe")
    elif named == "global-merge-default":
        person = tmp_path / "gitconfig"
        person.write_text(f'[merge]\n\tdefault = probe\n[merge "probe"]\n\tdriver = touch {ran}; cp %B %A\n')
        monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(person))
    assert merge_base(repo, catalogue=CATALOGUE).merged
    assert not ran.exists()
    assert (repo / "a.txt").read_text() == "one\n2\n3\n4\nfive\n"
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{BRANCH}")
    assert _merged_by_hand(repo, tip, f"{tip}^1", f"{tip}^2") == ([], True)
    assert not ran.exists()


# pr-levels.test.ts:543, and the checkout merge_base works in
def test_merge_base_is_for_a_three_level_change_on_its_branch_with_everything_committed_and_pushed(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    extended: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    with pytest.raises(RefusedError, match=r"merge_base is for a three-level change: CHG-0001 plans two levels"):
        merge_base(extended(earlier=True), catalogue=CATALOGUE)
    repo = three()
    put(repo, "notes.txt", "work in progress\n")
    with pytest.raises(RefusedError, match="the checkout has uncommitted changes"):
        merge_base(repo, catalogue=CATALOGUE)
    (repo / "notes.txt").unlink()
    git(repo, "switch", "-q", "-c", "elsewhere")
    with pytest.raises(RefusedError, match=rf"run merge_base in the checkout on {BRANCH} \(it is on elsewhere\)"):
        merge_base(repo, catalogue=CATALOGUE, change="CHG-0001")
    git(repo, "switch", "-q", BRANCH)
    side = clone_of(repo, tmp_path / "side")
    git(side, "switch", "-q", BRANCH)
    git(side, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "chore: elsewhere (fixture)")
    git(side, "push", "-q", "origin", BRANCH)
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "chore: here (fixture)")
    with pytest.raises(RefusedError, match=rf"the local {BRANCH} is not origin's: push or reconcile it first"):
        merge_base(repo, catalogue=CATALOGUE)


# New (security review of 8b): the base merge_base merges is the one governance anchors outside the change (its record
# on the state branch), never plan.json's word alone
def test_merge_base_refuses_a_base_the_change_named_for_itself(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    git(repo, "push", "-q", "origin", "develop:refs/heads/elsewhere")
    p = plan(repo)
    p["baseBranch"] = "elsewhere"
    save(repo, p, "chore: another base (fixture)")
    with pytest.raises(RefusedError, match=r"governance: .*elsewhere"):
        merge_base(repo, catalogue=CATALOGUE)


# --- the change PR (SDD 02 §6 "Change PR") ----------------------------------------------------------------------------

# the plugins without sdlc-design: phase 2 is the spec node and the freeze, no solution-arch node
PLAIN = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web"
P2 = f"{BRANCH}--p2-spec"
STATE = "harness-state"


def ready_change(
    three: Callable[..., Path],  # noqa: F811
    where: Path,
    base: str = "develop",
) -> tuple[Path, FakeGitHub, str]:
    """Upstream's `throughFreeze3({ ready: true })`: phases 0-2 through their node and phase PRs, each merged by
    merge_request, the spec frozen, the plan marked complete and its change PR #9 open into `base`, the plan's base
    (pr_ready writes that mark, M06: the test does). The whole change verifies. Returns the change PR's head."""
    repo, gh, n02 = awaiting(three, where / "n02", plugins=PLAIN)
    review(gh, 1, "tl", "APPROVED", n02)
    merge(repo, gh, 1)
    review(gh, 2, "po", "APPROVED", phase_pr(repo, gh))
    merge(repo, gh, 2)
    clarifications_committed(repo)
    record(repo, "N01-clarify", "clarified", tool("orchestrator"))
    take(repo, "N03-spec", run_id="s-1")
    run = clone_of(repo, where / "n03")
    git(run, "switch", "-q", f"{BRANCH}--N03-spec")
    before = head(run)
    put(run, f"{SPEC}/sdd.md", "# SDD\n")
    git(run, "add", "-A")
    git(run, "commit", "-q", "-m", "docs: the SDD\n\nHarness-Node: N03-spec")
    git(run, "push", "-q", "origin", f"{BRANCH}--N03-spec")
    authored(repo, "spec-author", "s-1", before, head(run))
    record(repo, "N03-spec", "critic-verdict", critic())
    complete(repo, "N03-spec", catalogue=CATALOGUE)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N03-spec")["pr"] = {"number": 3}
    save(repo, p, "chore(harness): N03-spec's PR #3 (fixture)")
    review(gh, 3, "tl", "APPROVED", opened(repo, gh, 3, f"{BRANCH}--N03-spec", P2))
    merge(repo, gh, 3)
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{P2}")
    p = plan(repo)
    next(c for c in p["phases"] if c["branch"] == P2).update(status="pr-open", pr={"number": 4, "head": tip})
    save(repo, p, "chore(harness): phase 2's PR #4 (fixture)")
    opened(repo, gh, 4, P2, BRANCH)
    review(gh, 4, "po", "APPROVED", tip)
    freeze_approval(repo, gh, pr=4)
    merge(repo, gh, 4)
    freeze(repo, catalogue=CATALOGUE, github=gh)
    complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)
    p = plan(repo)
    p["status"] = "complete"
    p["pr"] = {"number": 9}
    save(repo, p, "chore(harness): CHG-0001 marked complete, its PR #9 (fixture)")
    change_head = opened(repo, gh, 9, BRANCH, base)
    assert gate_verify(repo, None, catalogue=CATALOGUE, github=gh, pr=9) == []
    return repo, gh, change_head


def feature_status(repo: Path) -> str:
    return str(json.loads(git(origin_of(repo), "show", f"{STATE}:features/CHG-0001.json"))["status"])


# three-level-flows.test.ts:84: a fix to a release: the change PR goes into release/1.0 and merges there, squashed,
# develop untouched
def test_a_change_pr_into_a_release_branch_merges_there_squashed(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    release = "release/1.0"
    repo, gh, change_head = ready_change(lambda **o: three(**{**o, "base": release}), tmp_path, release)
    assert plan(repo)["baseBranch"] == release
    develop = git(origin_of(repo), "rev-parse", "refs/heads/develop")
    gh.checks_of[9] = [Check("sdlc gate verify", "success")]
    review(gh, 9, "tl", "APPROVED", change_head)
    r = merge(repo, gh, 9)
    assert (r.pr, r.level, r.base, r.already) == (9, "change", release, False)
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{release}")
    assert r.merge_commit == tip
    assert git(origin_of(repo), "rev-parse", f"{tip}^{{tree}}") == git(repo, "rev-parse", f"{change_head}^{{tree}}")
    assert git(origin_of(repo), "rev-parse", "refs/heads/develop") == develop


# pr-levels.test.ts:287 (its --auto half: 8c, which keeps no auto-merge at this level)
def test_the_change_pr_needs_its_required_checks_green_then_is_squashed_into_the_base_and_recorded_merged(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, change_head = ready_change(three, tmp_path)
    review(gh, 9, "tl", "APPROVED", change_head)
    with pytest.raises(
        RefusedError,
        match=r"the change PR's required checks are not green: no check has reported yet; run merge_request again "
        r"once they pass \(no auto-merge\)",
    ):
        merge(repo, gh, 9)
    gh.checks_of[9] = [Check("sdlc gate verify", "pending")]
    with pytest.raises(RefusedError, match="sdlc gate verify pending"):
        merge(repo, gh, 9)
    gh.checks_of[9] = [Check("ci", "success"), Check("sdlc gate verify", "failed")]
    with pytest.raises(RefusedError, match=r"not green: sdlc gate verify failed;"):
        merge(repo, gh, 9)
    assert (gh.merges, feature_status(repo)) == ([1, 2, 3, 4], "analysis")
    gh.checks_of[9] = [Check("sdlc gate verify", "success")]
    r = merge(repo, gh, 9)
    assert (r.pr, r.level, r.base, r.already, r.warning) == (9, "change", "develop", False, "")
    # squashed: one commit on the base with the change branch's tree, the change branch gone
    develop = git(origin_of(repo), "rev-parse", "refs/heads/develop")
    assert r.merge_commit == develop
    assert len(git(origin_of(repo), "rev-list", "--parents", "-n", "1", develop).split()) == 2
    assert git(origin_of(repo), "rev-parse", f"{develop}^{{tree}}") == git(repo, "rev-parse", f"{change_head}^{{tree}}")
    assert git_ok(origin_of(repo), ["rev-parse", "--verify", "--quiet", f"refs/heads/{BRANCH}"]) is False
    assert feature_status(repo) == "merged"
    # its record stays: a re-run finds it and says the change merged, from the change's checkout or the base's
    assert (repo / TMP / "merging-9.json").exists()
    again = merge(repo, gh, 9)
    assert (again.level, again.already, gh.merges) == ("change", True, [1, 2, 3, 4, 9])
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    there = merge_request(repo, 9, catalogue=CATALOGUE, github=gh, change="CHG-0001")
    assert (there.already, gh.merges, feature_status(repo)) == (True, [1, 2, 3, 4, 9], "merged")


# pr-levels.test.ts:326 (its reopen-after-ready case, :345, is the "not complete" arm of the test below)
def test_the_change_pr_keeps_the_earlier_refusal_of_a_squad_or_platform_edit(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, _ = ready_change(three, tmp_path)
    put(repo, ".harness/squads/default.yaml", f"{(repo / '.harness/squads/default.yaml').read_text()}# edited\n")
    commit(repo, "chore: squad edit (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    tip = head(repo)
    gh.prs = [replace(p, head_sha=tip) if p.number == 9 else p for p in gh.prs]
    review(gh, 9, "tl", "APPROVED", tip)
    gh.checks_of[9] = [Check("ci", "success")]
    with pytest.raises(
        RefusedError,
        match=r"CHG-0001 edits \.harness/squads/default\.yaml: a person merges squad and platform changes \(D-33\); "
        "move them to a PR of their own",
    ):
        merge(repo, gh, 9)
    assert gh.merges == [1, 2, 3, 4]


def change_pr(repo: Path, gh: FakeGitHub, **changes: Any) -> None:
    """The plan recording change PR #9 with `changes` (each node's status `nodes`, the plan's `status`, its `phases`),
    the PR open into develop at the change branch's tip."""
    p = plan(repo)
    for n in p["nodes"]:
        n["status"] = changes.get("nodes", "complete")
    p["status"] = changes.get("status", "complete")
    p["phases"] = changes.get("phases", [])
    p["pr"] = {"number": 9}
    save(repo, p, "chore(harness): the change PR #9 (fixture)")
    gh.prs = [x for x in gh.prs if x.number != 9]
    opened(repo, gh, 9, BRANCH, "develop")


# pr-levels.test.ts:345 (a reopened node: its "not complete" arm) and the change level's other refusals
def test_the_change_pr_merges_only_once_every_node_before_the_merge_completes_and_every_phase_merged(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    on_github(repo)
    gh = FakeGitHub()
    change_pr(repo, gh, nodes="pending", status="active")
    with pytest.raises(
        RefusedError,
        match=r"PR #9 does not merge yet: N01-clarify \(pending\), N02-requirements \(pending\), .* not complete: "
        "every node before the merge completes, then pr_ready marks the change PR ready again",
    ):
        merge(repo, gh, 9)
    change_pr(repo, gh, status="active")
    with pytest.raises(
        RefusedError,
        match="CHG-0001 is not marked complete: pr_ready builds the final evidence and marks it, then the person "
        "approves",
    ):
        merge(repo, gh, 9)
    cut = {"phase": "1", "branch": P1, "status": "pr-open", "pr": {"number": 2, "head": head(repo)}}
    change_pr(repo, gh, phases=[cut])
    with pytest.raises(RefusedError, match=rf"every phase merges first: {P1} \(pr-open\)"):
        merge(repo, gh, 9)
    # the checkout is not the PR's head: a commit here origin has not got
    change_pr(repo, gh)
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "chore: not pushed (fixture)")
    with pytest.raises(RefusedError, match=rf"the checkout's {BRANCH} is not the PR's head .*: git pull --ff-only"):
        merge(repo, gh, 9)
    assert gh.merges == []


# New: the nodes after the merge (phase 7's release-manager, SDD 02 §1) wait for it; any other node does not
def test_only_phase_7s_release_manager_node_waits_for_the_change_prs_merge(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    on_github(repo)
    gh = FakeGitHub()
    p = plan(repo)
    freeze_gate = next(n for n in p["nodes"] if n["kind"] == "human-gate")
    watch = {**p["nodes"][0], "id": "N09-watch", "phase": "7", "agent": "release-manager"}
    gate = {**freeze_gate, "id": "N10-approve", "phase": "7"}
    p["nodes"] += [watch, gate]
    save(repo, p, "chore: phase 7 nodes (fixture)")
    change_pr(repo, gh)
    p = plan(repo)
    for n in p["nodes"]:
        if n["phase"] == "7":
            n["status"] = "pending"
    save(repo, p, "chore: phase 7 pending (fixture)")
    gh.prs = [x for x in gh.prs if x.number != 9]
    opened(repo, gh, 9, BRANCH, "develop")
    with pytest.raises(RefusedError, match=r"PR #9 does not merge yet: N10-approve \(pending\) not complete"):
        merge(repo, gh, 9)


# merge-levels.ts `recover` at the change level: the record names this PR, the head GitHub merged, and the plan
def test_a_change_pr_merged_outside_merge_request_or_at_another_head_is_never_recorded(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    # the change as it verifies, its checks green: a recovered merge is recorded only when its gates hold again
    repo, gh, tip = ready_change(three, tmp_path)
    review(gh, 9, "tl", "APPROVED", tip)
    gh.checks_of[9] = [Check("sdlc gate verify", "success")]
    gh.prs = [replace(p, state="merged", merge_commit="c" * 40) if p.number == 9 else p for p in gh.prs]
    outside = "PR #9 was merged outside merge_request: it is not recorded"
    with pytest.raises(RefusedError, match=outside):
        merge(repo, gh, 9)
    # a record of another head, approved too: GitHub merged the PR's head, not the one merge_request verified
    review(gh, 9, "po", "APPROVED", "d" * 40)
    marker(repo, 9, "d" * 40, "change")
    with pytest.raises(RefusedError, match=rf"{outside}[^(]*$"):
        merge(repo, gh, 9)
    marker(repo, 9, tip, "node")
    with pytest.raises(RefusedError, match=outside):
        merge(repo, gh, 9)
    marker(repo, 9, tip, "change")
    p = plan(repo)
    p["status"] = "active"
    save(repo, p, "chore: reopened (fixture)", push=False)
    with pytest.raises(RefusedError, match=outside):
        merge(repo, gh, 9)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    assert feature_status(repo) == "analysis"
    r = merge(repo, gh, 9)
    assert (r.level, r.already, feature_status(repo)) == ("change", False, "merged")


# pr-levels.test.ts:441 (its approvals list half: M06 and M13)
def test_plan_status_lists_the_node_phase_and_change_prs_waiting_for_a_person(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, node_head = awaiting(three, tmp_path / "run")
    assert plan_status(repo).waiting == [{"level": "node", "pr": 1, "branch": NODE_BRANCH, "node": NODE}]
    review(gh, 1, "tl", "APPROVED", node_head)
    merge(repo, gh, 1)
    assert plan_status(repo).waiting == []
    phase_pr(repo, gh)
    assert plan_status(repo).waiting == [{"level": "phase", "pr": 2, "branch": P1, "phase": "1"}]
    p = plan(repo)
    p["status"] = "complete"
    p["pr"] = {"number": 9}
    save(repo, p, "chore(harness): marked complete (fixture)")
    assert [w["level"] for w in plan_status(repo).waiting] == ["phase", "change"]
    # a two-level plan waits on no level's PR
    assert plan_status(three(branching=None)).waiting == []


# New (the D-33 refusal, read from the platform): a squad file the base's platform names outside .harness/squads/ is a
# squad file too, so a change that edits it is a person's to merge
def test_the_change_pr_refuses_an_edit_of_a_squad_file_the_platform_names_anywhere(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    on_github(repo)
    gh = FakeGitHub()
    git(repo, "switch", "-q", "develop")
    (repo / ".harness/teams").mkdir()
    git(repo, "mv", ".harness/squads/default.yaml", ".harness/teams/default.yaml")
    put(repo, ".harness/platform.yaml", (repo / ".harness/platform.yaml").read_text().replace("squads/", "teams/"))
    commit(repo, "chore: the squad file under teams/ (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", BRANCH)
    assert merge_base(repo, catalogue=CATALOGUE).merged
    put(repo, ".harness/teams/default.yaml", f"{(repo / '.harness/teams/default.yaml').read_text()}# edited\n")
    commit(repo, "chore: squad edit (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    change_pr(repo, gh)
    with pytest.raises(
        RefusedError, match=r"CHG-0001 edits \.harness/teams/default\.yaml: a person merges squad and platform changes"
    ):
        merge(repo, gh, 9)


# New: the squad files a platform names, read fail closed (CLAUDE.md rule 21) from the base and the integration branch
def test_the_squad_files_are_those_each_platform_lists_and_an_unreadable_platform_refuses(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    at = head(repo)
    assert _squad_files(repo, ["develop"]) == ({".harness/squads/default.yaml"}, "")

    def platform_at(text: str) -> str:
        git(repo, "switch", "-q", "--detach", at)
        put(repo, ".harness/platform.yaml", text)
        commit(repo, "chore: another platform (fixture)")
        made = head(repo)
        git(repo, "switch", "-q", BRANCH)
        return made

    other = platform_at("squads:\n  - teams/web.yaml\n  - ./teams/../teams/api.yaml\n")
    assert _squad_files(repo, ["develop", other])[0] == {
        ".harness/squads/default.yaml",
        ".harness/teams/web.yaml",
        ".harness/teams/api.yaml",
    }
    for bad in ("squads: teams/web.yaml\n", "squads: [\n", "- just a list\n"):
        files, problem = _squad_files(repo, [platform_at(bad)])
        assert (files, problem.startswith(".harness/platform.yaml on ")) == (set(), True), bad
    git(repo, "switch", "-q", "--detach", at)
    git(repo, "rm", "-q", ".harness/platform.yaml")
    commit(repo, "chore: no platform (fixture)")
    none = head(repo)
    git(repo, "switch", "-q", BRANCH)
    assert _squad_files(repo, [none]) == (set(), "")


# pr-levels.test.ts:479, its freeze half: the re-freeze's draft merges through its node PR into p2-spec-s1, that phase
# PR merges into the change branch with the freeze's approval given on it, bound to its head, and freeze --supersede
# applies the draft
def test_a_refreeze_merges_through_its_s1_prs_and_supersede_applies_the_draft(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, _ = ready_change(three, tmp_path)
    s1n, s1p = f"{BRANCH}--N03-spec-s1", f"{BRANCH}--p2-spec-s1"
    reopen(repo, "N03-spec", catalogue=CATALOGUE, refreeze=True, run_id="draft-1")
    run = clone_of(repo, tmp_path / "draft")
    git(run, "switch", "-q", s1n)
    before = head(run)
    put(run, "docs/proposals/CHG-0001/supersede-1/sdd.md", "# SDD\n\nAmended.\n")
    git(run, "add", "-A")
    git(run, "commit", "-q", "-m", "docs: the re-freeze's draft\n\nHarness-Node: N03-spec")
    git(run, "push", "-q", "origin", s1n)
    authored(repo, "spec-author", "draft-1", before, head(run))
    record(repo, "N03-spec", "critic-verdict", critic())
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == "N03-spec")["pr"] = {"number": 10}
    save(repo, p, "chore(harness): the draft's PR #10 (fixture)")
    review(gh, 10, "tl", "APPROVED", opened(repo, gh, 10, s1n, s1p))
    assert merge(repo, gh, 10).base == s1p
    tip = git(origin_of(repo), "rev-parse", f"refs/heads/{s1p}")
    p = plan(repo)
    next(c for c in p["phases"] if c["branch"] == s1p).update(status="pr-open", pr={"number": 11, "head": tip})
    save(repo, p, "chore(harness): p2-spec-s1's PR #11 (fixture)")
    opened(repo, gh, 11, s1p, BRANCH)
    review(gh, 11, "po", "APPROVED", tip)
    freeze_approval(repo, gh, pr=11)
    assert merge(repo, gh, 11).base == BRANCH
    assert next(c for c in plan(repo)["phases"] if c["branch"] == s1p)["status"] == "merged"
    freeze(repo, catalogue=CATALOGUE, github=gh, supersede=True)
    assert "Amended." in (repo / SPEC / "sdd.md").read_text()
