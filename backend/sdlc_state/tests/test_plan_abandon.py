"""plan abandon (carried SH-02 §6, sdlc-harness D-58; ADR-0012; D-51, D-52).

sdlc-harness `21adf8c` has no code for it, so these are new cases written from the carried design (D-52). GitHub is
reached through the `GitHub` interface (D-50), here a fake. Not here, each with its milestone: the person-only check
(refused in an agent's run, in CI and in a Claude Code session) is the `sdlc plan abandon` command's (PR 8); intents and
overlap holds are M13; the other repositories of a multi-repo change are M16; a three-level change's phase and node
branches are `test_branches.py`'s (a node's worktree is the worker's, M07). `gate verify` fails an abandoned change
(M04 PR 5a).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import pytest
from github_fake import FakeGitHub
from scratch import STATE, configure, git, onboarded, read
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.github import PullRequest
from sdlc_state.plan_abandon import Abandoned, abandon
from sdlc_state.plan_claim import claim
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import iso, plan_next, plan_status
from sdlc_state.plan_md import plan_md
from sdlc_state.state import Write, write_state
from test_plan_claim import CATALOGUE, plan

pytestmark = pytest.mark.usefixtures("no_actor")

CHANGE = "CHG-0001"
ENTRY = f"features/{CHANGE}.json"
FEATURE = f".harness/changes/{CHANGE}/feature.json"
NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
WHY = "the wrong vehicle: the work moves to a platform change"


def pr(
    number: int,
    head: str,
    *,
    base: str = "develop",
    state: Literal["open", "closed", "merged"] = "open",
    auto: bool = False,
) -> PullRequest:
    return PullRequest(number=number, head=head, base=base, state=state, auto_merge=auto)


def entry(repo: Path) -> Any:
    return json.loads(git(repo, "show", f"{STATE}:{ENTRY}"))


def subject(repo: Path, ref: str) -> str:
    return git(repo, "log", "-1", "--format=%s", ref)


def put_entry(repo: Path, change: Callable[[Any], None] | str) -> None:
    """Rewrites the change's index entry on the state branch (fixture), keeping the checkout where it is; a string is
    the entry's text as it is."""
    if isinstance(change, str):
        text = change
    else:
        e = entry(repo)
        change(e)
        text = json.dumps(e, indent=2) + "\n"
    write_state(repo, STATE, lambda tip: Write({ENTRY: text}, "chore: the entry (fixture)", None))


def run(repo: Path, gh: FakeGitHub | None = None, reason: str = WHY, **kw: Any) -> Abandoned:
    return abandon(repo, reason, github=gh or FakeGitHub(), catalogue=CATALOGUE, now=lambda: NOW, **kw)


def nothing_written(repo: Path, attempt: Callable[[], object], match: str) -> None:
    heads = (git(repo, "rev-parse", "HEAD"), git(repo, "rev-parse", STATE))
    with pytest.raises((RefusedError, UsageError), match=match):
        attempt()
    assert (git(repo, "rev-parse", "HEAD"), git(repo, "rev-parse", STATE)) == heads


# --- what it records -------------------------------------------------------------------------------------------------


def test_records_who_why_and_when_on_the_entry_then_abandons_the_plan_deleting_nothing(
    change: Callable[..., Path],
) -> None:
    repo = change()
    feature = read(repo, FEATURE)
    branch = plan(repo)["branch"]
    done = run(repo)
    assert entry(repo)["status"] == "abandoned"
    assert entry(repo)["abandonment"] == {"by": "dev", "reason": WHY, "at": iso(NOW)}
    assert subject(repo, STATE) == f"chore(harness): abandon {CHANGE}: {WHY}"
    assert plan(repo)["status"] == "abandoned"
    assert subject(repo, "HEAD") == f"chore(harness): abandon {CHANGE}: {WHY}"
    assert read(repo, FEATURE) == feature
    assert (done.entry_written, done.plan_written, done.by, done.reason) == (True, True, "dev", WHY)
    assert git(repo, "branch", "--list", branch) != ""
    assert any(f"git branch -D {branch}" in x for x in done.left)


def test_the_reason_is_one_line_of_1_to_200_characters(change: Callable[..., Path]) -> None:
    repo = change()
    nothing_written(repo, lambda: run(repo, reason=" \n\t "), "--reason says why")
    nothing_written(repo, lambda: run(repo, reason="x" * 201), "--reason is 201 characters; keep it to 200")
    run(repo, reason="wrong\nvehicle\x07 now")
    assert entry(repo)["abandonment"]["reason"] == "wrong vehicle now"


# --- merged work -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["merged", "ready-for-release", "released", "merging"])
def test_refuses_a_change_whose_entry_says_its_work_merged(change: Callable[..., Path], status: str) -> None:
    repo = change()

    def merged(e: Any) -> None:
        e["status"] = status

    put_entry(repo, merged)
    nothing_written(repo, lambda: run(repo), f"{CHANGE} is {status}: its work reached develop")


def test_refuses_a_pull_request_of_its_branch_merged_or_waiting_with_auto_merge(change: Callable[..., Path]) -> None:
    repo = change()
    branch = plan(repo)["branch"]
    merged = FakeGitHub(prs=[pr(7, branch, state="merged")])
    nothing_written(repo, lambda: run(repo, merged), f"#7 from {branch} into develop is merged")
    auto = FakeGitHub(prs=[pr(8, branch, auto=True)])
    nothing_written(
        repo, lambda: run(repo, auto), r"#8 .* has auto-merge on: turn it off first \(gh pr merge --disable"
    )
    bugfix = FakeGitHub(prs=[pr(9, f"bugfix/{CHANGE}-hotfix", state="merged")])
    nothing_written(repo, lambda: run(repo, bugfix), f"#9 from bugfix/{CHANGE}-hotfix into develop is merged")


def test_pull_requests_into_the_changes_own_branches_or_of_other_changes_are_not_merged_work(
    change: Callable[..., Path],
) -> None:
    repo = change()
    branch = plan(repo)["branch"]
    gh = FakeGitHub(
        prs=[
            pr(3, f"{branch}--node-n05", base=branch, state="merged"),
            pr(4, "feature/CHG-00012-other", state="merged"),
            pr(5, branch, state="closed"),
            pr(6, branch),
        ]
    )
    done = run(repo, gh)
    assert done.entry_written
    assert any("gh pr close 6" in x for x in done.left)
    assert not any("gh pr close 5" in x for x in done.left)


def test_refuses_a_linked_pull_request_that_merged_or_has_auto_merge_on(change: Callable[..., Path]) -> None:
    repo = change()

    def linked(e: Any) -> None:
        e["links"] = {"merged-pr": "https://github.com/acme/product/pull/12"}

    put_entry(repo, linked)
    gh = FakeGitHub(prs=[pr(12, "feature/elsewhere", state="merged")])
    nothing_written(repo, lambda: run(repo, gh), "merged-pr #12 is merged")
    waiting = FakeGitHub(prs=[pr(12, "feature/elsewhere", auto=True)])
    nothing_written(repo, lambda: run(repo, waiting), r"merged-pr #12 has auto-merge on: turn it off first")
    assert run(repo, FakeGitHub(prs=[pr(12, "feature/elsewhere")])).entry_written


def test_github_that_cannot_be_read_refuses(change: Callable[..., Path]) -> None:
    repo = change()
    nothing_written(repo, lambda: run(repo, FakeGitHub(unreadable=True)), "cannot read the pull requests on GitHub")


# --- live leases -----------------------------------------------------------------------------------------------------


def test_refuses_a_node_under_a_live_lease_and_takes_one_that_expired(change: Callable[..., Path]) -> None:
    repo = change()
    claim(repo, "N01-clarify", run_id="r1", executor="claude-code", catalogue=CATALOGUE, now=lambda: NOW)
    until = plan(repo)["nodes"][0]["claim"]["leaseUntil"]
    nothing_written(repo, lambda: run(repo), f"N01-clarify is running under r1 until {until}")
    later = NOW + timedelta(days=1)
    abandon(repo, WHY, github=FakeGitHub(), catalogue=CATALOGUE, now=lambda: later)
    assert plan(repo)["status"] == "abandoned"


def test_refuses_a_live_lease_on_the_entry_and_drops_the_expired_ones(change: Callable[..., Path]) -> None:
    repo = change()

    def running(until: datetime) -> Callable[[Any], None]:
        def add(e: Any) -> None:
            e["running"] = [
                {"node": "N01-clarify", "role": "analyst", "leaseUntil": iso(until), "runId": "r9", "holder": "x"}
            ]

        return add

    put_entry(repo, running(NOW + timedelta(minutes=5)))
    nothing_written(repo, lambda: run(repo), "N01-clarify is running under r9 until")
    put_entry(repo, running(NOW - timedelta(minutes=5)))
    run(repo)
    assert "running" not in entry(repo)


def test_a_live_lease_another_clone_pushed_refuses_before_the_entry_is_written(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    # carried SH-02 §6: decided on the plan as the plan writer's fetch has it, not on this checkout's copy
    repo = change(remote=True)
    branch = plan(repo)["branch"]
    git(repo, "push", "-q", "-u", "origin", branch)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "scratch-True" / "origin.git"), str(other))
    configure(other, "Other", "other@example.invalid")
    git(other, "switch", "-q", branch)
    claim(other, "N01-clarify", run_id="r1", executor="claude-code", catalogue=CATALOGUE, now=lambda: NOW)
    assert plan(repo)["nodes"][0]["status"] == "pending"  # this checkout has not pulled the claim
    nothing_written(repo, lambda: run(repo), "N01-clarify is running under r1 until")
    assert entry(repo)["status"] != "abandoned"


def test_a_plan_on_origin_it_cannot_read_refuses(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change(remote=True)
    branch = plan(repo)["branch"]
    git(repo, "push", "-q", "-u", "origin", branch)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "scratch-True" / "origin.git"), str(other))
    configure(other, "Other", "other@example.invalid")
    git(other, "switch", "-q", branch)
    (other / f".harness/changes/{CHANGE}/plan.json").write_text("{not json\n")
    git(other, "commit", "-q", "-am", "chore: a broken plan")
    git(other, "push", "-q", "origin", branch)
    nothing_written(repo, lambda: run(repo), f"origin's .harness/changes/{CHANGE}/plan.json on {branch} cannot be read")


# --- who may ---------------------------------------------------------------------------------------------------------


def test_a_gh_login_it_cannot_read_refuses(change: Callable[..., Path]) -> None:
    repo = change()
    nothing_written(repo, lambda: run(repo, FakeGitHub(user=None)), "cannot read your GitHub login")


@pytest.fixture
def regulated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A regulated repository whose change @dev requested (GITHUB_ACTOR); its squad's leads are @po and @tl."""
    repo, _ = onboarded(tmp_path / "regulated", remote=False, profile="regulated")
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    plan_create(repo, PlanCreateOptions(title="Statements"), catalogue=CATALOGUE)
    monkeypatch.delenv("GITHUB_ACTOR")
    return repo


def test_regulated_only_the_squads_leads_or_the_requester_may(regulated: Path) -> None:
    nothing_written(
        regulated,
        lambda: run(regulated, FakeGitHub(user="eve")),
        r"in the regulated profile only the squad's tech leads or product owners \(@po, @tl\) or the requester "
        r"\(@dev\) abandon CHG-0001; eve is none of them",
    )
    assert run(regulated, FakeGitHub(user="@TL")).by == "@TL"


def test_regulated_the_requester_may(regulated: Path) -> None:
    assert run(regulated, FakeGitHub(user="dev")).entry_written


def test_lite_records_the_login_without_checking_it(change: Callable[..., Path]) -> None:
    repo = change()
    assert run(repo, FakeGitHub(user="anyone")).by == "anyone"


# --- a re-run --------------------------------------------------------------------------------------------------------


def test_a_re_run_writes_only_the_missing_plan_half_with_the_first_reason_then_nothing(
    change: Callable[..., Path],
) -> None:
    repo = change()

    def abandoned(e: Any) -> None:
        e["status"] = "abandoned"
        e["abandonment"] = {"by": "dev", "reason": "the first reason", "at": iso(NOW)}

    put_entry(repo, abandoned)
    state = git(repo, "rev-parse", STATE)
    done = run(repo, reason="another reason")
    assert (done.entry_written, done.plan_written, done.reason) == (False, True, "the first reason")
    assert git(repo, "rev-parse", STATE) == state
    assert subject(repo, "HEAD") == f"chore(harness): abandon {CHANGE}: the first reason"
    head = git(repo, "rev-parse", "HEAD")
    again = run(repo)
    assert (again.entry_written, again.plan_written) == (False, False)
    assert git(repo, "rev-parse", "HEAD") == head


def test_a_re_run_after_plan_creates_rollback_takes_this_reason_and_checks_the_caller_again(regulated: Path) -> None:
    def rolled_back(e: Any) -> None:
        e["status"] = "abandoned"

    put_entry(regulated, rolled_back)
    nothing_written(regulated, lambda: run(regulated, FakeGitHub(user="eve")), "eve is none of them")
    done = run(regulated, FakeGitHub(user="tl"))
    assert (done.entry_written, done.plan_written, done.reason) == (False, True, WHY)


# --- which change ----------------------------------------------------------------------------------------------------


def test_change_serves_a_change_whose_branch_exists_nowhere_writing_the_state_branch_only(
    change: Callable[..., Path],
) -> None:
    repo = change(remote=True)
    branch = plan(repo)["branch"]
    git(repo, "push", "-q", "origin", branch)
    nothing_written(repo, lambda: run(repo, change=CHANGE), f"{branch} exists here: abandon {CHANGE} on it")
    git(repo, "switch", "-q", "develop")
    git(repo, "branch", "-q", "-D", branch)
    nothing_written(repo, lambda: run(repo, change=CHANGE), f"{branch} is on origin: abandon {CHANGE} on it")
    git(repo, "push", "-q", "origin", "--delete", branch)
    develop = git(repo, "rev-parse", "HEAD")
    done = run(repo, change=CHANGE)
    assert (done.entry_written, done.plan_written) == (True, False)
    assert entry(repo)["status"] == "abandoned"
    assert git(repo, "rev-parse", "HEAD") == develop


def test_change_refuses_while_origin_cannot_be_read(change: Callable[..., Path]) -> None:
    repo = change(remote=True)
    git(repo, "switch", "-q", "develop")
    git(repo, "remote", "set-url", "origin", str(repo.parent / "gone.git"))
    nothing_written(repo, lambda: run(repo, change=CHANGE), "origin cannot be read")


def test_off_the_change_branch_it_names_no_change(change: Callable[..., Path]) -> None:
    repo = change()
    git(repo, "switch", "-q", "develop")
    nothing_written(repo, lambda: run(repo), "no active change on develop")


def test_the_plan_half_is_pushed_when_origin_has_the_branch(change: Callable[..., Path]) -> None:
    repo = change(remote=True)
    branch = plan(repo)["branch"]
    git(repo, "push", "-q", "origin", branch)
    run(repo)
    assert git(repo, "ls-remote", "--heads", "origin", branch).split()[0] == git(repo, "rev-parse", "HEAD")


def test_a_branch_origin_never_had_stays_local(change: Callable[..., Path]) -> None:
    repo = change(remote=True)
    branch = plan(repo)["branch"]
    run(repo)
    assert plan(repo)["status"] == "abandoned"
    assert git(repo, "ls-remote", "--heads", "origin", branch) == ""


# --- afterwards ------------------------------------------------------------------------------------------------------


def test_afterwards_every_plan_write_and_plan_md_refuse_naming_the_record(change: Callable[..., Path]) -> None:
    repo = change()
    run(repo)
    nothing_written(
        repo,
        lambda: claim(repo, "N01-clarify", run_id="r1", executor="claude-code", catalogue=CATALOGUE),
        f"{CHANGE} is abandoned \\(plan.json\\)",
    )
    nothing_written(repo, lambda: plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o1"), "abandoned")


def test_afterwards_plan_next_refuses(change: Callable[..., Path]) -> None:
    # carried SH-02 §6 names plan next first among the commands an abandoned change refuses
    repo = change()
    run(repo)
    with pytest.raises(RefusedError, match=f"^{CHANGE} is abandoned \\(plan.json\\)"):
        plan_next(repo)


def test_an_entry_abandoned_before_its_plan_half_already_refuses_every_claim(change: Callable[..., Path]) -> None:
    repo = change()

    def abandoned(e: Any) -> None:
        e["status"] = "abandoned"

    put_entry(repo, abandoned)
    nothing_written(
        repo,
        lambda: claim(repo, "N01-clarify", run_id="r1", executor="claude-code", catalogue=CATALOGUE),
        f"{CHANGE} is abandoned \\({ENTRY} on {STATE}\\)",
    )


# carried SH-02 §6: gate verify fails an abandoned change, so its change PR's required check fails
def test_afterwards_gate_verify_fails_it_naming_the_record(change: Callable[..., Path]) -> None:
    repo = change()
    never = "an abandoned change is never resumed; its work goes in a new change"

    def abandoned(e: Any) -> None:
        e["status"] = "abandoned"

    put_entry(repo, abandoned)
    assert gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub()) == [
        f"{CHANGE} is abandoned ({ENTRY} on {STATE}): {never}"
    ]
    other = change(remote=True)
    run(other)
    assert gate_verify(other, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="chain") == [
        f"{CHANGE} is abandoned (plan.json): {never}"
    ]


def test_plan_status_shows_who_abandoned_it_when_and_why(change: Callable[..., Path]) -> None:
    repo = change()
    assert plan_status(repo).abandonment is None
    run(repo)
    s = plan_status(repo)
    assert (s.status, s.abandonment) == ("abandoned", {"by": "dev", "reason": WHY, "at": iso(NOW)})


def test_a_jira_features_change_says_how_to_free_its_key(change: Callable[..., Path]) -> None:
    repo = change()

    def jira(e: Any) -> None:
        e["jiraKey"] = "PAY-123"

    put_entry(repo, jira)
    branch = plan(repo)["branch"]
    done = run(repo)
    assert any(f"git push origin {branch}:refs/heads/abandoned/{CHANGE}" in x and "PAY-123" in x for x in done.left)


def test_an_entry_it_cannot_read_refuses(change: Callable[..., Path]) -> None:
    repo = change()
    put_entry(repo, "{not json")
    nothing_written(repo, lambda: run(repo), f"cannot read {CHANGE}'s record on {STATE}")


# --- the compare-and-swap decides on the state branch's tip ---------------------------------------------------------


def test_an_entry_abandoned_or_gone_at_the_tip_since_it_was_read_refuses(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = change()
    read_first = entry(repo)

    def abandoned(e: Any) -> None:
        e["status"] = "abandoned"

    put_entry(repo, abandoned)
    monkeypatch.setattr("sdlc_state.plan_abandon.change_record", lambda root, cid: (STATE, read_first))
    nothing_written(repo, lambda: run(repo), f"{CHANGE} was abandoned while this ran")
    monkeypatch.setattr("sdlc_state.plan_abandon.state_file", lambda root, tip, path: None)
    nothing_written(
        repo, lambda: run(repo), f"cannot read {CHANGE}'s record on {STATE}: abandon reads the change there"
    )
