"""The bound on a safe git read (sdlc-harness `21adf8c` `packages/cli/src/base.ts` `safeGit`: 8 MiB of output by
default, as its `maxBuffer`; a caller that reads more passes its own limit, as upstream's conformance and re-freeze
reads do). A read over its bound fails as a git error; it never holds more than the bound plus one read in memory.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scratch import IDENTITY, git
from sdlc_state.git import MAX_SAFE_READ, GitError, safe_git, safe_git_bytes


@pytest.fixture
def big(tmp_path: Path) -> Path:
    """A repository whose HEAD holds `big.bin`, one byte over the default bound."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "big.bin").write_bytes(b"x" * (MAX_SAFE_READ + 1))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: big")
    return repo


def test_the_default_bound_is_upstreams_8_mib() -> None:
    assert MAX_SAFE_READ == 8 * 1024 * 1024


def test_a_read_over_the_bound_fails_as_a_git_error(big: Path) -> None:
    with pytest.raises(GitError, match=f"more than {MAX_SAFE_READ} bytes"):
        safe_git(big, ["cat-file", "blob", "HEAD:big.bin"])
    with pytest.raises(GitError, match=f"more than {MAX_SAFE_READ} bytes"):
        safe_git_bytes(big, ["cat-file", "blob", "HEAD:big.bin"])


def test_a_caller_that_passes_a_larger_limit_reads_it_whole(big: Path) -> None:
    assert len(safe_git_bytes(big, ["cat-file", "blob", "HEAD:big.bin"], limit=MAX_SAFE_READ + 1)) == MAX_SAFE_READ + 1
    assert len(safe_git(big, ["cat-file", "blob", "HEAD:big.bin"], limit=16 * 1024 * 1024)) == MAX_SAFE_READ + 1


def test_a_failing_read_still_reports_gits_own_reason(big: Path) -> None:
    with pytest.raises(GitError) as err:
        safe_git(big, ["cat-file", "blob", "HEAD:missing.bin"])
    assert "missing.bin" in str(err.value)


# critic review (PR 5a): the bound keeps safe_git's text reading as it was, so no caller sees a stray \r
def test_safe_git_reads_text_with_universal_newlines_and_safe_git_bytes_byte_for_byte(big: Path) -> None:
    (big / "crlf.txt").write_bytes(b"a\r\nb\rc\n")
    git(big, "add", "-A")
    git(big, *IDENTITY, "commit", "-q", "-m", "chore: line endings")
    assert safe_git(big, ["cat-file", "blob", "HEAD:crlf.txt"]) == "a\nb\nc"
    assert safe_git_bytes(big, ["cat-file", "blob", "HEAD:crlf.txt"]) == b"a\r\nb\rc\n"
