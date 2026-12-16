"""The squad session and its ULID (carried D-27; carried SDD 02 §5, "Identity and separation of duties").

Ported from sdlc-harness `21adf8c` `packages/cli/test/gates-edges.test.ts` 69 and the squad-session halves of
`gates.test.ts` 191 and 246 and `gates-review.test.ts` 503: what `squadSession` does (mint, reuse the cache, take
HARNESS_SQUAD_SESSION_ID, refuse a malformed one, keep the cache to one squad). Their gate-record halves come with gate
record. The linked-worktree and race cases cover upstream's `sessionsRoot` (DEV-194) and its link-first write.
"""

from __future__ import annotations

import errno
import os
import re
from pathlib import Path

import pytest
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.sessions import CACHE, linked_main, sessions_root, squad_session, ulid

SQS = re.compile(r"^SQS-[a-z][a-z0-9-]*-[0-9A-HJKMNP-TV-Z]{26}$")
GIVEN = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"


@pytest.fixture(autouse=True)
def no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test starts without the variable a run or the person's shell may have set."""
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    put(r, "README.md", "# r\n")
    git(r, "add", "-A")
    git(r, *IDENTITY, "commit", "-q", "-m", "chore: initial")
    return r


# gates-edges.test.ts 69
def test_mints_ulids_in_crockford_base32_time_first() -> None:
    a = ulid(1_700_000_000_000)
    assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", a)
    assert ulid(1_700_000_000_001)[:10] > a[:10]
    assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", ulid())


# gates.test.ts 191 (the squad-session half)
def test_mints_a_squad_session_caches_it_and_reuses_it(repo: Path) -> None:
    first = squad_session(repo, "default")
    assert SQS.match(first)
    assert first.startswith("SQS-default-")
    assert read(repo, CACHE).strip() == first
    assert squad_session(repo, "default") == first
    assert not [p for p in (repo / CACHE).parent.iterdir() if p.name != "current"]  # no temporary file left


# gates.test.ts 246 (the squad-session half)
def test_uses_harness_squad_session_id_when_it_is_set(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", GIVEN)
    assert squad_session(repo, "default") == GIVEN
    assert not (repo / CACHE).exists()
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", "")  # empty is unset
    assert squad_session(repo, "default").startswith("SQS-default-")


# gates-review.test.ts 503 (the squad-session half)
def test_the_cache_belongs_to_one_squad_a_malformed_harness_squad_session_id_is_refused(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    put(repo, CACHE, "SQS-cards-01JB8Z6Q4V9K3M2N7P5R8T0W1X\n")
    mine = squad_session(repo, "default")
    assert mine.startswith("SQS-default-")
    assert read(repo, CACHE).strip() == mine  # another squad's cache is replaced whole
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", "garbage")
    with pytest.raises(UsageError, match=r'HARNESS_SQUAD_SESSION_ID "garbage" is not SQS-<squad>-<ULID>'):
        squad_session(repo, "default")
    # a value with a trailing newline is no session ID either (the pattern holds the whole value)
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", f"{GIVEN}\n")
    with pytest.raises(UsageError, match="is not SQS-<squad>-<ULID>"):
        squad_session(repo, "default")


def test_a_broken_cache_is_replaced(repo: Path) -> None:
    put(repo, CACHE, "not a session\n")
    mine = squad_session(repo, "default")
    assert read(repo, CACHE) == f"{mine}\n"


# security review (CLAUDE.md 19 and 21, repository content is data): a committed `.harness/tmp` link never sends the
# cache's folder, its temporary file or its replacement outside the repository, and a cache there is never read
@pytest.mark.parametrize("outside_holds", ["nothing", "a cached session"])
def test_never_reads_or_writes_the_cache_through_a_committed_link(
    repo: Path, tmp_path: Path, outside_holds: str
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    if outside_holds == "a cached session":
        put(outside, "sessions/current", f"{GIVEN}\n")
    (repo / ".harness").mkdir()
    (repo / ".harness/tmp").symlink_to(outside)
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: a link (fixture)")
    before = {p.relative_to(outside).as_posix(): p.read_bytes() for p in outside.rglob("*") if p.is_file()}
    with pytest.raises(RefusedError) as err:
        squad_session(repo, "default")
    assert (
        str(err.value)
        == ".harness/tmp is a symbolic link; the session cache writes only regular files in the repository"
    )
    assert {p.relative_to(outside).as_posix(): p.read_bytes() for p in outside.rglob("*") if p.is_file()} == before
    assert sorted(p.name for p in outside.rglob("*")) == (["current", "sessions"] if before else [])


def test_a_linked_worktree_shares_its_main_worktrees_session(repo: Path, tmp_path: Path) -> None:
    linked = tmp_path / "linked"
    git(repo, "worktree", "add", "-q", "-b", "side", str(linked))
    assert linked_main(repo) is None
    assert Path(linked_main(linked) or "").resolve() == repo.resolve()
    assert sessions_root(repo) == repo
    from_linked = squad_session(linked, "default")
    assert not (linked / CACHE).exists()
    assert squad_session(repo, "default") == from_linked


def test_outside_a_repository_and_in_a_bare_one_the_root_keeps_its_own_sessions(tmp_path: Path) -> None:
    assert linked_main(tmp_path) is None
    bare = tmp_path / "bare.git"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    work = tmp_path / "work"
    git(tmp_path, "clone", "-q", str(bare), str(work))
    put(work, "a.txt", "a\n")
    git(work, "add", "-A")
    git(work, *IDENTITY, "commit", "-q", "-m", "a")
    git(work, "push", "-q", "origin", "HEAD:main")
    wt = tmp_path / "wt"
    git(bare, "worktree", "add", "-q", str(wt), "main")
    assert linked_main(wt) is None  # the main worktree of a bare repository is none
    assert sessions_root(wt) == wt


def test_a_concurrent_first_call_that_linked_first_wins(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two first calls must agree: the one that links its id into place first wins, the other returns it."""
    theirs = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
    real_link = os.link

    def raced(src: str | Path, dst: str | Path) -> None:
        Path(dst).write_text(f"{theirs}\n")  # the other call got there first
        real_link(src, dst)  # raises FileExistsError, as the race does

    monkeypatch.setattr(os, "link", raced)
    assert squad_session(repo, "default") == theirs
    assert read(repo, CACHE) == f"{theirs}\n"
    assert not [p for p in (repo / CACHE).parent.iterdir() if p.name != "current"]


def test_without_hard_links_the_cache_is_created_exclusively(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_links(src: str | Path, dst: str | Path) -> None:
        raise OSError(errno.EPERM, "no hard links here")

    monkeypatch.setattr(os, "link", no_links)
    mine = squad_session(repo, "default")
    assert read(repo, CACHE) == f"{mine}\n"
    # the next call reads the cache the exclusive create wrote
    assert squad_session(repo, "default") == mine


def test_without_hard_links_a_concurrent_first_call_wins_too(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    theirs = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"

    def no_links(src: str | Path, dst: str | Path) -> None:
        Path(dst).write_text(f"{theirs}\n")  # the other call created it meanwhile
        raise OSError(errno.EPERM, "no hard links here")

    monkeypatch.setattr(os, "link", no_links)
    assert squad_session(repo, "default") == theirs


def test_without_hard_links_another_squads_cache_is_replaced(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    put(repo, CACHE, "SQS-cards-01JB8Z6Q4V9K3M2N7P5R8T0W1X\n")

    def no_links(src: str | Path, dst: str | Path) -> None:
        raise OSError(errno.EPERM, "no hard links here")

    monkeypatch.setattr(os, "link", no_links)
    monkeypatch.setattr("sdlc_state.sessions._WAITS", 2)
    mine = squad_session(repo, "default")
    assert mine.startswith("SQS-default-")
    assert read(repo, CACHE) == f"{mine}\n"


def test_an_exclusive_create_that_fails_otherwise_raises(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_links(src: str | Path, dst: str | Path) -> None:
        raise OSError(errno.EPERM, "no hard links here")

    real_open = os.open

    def read_only(path: str | Path, flags: int, mode: int = 0o777) -> int:
        if flags & os.O_EXCL:
            raise OSError(errno.EROFS, "read-only file system")
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "link", no_links)
    monkeypatch.setattr(os, "open", read_only)
    with pytest.raises(OSError, match="read-only"):
        squad_session(repo, "default")
    assert not (repo / CACHE).exists()
    assert not list((repo / CACHE).parent.iterdir())  # the temporary file is gone
