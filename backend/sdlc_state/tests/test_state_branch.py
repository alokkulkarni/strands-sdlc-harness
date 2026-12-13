"""The state branch and change IDs (REQ-STA-001, REQ-STA-003; carried ADR-0003, sdlc-harness D-28).

Ported from sdlc-harness `21adf8c` `packages/cli/test/`: edges.test.ts, review.test.ts, plan-create.test.ts and
base-safe.test.ts. Upstream drives these through `harness init`; `sdlc init` is the last M04 PR, so here the
library's `ensure_state_branch` does init's state-branch step. `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sdlc_state.git import safe_env, safe_git
from sdlc_state.state import StateBranch, StateError, allocate_change_id, ensure_state_branch, state_file, state_tip

STATE = "harness-state"

# Scratch repositories, as sdlc-harness `packages/cli/test/helpers.ts` builds them.
GIT = shutil.which("git") or "git"
IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]


def git(cwd: Path | str, *args: str) -> str:
    """Runs git in `cwd` and returns trimmed stdout (the test helper, not the library)."""
    done = subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def configure(repo: Path, name: str, email: str) -> None:
    git(repo, "config", "user.name", name)
    git(repo, "config", "user.email", email)
    git(repo, "config", "commit.gpgsign", "false")


ScratchRepo = Callable[..., tuple[Path, Path | None]]


@pytest.fixture
def scratch_repo(tmp_path: Path) -> Callable[..., tuple[Path, Path | None]]:
    """A fresh repo on `main` with one commit; with `remote=True`, also a bare `origin` it is pushed to."""
    count = 0

    def make(*, remote: bool = False) -> tuple[Path, Path | None]:
        nonlocal count
        count += 1
        base = tmp_path / f"scratch-{count}"
        repo = base / "repo"
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        configure(repo, "Test", "test@example.invalid")
        (repo / "README.md").write_text("# product\n")
        git(repo, "add", "-A")
        git(repo, *IDENTITY, "commit", "-q", "-m", "chore: initial")
        if not remote:
            return repo, None
        origin = base / "origin.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(origin))
        git(repo, "remote", "add", "origin", str(origin))
        git(repo, "push", "-q", "-u", "origin", "main")
        return repo, origin

    return make


@pytest.fixture
def clone_of(tmp_path: Path) -> Callable[..., Path]:
    """Another clone of `origin`, for concurrency tests; `single_branch` clones only that branch."""
    count = 0

    def make(origin: Path, *, single_branch: str | None = None) -> Path:
        nonlocal count
        count += 1
        repo = tmp_path / f"clone-{count}" / "repo"
        repo.parent.mkdir(parents=True)
        extra = ["--single-branch", "-b", single_branch] if single_branch else []
        git(repo.parent, "clone", "-q", *extra, str(origin), str(repo))
        configure(repo, "Clone", "clone@example.invalid")
        return repo

    return make


@pytest.fixture
def run_git() -> Callable[..., str]:
    return git


def counter(git: Callable[..., str], origin: Path) -> str:
    return git(origin, "show", f"{STATE}:ids/next-change-id")


def allocate(repo: Path, **kw: object) -> str:
    return allocate_change_id(repo, state_branch=STATE, feature=lambda i: {"changeId": i}, **kw)  # type: ignore[arg-type]


@pytest.fixture
def onboarded(scratch_repo: Callable[..., tuple[Path, Path | None]]) -> tuple[Path, Path]:
    """A repo with origin whose state branch exists on both (upstream's `onboarded()`, state part)."""
    repo, origin = scratch_repo(remote=True)
    assert origin is not None
    assert ensure_state_branch(repo, STATE) == StateBranch(created=True, pushed=True)
    return repo, origin


@pytest.fixture
def chdir_restored() -> Iterator[None]:
    before = os.getcwd()
    yield
    os.chdir(before)


# --- edges.test.ts ---------------------------------------------------------------------------------------------------


def test_leaves_no_temporary_index_files_behind_whatever_the_process_cwd(
    scratch_repo: Callable[..., tuple[Path, Path | None]], chdir_restored: None
) -> None:
    repo, _ = scratch_repo(remote=True)
    os.chdir(repo.parent)
    ensure_state_branch(repo, STATE)
    allocate(repo)
    assert [f for f in os.listdir(repo / ".git") if f.startswith("index.harness")] == []


def test_a_second_clone_tracks_harness_state_from_origin_and_writes_nothing(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path], run_git: Callable[..., str]
) -> None:
    _, origin = onboarded
    clone = clone_of(origin)
    assert ensure_state_branch(clone, STATE) == StateBranch(created=False, pushed=False)
    assert run_git(clone, "rev-parse", STATE) == run_git(origin, "rev-parse", STATE)


def test_pushes_an_existing_local_harness_state_once_a_remote_is_added(
    scratch_repo: Callable[..., tuple[Path, Path | None]], run_git: Callable[..., str]
) -> None:
    repo, _ = scratch_repo()
    assert ensure_state_branch(repo, STATE) == StateBranch(created=True, pushed=False)
    bare = repo.parent / "late.git"
    run_git(repo.parent, "init", "-q", "--bare", str(bare))
    run_git(repo, "remote", "add", "origin", str(bare))
    assert ensure_state_branch(repo, STATE) == StateBranch(created=False, pushed=True)
    assert run_git(bare, "rev-parse", STATE) == run_git(repo, "rev-parse", STATE)


def test_allocates_without_a_remote_by_compare_and_swap_of_the_local_ref(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo()
    ensure_state_branch(repo, STATE)
    assert [allocate(repo), allocate(repo)] == ["CHG-0001", "CHG-0002"]


def test_refuses_to_allocate_without_a_state_branch_or_with_a_broken_counter(
    scratch_repo: Callable[..., tuple[Path, Path | None]], run_git: Callable[..., str]
) -> None:
    repo, _ = scratch_repo()
    with pytest.raises(StateError, match="run sdlc init"):
        allocate(repo)
    ensure_state_branch(repo, STATE)

    def stdin(args: list[str], text: str) -> str:
        done = subprocess.run(
            [shutil.which("git") or "git", *args], cwd=repo, input=text, check=True, capture_output=True, text=True
        )
        return done.stdout.strip()

    blob = stdin(["hash-object", "-w", "--stdin"], "abc\n")
    ids = stdin(["mktree"], f"100644 blob {blob}\tnext-change-id\n")
    root = stdin(["mktree"], f"040000 tree {ids}\tids\n")
    commit = run_git(repo, "commit-tree", root, "-m", "broken")
    run_git(repo, "update-ref", f"refs/heads/{STATE}", commit)
    with pytest.raises(StateError, match="not a positive integer"):
        allocate(repo)


# --- review.test.ts --------------------------------------------------------------------------------------------------


def test_a_single_branch_clone_fetches_harness_state_by_refspec(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path], run_git: Callable[..., str]
) -> None:
    _, origin = onboarded
    single = clone_of(origin, single_branch="main")
    assert ensure_state_branch(single, STATE) == StateBranch(created=False, pushed=False)
    assert run_git(single, "rev-parse", STATE) == run_git(origin, "rev-parse", STATE)


def test_a_successful_push_is_never_retried_so_no_change_id_is_burnt(
    onboarded: tuple[Path, Path], run_git: Callable[..., str]
) -> None:
    repo, origin = onboarded
    assert allocate(repo) == "CHG-0001"
    assert counter(run_git, origin) == "2"


def test_the_retry_after_a_rejected_push_is_deterministic(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path], run_git: Callable[..., str]
) -> None:
    repo, origin = onboarded
    other = clone_of(origin)
    raced = False

    def before_push() -> None:
        nonlocal raced
        if raced:
            return
        raced = True
        allocate(other)

    assert allocate(repo, before_push=before_push) == "CHG-0002"
    assert raced
    assert counter(run_git, origin) == "3"


# --- plan-create.test.ts ---------------------------------------------------------------------------------------------


def test_two_clones_allocating_at_the_same_time_get_different_ids(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path], run_git: Callable[..., str]
) -> None:
    repo, origin = onboarded
    other = clone_of(origin)
    start = threading.Barrier(2)

    def go(r: Path) -> str:
        start.wait()
        return allocate(r)

    with ThreadPoolExecutor(2) as pool:
        ids = list(pool.map(go, [repo, other]))
    assert sorted(ids) == ["CHG-0001", "CHG-0002"]
    assert counter(run_git, origin) == "3"


# --- base-safe.test.ts -----------------------------------------------------------------------------------------------


def test_an_inherited_git_dir_does_not_send_the_read_to_another_repository(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
    run_git: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _ = scratch_repo()
    other, _ = scratch_repo()
    run_git(other, "commit", "-q", "--allow-empty", "-m", "another history")
    own = run_git(repo, "rev-parse", "HEAD")
    assert run_git(other, "rev-parse", "HEAD") != own
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert safe_git(repo, ["rev-parse", "HEAD"]) == own


# --- new: what the ported cases read back (no upstream case of their own) -------------------------------------------


def test_the_feature_record_and_counter_land_in_one_commit_and_read_back(onboarded: tuple[Path, Path]) -> None:
    repo, _ = onboarded
    assert allocate(repo) == "CHG-0001"
    tip = state_tip(repo, STATE)
    assert tip is not None
    assert state_file(repo, tip, "ids/next-change-id") == "2"
    assert state_file(repo, tip, "features/CHG-0001.json") == '{\n  "changeId": "CHG-0001"\n}'
    assert state_file(repo, tip, "features/CHG-9999.json") is None


def test_state_tip_without_a_state_branch_is_none(scratch_repo: Callable[..., tuple[Path, Path | None]]) -> None:
    repo, _ = scratch_repo(remote=True)
    assert state_tip(repo, STATE) is None


# --- security review of this port: stricter than 21adf8c (listed in the PR for the owner) ---------------------------


def test_a_state_write_runs_none_of_the_repositorys_hooks(
    onboarded: tuple[Path, Path], run_git: Callable[..., str]
) -> None:
    repo, _ = onboarded
    hooks = repo.parent / "hooks"
    hooks.mkdir()
    marker = repo.parent / "hook-ran"
    for name in ("reference-transaction", "pre-push"):
        (hooks / name).write_text(f'#!/bin/sh\ntouch "{marker}"\n')
        (hooks / name).chmod(0o755)
    run_git(repo, "config", "core.hooksPath", str(hooks))
    assert allocate(repo) == "CHG-0001"
    assert not marker.exists()


def test_safe_reads_never_fetch_missing_objects_lazily() -> None:
    assert safe_env()["GIT_NO_LAZY_FETCH"] == "1"
