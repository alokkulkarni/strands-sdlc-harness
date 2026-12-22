"""A two-level change merged with nodes still to run after it (carried D-56; carried SH-02 §1 and §6; REQ-ORC-008,
REQ-GOV-005): merge_request proves the merge (its anchor: the PR GitHub says merged into the base, its merge commit
on origin's base, holding this change's plan), records it on the index entry and moves the plan to
`docs/<the change branch less feature/ or bugfix/>`, cut from the base. Run on the base with `change`, it finishes a
move that did not happen; run again, it writes nothing.

Ported from sdlc-harness `21adf8c` `packages/cli/test/post-merge.test.ts` (D1: the rules, the anchor and the move).
Not carried: phase 8 after the merge in a plan laid out before D-56 (:153's legacy half, :185's P2-8 correction, :795's
4000-node walk: every plan this harness lays out runs phase 8 before verify), the auto-merge link (:520; no auto-merge,
frozen REQ-GOV-005), the PR found by its branch for a change merged before D-56 (:220's discovery, :720: no two-level
change merged before 8c, so the PR is always the one merge_request merged or names), and the readers on the base (plan
status, plan claim, feature and squad status, doctor, run: :220's views, :737, :752). Each case names its upstream test
by line.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import STATE, git, put
from sdlc_state.errors import RefusedError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.github import Check, Review
from sdlc_state.merge_request import LevelMerge, merge_request
from sdlc_state.plan_complete import complete
from sdlc_state.post_merge import PostMerge, finish_merge
from sdlc_state.post_merge_rules import after_merge, docs_branch_of
from sdlc_state.state import Write, write_state
from test_branches import origin_of
from test_freeze import head
from test_merge_change import BRANCH, PR, approved, entry, merge, merged_outside, moved, pushed, readied
from test_plan_claim import CATALOGUE, edit, plan, take

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
DOCS = "docs/CHG-0001-statements"
CHG = ".harness/changes/CHG-0001"
RELEASE = {
    "id": "N06-release",
    "kind": "agent",
    "agent": "release-manager",
    "phase": "7",
    "description": "Watch the non-prod deploy of the merge and record it.",
    "inputs": [],
    "outputs": [f"{CHG}/evidence/deploy-record/"],
    "dependsOn": ["N04-spec-freeze"],
    "gates": [],
    "status": "pending",
    "executor": "any",
    "isolation": "none",
    "attempts": 0,
    "maxAttempts": 3,
}


def released(change: Callable[..., Path], *extra: dict[str, Any]) -> tuple[Path, FakeGitHub, str]:
    """`readied` with phase 7's release-manager node (and `extra` nodes) still to run, pushed: PR #7 at that head."""
    repo, gh, _ = readied(change)
    edit(repo, lambda p: p["nodes"].extend([RELEASE, *extra]), "chore: the release node (fixture)")
    return repo, gh, pushed(repo, gh)


def on_base(repo: Path, change: str | None = "CHG-0001", pr: int = PR, gh: FakeGitHub | None = None) -> LevelMerge:
    assert gh is not None
    return merge_request(repo, pr, catalogue=CATALOGUE, github=gh, change=change)


def refused_on_base(repo: Path, gh: FakeGitHub, pr: int = PR) -> str:
    with pytest.raises(RefusedError) as err:
        on_base(repo, pr=pr, gh=gh)
    return str(err.value)


def rejecting_docs(repo: Path) -> Path:
    """origin refuses a push to docs/* (a pre-receive hook): the move's push fails."""
    hook = origin_of(repo) / "hooks" / "pre-receive"
    hook.write_text(
        '#!/bin/sh\nwhile read old new ref; do case "$ref" in refs/heads/docs/*) echo "rejected (fixture)" >&2; '
        "exit 1;; esac; done\nexit 0\n"
    )
    hook.chmod(0o755)
    return hook


def unmoved(change: Callable[..., Path], *extra: dict[str, Any]) -> tuple[Path, FakeGitHub, LevelMerge]:
    """The change PR merged by merge_request, its move refused by origin: back on develop, the merge recorded."""
    repo, gh, tip = released(change, *extra)
    approved(gh, "tl", tip)
    hook = rejecting_docs(repo)
    r = merge(repo, gh)
    hook.unlink()
    return repo, gh, r


def edit_entry(repo: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """The index entry on harness-state, edited as anyone with push access could (a fixture)."""

    def build(tip: str) -> Write[None]:
        e = json.loads(git(repo, "show", f"{tip}:features/CHG-0001.json"))
        change(e)
        return Write({"features/CHG-0001.json": json.dumps(e, indent=2) + "\n"}, "edit the entry (fixture)", None)

    write_state(repo, STATE, build)


def on_origin(repo: Path, branch: str) -> str:
    return git(origin_of(repo), "branch", "--list", branch)


# post-merge.test.ts:153 (the release half) and :177: phase 7's release-manager node runs after the merge, on docs/
# plus the change branch less feature/ or bugfix/; every other node, phase 8 included, completes before it
def test_the_post_merge_branch_and_the_nodes_that_run_after_the_merge() -> None:
    assert docs_branch_of("feature/CHG-0001-create-a-to-do-list") == "docs/CHG-0001-create-a-to-do-list"
    assert docs_branch_of("feature/PAY-123-card-limits") == "docs/PAY-123-card-limits"
    assert docs_branch_of("bugfix/CHG-0007-fix") == "docs/CHG-0007-fix"
    assert after_merge({"id": "N16-release", "phase": "7", "kind": "agent", "agent": "release-manager"})
    assert not after_merge({"id": "N07-pr-approval", "phase": "7", "kind": "human-gate"})
    assert not after_merge({"id": "N14-docs", "phase": "8", "kind": "agent", "agent": "okf-documenter"})


# post-merge.test.ts:486 and :666's first half: merged now, the plan moves to docs/<change> in a commit of its own,
# pushed, and the entry records the merge; run again on the base it writes nothing; on docs/<change> the post-merge
# PR waits for its nodes (:220's last steps)
def test_merged_now_the_plan_moves_to_its_post_merge_branch_and_the_entry_records_the_merge(
    change: Callable[..., Path],
) -> None:
    repo, gh, tip = released(change)
    approved(gh, "tl", tip)
    r = merge(repo, gh)
    squash = r.merge_commit
    assert (r.level, r.warning) == ("change", "")
    assert r.post_merge == PostMerge("CHG-0001", PR, squash, DOCS, True, ["N06-release"])
    assert git(repo, "branch", "--show-current") == DOCS
    assert git(origin_of(repo), "rev-parse", f"refs/heads/{DOCS}") == head(repo)
    assert git(repo, "log", "-1", "--format=%s") == (
        f"chore(harness): CHG-0001's post-merge nodes on {DOCS} (merged in PR #7 as {squash[:12]})"
    )
    assert git(repo, "rev-parse", "HEAD~1") == squash
    p = plan(repo)
    assert (p["branch"], p["status"]) == (DOCS, "active")
    e = entry(repo)
    assert e["status"] == "merged"
    assert e["links"] == {"branch": DOCS, "merged-pr": "7", "merge-commit": squash}
    # run again on the base: the plan is on its branch already, nothing written
    moved_to = head(repo)
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    again = on_base(repo, gh=gh)
    assert again.post_merge == PostMerge("CHG-0001", PR, squash, DOCS, False, ["N06-release"])
    assert git(origin_of(repo), "rev-parse", f"refs/heads/{DOCS}") == moved_to
    # on docs/<change>, merge_request is its PR's merge: refused while a post-merge node is pending
    git(repo, "switch", "-q", DOCS)
    gh.prs.append(replace(gh.prs[0], number=8, head=DOCS, state="open", merge_commit="", head_sha=moved_to))
    with pytest.raises(RefusedError) as err:
        merge_request(repo, 8, catalogue=CATALOGUE, github=gh)
    assert str(err.value) == (
        f"CHG-0001 has 1 node(s) not complete: N06-release (pending); merge_request merges {DOCS} once every "
        "post-merge node is complete"
    )


# post-merge.test.ts:818: the move is undone when its push fails (the merge is a warning naming the way on), and it
# finishes when run again on the base
def test_a_move_whose_push_fails_is_undone_and_finishes_when_run_again_on_the_base(
    change: Callable[..., Path],
) -> None:
    repo, gh, r = unmoved(change)
    assert r.post_merge is None
    assert r.warning.startswith("merged, but CHG-0001's post-merge nodes were not moved to their branch (")
    assert r.warning.endswith(": run merge_request for PR #7 with change CHG-0001 on develop")
    assert git(repo, "branch", "--show-current") == "develop"
    assert git(repo, "branch", "--list", DOCS) == ""
    assert git(repo, "status", "--porcelain") == ""
    assert on_origin(repo, DOCS) == ""
    assert entry(repo)["links"] == {"branch": DOCS, "merged-pr": "7", "merge-commit": r.merge_commit}
    again = on_base(repo, gh=gh)
    assert again.post_merge == PostMerge("CHG-0001", PR, r.merge_commit, DOCS, True, ["N06-release"])
    assert git(repo, "branch", "--show-current") == DOCS


# a re-run on the change branch (the PR found merged, the entry merged already) finishes the move too
def test_a_re_run_on_the_change_branch_finishes_the_move(change: Callable[..., Path]) -> None:
    repo, gh, r = unmoved(change)
    git(repo, "switch", "-q", BRANCH)
    again = merge(repo, gh)
    assert again.already
    assert again.post_merge == PostMerge("CHG-0001", PR, r.merge_commit, DOCS, True, ["N06-release"])
    assert git(repo, "branch", "--show-current") == DOCS


# post-merge.test.ts:309: a merge commit the entry records that is not the PR's is never taken on the entry's word
def test_a_recorded_merge_github_does_not_confirm_is_refused(change: Callable[..., Path]) -> None:
    repo, gh, r = unmoved(change)
    edit_entry(repo, lambda e: e["links"].update({"merge-commit": "0" * 40}))
    why = refused_on_base(repo, gh)
    assert why == (
        f"cannot prove CHG-0001's merge: the recorded merge commit 000000000000 is not PR #7's ({r.merge_commit[:12]})"
    )
    assert git(repo, "branch", "--show-current") == "develop"
    assert on_origin(repo, DOCS) == ""


# post-merge.test.ts:542: a PR GitHub shows open, merged into another branch, a merge commit not on the base, or one
# holding another change's plan; and a PR other than the one the entry records
def test_the_anchor_is_proved_from_github_and_git_never_a_record(change: Callable[..., Path]) -> None:
    repo, gh, r = unmoved(change)
    edit_entry(repo, lambda e: e["links"].pop("merge-commit"))
    tip = gh.prs[0].head_sha
    before = git(repo, "rev-parse", f"{r.merge_commit}~1")
    cases = [
        (
            {"state": "open"},
            f"cannot prove CHG-0001's merge: PR #7 is open: merge_request merges it first, run on {BRANCH}",
        ),
        ({"base": "main"}, "cannot prove CHG-0001's merge: PR #7 merged into main, not CHG-0001's base develop"),
        ({"merge_commit": ""}, "cannot prove CHG-0001's merge: GitHub names no merge commit for PR #7"),
        (
            {"merge_commit": tip},
            f"cannot prove CHG-0001's merge: PR #7's merge commit {tip[:12]} is not on develop: fetch it",
        ),
        (
            {"merge_commit": before},
            f"cannot prove CHG-0001's merge: the plan PR #7's merge commit {before[:12]} holds is not CHG-0001's from "
            f"{BRANCH}",
        ),
    ]
    for pull, why in cases:
        gh.prs[0] = replace(gh.prs[0], state="merged", base="develop", merge_commit=r.merge_commit)
        moved(gh, **pull)
        assert refused_on_base(repo, gh) == why
        assert git(repo, "branch", "--show-current") == "develop"
        assert on_origin(repo, DOCS) == ""
    gh.prs[0] = replace(gh.prs[0], state="merged", base="develop", merge_commit=r.merge_commit)
    assert refused_on_base(repo, gh, pr=9) == (
        "cannot prove CHG-0001's merge: its index entry records PR #7 as its merged change PR, not #9"
    )


# a change PR GitHub merged outside merge_request (no approval or gate verify read) is never recorded on the base nor
# moved: the index entry says merged only once merge_request made the merge (_recover's rule, frozen REQ-GOV-005)
def test_a_change_pr_merged_outside_merge_request_is_not_recorded_or_moved(change: Callable[..., Path]) -> None:
    repo, gh, tip = released(change)
    gh.merge(repo, PR, head=tip, branch=BRANCH, squash=True)
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    before = entry(repo)
    assert refused_on_base(repo, gh) == (
        "CHG-0001's index entry on harness-state does not say merged: PR #7 was not merged by merge_request, so its "
        "merge is not recorded and nothing is moved; a person reverts that merge on develop, then the PR goes through "
        "merge_request"
    )
    assert entry(repo) == before
    assert on_origin(repo, DOCS) == ""


# post-merge.test.ts:580: a change whose nodes before the merge were not all complete when it merged is never moved,
# even with an index entry that says merged (edited, a fixture: merge_request merges only with those nodes complete)
def test_a_change_whose_nodes_before_the_merge_were_open_when_it_merged_is_not_moved(
    change: Callable[..., Path],
) -> None:
    review = {**RELEASE, "id": "N07-pr-review", "agent": "critic", "phase": "6", "gates": ["critic-verdict"]}
    repo, gh, tip = released(change, review)
    gh.merge(repo, PR, head=tip, branch=BRANCH, squash=True)
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    edit_entry(repo, lambda e: e.update(status="merged"))
    why = refused_on_base(repo, gh)
    assert why.startswith("N07-pr-review (pending) did not complete before CHG-0001 merged (PR #7)")
    assert on_origin(repo, DOCS) == ""


# post-merge.test.ts:596: a local branch of the post-merge name that origin does not have is someone's work: kept
def test_a_local_post_merge_branch_origin_does_not_have_is_kept(change: Callable[..., Path]) -> None:
    repo, gh, _ = unmoved(change)
    git(repo, "branch", DOCS, "develop")
    mine = git(repo, "rev-parse", DOCS)
    assert refused_on_base(repo, gh).startswith(f"a local branch {DOCS} exists that origin does not have")
    assert git(repo, "rev-parse", DOCS) == mine
    assert git(repo, "branch", "--show-current") == "develop"


# the move refuses, writing nothing, whatever it cannot prove or would overwrite: the checkout off the base, uncommitted
# changes, a post-merge branch on origin that holds no post-merge plan, an entry whose PR is no number, a PR GitHub
# cannot show, or shows closed; once moved, the plan on its post-merge branch has nothing left to move
def test_the_move_refuses_what_it_cannot_prove_and_writes_nothing(change: Callable[..., Path]) -> None:
    repo, gh, _ = unmoved(change)
    git(repo, "switch", "-q", BRANCH)
    with pytest.raises(RefusedError) as err:
        finish_merge(repo, "CHG-0001", github=gh, catalogue=CATALOGUE, pr=PR)
    assert str(err.value) == (
        "run merge_request for PR #7 with change CHG-0001 on develop, where CHG-0001 merged (the checkout is on "
        f"{BRANCH})"
    )
    git(repo, "switch", "-q", "develop")
    (repo / "stray.txt").write_text("mine\n")
    assert refused_on_base(repo, gh).startswith("the checkout has uncommitted changes")
    (repo / "stray.txt").unlink()
    git(repo, "push", "-q", "origin", f"develop:refs/heads/{DOCS}")
    assert refused_on_base(repo, gh).startswith(f"{DOCS} exists but does not hold CHG-0001's post-merge plan")
    git(repo, "push", "-q", "origin", f":refs/heads/{DOCS}")
    git(repo, "update-ref", "-d", f"refs/remotes/origin/{DOCS}")
    edit_entry(repo, lambda e: e["links"].update({"merged-pr": "seven"}))
    assert refused_on_base(repo, gh) == (
        "cannot prove CHG-0001's merge: its index entry on harness-state records 'seven', no PR number"
    )
    edit_entry(repo, lambda e: e["links"].pop("merged-pr"))
    assert refused_on_base(repo, gh, pr=9) == (
        "cannot prove CHG-0001's merge: cannot read PR #9 on GitHub: HTTP 404: no pull request 9"
    )
    moved(gh, state="closed")
    assert refused_on_base(repo, gh) == "cannot prove CHG-0001's merge: PR #7 is closed, not merged"
    assert on_origin(repo, DOCS) == ""
    moved(gh, state="merged")
    assert on_base(repo, gh=gh).post_merge is not None
    with pytest.raises(RefusedError) as err:
        finish_merge(repo, "CHG-0001", github=gh, catalogue=CATALOGUE, pr=PR)
    assert str(err.value) == f"CHG-0001's plan is on its post-merge branch {DOCS} already: nothing to move"


# --- D2: gate verify on the post-merge branch, and its PR's merge ---------------------------------------------------

DOCS_PR = 8


def on_docs(change: Callable[..., Path], before: Callable[[Path], None] | None = None) -> tuple[Path, FakeGitHub, str]:
    """The change PR merged by merge_request and the plan moved to its post-merge branch: the checkout on it. `before`
    commits on the change branch first."""
    repo, gh, tip = released(change)
    if before is not None:
        before(repo)
        tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    r = merge(repo, gh)
    assert git(repo, "branch", "--show-current") == DOCS
    return repo, gh, r.merge_commit


def verify(repo: Path, gh: FakeGitHub, **options: Any) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=gh, **options)


def ran_release(repo: Path) -> None:
    """N06 run on the post-merge branch as a run runs it: claimed, its deploy record committed, completed."""
    take(repo, "N06-release")
    release(repo)


def release(repo: Path) -> None:
    """The claimed N06's deploy record committed, and N06 completed."""
    out = repo / CHG / "evidence/deploy-record/record.md"
    out.write_text("deployed to non-prod\n")
    git(repo, "add", "--", str(out))
    git(repo, "commit", "-q", "-m", "docs: the deploy record")
    complete(repo, "N06-release", catalogue=CATALOGUE)


def docs_pr(repo: Path, gh: FakeGitHub) -> None:
    """The post-merge branch pushed, PR #8 open from it into develop at its head, the checks green."""
    git(repo, "push", "-q", "origin", DOCS)
    gh.prs = [p for p in gh.prs if p.number != DOCS_PR]
    gh.prs.append(replace(gh.prs[0], number=DOCS_PR, head=DOCS, state="open", merge_commit="", head_sha=head(repo)))
    gh.checks_of[DOCS_PR] = [Check("ci", "success")]


def approve_docs(gh: FakeGitHub, commit_: str) -> None:
    reviews = gh.reviews_of.setdefault(DOCS_PR, [])
    rid = 800 + len(reviews) + 1
    url = f"https://github.com/acme/shop/pull/{DOCS_PR}#pullrequestreview-{rid}"
    reviews.append(Review(rid, "tl", "APPROVED", commit_, f"2026-12-21T11:{len(reviews):02d}:00Z", url))


def merge_docs(repo: Path, gh: FakeGitHub) -> LevelMerge:
    return merge_request(repo, DOCS_PR, catalogue=CATALOGUE, github=gh)


def commit_plan(repo: Path, change: Callable[[Any], object]) -> None:
    p = plan(repo)
    change(p)
    (repo / CHG / "plan.json").write_text(json.dumps(p, indent=2) + "\n")
    git(repo, "commit", "-q", "-am", "edit the live plan (fixture)")


# post-merge.test.ts:333 and :666's second half: on the post-merge branch the merge proved the nodes before it, so they
# are not checked again; the post-merge node runs and completes, its PR merges (marked, approved at that head, green),
# the index entry records it, and run again from the post-merge branch or the base it says so and writes nothing
def test_on_the_post_merge_branch_the_merged_nodes_stand_and_its_pr_merges(change: Callable[..., Path]) -> None:
    repo, gh, squash = on_docs(change)
    assert verify(repo, gh) == []
    take(repo, "N06-release")
    assert verify(repo, gh) == []  # mid-run: the claim's fields are a run's
    release(repo)
    assert verify(repo, gh) == []
    docs_pr(repo, gh)
    with pytest.raises(RefusedError) as err:
        merge_docs(repo, gh)
    assert str(err.value).startswith(f"marked CHG-0001 complete in {head(repo)[:12]} and pushed it")
    marked = head(repo)
    gh.prs = [replace(p, head_sha=marked) if p.number == DOCS_PR else p for p in gh.prs]
    approve_docs(gh, marked)
    r = merge_docs(repo, gh)
    assert (r.pr, r.level, r.base, r.already, r.warning, r.post_merge) == (
        DOCS_PR,
        "change",
        "develop",
        False,
        "",
        None,
    )
    assert on_origin(repo, DOCS) == ""
    e = entry(repo)
    assert e["status"] == "merged"
    assert e["links"] == {"branch": DOCS, "merged-pr": "7", "merge-commit": squash, "post-merge-pr": "8"}
    assert merge_docs(repo, gh).already
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    assert (plan(repo)["branch"], plan(repo)["status"]) == (DOCS, "complete")
    assert refused_on_base(repo, gh) == (
        f"CHG-0001 has merged, and every node of it is complete (the last on {DOCS}): nothing to merge or move"
    )


# post-merge.test.ts:414: a merged node's work changed on the post-merge branch, or any path outside the post-merge
# nodes' outputs, fails; so does a run record of the merge changed (a post-merge node's run adds its own)
def test_on_the_post_merge_branch_a_change_to_merged_work_fails(change: Callable[..., Path]) -> None:
    def a_run(repo: Path) -> None:
        put(repo, f"{CHG}/runs/run-before.json", '{"runId": "run-before"}\n')
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "a run record of a merged node (fixture)")

    repo, gh, squash = on_docs(change, a_run)
    record = f"{CHG}/runs/run-before.json"
    put(repo, record, '{"runId": "run-before", "edited": true}\n')
    (repo / CHG / "clarifications.md").write_text("# Clarifications\n\n## Q1. Scope?\n\n**Answer:** Other.\n")
    (repo / "README.md").write_text("# changed\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs: edit merged work (fixture)")
    found = [f for f in verify(repo, gh) if f.startswith("merged: ")]
    assert found == [
        f"merged: {CHG}/clarifications.md, {record}, README.md changed after CHG-0001's merge (PR #7 as "
        f"{squash[:12]}): the merged nodes stand as merged, and {DOCS} changes only its post-merge nodes' outputs "
        "(N06-release); restore the rest"
    ]


# post-merge.test.ts:613: the live plan as merged and moved: a post-merge node's outputs or gates edited, a node added,
# a merged node edited, or a plan field changed, fail
def test_the_live_plan_differs_from_the_plan_merged_fails(change: Callable[..., Path]) -> None:
    repo, gh, _ = on_docs(change)
    extra = {**RELEASE, "id": "N09-extra", "phase": "8", "agent": "okf-documenter", "outputs": ["src/"]}
    edits: list[tuple[Callable[[Any], object], str]] = [
        (
            lambda p: p["nodes"][-1].update(outputs=[f"{CHG}/evidence/deploy-record/", "README.md"]),
            "N06-release: outputs",
        ),
        (lambda p: p["nodes"][-1].update(gates=["critic-verdict"]), "N06-release: gates"),
        (lambda p: p["nodes"].append(extra), "N09-extra is not in the plan PR #7 merged"),
        (lambda p: p["nodes"][0].update(description="other"), "N01-"),
        (lambda p: p.update(title="other"), "plan title"),
        (lambda p: p["nodes"].pop(), "N06-release is gone"),
    ]
    moved_to = head(repo)
    for edit_, why in edits:
        git(repo, "reset", "-q", "--hard", moved_to)
        commit_plan(repo, edit_)
        found = [f for f in verify(repo, gh) if f.startswith(f"merged: the plan on {DOCS} differs from the plan PR #7")]
        assert len(found) == 1, verify(repo, gh)
        assert why in found[0]


# post-merge.test.ts:644: a post-merge node's verdict file that holds a merged node's verdict is checked, never skipped
def test_a_post_merge_nodes_verdict_file_naming_a_merged_node_fails(change: Callable[..., Path]) -> None:
    repo, gh, _ = on_docs(change)
    merged = sorted((repo / CHG / "verdicts").glob("N0*.json"))[0]
    copy = repo / CHG / "verdicts" / "N06-release.critic-verdict.json"
    copy.write_text(merged.read_text())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a verdict named for N06, of a merged node (fixture)")
    assert any(f.startswith("N06-release.critic-verdict: ") for f in verify(repo, gh)), verify(repo, gh)


# a post-merge branch the plan names but that is not this change's (its anchor's branch less feature/), or one that does
# not hold the merge commit, fails on its anchor alone: nothing else is read
def test_the_post_merge_branch_is_the_anchors_and_holds_its_merge(change: Callable[..., Path]) -> None:
    repo, gh, squash = on_docs(change)
    moved_to = head(repo)
    commit_plan(repo, lambda p: p.update(branch="docs/CHG-0001-other"))
    git(repo, "branch", "-q", "-m", "docs/CHG-0001-other")
    assert verify(repo, gh) == [
        f"merged: docs/CHG-0001-other is not CHG-0001's post-merge branch {DOCS} (PR #7 merged {BRANCH})"
    ]
    git(repo, "switch", "-q", "-c", DOCS + "-2", f"{squash}~1")
    git(repo, "checkout", "-q", moved_to, "--", f"{CHG}/plan.json")
    git(repo, "commit", "-q", "-m", "the plan without the merge (fixture)")
    git(repo, "branch", "-q", "-m", DOCS)
    assert verify(repo, gh) == [
        f"merged: {DOCS} does not hold PR #7's merge commit {squash[:12]}: cut it from develop again"
    ]


# a post-merge PR GitHub shows merged at the marked head, with merge_request's own record of that merge, is recorded
# only once its verify holds again, read now (its checks here): the index entry says merged since the change PR, so it
# never stands for the post-merge PR's merge
def test_a_recovered_post_merge_pr_runs_its_verify_again(change: Callable[..., Path]) -> None:
    repo, gh, _ = on_docs(change)
    ran_release(repo)
    docs_pr(repo, gh)
    with pytest.raises(RefusedError):
        merge_docs(repo, gh)  # marks the plan complete and stops
    tip = head(repo)
    gh.prs = [replace(p, head_sha=tip) if p.number == DOCS_PR else p for p in gh.prs]
    approve_docs(gh, tip)
    gh.merge(repo, DOCS_PR, head=tip, branch=DOCS, squash=True)
    marker = repo / ".harness" / "tmp" / f"merging-{DOCS_PR}.json"
    marker.write_text(json.dumps({"pr": DOCS_PR, "head": tip, "review": "", "level": "change"}) + "\n")
    gh.checks_of[DOCS_PR] = [Check("ci", "failed")]
    why = refused_merge_docs(repo, gh)
    assert "PR #8 was merged outside merge_request" in why
    assert "ci failed" in why
    assert "post-merge-pr" not in entry(repo)["links"]
    gh.checks_of[DOCS_PR] = [Check("ci", "success")]
    assert not merge_docs(repo, gh).already
    assert entry(repo)["links"]["post-merge-pr"] == "8"


def refused_merge_docs(repo: Path, gh: FakeGitHub) -> str:
    with pytest.raises(RefusedError) as err:
        merge_docs(repo, gh)
    return str(err.value)


# a post-merge PR merged at a head whose plan was marked complete by hand with a post-merge node pending, with
# merge_request's own record of that merge, is never recorded: its recovered verify counts every node, the release
# node too (the change PR's exemption is the change PR's)
def test_a_recovered_post_merge_pr_with_a_node_pending_is_never_recorded(change: Callable[..., Path]) -> None:
    repo, gh, _ = on_docs(change)
    commit_plan(repo, lambda p: p.update(status="complete"))
    docs_pr(repo, gh)
    tip = head(repo)
    approve_docs(gh, tip)
    gh.merge(repo, DOCS_PR, head=tip, branch=DOCS, squash=True)
    marker = repo / ".harness" / "tmp" / f"merging-{DOCS_PR}.json"
    marker.write_text(json.dumps({"pr": DOCS_PR, "head": tip, "review": "", "level": "change"}) + "\n")
    why = refused_merge_docs(repo, gh)
    assert "PR #8 was merged outside merge_request" in why
    assert "N06-release (pending) not complete" in why
    assert "post-merge-pr" not in entry(repo)["links"]


# on the base after the move, a plan write names the post-merge branch, never the change branch GitHub deleted (plan
# status and plan next read the base's copy: upstream's liveCopy, not carried)
def test_a_plan_write_on_the_base_after_the_move_names_the_post_merge_branch(change: Callable[..., Path]) -> None:
    repo, _, _ = on_docs(change)
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    with pytest.raises(RefusedError) as err:
        take(repo, "N06-release", change="CHG-0001")
    assert str(err.value) == (
        f"plan writes for CHG-0001 happen only on {DOCS}, its post-merge branch since the change merged (you are on "
        "develop)"
    )


# critic round 1 of 8c: a recovered change PR whose index entry records another PR's merge is never recorded, and its
# verify is never skipped on the word of that entry
def test_a_recovered_change_pr_whose_entry_records_another_prs_merge_is_never_recorded(
    change: Callable[..., Path],
) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    merged_outside(repo, gh, tip)

    def other(e: dict[str, Any]) -> None:
        e["status"] = "merged"
        e.setdefault("links", {})["merged-pr"] = "5"

    edit_entry(repo, other)
    with pytest.raises(RefusedError) as err:
        merge(repo, gh)
    assert "PR #7 was merged outside merge_request" in str(err.value)
    assert entry(repo)["links"]["merged-pr"] == "5"


# critic round 1 of 8c: the post-merge PR's merge records its PR on an entry past merged and keeps its status
def test_a_post_merge_prs_merge_keeps_an_entry_past_merged(change: Callable[..., Path]) -> None:
    repo, gh, _ = on_docs(change)
    ran_release(repo)
    docs_pr(repo, gh)
    with pytest.raises(RefusedError):
        merge_docs(repo, gh)  # marks the plan complete and stops
    marked = head(repo)
    gh.prs = [replace(p, head_sha=marked) if p.number == DOCS_PR else p for p in gh.prs]
    approve_docs(gh, marked)
    edit_entry(repo, lambda e: e.update(status="released"))
    assert not merge_docs(repo, gh).already
    e = entry(repo)
    assert (e["status"], e["links"]["post-merge-pr"]) == ("released", "8")
