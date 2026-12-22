"""merge_request on a two-level change PR no check has reported on (carried D-54; carried SH-02 §6 "Checks on the
change PR"; REQ-GOV-005, REQ-GOV-008): it asks GitHub, read-only, whether a check could ever report on a PR into the
base. A lite change whose base declares `github.checks: none` merges with none configured once approved, recorded
`none-configured`; without the setting it refuses, naming the ways out.

Ported from sdlc-harness `21adf8c` `packages/cli/test/merge-checks.test.ts` and `merge.test.ts:445`. Not carried: the
`--auto` cases (:227, :248, :312; no auto-merge, frozen REQ-GOV-005), and :325's origin off github.com (merge_request
refuses an origin not on GitHub before it reads a check). :407, the regulated profile refusing `github.checks: none`, is
the config schema's. Departure: an approving review of the head is needed in every profile. Each case names its
upstream test by line.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from github_fake import FakeGitHub
from scratch import git, put, read
from sdlc_state.checks_drift import checks_configured
from sdlc_state.github import BranchRules, Check
from test_freeze import head
from test_merge_change import PR, approved, entry, merge, merged_outside, pushed, readied, refused
from test_plan_claim import plan

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
CONFIG = ".harness/config.yaml"
NO_CI = (
    "acme/shop has no CI checks (no workflow on develop, no required status check on develop): add a workflow that "
    "runs on pull_request (as the harness's harness-gates.yml template does), or declare github.checks: none in "
    ".harness/config.yaml on develop (lite only) through a person's reviewed PR into develop, outside any change "
    "(sdlc init commits nothing, and no node of a change owns .harness/config.yaml)"
)
NOT_GREEN = "the change PR's required checks are not green: "


def declares_none(repo: Path) -> None:
    """The checkout's .harness/config.yaml declares `github.checks: none`, committed."""
    put(repo, CONFIG, f"{read(repo, CONFIG)}github:\n  owner: acme\n  enforcement: harness-fallback\n  checks: none\n")
    git(repo, "commit", "-q", "-am", "chore: this repository runs no PR checks")


def none_on_develop(repo: Path) -> None:
    """A person's reviewed PR lands `github.checks: none` on develop (merge-checks.test.ts:377's path)."""
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    git(repo, "pull", "-q", "--ff-only", "origin", "develop")
    declares_none(repo)
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", branch)


def took_develop(repo: Path, gh: FakeGitHub) -> str:
    """The change merges develop in and pushes; PR #7 at that head."""
    git(repo, "merge", "-q", "--no-edit", "develop")
    return pushed(repo, gh)


def declared(change: Callable[..., Path], *, open_: bool = False) -> tuple[Path, FakeGitHub, str]:
    """`readied` on a base that declares `github.checks: none`, taken into the change; no check has reported."""
    repo, gh, _ = readied(change, open_=open_)
    none_on_develop(repo)
    tip = took_develop(repo, gh)
    gh.checks_of[PR] = []
    return repo, gh, tip


# merge-checks.test.ts:148: GitHub shows no workflow and no required check, so none ever reports: the ways out
def test_no_workflow_and_no_required_check_refuses_with_the_ways_out(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    why = refused(repo, gh)
    assert NO_CI in why
    assert "no check has reported yet" not in why
    assert gh.merges == []


# merge-checks.test.ts:167: with github.checks: none (lite) it merges once approved, and the record says so
def test_github_checks_none_merges_once_approved_and_records_none_configured(change: Callable[..., Path]) -> None:
    repo, gh, tip = declared(change)
    approved(gh, "tl", tip)
    r = merge(repo, gh)
    assert (r.level, r.checks) == ("change", "none-configured")
    assert gh.merges == [PR]
    assert (entry(repo)["status"], entry(repo)["checks"]) == ("merged", "none-configured")


# merge-checks.test.ts:180: github.checks: none still waits for a check that reports, and for one GitHub shows
# configured
def test_github_checks_none_still_waits_for_a_reported_or_configured_check(change: Callable[..., Path]) -> None:
    repo, gh, tip = declared(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = [Check("ci/e2e", "pending")]
    assert "ci/e2e pending" in refused(repo, gh)
    gh.checks_of[PR] = [Check("t", "failed")]
    assert "t failed" in refused(repo, gh)
    gh.checks_of[PR] = []
    gh.workflows_of["develop"] = ["ci.yml"]
    assert (
        f"{NOT_GREEN}no check has reported yet (github.checks: none, but GitHub shows 1 workflow on develop: any "
        "workflow file on develop counts)"
    ) in refused(repo, gh)
    assert gh.merges == []


# merge-checks.test.ts:203 and merge.test.ts:445: configured but not reported is pending, and so is a GitHub it cannot
# read (fails closed)
@pytest.mark.parametrize(
    ("github", "why"),
    [
        ({"workflows_of": {"develop": ["a.yml", "b.yaml", "README.md"]}}, "(2 workflows on develop)"),
        (
            {"rules_of": {"develop": BranchRules(True, True, ("sdlc gate verify",), 0)}},
            "(required status check sdlc gate verify on develop)",
        ),
        (
            {"unreadable_rules": "Resource not accessible by integration (HTTP 403)"},
            "(cannot read develop's protection (Resource not accessible by integration (HTTP 403)))",
        ),
    ],
)
def test_checks_configured_but_not_reported_stay_pending(
    change: Callable[..., Path], github: dict[str, object], why: str
) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    for k, v in github.items():
        setattr(gh, k, v)
    out = refused(repo, gh)
    assert f"{NOT_GREEN}no check has reported yet {why}; run merge_request again once they pass (no auto-merge)" in out
    assert gh.merges == []


# merge-checks.test.ts:267: no check configured is refused before the completion mark is written
def test_no_checks_configured_is_refused_before_the_mark(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change, open_=True)
    gh.checks_of[PR] = []
    assert NO_CI in refused(repo, gh)
    assert head(repo) == tip
    assert plan(repo)["status"] == "active"


# merge-checks.test.ts:277 (its lite half is test_merge_change's mark case): under github.checks: none the mark's
# refusal says there is nothing to wait for but the approval
def test_the_marks_refusal_under_github_checks_none_names_only_the_approval(change: Callable[..., Path]) -> None:
    repo, gh, _ = declared(change, open_=True)
    why = refused(repo, gh)
    marked = head(repo)[:12]
    assert (
        f"marked CHG-0001 complete in {marked} and pushed it; run merge_request again once a listed approver's "
        f"approving review of {marked} covers that commit (an approval of an earlier commit does not): PR #7 has no "
        "checks to wait for (github.checks: none)"
    ) in why


# merge-checks.test.ts:298: a workflow the change itself adds counts as configured, whatever GitHub shows on the base
def test_a_workflow_the_change_adds_counts_as_configured(change: Callable[..., Path]) -> None:
    repo, gh, _ = declared(change)
    put(repo, ".github/workflows/ci.yml", "on: pull_request\njobs: {}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ci: the first workflow")
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    assert f"{NOT_GREEN}no check has reported yet (1 workflow in this change)" in refused(repo, gh)
    assert gh.merges == []


# merge-checks.test.ts:354: github.checks is governance, set on the base only: a change that declares it fails gate
# verify, so merge_request refuses
def test_a_change_that_declares_github_checks_none_on_its_own_branch_is_refused(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    declares_none(repo)
    tip = pushed(repo, gh)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    why = refused(repo, gh)
    assert "changes github.checks from develop" in why
    # DEV-292: where the setting changes, and how
    assert (
        "these settings change only on develop, through a person's reviewed PR into develop, outside any change;"
    ) in why
    assert gh.merges == []


# merge-checks.test.ts:377: a change in flight when a person lands github.checks: none on develop takes it by merging
# develop in, then merges
def test_a_change_in_flight_takes_github_checks_none_from_develop_then_merges(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    none_on_develop(repo)
    gh.checks_of[PR] = []
    approved(gh, "tl", tip)
    before = refused(repo, gh)
    assert "github.checks" in before
    assert gh.merges == []
    tip = took_develop(repo, gh)
    approved(gh, "tl", tip)
    assert merge(repo, gh).checks == "none-configured"
    assert gh.merges == [PR]


# checks-drift.ts `checksConfigured`: a base GitHub says is not there is a read that failed, not "none"; one read that
# shows a check is enough
def test_checks_configured_tells_configured_none_and_unknown_apart(change: Callable[..., Path]) -> None:
    repo, gh, _ = readied(change)
    assert checks_configured(repo, gh, "develop").state == "none"
    gh.rules_of["develop"] = BranchRules(False, False, (), 0)
    gone = checks_configured(repo, gh, "develop")
    assert (gone.state, gone.why) == ("unknown", "GitHub says develop is not there")
    gh.unreadable_workflows = "Bad Gateway (HTTP 502)"
    gh.rules_of["develop"] = BranchRules(True, True, ("ci",), 0)
    assert checks_configured(repo, gh, "develop").state == "configured"
    gh.rules_of.clear()
    found = checks_configured(repo, gh, "develop")
    assert (found.state, found.why) == ("unknown", "cannot read the workflows on develop (Bad Gateway (HTTP 502))")
    assert checks_configured(repo, gh, "-x").state == "unknown"


# a merge found made, with merge_request's record: no check reported is worked out again from GitHub, never from the
# record, so a declared base records none-configured and one that declares nothing is never recorded
def test_a_recovered_merge_with_no_check_reported_is_worked_out_again_from_github(change: Callable[..., Path]) -> None:
    repo, gh, tip = declared(change)
    approved(gh, "tl", tip)
    merged_outside(repo, gh, tip)
    r = merge(repo, gh)
    assert (r.already, r.checks) == (False, "none-configured")
    assert entry(repo)["checks"] == "none-configured"


def test_a_recovered_merge_no_check_could_report_on_is_never_recorded(change: Callable[..., Path]) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    merged_outside(repo, gh, tip)
    why = refused(repo, gh)
    assert "PR #7 was merged outside merge_request" in why
    assert "acme/shop has no CI checks" in why
    assert entry(repo)["status"] != "merged"


# merge.ts `workflowsInChange`: a diff it cannot read keeps the PR pending (fails closed)
def test_a_change_whose_workflows_cannot_be_read_stays_pending(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = readied(change)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    monkeypatch.setattr("sdlc_state.merge_request.workflows_in_change", lambda root, base_ref: None)
    assert f"{NOT_GREEN}no check has reported yet (cannot read the change's workflows)" in refused(repo, gh)


@pytest.fixture
def regulated_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """`change` in the regulated profile, its base recording `github.enforcement: github` (regulated needs it, D-49)."""
    from scratch import onboarded
    from sdlc_state.plan_create import PlanCreateOptions, plan_create
    from test_plan_claim import CATALOGUE

    def make(*, remote: bool = False) -> Path:
        repo, _ = onboarded(tmp_path / "regulated", remote=remote, profile="regulated")
        put(repo, CONFIG, f"{read(repo, CONFIG)}github:\n  owner: acme\n  enforcement: github\n")
        git(repo, "commit", "-q", "-am", "chore: branch protection on GitHub (fixture)")
        if remote:
            git(repo, "push", "-q", "origin", "develop")
        # regulated: the requester is the person running plan create (GITHUB_ACTOR), never named
        with monkeypatch.context() as m:
            m.setenv("GITHUB_ACTOR", "dev")
            plan_create(repo, PlanCreateOptions(title="Statements"), catalogue=CATALOGUE)
        return repo

    return make


def regulated_ready(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch, *, open_: bool = False
) -> tuple[Path, FakeGitHub, str]:
    """`readied` in the regulated profile, the freeze approved on PR #7. Regulated gate verify cannot pass before M13
    (its evidence ships the audit log first, D-52), so its own failures are left out here: these cases are about the
    comparison merge_request runs after it, before anything is written."""
    repo, gh, tip = readied(regulated_change, open_=open_, on_pr=True)
    monkeypatch.setattr("sdlc_state.merge_request.gate_verify", lambda *args, **kwargs: [])
    return repo, gh, tip


def enforced(gh: FakeGitHub) -> None:
    """GitHub enforces what the config says: develop and main protected with the required check and an approving
    review, the harness workflow on develop."""
    rules = BranchRules(True, True, ("harness gate verify",), 1)
    gh.rules_of.update(develop=rules, main=rules)
    gh.workflows_of["develop"] = ["harness-gates.yml"]


# merge.test.ts:848: regulated, merge_request runs the comparison gate verify runs, before anything is written
def test_regulated_refuses_when_github_does_not_enforce_what_the_config_says(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = regulated_ready(regulated_change, monkeypatch)
    approved(gh, "tl", tip)
    why = refused(repo, gh)
    assert why.startswith("gate verify fails; nothing merged: ")
    assert "github: github.enforcement: github, but develop has no branch protection on GitHub" in why
    assert (gh.merges, head(repo)) == ([], tip)


# merge.test.ts:866: regulated, a repository no check can report on fails the comparison first, with no github.checks
# way out (lite's alone)
def test_regulated_with_no_check_configured_fails_the_comparison_without_lites_way_out(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = regulated_ready(regulated_change, monkeypatch)
    approved(gh, "tl", tip)
    gh.checks_of[PR] = []
    gh.rules_of["develop"] = BranchRules(True, True, (), 1)
    why = refused(repo, gh)
    assert why.startswith("gate verify fails; nothing merged: ")
    assert "github: acme/shop has no CI checks" in why
    assert "github.checks" not in why
    assert (gh.merges, head(repo)) == ([], tip)


# the regulated merge once GitHub enforces what the config says: it merges at the approved head
def test_regulated_merges_once_github_enforces_what_the_config_says(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = regulated_ready(regulated_change, monkeypatch)
    approved(gh, "tl", tip)
    enforced(gh)
    r = merge(repo, gh)
    assert (r.level, gh.merges) == ("change", [PR])


# merge.test.ts:817 (carried D-54 (4)): regulated, the approval must cover the marked head; the refusal says a new
# review is needed, an approval of the earlier head is refused, and a new one merges
def test_regulated_the_approval_must_cover_the_marked_head(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = regulated_ready(regulated_change, monkeypatch, open_=True)
    enforced(gh)
    approved(gh, "tl", tip)
    first = refused(repo, gh)
    marked = head(repo)
    assert first.startswith(
        f"marked CHG-0001 complete in {marked[:12]} and pushed it; run merge_request again once PR #7's checks and a "
        f"listed approver's approving review of {marked[:12]} cover that commit"
    )
    pushed(repo, gh)
    assert f"PR #7 needs an approving review of {marked[:12]}" in refused(repo, gh)
    approved(gh, "tl", marked)
    assert (merge(repo, gh).level, gh.merges) == ("change", [PR])


# a regulated merge found made outside merge_request is recorded only when the comparison holds again, read now
def test_a_recovered_regulated_merge_runs_the_comparison_again(
    regulated_change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh, tip = regulated_ready(regulated_change, monkeypatch)
    approved(gh, "tl", tip)
    merged_outside(repo, gh, tip)
    why = refused(repo, gh)
    assert "PR #7 was merged outside merge_request" in why
    assert "github: github.enforcement: github, but develop has no branch protection on GitHub" in why
    assert entry(repo)["status"] != "merged"
    enforced(gh)
    assert merge(repo, gh).merge_commit
    assert entry(repo)["status"] == "merged"
