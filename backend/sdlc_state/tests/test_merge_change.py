"""merge_request of a two-level change's PR (a change of the earlier model, without `branching`; carried SH-02 §6
"Checks on the change PR", D-35, D-33; REQ-GOV-005, REQ-GOV-008, REQ-APR-005, REQ-ORC-008).

Ported from sdlc-harness `21adf8c` `packages/cli/test/merge.test.ts` and `merge-pending.test.ts`. Departures (owner
decision 2026-12-21, frozen REQ-GOV-005 "Acceptance here"): a person's approving review of the head is needed in every
profile (upstream's lite merge read none), and there is no `--auto` and no auto-merge: the PR merges now or is refused.
`merge --pr` is merge_request's PR number; `harness merge` with no PR (the branch's) is not carried. Each case names
its upstream test by line.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import STATE, git, put, read
from sdlc_state.errors import RefusedError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.github import Check, PullRequest, Review
from sdlc_state.merge_request import LevelMerge, merge_request
from sdlc_state.plan_complete import complete
from sdlc_state.post_merge_rules import after_merge
from test_branches import origin_of, three  # noqa: F401 (the fixture)
from test_freeze import CHG, approve, commit, frz, head, review, through_spec
from test_gate_levels import SLUG, on_github
from test_gate_verify import drafted
from test_plan_claim import CATALOGUE, edit, plan
from test_refreeze_draft import phase_0_2_verdicts

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
BRANCH = "feature/CHG-0001-statements"
PR = 7


def readied(change: Callable[..., Path], *, open_: bool = False, on_pr: bool = False) -> tuple[Path, FakeGitHub, str]:
    """Upstream's `ready()`: a change through phases 0-2 (its verdicts, the freeze approved and its node complete), so
    gate verify passes and no node before the merge is open; marked complete by hand unless `open_`; on GitHub with PR
    #7 from its branch into develop at its head, the checks green. With `on_pr`, the freeze approval is @po's review on
    PR #7 (the regulated profile reads it from GitHub). Returns the head."""
    repo = drafted(lambda: change(remote=True))
    through_spec(repo)
    phase_0_2_verdicts(repo)
    commit(repo, "chore: the phase 0-2 verdicts (fixture)")
    review(repo, "N03-spec", "spec-author")
    gh = FakeGitHub(origin=origin_of(repo))
    pull = PullRequest(PR, BRANCH, "develop", "open", False, head_repo=SLUG, author="dev", mergeable=True)
    gh.prs.append(pull)
    if on_pr:
        freeze = f"https://github.com/{SLUG}/pull/{PR}#pullrequestreview-700"
        on_github(repo)
        gh.reviews_of[PR] = [Review(700, "po", "APPROVED", head(repo), "2026-12-21T09:00:00Z", freeze)]
        approve(repo, freeze)
    else:
        approve(repo)
    frz(repo, gh)
    complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)
    if not open_:
        edit(repo, lambda p: p.update(status="complete"), "chore(harness): mark CHG-0001 complete (fixture)")
    on_github(repo)
    git(repo, "push", "-q", "origin", BRANCH)
    # sdlc init's .gitignore keeps .harness/tmp/ (merge_request's record of a merge) out of the tree
    with (repo / ".git" / "info" / "exclude").open("a") as f:
        f.write(".harness/tmp/\n")
    tip = head(repo)
    moved(gh, head_sha=tip)
    gh.checks_of[PR] = [Check("ci", "success")]
    return repo, gh, tip


def approved(gh: FakeGitHub, login: str, commit_: str) -> None:
    reviews = gh.reviews_of.setdefault(PR, [])
    rid = 700 + len(reviews) + 1
    url = f"https://github.com/{SLUG}/pull/{PR}#pullrequestreview-{rid}"
    reviews.append(Review(rid, login, "APPROVED", commit_, f"2026-12-21T10:{len(reviews):02d}:00Z", url))


def moved(gh: FakeGitHub, **pull: Any) -> None:
    """PR #7 as GitHub shows it now (`head_sha`, `base`, `state`, ...)."""
    gh.prs = [replace(p, **pull) if p.number == PR else p for p in gh.prs]


def pushed(repo: Path, gh: FakeGitHub) -> str:
    """The checkout's commits on origin, and PR #7 at them."""
    git(repo, "push", "-q", "origin", BRANCH)
    moved(gh, head_sha=head(repo))
    return head(repo)


def merge(repo: Path, gh: FakeGitHub) -> LevelMerge:
    return merge_request(repo, PR, catalogue=CATALOGUE, github=gh)


def refused(repo: Path, gh: FakeGitHub) -> str:
    with pytest.raises(RefusedError) as err:
        merge(repo, gh)
    return str(err.value)


def entry(repo: Path) -> dict[str, Any]:
    return dict(json.loads(git(origin_of(repo), "show", f"{STATE}:features/CHG-0001.json")))


# merge.test.ts:401, :570 and :735: the gates verified, a listed approver's approval of the head (not the requester's),
# then the verified head squashed into the base, its branch deleted and the index entry merged; a re-run says merged
def test_a_two_level_change_pr_merges_squashed_once_a_listed_approver_approved_its_head(
    change: Callable[..., Path],
) -> None:
    repo, gh, tip = readied(change)
    assert f"PR #7 needs an approving review of {tip[:12]}" in refused(repo, gh)
    approved(gh, "dev", tip)
    assert "(not the requester @dev)" in refused(repo, gh)
    approved(gh, "tl", tip)
    r = merge(repo, gh)
    assert (r.pr, r.level, r.base, r.already) == (PR, "change", "develop", False)
    assert gh.merges == [PR]
    assert git(origin_of(repo), "rev-list", "--parents", "-n", "1", "develop").count(" ") == 1  # squashed
    assert git(origin_of(repo), "for-each-ref", f"refs/heads/{BRANCH}") == ""
    assert entry(repo)["status"] == "merged"
    assert merge(repo, gh).already


# merge.test.ts:670 (D-35): the requester is the one the state branch records, never the change's own feature.json
def test_the_requester_is_the_state_branchs_never_the_changes_feature_json(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    record = json.loads(read(repo, f"{CHG}/feature.json"))
    put(repo, f"{CHG}/feature.json", json.dumps({**record, "requestedBy": "@someone"}, indent=2) + "\n")
    commit(repo, "chore: someone else asked for it (fixture)")
    tip = pushed(repo, gh)
    approved(gh, "dev", tip)
    assert "(not the requester @dev)" in refused(repo, gh)
    assert gh.merges == []


# merge.test.ts:410 (its --auto halves not carried: merge_request never auto-merges)
@pytest.mark.parametrize(
    ("state", "why"),
    [("failed", "ci failed"), ("pending", "ci pending; run merge_request again once they pass (no auto-merge)")],
)
def test_red_or_pending_checks_refuse(change: Callable[..., Path], state: str, why: str) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = [Check("lint", "success"), Check("ci", state)]  # type: ignore[arg-type]
    assert f"the change PR's required checks are not green: {why}" in refused(repo, gh)
    assert gh.merges == []


# merge.test.ts:474: only the commit it verified: at the PR's head, committed, on the plan's branch
def test_it_merges_only_the_commit_it_verified(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    moved(gh, head_sha="f" * 40)
    assert "PR #7 is at ffffffffffff, not the verified HEAD" in refused(repo, gh)
    moved(gh, head_sha=tip)
    put(repo, "notes.txt", "uncommitted\n")
    assert "uncommitted changes" in refused(repo, gh)
    git(repo, "clean", "-qfd")
    git(repo, "switch", "-q", "-c", "scratch")  # the plan is here, but this is not its branch
    with pytest.raises(RefusedError, match=f"run merge_request in the checkout on {BRANCH}"):
        merge_request(repo, PR, catalogue=CATALOGUE, github=gh, change="CHG-0001")
    assert gh.merges == []


# merge.test.ts:493 and :721: gate verify fails before anything reaches GitHub, and nothing is marked
def test_a_failing_gate_verify_refuses_and_marks_nothing(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change, open_=True)
    git(repo, "rm", "-q", f"{CHG}/verdicts/N01-clarify.clarified.json")
    commit(repo, "chore: drop a verdict by hand")
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    assert "gate verify fails" in refused(repo, gh)
    assert head(repo) == tip
    assert plan(repo)["status"] == "active"
    assert gh.merges == []


# merge.test.ts:506, :528 and :916: only into the plan's base, never main; a base that is not there refuses
def test_it_merges_only_into_the_plans_base_branch(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    for base in ("main", "release/1.2.0"):
        moved(gh, base=base)
        assert f"PR #7 targets {base}; merge_request merges only into develop" in refused(repo, gh)
    moved(gh, base="develop")
    for base in ("main", "release/9.9.9"):

        def rebased(p: dict[str, Any], b: str = base) -> None:
            p["baseBranch"] = b

        edit(repo, rebased, "chore: hand edit")
        pushed(repo, gh)
        assert base in refused(repo, gh)
    assert gh.merges == []


# merge.test.ts:541 and :802: another branch's PR, a closed one and a draft are refused, before the plan is marked
@pytest.mark.parametrize(
    ("pull", "why"),
    [
        ({"head": "feature/other"}, "PR #7 is from feature/other, not feature/CHG-0001-statements"),
        ({"state": "closed"}, "PR #7 is closed"),
        ({"draft": True}, "PR #7 is a draft"),
    ],
)
def test_a_pr_it_cannot_merge_is_refused_and_nothing_is_marked(
    change: Callable[..., Path], pull: dict[str, Any], why: str
) -> None:
    repo, gh, tip = readied(change, open_=True)
    moved(gh, **pull)
    assert why in refused(repo, gh)
    assert head(repo) == tip
    assert gh.merges == []


# merge.test.ts:557: GitHub's refusal of the merge is the refusal, and nothing is recorded
def test_a_merge_github_refuses_is_refused_with_its_message(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.refuse_merge = "Base branch was modified. Review and try the merge again. (HTTP 405)"
    assert "GitHub did not merge PR #7: Base branch was modified" in refused(repo, gh)
    assert entry(repo)["status"] != "merged"


# merge.test.ts:696: an unmarked plan is marked complete in a commit of its own, and the run stops; the next run
# merges that head, once a listed approver approved it (an approval of the head before the mark does not cover it)
def test_the_plan_is_marked_complete_in_a_commit_of_its_own_then_that_head_merges(
    change: Callable[..., Path],
) -> None:
    repo, gh, before = readied(change, open_=True)
    approved(gh, "tl", before)
    why = refused(repo, gh)
    marked = head(repo)
    assert marked != before
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): mark CHG-0001 complete for merge"
    assert git(repo, "diff", "--name-only", before, marked) == f"{CHG}/plan.json"
    assert plan(repo)["status"] == "complete"
    assert git(origin_of(repo), "rev-parse", BRANCH) == marked  # pushed
    assert (
        f"marked CHG-0001 complete in {marked[:12]} and pushed it; run merge_request again once PR #7's checks and a "
        f"listed approver's approving review of {marked[:12]} cover that commit"
    ) in why
    assert gh.merges == []
    moved(gh, head_sha=marked)
    assert f"PR #7 needs an approving review of {marked[:12]}" in refused(repo, gh)
    approved(gh, "tl", marked)
    assert merge(repo, gh).level == "change"
    assert head(repo) == marked  # marked once


# merge.test.ts:786 and :905: a squad or platform edit, a squad file moved away too, is refused before the mark
@pytest.mark.parametrize("file", [".harness/squads/default.yaml", ".harness/platform.yaml", "moved"])
def test_a_change_that_edits_a_squad_or_platform_file_is_refused_before_anything_is_written(
    change: Callable[..., Path], file: str
) -> None:
    repo, gh, _ = readied(change, open_=True)
    if file == "moved":
        git(repo, "mv", ".harness/squads/default.yaml", "docs-default.yaml")
        file = ".harness/squads/default.yaml"
    else:
        put(repo, file, f"{read(repo, file)}# edited by the change\n")
    commit(repo, "chore: edit squad files")
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    why = refused(repo, gh)
    assert f"edits {file}" in why
    assert "a person merges squad and platform changes" in why
    assert head(repo) == tip
    assert gh.merges == []


# merge.test.ts:890
@pytest.mark.parametrize("status", ["abandoned", "paused-budget"])
def test_an_abandoned_or_paused_plan_is_refused(change: Callable[..., Path], status: str) -> None:
    repo, gh, _ = readied(change)
    edit(repo, lambda p: p.update(status=status), f"chore: {status}")
    approved(gh, "tl", pushed(repo, gh))
    assert f"CHG-0001 is {status}" in refused(repo, gh)
    assert gh.merges == []


# merge.test.ts:930: the squash has landed, so an index entry it cannot write is a warning
def test_a_merge_that_landed_is_merged_even_when_the_index_entry_cannot_be_written(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    real = gh.merge

    def landed(root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        made = real(root, number, head=head, branch=branch, squash=squash)
        for where in (repo, origin_of(repo)):  # the state branch goes away as the squash lands
            git(where, "update-ref", "-d", f"refs/heads/{STATE}")
        git(repo, "update-ref", "-d", f"refs/remotes/origin/{STATE}")
        return made

    monkeypatch.setattr(gh, "merge", landed)
    r = merge(repo, gh)
    assert gh.merges == [PR]
    assert "could not set CHG-0001's index entry merged" in r.warning


def merged_outside(repo: Path, gh: FakeGitHub, tip: str) -> None:
    """PR #7 merged on GitHub by someone else, and merge_request's local record of a merge of `tip` written by hand:
    the record is a local file, so a recovery holds only when the gates hold again, read now."""
    gh.merge(repo, PR, head=tip, branch=BRANCH, squash=True)
    marker = repo / ".harness" / "tmp" / f"merging-{PR}.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"pr": PR, "head": tip, "review": "", "level": "change"}) + "\n")


# security review of slice A: a recovered two-level merge re-reads its checks at the head
def test_a_merge_found_with_a_record_but_a_failed_check_is_never_recorded(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    merged_outside(repo, gh, tip)
    gh.checks_of[PR] = [Check("ci", "failed")]
    why = refused(repo, gh)
    assert "PR #7 was merged outside merge_request" in why
    assert "ci failed" in why
    assert entry(repo)["status"] != "merged"


# security review of slice A: a recovered two-level merge re-runs the gates before the merge at the head
def test_a_merge_found_with_a_record_but_a_node_not_complete_is_never_recorded(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    nodes(repo, {"id": "N05-build", "phase": "5", "agent": "java-engineer"})
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    merged_outside(repo, gh, tip)
    why = refused(repo, gh)
    assert "PR #7 was merged outside merge_request" in why
    assert "N05-build (pending)" in why
    assert entry(repo)["status"] != "merged"


def nodes(repo: Path, *added: dict[str, Any]) -> None:
    def change(p: Any) -> None:
        for n in added:
            p["nodes"].append(
                {
                    "kind": "agent",
                    "status": "pending",
                    "dependsOn": ["N04-spec-freeze"],
                    "inputs": [],
                    "outputs": [],
                    "gates": [],
                    **n,
                }
            )

    edit(repo, change, "chore: nodes after the freeze (fixture)")


# merge-pending.test.ts:99: every node before the merge that is not complete is named, and nothing is marked or merged
def test_every_node_not_complete_is_named_with_its_status(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change, open_=True)
    nodes(
        repo,
        {"id": "N05-tests-backend", "phase": "4", "agent": "backend-qa", "status": "running"},
        {
            "id": "N06-build-java",
            "phase": "5",
            "agent": "java-engineer",
            "status": "blocked",
            "blockedReason": "overlap",
        },
        {"id": "N07-security", "phase": "6", "agent": "security-reviewer", "status": "awaiting-gates"},
        {"id": "N08-validate", "phase": "6", "agent": "validator", "status": "failed"},
        {"id": "N09-pr-review", "phase": "6", "agent": "critic", "status": "paused-budget"},
        {"id": "N10-y", "phase": "6", "agent": "critic"},
    )
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    why = refused(repo, gh)
    assert "CHG-0001 has 6 node(s) not complete" in why
    for named in (
        "N05-tests-backend (running)",
        "N06-build-java (blocked)",
        "N07-security (awaiting-gates)",
        "N08-validate (failed)",
        "N09-pr-review (paused-budget)",
        "N10-y (pending)",
    ):
        assert named in why
    assert head(repo) == tip
    assert gh.merges == []


# merge-pending.test.ts:130: the fresh plan of a change whose phases 0-2 never ran, marked complete or not
@pytest.mark.parametrize("status", ["complete", "active"])
def test_a_fresh_plan_is_refused_with_its_pending_nodes(change: Callable[..., Path], status: str) -> None:
    repo = change(remote=True)
    on_github(repo)
    edit(repo, lambda p: p.update(status=status), "chore: the plan's status (fixture)")
    git(repo, "push", "-q", "origin", BRANCH)
    gh = FakeGitHub(origin=origin_of(repo))
    gh.prs.append(PullRequest(PR, BRANCH, "develop", "open", False, head_repo=SLUG, head_sha=head(repo)))
    why = refused(repo, gh)
    assert "N01-clarify (pending)" in why
    assert "N04-spec-freeze (pending)" in why
    assert "marked CHG-0001 complete" not in why
    assert plan(repo)["status"] == status


# merge-pending.test.ts:145: a pending node is named before gate verify runs
def test_a_pending_node_is_named_before_gate_verify(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    git(repo, "rm", "-q", f"{CHG}/verdicts/N01-clarify.clarified.json")
    nodes(repo, {"id": "N05-build", "phase": "5", "agent": "java-engineer"})
    approved(gh, "tl", pushed(repo, gh))
    why = refused(repo, gh)
    assert "N05-build (pending)" in why
    assert "gate verify fails" not in why


# merge-pending.test.ts:160 (its phase-8 half not carried: phase 8 runs before verify in every plan this harness lays
# out, D-56): phase 7's release-manager node runs after the merge, so pending it does not hold it
def test_phase_7s_release_manager_node_does_not_hold_the_merge(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    nodes(repo, {"id": "N06-release", "phase": "7", "agent": "release-manager"})
    approved(gh, "tl", pushed(repo, gh))
    assert merge(repo, gh).level == "change"
    assert gh.merges == [PR]


# merge-pending.test.ts:184: regulated pr-approval and a migration's cutover are phase 7 too, and hold the merge
def test_a_phase_7_human_gate_and_cutover_hold_the_merge(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    nodes(
        repo,
        {"id": "N05-pr-approval", "phase": "7", "kind": "human-gate", "approvers": ["@tl"], "gates": ["pr-approval"]},
        {"id": "N06-cutover", "phase": "7", "agent": "characterisation-tester"},
        {"id": "N07-release", "phase": "7", "agent": "release-manager"},
    )
    approved(gh, "tl", pushed(repo, gh))
    why = refused(repo, gh)
    assert "2 node(s) not complete" in why
    assert "N05-pr-approval (pending)" in why
    assert "N06-cutover (pending)" in why
    assert "N07-release" not in why


# merge-pending.test.ts:212 (phase 8's exemption not carried, as above)
def test_after_merge_exempts_phase_7s_release_manager_agent_node_only() -> None:
    def node(phase: str, **x: Any) -> dict[str, Any]:
        return {"id": "N", "phase": phase, "kind": "agent", "agent": "release-manager", **x}

    assert after_merge(node("7"))
    assert not after_merge(node("7", kind="human-gate"))
    assert not after_merge(node("7", agent="characterisation-tester"))
    assert not after_merge(node("8", agent="okf-documenter"))
    assert not after_merge(node("6"))


# security review of slice A (owner decision 2026-12-21): a change finishes as it began, so a three-level change that
# drops `branching` from its plan.json never takes the two-level merge, and its gate verify fails
def test_a_three_level_change_that_dropped_branching_is_refused(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    edit(repo, lambda p: p.pop("branching"), "chore: one change PR after all (fixture)")
    gh = FakeGitHub()
    with pytest.raises(
        RefusedError,
        match=r"CHG-0001 was planned three-level \(its plan.json says branching: "
        r"three-level in [0-9a-f]{12}\)",
    ):
        merge_request(repo, PR, catalogue=CATALOGUE, github=gh)
    failures = gate_verify(repo, None, catalogue=CATALOGUE, github=gh)
    assert any(f.startswith("branching: CHG-0001 was planned three-level") for f in failures), failures


# the same review: a plan without `branching` that keeps a three-level record (here a change PR) is refused too
def test_a_plan_without_branching_that_keeps_a_three_level_record_is_refused(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    edit(repo, lambda p: p.update(pr={"number": PR}), "chore: a change PR record (fixture)")
    pushed(repo, gh)
    why = "CHG-0001's plan.json has no branching but keeps three-level records (pr)"
    assert why in refused(repo, gh)
    assert f"branching: {why}" in "\n".join(gate_verify(repo, None, catalogue=CATALOGUE, github=gh))


# the security review of that check: any version of plan.json reachable from the head counts, not only plan create's
def test_a_plan_that_said_three_level_in_any_commit_and_dropped_it_is_refused(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    edit(repo, lambda p: p.update(branching="three-level"), "chore: three levels (fixture)")
    edit(repo, lambda p: p.pop("branching"), "chore: one change PR after all (fixture)")
    pushed(repo, gh)
    assert "CHG-0001 was planned three-level (its plan.json says branching: three-level in" in refused(repo, gh)


# the security review of the history read: a .gitattributes the change commits never hides a version of plan.json
def test_a_gitattributes_that_marks_the_plan_binary_does_not_hide_that_it_said_three_level(
    change: Callable[..., Path],
) -> None:
    repo, gh, _ = readied(change)
    put(repo, ".gitattributes", ".harness/** binary -diff\n")
    commit(repo, "chore: the plan as binary (fixture)")
    edit(repo, lambda p: p.update(branching="three-level"), "chore: three levels (fixture)")
    edit(repo, lambda p: p.pop("branching"), "chore: one change PR after all (fixture)")
    pushed(repo, gh)
    assert "CHG-0001 was planned three-level (its plan.json says branching: three-level in" in refused(repo, gh)
