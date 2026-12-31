"""The run's PR open (D-90, REQ-RUN-015, ADR-0014 decision 1; owner 2026-12-31): `pr_open` takes a title and body,
and the worker opens the run's PR from its branch into the branch the plan says, as a draft, under the key
`pr_open:<head>:<base>`. A PR on GitHub with that head and base from the repository itself, open or merged, is the
run's (an earlier run's included, found as any call finds it); the plan's record of its number is written before the
key's result, so a key with a result always has it. A kill at any point never opens a second PR.

GitHub is `FakeGitHub`, its PRs opened on the fixture's bare origin."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import git
from sdlc_state.errors import RefusedError
from sdlc_state.github import PullRequest
from sdlc_tools import Opened, ToolError
from sdlc_worker.operations import RunOperations
from sdlc_worker.pulls import RunPulls
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    origin_of,
    plan,
    requirements_claimed,
    three,
)
from test_gate_levels import SLUG, on_github

NODE = "N02-requirements"
NODE_BRANCH = f"{BRANCH}--{NODE}"
P1 = f"{BRANCH}--p1-requirements"
KEY = f"pr_open:{NODE_BRANCH}:{P1}"


class Killed(BaseException):
    """The worker dies: no handler tidies anything up."""


class KilledAfterOpen(FakeGitHub):
    """GitHub opens the PR, and the worker dies before it hears back."""

    def open_pull_request(self, root: Path, **pr: Any) -> PullRequest:
        super().open_pull_request(root, **pr)
        raise Killed


@pytest.fixture
def claimed(three: Callable[..., Path], tmp_path: Path) -> Iterator[tuple[Path, FakeGitHub]]:  # noqa: F811
    """N02 running under r-1 on its node branch, pushed; origin on GitHub."""
    repo, _ = requirements_claimed(three, tmp_path / "run")
    on_github(repo)
    yield repo, FakeGitHub(origin=origin_of(repo), repo=SLUG)


def pulls(repo: Path, gh: FakeGitHub, audit: list[dict[str, Any]] | None = None) -> RunPulls:
    ops = RunOperations(repo, NODE, "r-1", catalogue=CATALOGUE, audit=(audit if audit is not None else []).append)
    return RunPulls(repo, NODE, "r-1", catalogue=CATALOGUE, github=gh, operations=ops)


def resume(repo: Path, gh: FakeGitHub, audit: list[dict[str, Any]] | None = None) -> None:
    """A resumed run's reconcile before its first turn."""
    ops = RunOperations(repo, NODE, "r-1", catalogue=CATALOGUE, audit=(audit if audit is not None else []).append)
    ops.reconcile(RunPulls(repo, NODE, "r-1", catalogue=CATALOGUE, github=gh, operations=ops).reconcilers())


def keys(repo: Path) -> list[dict[str, Any]]:
    runs = next(p for p in (repo / ".harness/changes").glob("*/runs/r-1.json"))
    return list(json.loads(runs.read_text()).get("operations") or [])


def node_pr(repo: Path) -> object:
    return next(n for n in plan(repo)["nodes"] if n["id"] == NODE).get("pr")


def url(n: int) -> str:
    return f"https://github.com/{SLUG}/pull/{n}"


def test_a_nodes_run_opens_its_draft_pr_into_its_phase_cut_and_the_plan_records_it_before_the_keys_result(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed
    assert pulls(repo, gh).open("N02: the requirements", "Evidence: …") == Opened(1, P1, url(1))
    assert gh.opened == [(NODE_BRANCH, P1, "N02: the requirements", "Evidence: …", True)]
    assert node_pr(repo) == {"number": 1}
    [op] = keys(repo)
    assert (op["key"], op["tool"], op["result"]) == (KEY, "pr_open", {"number": 1, "url": url(1)})
    log = git(repo, "log", "-3", "--format=%s").splitlines()
    assert log[0].endswith(f"operation {KEY} returned") and log[1] == f"chore(harness): {NODE}'s PR #1"
    # again: the recorded PR, nothing opened and no key written
    assert pulls(repo, gh).open("again", "") == Opened(1, P1, url(1))
    assert len(gh.opened) == 1 and len(keys(repo)) == 1


def test_an_earlier_runs_pr_on_github_is_the_runs_and_nothing_is_opened(claimed: tuple[Path, FakeGitHub]) -> None:
    repo, gh = claimed
    gh.prs.append(PullRequest(5, NODE_BRANCH, P1, "open", False, head_repo=SLUG))  # an earlier run's, not recorded
    assert pulls(repo, gh).open("t", "b") == Opened(5, P1, url(5))
    assert gh.opened == [] and node_pr(repo) == {"number": 5}


def test_a_forks_pr_of_the_same_branch_is_never_the_runs(claimed: tuple[Path, FakeGitHub]) -> None:
    repo, gh = claimed
    gh.prs.append(PullRequest(3, NODE_BRANCH, P1, "open", False, head_repo="evil/shop"))
    assert pulls(repo, gh).open("t", "b") == Opened(4, P1, url(4))
    assert [o[:2] for o in gh.opened] == [(NODE_BRANCH, P1)] and node_pr(repo) == {"number": 4}


def test_a_kill_after_the_key_drops_it_on_resume_and_the_next_open_opens_one_pr(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed

    class Dies(FakeGitHub):
        def open_pull_request(self, root: Path, **pr: Any) -> PullRequest:
            raise Killed

    with pytest.raises(Killed):
        pulls(repo, Dies(origin=gh.origin, repo=SLUG)).open("t", "b")
    assert [o["key"] for o in keys(repo)] == [KEY] and "result" not in keys(repo)[0]
    seen: list[dict[str, Any]] = []
    resume(repo, gh, seen)
    assert keys(repo) == [] and seen[0]["event"] == "operation-dropped" and seen[0]["key"] == KEY
    assert pulls(repo, gh).open("t", "b").number == 1
    assert len(gh.opened) == 1


def test_a_kill_after_githubs_open_is_found_on_resume_recorded_and_never_opened_again(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed
    dies = KilledAfterOpen(origin=gh.origin, repo=SLUG)
    with pytest.raises(Killed):
        pulls(repo, dies).open("t", "b")
    assert len(dies.opened) == 1 and node_pr(repo) is None and "result" not in keys(repo)[0]
    gh.prs = list(dies.prs)
    resume(repo, gh)
    assert node_pr(repo) == {"number": 1} and keys(repo)[0]["result"] == {"number": 1, "url": url(1)}
    assert pulls(repo, gh).open("t", "b") == Opened(1, P1, url(1))
    assert gh.opened == []  # one PR ever: the one the killed run opened


def test_a_kill_between_the_plans_record_and_the_keys_result_finishes_the_key_on_resume(
    claimed: tuple[Path, FakeGitHub], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh = claimed

    def killed(*_: object, **__: object) -> None:
        raise Killed

    with monkeypatch.context() as m:
        m.setattr("sdlc_worker.operations.finish_operation", killed)
        with pytest.raises(Killed):
            pulls(repo, gh).open("t", "b")
    assert node_pr(repo) == {"number": 1} and "result" not in keys(repo)[0]
    resume(repo, gh)
    assert keys(repo)[0]["result"] == {"number": 1, "url": url(1)} and len(gh.opened) == 1


def test_githubs_refusal_reaches_the_agent_drops_the_key_audited_and_records_nothing(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed
    gh.refuse_open = "Validation Failed (HTTP 422): no commits between the branches"
    seen: list[dict[str, Any]] = []
    with pytest.raises(ToolError, match=r"could not open the PR: Validation Failed \(HTTP 422\)"):
        pulls(repo, gh, seen).open("t", "b")
    assert keys(repo) == [] and node_pr(repo) is None
    assert [e["event"] for e in seen] == ["operation-dropped"]


def test_a_pr_the_plan_does_not_let_the_run_open_is_refused_before_any_key(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed
    seen: list[dict[str, Any]] = []
    ops = RunOperations(repo, NODE, "r-2", catalogue=CATALOGUE, audit=seen.append)
    with pytest.raises(ToolError, match=rf"{NODE} is not running under r-2: it opens no PR"):
        RunPulls(repo, NODE, "r-2", catalogue=CATALOGUE, github=gh, operations=ops).open("t", "b")
    assert keys(repo) == [] and gh.opened == []


def test_a_repository_whose_origin_is_not_on_github_opens_no_pr(claimed: tuple[Path, FakeGitHub]) -> None:
    repo, gh = claimed
    git(repo, "remote", "set-url", "origin", str(gh.origin))
    with pytest.raises(ToolError, match=r"this repository's origin is not on GitHub: the run opens no PR"):
        pulls(repo, gh).open("t", "b")
    assert keys(repo) == [] and gh.opened == []


def test_a_key_that_is_not_the_runs_pr_or_an_origin_off_github_fails_the_reconcile_closed(
    claimed: tuple[Path, FakeGitHub],
) -> None:
    repo, gh = claimed
    reconcile = pulls(repo, gh).reconcilers()["pr_open"]
    with pytest.raises(
        ToolError, match=rf"pr_open:{NODE_BRANCH}:develop is not this run's PR \({NODE_BRANCH} into {P1}\)"
    ):
        reconcile(f"pr_open:{NODE_BRANCH}:develop")
    git(repo, "remote", "set-url", "origin", str(gh.origin))
    with pytest.raises(ToolError, match=r"origin is not on GitHub: its PR key cannot be reconciled"):
        reconcile(KEY)


def test_an_unreadable_pr_listing_sends_nothing_and_drops_the_key(claimed: tuple[Path, FakeGitHub]) -> None:
    repo, gh = claimed
    gh.unreadable = True
    with pytest.raises(ToolError, match=r"could not read the repository's PRs: HTTP 502"):
        pulls(repo, gh).open("t", "b")
    assert gh.opened == []
    # the failed call's reconcile could not read either: its own error stands and the key stays open for the resume
    assert [o["key"] for o in keys(repo)] == [KEY] and "result" not in keys(repo)[0]


def test_a_pr_the_plan_cannot_record_is_named_and_its_key_stays_open(
    claimed: tuple[Path, FakeGitHub], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, gh = claimed
    gh.prs.append(PullRequest(5, NODE_BRANCH, P1, "open", False, head_repo=SLUG))

    def refused(*_: object, **__: object) -> bool:
        raise RefusedError(f"{NODE} records PR #4: PR #5 is never recorded in its place")

    monkeypatch.setattr("sdlc_worker.pulls.record_pr", refused)
    with pytest.raises(ToolError, match=r"PR #5 is open, but the plan could not record it: .* records PR #4"):
        pulls(repo, gh).open("t", "b")
    assert gh.opened == [] and [o["key"] for o in keys(repo)] == [KEY] and "result" not in keys(repo)[0]
