"""The worker's hook records (owner 2026-12-23 and 24; carried SDD 02 §5, D-27, owner decision 115): what upstream's
agent-session hook wrote into `.harness/tmp/sessions/`, written by the worker on the run volume's
`changes/<change>/sessions/`, never mounted in a run's container, and read there by the same readers. Each case is
checked through those readers, not the files' text."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from sdlc_state.hook_records import HookRecords, sessions_on_volume
from sdlc_state.review_sessions import attributed_runs, commit_work, recorded_runs

SQS = "SQS-core-01JZ0000000000000000000000"
CHANGE = "CHG-0001"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],  # noqa: S607
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def records(volume: Path, run: str = "run-a1", agent: str = "requirements-analyst") -> HookRecords:
    return HookRecords.on_volume(volume, squad_session_id=SQS, change_id=CHANGE, agent=agent, run_id=run)


def test_the_run_is_recorded_once_under_its_squad_session_and_agent(tmp_path: Path) -> None:
    """m22b-hooks.test.ts:233: `<squad session>/<change>/<agent>/<run>`; a resume keeps the first record's start."""
    r = records(tmp_path)
    r.started()
    first = (r.root / SQS / CHANGE / "requirements-analyst" / "run-a1").read_text()
    r.started()
    assert (r.root / SQS / CHANGE / "requirements-analyst" / "run-a1").read_text() == first
    assert r.root == sessions_on_volume(tmp_path, CHANGE) == tmp_path / "changes" / CHANGE / "sessions"
    assert recorded_runs(tmp_path, CHANGE, sessions=r.root) == [
        {"squadSessionId": SQS, "changeId": CHANGE, "agent": "requirements-analyst", "agentRunId": "run-a1"}
    ]
    assert json.loads(first)["at"]


def test_the_node_the_run_works_is_recorded_once(tmp_path: Path) -> None:
    """review-authors.test.ts:137: the node the claim gave the run, whatever its agent (the worker's, not a line's)."""
    r = records(tmp_path, agent="spec-author")
    r.started()
    r.node("N13-requirements")
    r.node("N13-requirements")
    runs = recorded_runs(tmp_path, CHANGE, sessions=r.root)
    node = {"id": "N13-requirements", "agent": "requirements-analyst"}
    assert attributed_runs(tmp_path, CHANGE, node, runs, sessions=r.root) == runs
    assert attributed_runs(tmp_path, CHANGE, {"id": "N14-other", "agent": "x"}, runs, sessions=r.root) == []


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    (repo / "README.md").write_text("# x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "switch", "-q", "-c", "feature/CHG-0001-x")
    return repo


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD")


def test_a_push_records_the_commits_it_sent_and_no_one_elses(repo: Path, tmp_path: Path) -> None:
    """review-authors.test.ts:88, :106, :184: the move is from the branch's tip as fetched to what the run pushed, so
    a state commit the run rebased onto (another writer's) is never the run's."""
    volume = tmp_path / "volume"
    plan = {"baseBranch": "develop", "changeId": CHANGE}
    tip = commit(repo, "heartbeat")  # the state write the push rebased onto
    mine = [commit(repo, "requirements.md"), commit(repo, "more.md")]
    r = records(volume)
    r.started()
    r.moved(tip, mine[-1])
    work = commit_work(repo, plan, mine[-1], sessions=r.root)
    assert sorted(work.commits_of("run-a1")) == sorted(mine)
    assert tip not in work.commits_of("run-a1")


def test_two_pushes_append_two_moves(repo: Path, tmp_path: Path) -> None:
    volume = tmp_path / "volume"
    base = git(repo, "rev-parse", "HEAD")
    first = commit(repo, "a.md")
    second = commit(repo, "b.md")
    r = records(volume)
    r.moved(base, first)
    r.moved(first, second)
    work = commit_work(repo, {"baseBranch": "develop", "changeId": CHANGE}, second, sessions=r.root)
    assert sorted(work.commits_of("run-a1")) == sorted([first, second])


def test_a_move_recorded_for_a_push_that_never_landed_attributes_nothing(repo: Path, tmp_path: Path) -> None:
    """Security review of 7fc6a1f: the move is recorded before the push sends anything, so a transfer that then fails
    leaves a move whose commit origin never got. It gives the run no commit; the run's retry, recorded again, gives it
    the commits that landed. A run with only such a move is `elsewhere` to review_sessions (it moved, nothing in
    range), where an empty record was `silent`: both refuse a review that has no author (gate_record)."""
    volume = tmp_path / "volume"
    plan = {"baseBranch": "develop", "changeId": CHANGE}
    base = git(repo, "rev-parse", "HEAD")
    r = records(volume)
    r.started()
    r.moved(base, "e" * 40)  # what the run was about to push, rebased again before its retry
    landed = commit(repo, "requirements.md")
    work = commit_work(repo, plan, landed, sessions=r.root)
    assert work.moved("run-a1") and work.commits_of("run-a1") == []
    r.moved(base, landed)
    work = commit_work(repo, plan, landed, sessions=r.root)
    assert work.commits_of("run-a1") == [landed]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("squad_session_id", "local-N13"),  # names no squad session the readers take
        ("squad_session_id", "../SQS-core-01JZ0000000000000000000000"),
        ("change_id", "../CHG-0001"),
        ("agent", "sdlc-core/requirements-analyst"),  # the plan's bare name, never a nested folder
        ("agent", ".."),
        ("run_id", "../../escape"),
        ("run_id", ""),
    ],
)
def test_a_name_that_is_no_safe_path_segment_is_refused(tmp_path: Path, field: str, value: str) -> None:
    """m04e-review.test.ts:173: never written outside its folder; every segment from the claim and definition."""
    names = {"squad_session_id": SQS, "change_id": CHANGE, "agent": "requirements-analyst", "run_id": "run-a1"}
    with pytest.raises(ValueError, match="hook record"):
        HookRecords.on_volume(tmp_path, **{**names, field: value})


def test_a_node_or_commit_that_is_no_safe_name_is_refused(tmp_path: Path) -> None:
    r = records(tmp_path)
    with pytest.raises(ValueError, match="hook record"):
        r.node("../N01")
    with pytest.raises(ValueError, match="hook record"):
        r.moved("HEAD", "a" * 40)


def test_a_record_that_cannot_be_written_raises(tmp_path: Path) -> None:
    """Owner 2026-12-24: a record that cannot be written is never silent (the caller fails the tool call)."""
    (tmp_path / "changes").write_text("not a directory\n")
    with pytest.raises(OSError):
        records(tmp_path).started()
