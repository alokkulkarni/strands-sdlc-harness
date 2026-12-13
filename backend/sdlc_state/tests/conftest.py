"""Scratch repositories for the state tests, as sdlc-harness `packages/cli/test/helpers.ts` builds them."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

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
Git = Callable[..., str]


@pytest.fixture
def run_git() -> Git:
    """The `git` helper, as a fixture (under importlib mode a conftest is not importable by name)."""
    return git


@pytest.fixture
def scratch_repo(tmp_path: Path) -> ScratchRepo:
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
