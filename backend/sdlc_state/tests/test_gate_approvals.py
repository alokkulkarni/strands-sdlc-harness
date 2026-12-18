"""gate record of a person's approval (REQ-GOV-002, REQ-GOV-006; carried D-35, DEV-099, owner decision 23).

Ported from sdlc-harness `21adf8c`: `packages/cli/test/gates.test.ts`, `gates-rereview.test.ts`, `gates-review.test.ts`,
`plan-dag.test.ts` (an approval by PR without --human), `regulated.test.ts` (approvals read from GitHub),
`m13-edges.test.ts`, `gate-binding.test.ts` and `approved-wording.test.ts`, each case citing its upstream line. GitHub
is `FakeGitHub` (D-50). Not here, each with where it goes:

- the halves that run `freeze` (gates.test.ts:1452) and 1230's gate verify: `test_freeze.py`, `test_gate_verify.py`.
  The gate verify halves of 1415, 1475, 1526, 1550 and 1575 are here (`verify_failures`), and so are
  regulated.test.ts:215's, 271's, 296's and 1179's (`spec_failures`); 1179's other checks are asserted on
  `approval_problems`, the function gate verify calls;
- a Jira approval (gate-jira.test.ts; gates.test.ts:1475's Jira line is the key only): refused naming M13;
- a gate given on a phase PR (`gateCuts`, `gatePr`): ported in PR 7c (`test_gate_levels.py`);
- the CLI and definition text scans (approved-wording.test.ts:97, 137): the `sdlc` CLI (PR 8) and its definitions;
- regulated.test.ts's set-up (java stack, solution architecture, the critic's spec review): these cases need only a
  regulated change through phase 2, which `drafted` gives.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import (
    CATALOGUE,
    CHG,
    PLAN,
    approved_on_github,
    drafted,
    github_origin,
    record,
    replan,
    verdict,
)
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.approvals import approval_problems
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_binding import approval_key
from sdlc_state.gate_verify import gate_verify
from sdlc_state.github import PullRequest, Review, WorkflowRun
from sdlc_state.plan_complete import complete

REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
FREEZE = "N04-spec-freeze"
GATE = "spec-freeze-approval"
FILE = f"{CHG}/verdicts/{FREEZE}.{GATE}.json"
SHOP = "git@github.com:acme/shop.git"


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    yield


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def branch(repo: Path) -> str:
    return git(repo, "branch", "--show-current")


def commit_all(repo: Path, message: str) -> str:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)
    return head(repo)


def through_spec(repo: Path) -> None:
    """Phases 0 to 2 done, so the freeze node waits (upstream's `throughSpec`)."""

    def done(p: Any) -> None:
        for n in p["nodes"][:3]:
            n["status"] = "complete"

    replan(repo, done)


def human(who: str, commit: str | None) -> dict[str, Any]:
    v: dict[str, Any] = {"verdict": "pass", "reviewer": {"id": who}, "findings": []}
    return {**v, "reviewedCommit": commit} if commit else v


def approve(
    repo: Path,
    who: str = "@po",
    *,
    ref: str | None = REF,
    commit: str | None = "HEAD",
    github: FakeGitHub | None = None,
    node: str = FREEZE,
    gate: str = GATE,
) -> Any:
    """A person's approval recorded with --human --ref (upstream's `approve` and `recordAt`)."""
    at = head(repo) if commit == "HEAD" else commit
    return record(repo, node, gate, human(who, at), human=True, ref=ref, github=github)


def by_pr(repo: Path, github: FakeGitHub, text: str = "", **over: Any) -> Any:
    return record(repo, FREEZE, GATE, text, human=True, pr=8, github=github, **over)


def nothing_written(repo: Path) -> None:
    assert not (repo / FILE).exists()


def approval(commit: str, ref: str = REF, **over: Any) -> dict[str, Any]:
    """A committed human verdict, as gate record writes it."""
    return {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": FREEZE,
        "gate": GATE,
        "verdict": "pass",
        "reviewer": {"kind": "human", "id": "@po", "reference": ref},
        "reviewedCommit": commit,
        "createdAt": "2026-11-01T00:00:00Z",
        "findings": [],
        **over,
    }


# --- gates.test.ts: human verdicts --------------------------------------------------------------------------------


# gates.test.ts:311
def test_human_verdicts_need_ref_and_a_listed_approver_regulated_not_the_requester(tmp_path: Path) -> None:
    repo = drafted(tmp_path, profile="regulated")
    github_origin(repo, "https://github.com/o/r.git")  # the regulated profile reads the approval from GitHub
    through_spec(repo)  # the freeze gate waits at the reviewed commit (DEV-099)
    at = head(repo)
    gh = approved_on_github("o/r", 1, 1, "@tl", at, branch(repo))
    with pytest.raises(UsageError, match=r"--human needs --ref"):
        approve(repo, ref=None, commit=at, github=gh)
    with pytest.raises(RefusedError, match=r"@eve is not an approver of N04-spec-freeze"):
        approve(repo, "@eve", commit=at, github=gh)
    feature = json.loads(read(repo, f"{CHG}/feature.json"))
    put(repo, f"{CHG}/feature.json", json.dumps({**feature, "requestedBy": "@po"}))
    commit_all(repo, "chore: requester (fixture)")
    with pytest.raises(RefusedError, match=r"requester @po cannot approve"):
        approve(repo, "@po", commit=at, github=gh)
    approve(repo, "@tl", commit=at, github=gh)
    assert verdict(repo, FREEZE, GATE)["reviewer"] == {"kind": "human", "id": "@tl", "reference": REF}


# gates.test.ts:374
def test_ref_must_be_a_github_pr_review_or_an_actions_run(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    for ref in (
        "https://github.com/o/r/pull/1",
        "https://github.com/o/r/pull/1#issuecomment-5",
        "https://github.com/o/r/commit/7500910",
        "https://github.com/o/r/pull/1/files#pullrequestreview-x",
        "https://acme.atlassian.net/browse/PAY-1",
    ):
        with pytest.raises(
            UsageError, match=r"a review \(…/pull/<n>#pullrequestreview-<id>\) or an environment approval"
        ):
            approve(repo, ref=ref)
    nothing_written(repo)
    approve(repo, ref="https://github.com/o/r/actions/runs/42")
    approve(repo, ref=REF)


# not upstream's: a Jira approval is read from Jira (upstream's jiraApproval), which is M13's
def test_a_jira_approval_is_refused_until_jira_comes(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    with pytest.raises(RefusedError, match=r"a Jira approval is read from Jira, which comes with M13"):
        approve(repo, ref=" https://example.atlassian.net/browse/ACC-1?focusedTransitionId=5 ")
    nothing_written(repo)


def _pr(repo: Path, *, head_ref: str | None = None, head_repo: str = "acme/shop", author: str = "po") -> PullRequest:
    return PullRequest(8, head_ref or branch(repo), "develop", "open", False, head_repo=head_repo, author=author)


def _review(review_id: int, login: str, state: str, body: str, commit: str, at: str | None = None) -> Review:
    url = f"https://github.com/acme/shop/pull/8#pullrequestreview-{review_id}"
    return Review(review_id, login, state, commit, at or f"2026-11-01T10:{review_id % 60:02d}:00Z", url, body)


# gates.test.ts:982
def test_pr_reads_the_approval_from_the_pull_request_itself(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    github_origin(repo, SHOP)  # a GitHub origin served from a local bare repository
    at = head(repo)
    pr = _pr(repo)
    gh = FakeGitHub(
        prs=[pr],
        reviews_of={
            8: [
                _review(1, "eve", "APPROVED", "", at, "2026-11-01T10:00:00Z"),
                _review(2, "po", "COMMENTED", "LGTM", at, "2026-11-01T10:01:00Z"),
                _review(3, "po", "APPROVED", "", at, "2026-11-01T10:02:00Z"),
            ]
        },
    )
    v = by_pr(repo, gh).verdict
    assert v["reviewer"] == {
        "kind": "human",
        "id": "@po",
        "reference": "https://github.com/acme/shop/pull/8#pullrequestreview-3",
    }
    assert (v["reviewedCommit"], v["verdict"]) == (at, "pass")
    # a later "changes requested" by the same approver withdraws the approval
    gh.reviews_of[8] = [
        _review(3, "po", "APPROVED", "", at, "2026-11-01T10:02:00Z"),
        _review(4, "po", "CHANGES_REQUESTED", "Wait", at, "2026-11-01T10:03:00Z"),
    ]
    with pytest.raises(RefusedError, match=r"PR #8: @po requested changes"):
        by_pr(repo, gh)
    with pytest.raises(UsageError, match=r"--pr or --ref, not both"):
        by_pr(repo, gh, ref=REF)


# gates.test.ts:1090
def test_pr_refuses_another_branchs_pr_a_full_first_page_a_dismissed_or_someone_elses_approval(
    tmp_path: Path,
) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    github_origin(repo, SHOP)
    at = head(repo)
    approved = [_review(3, "po", "APPROVED", "", at)]
    # an approval on a pull request of another branch is not this change's
    gh = FakeGitHub(prs=[_pr(repo, head_ref="feature/CHG-0099-other")], reviews_of={8: approved})
    with pytest.raises(RefusedError, match=r"PR #8 is not this change's pull request"):
        by_pr(repo, gh)
    # a fork's branch of the same name is not this change's branch either
    gh.prs = [_pr(repo, head_repo="mallory/shop")]
    with pytest.raises(RefusedError, match=r"not this change's pull request"):
        by_pr(repo, gh)
    # a full first page may hide a later "changes requested": refuse rather than read part of it
    gh.prs = [_pr(repo)]
    gh.reviews_of[8] = approved + [_review(100 + i, "eve", "COMMENTED", "+1", at) for i in range(99)]
    with pytest.raises(RefusedError, match=r"100 reviews or more"):
        by_pr(repo, gh)
    # a dismissal withdraws an approval; a Comment "Approved" by someone who did not open the PR is no approval
    gh.prs = [_pr(repo, author="dev")]
    gh.reviews_of[8] = [
        _review(4, "po", "APPROVED", "", at),
        _review(5, "po", "DISMISSED", "", at),
        _review(6, "po", "COMMENTED", "Approved", at),
    ]
    with pytest.raises(RefusedError, match=r"no approving review"):
        by_pr(repo, gh)
    # another listed approver's outstanding "changes requested" stands over an approval
    gh.reviews_of[8] = [
        _review(7, "tl", "CHANGES_REQUESTED", "Not yet", at),
        _review(8, "po", "APPROVED", "", at),
    ]
    with pytest.raises(RefusedError, match=r"@tl requested changes"):
        by_pr(repo, gh)
    # the verdict given is ignored with --pr: it comes from the pull request
    gh.reviews_of[8] = approved
    by_pr(repo, gh, '{"verdict":"fail","reviewer":{"id":"@eve"}}')
    v = verdict(repo, FREEZE, GATE)
    assert (v["verdict"], v["reviewer"]["id"]) == ("pass", "@po")


# not upstream's: ADR-0004, P-05 and REQ-GOV-005 withdraw owner decision 23, so the PR author's "Approved" Comment
# review is no approval on lite either: only an APPROVED review counts, and the refusal offers no Comment path
def test_the_pr_authors_approved_comment_is_no_approval_on_lite_either(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    github_origin(repo, SHOP)
    at = head(repo)
    gh = FakeGitHub(prs=[_pr(repo)], reviews_of={8: [_review(3, "po", "COMMENTED", "Approved", at)]})
    with pytest.raises(RefusedError, match=r"no approving review by @po, @tl on PR #8$"):
        by_pr(repo, gh)
    nothing_written(repo)


# not upstream's: GitHub that cannot be read, or an origin not on GitHub, refuses --pr (fails closed)
def test_pr_refuses_when_github_cannot_be_read_or_origin_is_not_on_github(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    with pytest.raises(RefusedError, match=r"--pr needs this repository's origin on GitHub"):
        by_pr(repo, FakeGitHub())
    github_origin(repo, SHOP)
    with pytest.raises(RefusedError, match=r"cannot read PR #8's reviews: HTTP 502"):
        by_pr(repo, FakeGitHub(prs=[_pr(repo)], unreadable=True))
    nothing_written(repo)


# gates.test.ts:1281
def test_an_approver_the_change_adds_to_its_own_plan_and_squad_file_is_not_an_approver(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    squad = ".harness/squads/default.yaml"
    text = read(repo, squad)
    assert 'productOwners: ["@po"]' in text
    put(repo, squad, text.replace('productOwners: ["@po"]', 'productOwners: ["@po", "@eve"]'))

    def eve(p: Any) -> None:
        for n in p["nodes"]:
            if n["id"] == FREEZE:
                n["approvers"] = [*n["approvers"], "@eve"]

    git(repo, "add", "-A")
    replan(repo, eve)
    with pytest.raises(RefusedError, match=r"@eve is not an approver of N04-spec-freeze"):
        approve(repo, "@eve")


# --- gates.test.ts: human approvals are bound to their gate node (DEV-099) -----------------------------------------


# gates.test.ts:1372
def test_refuses_a_review_of_a_commit_at_which_the_gate_was_not_yet_waiting(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    early = head(repo)  # phases 0 to 2 still pending here
    before_plan = git(repo, "rev-list", "--max-parents=0", "HEAD")
    through_spec(repo)
    with pytest.raises(
        RefusedError,
        match=r"at the reviewed commit [0-9a-f]{7}, N04-spec-freeze was not yet waiting \(N0[1-3]-[a-z-]+"
        r"(, N0[1-3]-[a-z-]+)* not complete\): ask for a new review of the current head",
    ):
        approve(repo, commit=early)
    # a commit before the plan existed: the gate did not exist
    with pytest.raises(RefusedError, match=r"has no readable \.harness/changes/CHG-0001/plan\.json"):
        approve(repo, commit=before_plan)
    nothing_written(repo)
    approve(repo)


# gates.test.ts:1393
def test_a_reviewed_commit_whose_plan_is_not_json_or_a_node_missing_there_does_not_count(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    good = read(repo, PLAN)
    put(repo, PLAN, "{ not json")
    broken = commit_all(repo, "chore: a broken plan (fixture)")
    p = json.loads(good)
    p["nodes"] = [n for n in p["nodes"] if n["id"] != FREEZE]
    put(repo, PLAN, json.dumps(p, indent=2))
    without = commit_all(repo, "chore: no freeze node (fixture)")
    put(repo, PLAN, good)
    commit_all(repo, "chore: the plan back (fixture)")
    with pytest.raises(RefusedError, match=r"plan\.json at [0-9a-f]{7} is not JSON"):
        approve(repo, commit=broken)
    with pytest.raises(RefusedError, match=r"N04-spec-freeze did not exist at the reviewed commit [0-9a-f]{7}"):
        approve(repo, commit=without)


def verify_failures(repo: Path, gate: str | None = GATE) -> list[str]:
    """gate verify's failures (upstream's `gate verify --gate spec-freeze-approval --json`)."""
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate=gate)


def matching(pattern: str, failures: list[str]) -> list[str]:
    return [f for f in failures if re.search(pattern, f)]


# gates.test.ts:1415
def test_gate_verify_and_plan_complete_refuse_an_approval_that_predates_its_gate_or_that_another_node_cites(
    tmp_path: Path,
) -> None:
    repo = drafted(tmp_path)
    early = head(repo)
    through_spec(repo)
    put(repo, FILE, json.dumps(approval(early)))
    commit_all(repo, "chore: an approval of an earlier commit (fixture)")
    failures = verify_failures(repo)
    assert matching(r"N04-spec-freeze\.spec-freeze-approval: at the reviewed commit .* not yet waiting", failures), (
        failures
    )
    with pytest.raises(RefusedError, match=r"spec-freeze-approval: at the reviewed commit .* not yet waiting"):
        complete(repo, FREEZE, catalogue=CATALOGUE)
    # the same review cited by another node's verdict (here in its history) counts for that node only
    put(repo, FILE, json.dumps(approval(head(repo))))
    history = f"{CHG}/verdicts/history/N03-spec.critic-verdict.attempt-1.json"
    put(repo, history, json.dumps(approval(early, node="N03-spec", gate="critic-verdict")))
    commit_all(repo, "chore: the review cited twice (fixture)")
    twice = verify_failures(repo)
    assert matching(
        r"the approval https://github\.com/o/r/pull/1#pullrequestreview-1 is already recorded for N03-spec: "
        r"one approval satisfies one gate node",
        twice,
    ), twice
    with pytest.raises(RefusedError, match="already recorded for N03-spec"):
        complete(repo, FREEZE, catalogue=CATALOGUE)


# gates.test.ts:1475. Its Jira line is approval_key's here (gate-binding.test.ts): the verdict rules refuse a Jira
# reference until M13, so gate verify never reaches the binding rule with one.
def test_one_approval_one_gate_the_same_review_written_another_way_is_still_the_same(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    at = head(repo)
    history = f"{CHG}/verdicts/history/N03-spec.critic-verdict.attempt-1.json"

    def cited(ref: str) -> str:
        return json.dumps(approval(at, ref, node="N03-spec", gate="critic-verdict"))

    put(repo, history, cited(REF))
    commit_all(repo, "chore: a review cited by another node (fixture)")
    # gate record: another case for owner and repository, a padded PR number and review ID
    with pytest.raises(RefusedError, match=r"is already recorded for N03-spec: one approval satisfies one gate node"):
        approve(repo, ref="https://github.com/O/R/pull/01#pullrequestreview-01")
    # gate verify: an Actions run the same way
    put(repo, history, cited("https://github.com/O/r/actions/runs/042"))
    put(repo, FILE, json.dumps(approval(head(repo), "https://github.com/o/r/actions/runs/42")))
    commit_all(repo, "chore: the same approval, written another way (fixture)")
    failures = verify_failures(repo)
    assert matching(r"N04-spec-freeze\.spec-freeze-approval: .* is already recorded for N03-spec", failures), failures


# gates.test.ts:1515
def test_refuses_while_a_verdict_of_the_change_cannot_be_read(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    put(repo, f"{CHG}/verdicts/history/N03-spec.critic-verdict.attempt-1.json", "{")
    commit_all(repo, "chore: a broken verdict (fixture)")
    with pytest.raises(RefusedError, match=r"history/N03-spec\.critic-verdict\.attempt-1\.json cannot be read"):
        approve(repo)


# gates.test.ts:1526
def test_gate_verify_reports_an_unreadable_history_verdict_once_with_or_without_human_verdicts(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    broken = f"{CHG}/verdicts/history/N03-spec.critic-verdict.attempt-1.json"
    put(repo, broken, "{")
    commit_all(repo, "chore: a broken history verdict (fixture)")

    def unreadable() -> list[str]:
        return [f for f in verify_failures(repo, None) if "attempt-1.json" in f]

    assert unreadable() == [f"{broken}: cannot be read (DEV-099)"]
    with pytest.raises(RefusedError):
        approve(repo)
    put(repo, FILE, json.dumps(approval(head(repo))))
    commit_all(repo, "chore: a human verdict (fixture)")
    assert len(unreadable()) == 1, unreadable()


# gates.test.ts:1550
def test_gate_verify_refuses_an_approval_of_a_commit_not_in_this_branch_whatever_its_plan_says(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    mine = branch(repo)
    git(repo, "switch", "-q", "-c", "side")
    put(repo, "side.txt", "a side commit\n")
    side = commit_all(repo, "chore: a side commit (fixture)")
    git(repo, "switch", "-q", mine)
    put(repo, FILE, json.dumps(approval(side)))
    commit_all(repo, "chore: an approval of a side commit (fixture)")
    failures = verify_failures(repo)
    assert matching(
        r"N04-spec-freeze\.spec-freeze-approval: the reviewed commit [0-9a-f]{7} is not in this branch", failures
    ), failures


# gates.test.ts:1575
def test_gate_verify_refuses_an_approval_whose_reviewed_commit_is_abbreviated_or_missing(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    put(repo, FILE, json.dumps(approval(git(repo, "rev-parse", "--short=7", "HEAD"))))
    commit_all(repo, "chore: an approval naming an abbreviated commit (fixture)")
    failures = verify_failures(repo)
    assert matching(r"the approval names no reviewed commit \(a 40-hex commit id\)", failures), failures
    bare = approval("0" * 40)
    del bare["reviewedCommit"]
    put(repo, FILE, json.dumps(bare))
    commit_all(repo, "chore: an approval naming no commit (fixture)")
    failures = verify_failures(repo)
    assert matching(r"the approval names no reviewed commit", failures), failures


# not upstream's: a verdict folder reached through a link is never read through (CLAUDE.md rules 19, 21)
def test_a_linked_verdict_folder_cannot_be_read(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (repo / f"{CHG}/verdicts").mkdir(parents=True, exist_ok=True)
    (repo / f"{CHG}/verdicts/history").symlink_to(elsewhere)
    with pytest.raises(
        RefusedError, match=r"verdicts/history cannot be read: one approval, one gate cannot be checked"
    ):
        approve(repo)


# not upstream's (CLAUDE.md rule 21): a history that is there but cannot be listed is not read as empty
def test_a_verdict_history_that_is_not_a_folder_cannot_be_read(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    put(repo, f"{CHG}/verdicts/history", "not a folder\n")
    with pytest.raises(
        RefusedError, match=r"verdicts/history cannot be read: one approval, one gate cannot be checked"
    ):
        approve(repo)


# not upstream's (CLAUDE.md rule 21): gate verify reports a history folder it cannot read, as gate record refuses it
def test_gate_verify_reports_a_verdict_history_it_cannot_read(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    put(repo, f"{CHG}/verdicts/history", "not a folder\n")
    commit_all(repo, "chore: a history that is a file (fixture)")
    assert f"{CHG}/verdicts/history: cannot be read (DEV-099)" in verify_failures(repo, None)


# not upstream's (CLAUDE.md rules 19, 21): a verdicts folder gate verify cannot read is reported, never read as empty
# or through a link (upstream's readdir throws on a file and follows a link)
def test_gate_verify_reports_a_verdicts_folder_it_cannot_read(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    put(repo, f"{CHG}/verdicts", "not a folder\n")
    assert f"{CHG}/verdicts: cannot be read (DEV-099)" in verify_failures(repo, None)
    (repo / f"{CHG}/verdicts").unlink()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / f"{FREEZE}.{GATE}.json").write_text(json.dumps(approval(head(repo))))
    (repo / f"{CHG}/verdicts").symlink_to(elsewhere)
    found = verify_failures(repo, None)
    assert f"{CHG}/verdicts: cannot be read (DEV-099)" in found, found
    assert not [f for f in found if f.startswith(f"{FREEZE}.{GATE}")], found


# --- gates-rereview.test.ts, gates-review.test.ts, plan-dag.test.ts ------------------------------------------------


# gates-rereview.test.ts:150
def test_human_needs_reviewed_commit_in_this_branch(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    with pytest.raises(UsageError, match=r"the commit the approver reviewed"):
        approve(repo, commit=None)
    with pytest.raises(RefusedError, match=r"is not in this branch"):
        approve(repo, commit="0" * 40)


# gates-rereview.test.ts:201 (gate record's half; plan create's is test_plan_create.py's)
def test_the_requester_is_a_github_login_compared_case_insensitively(tmp_path: Path) -> None:
    repo = drafted(tmp_path, profile="regulated", requester="PO")
    assert json.loads(read(repo, f"{CHG}/feature.json"))["requestedBy"] == "@PO"
    with pytest.raises(RefusedError, match=r"(?i)requester @po cannot approve"):
        approve(repo)


# gates-review.test.ts:205
def test_ref_must_be_an_https_url(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    with pytest.raises(UsageError):
        approve(repo, ref="x")


# plan-dag.test.ts:517 (an approval by PR without --human)
def test_an_approval_read_from_a_pr_is_a_persons_pr_needs_human(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    with pytest.raises(UsageError, match=r"--pr reads a person's approval: add --human"):
        record(repo, FREEZE, GATE, "", pr=7)


# --- regulated.test.ts: approvals read from GitHub (REQ-GOV-002) ----------------------------------------------------


def _ref7(review_id: int) -> str:
    return f"https://github.com/acme/shop/pull/7#pullrequestreview-{review_id}"


def _line(review_id: int, login: str, commit: str, state: str = "APPROVED") -> Review:
    return Review(review_id, login, state, commit, "", _ref7(review_id))


@pytest.fixture
def regulated(tmp_path: Path) -> Path:
    """A regulated change through phase 2 whose origin is acme/shop on GitHub (upstream's `regulatedChange`)."""
    repo = drafted(tmp_path, profile="regulated")
    github_origin(repo, SHOP)
    through_spec(repo)
    return repo


def shop(repo: Path, *reviews: Review, pr: PullRequest | None = None, **over: Any) -> FakeGitHub:
    """GitHub whose PR #7 is the change's own (unless `pr` says otherwise), with `reviews`."""
    seven = pr or PullRequest(7, branch(repo), "develop", "open", False, head_repo="acme/shop")
    return FakeGitHub(prs=[seven], reviews_of={seven.number: list(reviews)}, **over)


def approve7(repo: Path, github: FakeGitHub, review_id: int = 101, **over: Any) -> Any:
    return approve(repo, "@tl", ref=_ref7(review_id), github=github, **over)


def spec_failures(repo: Path, github: FakeGitHub) -> list[str]:
    """gate verify --gate spec-freeze-approval's failures of the freeze node (upstream's `spec()`)."""
    failures = gate_verify(repo, None, catalogue=CATALOGUE, github=github, gate=GATE)
    return [f for f in failures if f.startswith(FREEZE)]


# regulated.test.ts:207
def test_refuses_the_requesters_own_approval_even_though_github_shows_their_approving_review(tmp_path: Path) -> None:
    repo = drafted(tmp_path, profile="regulated", requester="po")
    github_origin(repo, SHOP)
    through_spec(repo)
    with pytest.raises(RefusedError, match=r"the requester @po cannot approve in the regulated profile"):
        approve(repo, "@po", ref=_ref7(101), github=shop(repo, _line(101, "po", head(repo))))


# regulated.test.ts:215 (gate record's and gate verify's halves; the freeze half comes with the freeze port)
def test_accepts_a_named_approver_whose_approving_review_github_shows(regulated: Path) -> None:
    gh = shop(regulated, _line(101, "TL", head(regulated)))  # logins compare case-insensitively
    approve7(regulated, gh)
    assert verdict(regulated, FREEZE, GATE)["reviewer"] == {"kind": "human", "id": "@tl", "reference": _ref7(101)}
    assert spec_failures(regulated, gh) == []


# regulated.test.ts:232
def test_reads_the_approvers_identity_from_github_forged_unapproved_stale_or_foreign_reviews_refused(
    regulated: Path,
) -> None:
    at = head(regulated)

    class NoReviews(FakeGitHub):
        def reviews(self, root: Path, number: int) -> list[Review]:
            raise RuntimeError("HTTP 502: Bad Gateway")

    seven = PullRequest(7, branch(regulated), "develop", "open", False, head_repo="acme/shop")
    for gh, review_id, message in (
        # the verdict names @tl, but the review is @dev's (the requester's)
        (shop(regulated, _line(101, "dev", at)), 101, r"the review .*pullrequestreview-101 is by @dev, not @tl"),
        (shop(regulated, _line(102, "tl", at, "COMMENTED")), 102, r"is COMMENTED, not an approval"),
        (shop(regulated, _line(103, "tl", at, "DISMISSED")), 103, r"is DISMISSED, not an approval"),
        (shop(regulated, _line(104, "tl", "0" * 40)), 104, r"covers 0000000, not the recorded reviewed commit"),
        # GitHub does not answer: nothing is trusted (fail closed)
        (NoReviews(prs=[seven]), 105, r"cannot read the reviews of PR #7 on GitHub"),
    ):
        with pytest.raises(RefusedError, match=message):
            approve7(regulated, gh, review_id)
    with pytest.raises(RefusedError, match=r"evil/fork, not this repository \(acme/shop\)"):
        approve(
            regulated,
            "@tl",
            ref="https://github.com/evil/fork/pull/7#pullrequestreview-101",
            github=shop(regulated, _line(101, "tl", at)),
        )
    nothing_written(regulated)


# regulated.test.ts:296
def test_an_environment_approval_on_an_actions_run_is_read_from_github_as_well(regulated: Path) -> None:
    run = WorkflowRun(head(regulated), branch(regulated), ".github/workflows/harness-run.yml", "acme/shop", ("tl",))
    approve(regulated, "@tl", ref="https://github.com/acme/shop/actions/runs/555", github=FakeGitHub(runs={"555": run}))
    assert verdict(regulated, FREEZE, GATE)["reviewer"]["reference"].endswith("/actions/runs/555")
    rejected = FakeGitHub(runs={"555": WorkflowRun(run.head_sha, run.head_branch, run.path, run.head_repo, ())})
    assert any(re.search(r"no approval by @tl on .*actions/runs/555", f) for f in spec_failures(regulated, rejected))


# regulated.test.ts:271, 285 (gate record's step, 271's gate verify re-read; 285's freeze re-read: the freeze port)
def test_a_recorded_approval_is_read_again_from_github(regulated: Path) -> None:
    at = head(regulated)
    approve7(regulated, shop(regulated, _line(101, "tl", at)))
    assert any(
        re.search(r"^N04-spec-freeze\.spec-freeze-approval: the review .* is DISMISSED, not an approval", f)
        for f in spec_failures(regulated, shop(regulated, _line(101, "tl", at, "DISMISSED")))
    )
    spec = verdict(regulated, FREEZE, GATE)
    dismissed = approval_problems(
        regulated, shop(regulated, _line(101, "tl", at, "DISMISSED")), spec, branch(regulated), "develop"
    )
    assert any(re.search(r"the review .* is DISMISSED, not an approval", p) for p in dismissed), dismissed
    other = approval_problems(regulated, shop(regulated, _line(101, "rel", at)), spec, branch(regulated), "develop")
    assert any("is by @rel, not @tl" in p for p in other), other


# not upstream's: an abbreviated reviewed commit, and a plan at it too large to read, do not count (DEV-099)
def test_an_abbreviated_reviewed_commit_or_an_oversized_plan_at_it_does_not_count(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    through_spec(repo)
    with pytest.raises(RefusedError, match=r"the approval names no reviewed commit \(a 40-hex commit id\)"):
        approve(repo, commit=head(repo)[:7])
    good = read(repo, PLAN)
    put(repo, PLAN, " " * (2 * 1024 * 1024 + 1))
    big = commit_all(repo, "chore: an oversized plan (fixture)")
    put(repo, PLAN, good)
    commit_all(repo, "chore: the plan back (fixture)")
    with pytest.raises(RefusedError, match=r"[0-9a-f]{7} has no readable \.harness/changes/CHG-0001/plan\.json"):
        approve(repo, commit=big)


# not upstream's (stricter than its attest.ts): a review counts on the change's own PR, into the change's base too
def test_regulated_a_review_on_a_pr_into_another_base_is_refused(regulated: Path) -> None:
    into_main = PullRequest(7, branch(regulated), "main", "open", False, head_repo="acme/shop")
    with pytest.raises(RefusedError, match=r"PR #7 is into main, not the change's base develop"):
        approve7(regulated, shop(regulated, _line(101, "tl", head(regulated)), pr=into_main))
    nothing_written(regulated)


# not upstream's (stricter than its attest.ts): as a PR's author never approves it, a run's actor never approves it
def test_regulated_the_runs_actor_never_approves_it(regulated: Path) -> None:
    ref = "https://github.com/acme/shop/actions/runs/555"
    run = WorkflowRun(
        head(regulated), branch(regulated), ".github/workflows/harness-run.yml", "acme/shop", ("tl",), actor="TL"
    )
    with pytest.raises(RefusedError, match=r"@tl triggered the run .*runs/555: the run's actor never approves it"):
        approve(regulated, "@tl", ref=ref, github=FakeGitHub(runs={"555": run}))
    nothing_written(regulated)


# regulated.test.ts:1043
def test_a_review_of_the_same_commit_on_another_pr_or_a_forks_is_refused_a_run_of_another_branch_too(
    regulated: Path,
) -> None:
    at = head(regulated)
    for pr, other, message in (
        (
            8,
            PullRequest(8, "feature/CHG-0099-other", "develop", "open", False, head_repo="acme/shop"),
            r"PR #8 is from feature/CHG-0099-other, not the change's branch",
        ),
        (
            9,
            PullRequest(9, branch(regulated), "develop", "open", False, head_repo="mallory/shop"),
            r"PR #9 is from mallory/shop, not this repository",
        ),
    ):
        gh = shop(regulated, Review(301, "tl", "APPROVED", at, "", ""), pr=other)
        with pytest.raises(RefusedError, match=message):
            approve(regulated, "@tl", ref=f"https://github.com/acme/shop/pull/{pr}#pullrequestreview-301", github=gh)
    run = WorkflowRun(at, "main", ".github/workflows/harness-run.yml", "acme/shop", ("tl",))
    with pytest.raises(RefusedError, match=r"the run .*runs/556 is of main, not the change's branch"):
        approve(
            regulated, "@tl", ref="https://github.com/acme/shop/actions/runs/556", github=FakeGitHub(runs={"556": run})
        )


# regulated.test.ts:1152
def test_a_later_changes_requested_withdraws_an_approval_a_later_approved_of_the_same_commit_keeps_it(
    regulated: Path,
) -> None:
    at = head(regulated)
    gh = shop(
        regulated, _line(101, "tl", at), _line(102, "tl", at, "COMMENTED"), _line(103, "tl", at, "CHANGES_REQUESTED")
    )
    with pytest.raises(RefusedError, match=r"@tl's latest review on PR #7 is CHANGES_REQUESTED.*withdrawn"):
        approve7(regulated, gh)
    gh = shop(regulated, _line(101, "tl", at), _line(103, "tl", at, "CHANGES_REQUESTED"), _line(104, "tl", at))
    approve7(regulated, gh)
    with pytest.raises(RefusedError, match=r"pullrequestreview-101 is not a review of PR #7"):
        approve7(regulated, shop(regulated, _line(102, "po", at)))


# regulated.test.ts:1179 (gate record's half, and gate verify's: spec_failures, with approval_problems for each history)
def test_sequential_gates_one_approver_a_later_approval_of_a_descendant_keeps_the_earlier_of_another_withdraws(
    regulated: Path,
) -> None:
    c1 = head(regulated)
    approve7(regulated, shop(regulated, _line(101, "tl", c1)))

    def second_gate(p: Any) -> None:
        next(n for n in p["nodes"] if n["id"] == FREEZE)["status"] = "complete"
        p["nodes"].append(
            {
                "id": "N05-pr-approval",
                "kind": "human-gate",
                "phase": "7",
                "description": "A tech lead approves the change PR (fixture).",
                "approvers": ["@tl"],
                "inputs": [],
                "outputs": [],
                "dependsOn": [FREEZE],
                "gates": ["pr-approval"],
                "status": "pending",
            }
        )

    git(regulated, "add", "-A")
    replan(regulated, second_gate)
    c2 = head(regulated)
    gh = shop(regulated, _line(101, "tl", c1), _line(102, "tl", c2), compares={(c1, c2): "ahead"})
    approve(regulated, "@tl", ref=_ref7(102), github=gh, node="N05-pr-approval", gate="pr-approval")
    spec = verdict(regulated, FREEZE, GATE)

    def problems(*reviews: Review, **compares: str) -> list[str]:
        pairs = {(c1, k.removeprefix("to_")): s for k, s in compares.items()}
        return approval_problems(
            regulated, shop(regulated, *reviews, compares=pairs), spec, branch(regulated), "develop"
        )

    # the spec approval at c1 still stands: c2 contains it
    assert approval_problems(regulated, gh, spec, branch(regulated), "develop") == []
    assert spec_failures(regulated, gh) == []
    # an approval of a commit that does not contain c1 withdraws it
    tree = git(regulated, "rev-parse", "HEAD^{tree}")
    other = git(regulated, *IDENTITY, "commit-tree", tree, "-p", f"{c1}^", "-m", "elsewhere (fixture)")
    withdrawn = problems(_line(101, "tl", c1), _line(102, "tl", c2), _line(103, "tl", other), **{f"to_{c2}": "ahead"})
    assert any(
        re.search(r"@tl's latest review on PR #7 is APPROVED \(review 103\): the approval .*-101 was withdrawn", p)
        for p in withdrawn
    ), withdrawn
    reviews = (_line(101, "tl", c1), _line(102, "tl", c2), _line(103, "tl", other))
    assert any(
        "(review 103)" in f and "withdrawn" in f
        for f in spec_failures(regulated, shop(regulated, *reviews, compares={(c1, c2): "ahead"}))
    )
    # a later approval of a commit this clone does not have counts when GitHub says it contains c1
    gone = "ab" * 20
    assert problems(_line(101, "tl", c1), _line(104, "tl", gone), **{f"to_{gone}": "ahead"}) == []
    # an approval of c1's parent withdraws it
    parent = git(regulated, "rev-parse", f"{c1}^")
    behind = problems(_line(101, "tl", c1), _line(105, "tl", parent), **{f"to_{parent}": "behind"})
    assert any(re.search(r"\(review 105\).*withdrawn", p) for p in behind), behind
    # GitHub's compare not answering, or a later approval naming no commit, withdraws it, and says why
    failing = shop(regulated, _line(101, "tl", c1), _line(108, "tl", c2), unreadable_compare=True)
    assert any(
        re.search(
            r"review 108\).*was withdrawn \(GitHub's compare of review 108's commit could not be read: .*HTTP 502", p
        )
        for p in approval_problems(regulated, failing, spec, branch(regulated), "develop")
    )
    nameless = problems(_line(101, "tl", c1), Review(109, "tl", "APPROVED", "", "", ""))
    assert any(re.search(r"review 109\).*was withdrawn \(review 109 names no commit\)", p) for p in nameless)
    # the latest decisive review decides: a CHANGES_REQUESTED followed by an approval of a commit containing c1
    later = problems(
        _line(101, "tl", c1), _line(106, "tl", c1, "CHANGES_REQUESTED"), _line(107, "tl", c2), **{f"to_{c2}": "ahead"}
    )
    assert later == []


# regulated.test.ts:1278
def test_the_prs_author_never_approves_it_and_githubs_odd_answers_are_problems(regulated: Path) -> None:
    at = head(regulated)
    own = PullRequest(7, branch(regulated), "develop", "open", False, head_repo="acme/shop", author="TL")
    with pytest.raises(RefusedError, match=r"@tl authored PR #7"):
        approve7(regulated, shop(regulated, _line(101, "tl", at), pr=own))
    deleted = PullRequest(7, "", "", "open", False)
    with pytest.raises(RefusedError, match=r"PR #7 is from a deleted repository"):
        approve7(regulated, shop(regulated, _line(101, "tl", at), pr=deleted))
    with pytest.raises(RefusedError, match=r"is not a review of PR #7"):
        approve7(regulated, shop(regulated))


# regulated.test.ts:1312
def test_an_environment_approval_counts_only_on_a_run_of_the_harness_workflow_in_this_repository(
    regulated: Path,
) -> None:
    at, mine = head(regulated), branch(regulated)
    ref = "https://github.com/acme/shop/actions/runs/557"
    for runs, message in (
        (
            {"557": WorkflowRun(at, mine, ".github/workflows/harness-run.yml", "mallory/shop", ("tl",))},
            r"runs/557 ran mallory/shop's code, not this repository's",
        ),
        (
            {"557": WorkflowRun(at, mine, ".github/workflows/other.yml", "acme/shop", ("tl",))},
            r"runs/557 is a run of \.github/workflows/other\.yml, not a harness workflow",
        ),
        ({}, r"cannot read the run .*runs/557"),
    ):
        with pytest.raises(RefusedError, match=message):
            approve(regulated, "@tl", ref=ref, github=FakeGitHub(runs=runs))
    good = WorkflowRun(at, mine, ".github/workflows/harness-run.yml", "acme/shop", ("tl",))
    approve(regulated, "@tl", ref=ref, github=FakeGitHub(runs={"557": good}))


# regulated.test.ts:1713
def test_the_latest_decisive_review_is_taken_by_review_id_whatever_order_github_lists_them_in(regulated: Path) -> None:
    at = head(regulated)
    with pytest.raises(RefusedError, match=r"latest review on PR #7 is CHANGES_REQUESTED \(review 205\)"):
        approve7(regulated, shop(regulated, _line(205, "tl", at, "CHANGES_REQUESTED"), _line(101, "tl", at)))
    approve7(
        regulated,
        shop(regulated, _line(210, "tl", at), _line(101, "tl", at), _line(205, "tl", at, "CHANGES_REQUESTED")),
    )


# not upstream's: the regulated profile reads approvals from GitHub, so a reference to another repository refuses
def test_regulated_an_approval_on_another_repository_is_refused(regulated: Path) -> None:
    with pytest.raises(RefusedError, match=r"the approval is on o/r, not this repository \(acme/shop\)"):
        approve(regulated, "@tl", ref=REF, github=FakeGitHub())


# --- m13-edges.test.ts ----------------------------------------------------------------------------------------------


# m13-edges.test.ts:52
def test_an_origin_that_is_not_github_and_an_actions_run_github_cannot_show_or_that_ran_another_commit(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    work = "feature/CHG-0001-x"

    def v(reference: str) -> dict[str, Any]:
        return approval("a" * 40, reference, reviewer={"kind": "human", "id": "@tl", "reference": reference})

    run1 = "https://github.com/o/r/actions/runs/1"
    review2 = "https://github.com/o/r/pull/1#pullrequestreview-2"
    one = approval_problems(repo, FakeGitHub(), v(run1), work, "develop")
    assert len(one) == 1 and "origin is not a GitHub repository" in one[0]
    git(repo, "remote", "add", "origin", "https://github.com/o/r.git")
    neither = approval_problems(repo, FakeGitHub(), v("https://example.com/x"), work, "develop")
    assert len(neither) == 1 and "neither a pull-request review nor an Actions run" in neither[0]
    unread = approval_problems(repo, FakeGitHub(), v(run1), work, "develop")
    assert len(unread) == 1 and re.search(r"cannot read the run .*runs/1 on GitHub", unread[0])
    other_commit = WorkflowRun("b" * 40, work, ".github/workflows/harness-run.yml", "o/r", ())
    ran = approval_problems(repo, FakeGitHub(runs={"1": other_commit}), v(run1), work, "develop")
    assert len(ran) == 2
    assert "no approval by @tl" in ran[0]
    assert "is of bbbbbbb, not the recorded reviewed commit aaaaaaa" in ran[1]
    no_pr = approval_problems(repo, FakeGitHub(), v(review2), work, "develop")
    assert len(no_pr) == 1 and "cannot read PR #1 on GitHub" in no_pr[0]
    gone = FakeGitHub(
        prs=[PullRequest(1, work, "develop", "open", False)], reviews_of={1: [Review(2, "", "", "", "", "")]}
    )
    odd = approval_problems(repo, gone, v(review2), work, "develop")
    assert len(odd) == 4
    for problem, expected in zip(
        odd,
        (
            "PR #1 is from a deleted repository",
            "is by @nobody, not @tl",
            "is unknown, not an approval",
            "covers nothing",
        ),
        strict=True,
    ):
        assert expected in problem

    class NoReviews(FakeGitHub):
        def reviews(self, root: Path, number: int) -> list[Review]:
            raise RuntimeError("HTTP 502: the reviews could not be read")

    unreadable = approval_problems(
        repo,
        NoReviews(prs=[PullRequest(1, work, "develop", "open", False, head_repo="o/r")]),
        v(review2),
        work,
        "develop",
    )
    assert len(unreadable) == 1 and "cannot read the reviews of PR #1 on GitHub" in unreadable[0]
    bare = WorkflowRun("", work, "", "", ())
    empty = approval_problems(repo, FakeGitHub(runs={"1": bare}), v(run1), work, "develop")
    for expected in (
        "no approval by @tl",
        "ran a deleted repository's code",
        "is a run of an unknown workflow",
        "is of nothing, not the recorded reviewed commit",
    ):
        assert any(expected in p for p in empty), (expected, empty)


# --- gate-binding.test.ts: approval_key -----------------------------------------------------------------------------


# gate-binding.test.ts:6
def test_one_github_review_or_run_however_its_url_is_written_is_one_key() -> None:
    review = approval_key("https://github.com/acme/pay/pull/9#pullrequestreview-17")
    assert approval_key("https://github.com/ACME/Pay/pull/09#pullrequestreview-017") == review
    assert approval_key("https://github.com/acme/pay/pull/10#pullrequestreview-17") == review
    assert approval_key("https://github.com/acme/pay/pull/9#pullrequestreview-18") != review
    assert approval_key("https://github.com/acme/other/pull/9#pullrequestreview-17") != review
    run = approval_key("https://github.com/acme/pay/actions/runs/42")
    assert approval_key("https://github.com/Acme/pay/actions/runs/0042") == run
    assert run != approval_key("https://github.com/acme/pay/pull/1#pullrequestreview-42")


# gate-binding.test.ts:19
def test_a_jira_item_by_site_key_kind_and_id() -> None:
    def t(site: str, key: str, item: str, kind: str = "focusedTransitionId") -> str:
        return approval_key(f"https://{site}/browse/{key}?{kind}={item}")

    assert t("EXAMPLE.atlassian.net", "acc-1", "005") == t("example.atlassian.net", "ACC-1", "5")
    assert t("example.atlassian.net", "ACC-1", "0a1") != t("example.atlassian.net", "ACC-1", "a1")
    assert t("example.atlassian.net", "ACC-1", "AB") != t("example.atlassian.net", "ACC-1", "ab")
    assert t("example.atlassian.net", "ACC-1", "5", "focusedCommentId") != t("example.atlassian.net", "ACC-1", "5")
    assert t("example.atlassian.net", "ACC-2", "5") != t("example.atlassian.net", "ACC-1", "5")


# gate-binding.test.ts:39
def test_surrounding_whitespace_and_an_all_zero_id_do_not_change_the_key() -> None:
    assert approval_key(" https://github.com/acme/pay/pull/9#pullrequestreview-17\n") == approval_key(
        "https://github.com/acme/pay/pull/9#pullrequestreview-17"
    )
    assert approval_key("https://github.com/acme/pay/actions/runs/000") == approval_key(
        "https://github.com/acme/pay/actions/runs/0"
    )


# gate-binding.test.ts:48
def test_anything_else_is_its_trimmed_lower_cased_text() -> None:
    assert approval_key(" https://example.com/Approval ") == "https://example.com/approval"
