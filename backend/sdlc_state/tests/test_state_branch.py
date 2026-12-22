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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sdlc_state.git import GitError, commit_files, safe_env, safe_git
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


def counter(origin: Path) -> str:
    return git(origin, "show", f"{STATE}:ids/next-change-id")


def allocate(repo: Path, before_push: Callable[[], None] | None = None) -> str:
    return allocate_change_id(repo, state_branch=STATE, feature=lambda i: {"changeId": i}, before_push=before_push)


@pytest.fixture
def onboarded(scratch_repo: Callable[..., tuple[Path, Path | None]]) -> tuple[Path, Path]:
    """A repo with origin whose state branch exists on both (upstream's `onboarded()`, state part)."""
    repo, origin = scratch_repo(remote=True)
    assert origin is not None
    assert ensure_state_branch(repo, STATE) == StateBranch(created=True, pushed=True)
    return repo, origin


def test_leaves_no_temporary_index_files_behind_whatever_the_process_cwd(
    scratch_repo: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = scratch_repo(remote=True)
    monkeypatch.chdir(repo.parent)
    ensure_state_branch(repo, STATE)
    allocate(repo)
    assert [f for f in os.listdir(repo / ".git") if f.startswith("index.harness")] == []


def test_a_second_clone_tracks_harness_state_from_origin(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path]
) -> None:
    _, origin = onboarded
    clone = clone_of(origin)
    assert ensure_state_branch(clone, STATE) == StateBranch(created=False, pushed=False)
    assert git(clone, "rev-parse", STATE) == git(origin, "rev-parse", STATE)


def test_pushes_an_existing_local_harness_state_once_a_remote_is_added(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo()
    assert ensure_state_branch(repo, STATE) == StateBranch(created=True, pushed=False)
    bare = repo.parent / "late.git"
    git(repo.parent, "init", "-q", "--bare", str(bare))
    git(repo, "remote", "add", "origin", str(bare))
    assert ensure_state_branch(repo, STATE) == StateBranch(created=False, pushed=True)
    assert git(bare, "rev-parse", STATE) == git(repo, "rev-parse", STATE)


def test_allocates_without_a_remote_by_compare_and_swap_of_the_local_ref(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo()
    ensure_state_branch(repo, STATE)
    assert [allocate(repo), allocate(repo)] == ["CHG-0001", "CHG-0002"]


def test_refuses_to_allocate_without_a_state_branch_or_with_a_broken_counter(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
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
    commit = git(repo, "commit-tree", root, "-m", "broken")
    git(repo, "update-ref", f"refs/heads/{STATE}", commit)
    with pytest.raises(StateError, match="not a positive integer"):
        allocate(repo)


# --- review.test.ts --------------------------------------------------------------------------------------------------


def test_a_single_branch_clone_fetches_harness_state_by_refspec(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path]
) -> None:
    _, origin = onboarded
    single = clone_of(origin, single_branch="main")
    assert ensure_state_branch(single, STATE) == StateBranch(created=False, pushed=False)
    assert git(single, "rev-parse", STATE) == git(origin, "rev-parse", STATE)


def test_a_successful_push_is_never_retried_so_no_change_id_is_burnt(onboarded: tuple[Path, Path]) -> None:
    repo, origin = onboarded
    assert allocate(repo) == "CHG-0001"
    assert counter(origin) == "2"


def test_the_retry_after_a_rejected_push_is_deterministic(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path]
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
    assert counter(origin) == "3"


# --- plan-create.test.ts ---------------------------------------------------------------------------------------------


def test_two_clones_allocating_at_the_same_time_get_different_ids(
    onboarded: tuple[Path, Path], clone_of: Callable[..., Path]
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
    assert counter(origin) == "3"


# --- base-safe.test.ts -----------------------------------------------------------------------------------------------


def test_an_inherited_git_dir_does_not_send_the_read_to_another_repository(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, _ = scratch_repo()
    other, _ = scratch_repo()
    git(other, "commit", "-q", "--allow-empty", "-m", "another history")
    own = git(repo, "rev-parse", "HEAD")
    assert git(other, "rev-parse", "HEAD") != own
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


def test_a_state_write_runs_none_of_the_repositorys_hooks(onboarded: tuple[Path, Path]) -> None:
    repo, _ = onboarded
    hooks = repo.parent / "hooks"
    hooks.mkdir()
    marker = repo.parent / "hook-ran"
    for name in ("reference-transaction", "pre-push"):
        (hooks / name).write_text(f'#!/bin/sh\ntouch "{marker}"\n')
        (hooks / name).chmod(0o755)
    git(repo, "config", "core.hooksPath", str(hooks))
    assert allocate(repo) == "CHG-0001"
    assert not marker.exists()
    git(repo, "update-ref", "refs/heads/control", "HEAD")  # positive control: plain git does run the planted hook
    assert marker.exists()


def test_safe_reads_never_fetch_missing_objects_lazily() -> None:
    assert safe_env()["GIT_NO_LAZY_FETCH"] == "1"


# --- validator review: the stricter counter, UTF-8 records, and the fail-closed paths -------------------------------


def put_counter(repo: Path, text: str) -> None:
    """Points the local state branch at a commit whose counter is `text`."""
    parent = git(repo, "rev-parse", STATE)
    blob = subprocess.run(
        [GIT, "hash-object", "-w", "--stdin"], cwd=repo, input=text, check=True, capture_output=True, text=True
    ).stdout.strip()
    env = {**os.environ, "GIT_INDEX_FILE": str(repo.parent / "tmp-index")}
    subprocess.run([GIT, "read-tree", parent], cwd=repo, env=env, check=True)
    subprocess.run(
        [GIT, "update-index", "--add", "--cacheinfo", f"100644,{blob},ids/next-change-id"],
        cwd=repo,
        env=env,
        check=True,
    )
    tree = subprocess.run([GIT, "write-tree"], cwd=repo, env=env, check=True, capture_output=True, text=True)
    commit = git(repo, "commit-tree", tree.stdout.strip(), "-p", parent, "-m", "counter")
    git(repo, "update-ref", f"refs/heads/{STATE}", commit)


@pytest.mark.parametrize("text", ["3x\n", "01\n", "0\n", "-1\n", "\n"])
def test_the_counter_must_be_a_plain_positive_integer(
    scratch_repo: Callable[..., tuple[Path, Path | None]], text: str
) -> None:
    repo, _ = scratch_repo()
    ensure_state_branch(repo, STATE)
    put_counter(repo, text)
    with pytest.raises(StateError, match="not a positive integer"):
        allocate(repo)


def test_a_feature_record_keeps_non_ascii_text_as_utf8(onboarded: tuple[Path, Path]) -> None:
    repo, _ = onboarded
    allocate_change_id(repo, state_branch=STATE, feature=lambda i: {"changeId": i, "title": "Café ☕"})
    tip = state_tip(repo, STATE)
    assert tip is not None
    assert '"title": "Café ☕"' in (state_file(repo, tip, "features/CHG-0001.json") or "")


def test_ensuring_an_existing_state_branch_again_changes_nothing(onboarded: tuple[Path, Path]) -> None:
    repo, origin = onboarded
    before = git(origin, "rev-parse", STATE)
    assert ensure_state_branch(repo, STATE) == StateBranch(created=False, pushed=False)
    assert git(origin, "rev-parse", STATE) == before


def test_a_push_that_fails_for_another_reason_is_raised_not_retried(onboarded: tuple[Path, Path]) -> None:
    repo, origin = onboarded
    gone = origin.with_name("moved.git")

    def move_origin() -> None:
        origin.rename(gone)

    with pytest.raises(GitError):
        allocate(repo, before_push=move_origin)
    gone.rename(origin)
    assert counter(origin) == "1"


def test_a_write_origin_always_rejects_gives_up_after_the_attempt_limit(onboarded: tuple[Path, Path]) -> None:
    repo, origin = onboarded
    hook = origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(StateError, match=f"(?s)could not write {STATE} after 8 attempts.*pre-receive hook declined"):
        allocate(repo)
    assert counter(origin) == "1"


# --- critic review -------------------------------------------------------------------------------------------------


def test_a_state_write_runs_no_receive_pack_set_in_the_repository_config(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo(remote=True)
    marker = repo.parent / "pack-ran"
    git(repo, "config", "remote.origin.receivepack", f'touch "{marker}"; git-receive-pack')
    assert ensure_state_branch(repo, STATE) == StateBranch(created=True, pushed=True)
    assert allocate(repo) == "CHG-0001"
    assert not marker.exists()
    git(repo, "push", "-q", "origin", "main:control")  # positive control: plain git runs it
    assert marker.exists()


def test_an_inherited_git_dir_does_not_send_a_write_to_another_repository(
    scratch_repo: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = scratch_repo()
    other, _ = scratch_repo()
    ensure_state_branch(repo, STATE)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert allocate(repo) == "CHG-0001"
    monkeypatch.delenv("GIT_DIR")
    assert git(repo, "show", f"{STATE}:ids/next-change-id") == "2"
    assert git(other, "branch", "--list", STATE) == ""


@pytest.mark.parametrize("where", ["relative", "subfolder"])
def test_writes_work_from_a_relative_path_or_a_subfolder(
    scratch_repo: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    repo, _ = scratch_repo()
    (repo / "sub").mkdir()
    monkeypatch.chdir(repo.parent)
    cwd = Path("repo") if where == "relative" else repo / "sub"
    ensure_state_branch(cwd, STATE)
    assert allocate(cwd) == "CHG-0001"
    assert [f for f in os.listdir(repo / ".git") if f.startswith("index.harness")] == []


def test_a_failed_commit_leaves_no_temporary_index_behind(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo()
    with pytest.raises(GitError):
        commit_files(repo, {"a.txt": "a"}, "m", parent="0" * 40)
    assert [f for f in os.listdir(repo / ".git") if f.startswith("index.harness")] == []


def test_refuses_to_allocate_when_origin_has_no_state_branch(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = scratch_repo(remote=True)
    with pytest.raises(StateError, match="run sdlc init"):
        allocate(repo)


def test_a_lost_local_compare_and_swap_is_retried(scratch_repo: Callable[..., tuple[Path, Path | None]]) -> None:
    repo, _ = scratch_repo()
    ensure_state_branch(repo, STATE)
    raced = False

    def another_writer_first() -> None:
        nonlocal raced
        if not raced:
            raced = True
            allocate(repo)

    assert allocate(repo, before_push=another_writer_first) == "CHG-0002"
    assert git(repo, "show", f"{STATE}:ids/next-change-id") == "3"


@pytest.mark.parametrize("name", ["-x", "a*b", "a..b", ""])
def test_a_state_branch_name_git_would_not_take_is_refused(
    scratch_repo: Callable[..., tuple[Path, Path | None]], name: str
) -> None:
    repo, _ = scratch_repo()
    with pytest.raises(StateError, match="not a valid branch name"):
        ensure_state_branch(repo, name)
    with pytest.raises(StateError, match="not a valid branch name"):
        allocate_change_id(repo, state_branch=name, feature=lambda i: {"changeId": i})


def test_a_state_write_runs_no_hook_defined_in_the_repository_config(onboarded: tuple[Path, Path]) -> None:
    repo, _ = onboarded
    marker = repo.parent / "config-hook-ran"
    for event in ("reference-transaction", "pre-push"):
        git(repo, "config", f"hook.spy-{event}.command", f'touch "{marker}"')
        git(repo, "config", f"hook.spy-{event}.event", event)
    assert allocate(repo) == "CHG-0001"
    assert safe_git(repo, ["update-ref", "refs/heads/safe", "HEAD"]) == ""
    assert not marker.exists()
    git(repo, "update-ref", "refs/heads/control", "HEAD")  # positive control: plain git runs a config-defined hook
    assert marker.exists()


# the branching check's history read: every version of a file in one git process, each as committed (no textconv, no
# end-of-line filter a .gitattributes names), None where the commit has no such file, and anything not a blob refused
def test_cat_blobs_reads_each_version_as_committed_in_one_process(
    scratch_repo: Callable[..., tuple[Path, Path | None]],
) -> None:
    from sdlc_state.git import cat_blobs

    repo, _ = scratch_repo()
    (repo / ".gitattributes").write_text("*.json text eol=crlf diff=evil\n")
    (repo / "a.json").write_bytes(b'{"n": 1}\n')
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "one")
    first = git(repo, "rev-parse", "HEAD")
    (repo / "a.json").write_bytes(b'{\n  "n": 2, "\xc3\xa9": 1\n}\n')
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "two")
    assert cat_blobs(repo, [f"{first}:a.json", "HEAD:a.json", f"{first}:gone.json"]) == [
        b'{"n": 1}\n',
        b'{\n  "n": 2, "\xc3\xa9": 1\n}\n',
        None,
    ]
    assert cat_blobs(repo, []) == []
    with pytest.raises(GitError, match="not a blob"):
        cat_blobs(repo, ["HEAD:"])
