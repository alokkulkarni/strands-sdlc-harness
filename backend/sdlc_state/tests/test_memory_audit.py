"""The memory audit log (REQ-STA-006, SDD §8, D-52; owner's layout for PR 6a).

New tests: sdlc-harness `21adf8c` has no long-term memory. A maintainer's deletion of a memory entry appends a record
to one hash-chained log per repository, `.harness/audit/memory/deletions.jsonl` on its state branch, written with git
plumbing, so it never appears in a working tree. A record names the maintainer, the agent role, the time and the
entry's SHA-256, never its content; `audit verify` checks the chain, and a broken chain refuses the next record, as
the CLI's own chains do.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from scratch import STATE, configure, git, onboarded
from sdlc_state import audit
from sdlc_state.audit import MEMORY_LOG, audit_verify, record_memory_deletion
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import commit_files
from sdlc_state.state import StateError, Write, state_file, state_tip, write_state

ENTRY = hashlib.sha256(b"the entry's text").hexdigest()
AT = datetime(2026, 12, 17, 9, 30, 0, 123000, tzinfo=UTC)
WHERE = f"{STATE}:{MEMORY_LOG}"


def log(repo: Path) -> list[dict[str, object]]:
    tip = state_tip(repo, STATE)
    text = state_file(repo, tip, MEMORY_LOG) if tip else None
    return [json.loads(line) for line in (text or "").split("\n") if line]


def rewrite(repo: Path, text: str) -> None:
    """Commits `text` as the memory log on the local state branch (a hand edit, as an attacker would make one)."""
    tip = git(repo, "rev-parse", STATE)
    commit = commit_files(repo, {MEMORY_LOG: text}, "edit", tip)
    git(repo, "update-ref", f"refs/heads/{STATE}", commit, tip)


def test_a_deletion_is_recorded_on_the_state_branch_never_in_the_working_tree(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    head = git(repo, "rev-parse", "HEAD")
    seq = record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    assert seq == 1
    [record] = log(repo)
    assert list(record) == ["seq", "at", "event", "maintainer", "agent", "entrySha256", "prevHash", "hash"]
    assert record == {
        "seq": 1,
        "at": "2026-12-17T09:30:00.123Z",
        "event": "memory-delete",
        "maintainer": "@maint",
        "agent": "spec-author",
        "entrySha256": ENTRY,
        "prevHash": "",
        "hash": record["hash"],
    }
    body = {k: v for k, v in record.items() if k != "hash"}
    assert record["hash"] == hashlib.sha256(json.dumps(body, separators=(",", ":")).encode()).hexdigest()
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "status", "--porcelain") == ""
    assert not (repo / ".harness/audit").exists()


def test_deletions_chain_and_audit_verify_checks_the_log(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    other = hashlib.sha256(b"another entry").hexdigest()
    assert record_memory_deletion(repo, maintainer="@other", agent="critic", entry_sha256=other) == 2
    first, second = log(repo)
    assert (second["seq"], second["prevHash"], second["agent"]) == (2, first["hash"], "critic")
    r = audit_verify(repo)
    assert (r.ok, r.files, r.records) == (True, 1, 2)


def test_a_tampered_log_fails_verify_and_refuses_the_next_deletion(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    lines = state_file(repo, git(repo, "rev-parse", STATE), MEMORY_LOG)
    assert lines is not None
    rewrite(repo, lines.replace('"@maint"', '"@someone"', 1) + "\n")
    assert audit_verify(repo).failures == [f"{WHERE}:1: the record was changed (hash)"]
    tip = git(repo, "rev-parse", STATE)
    with pytest.raises(RefusedError, match=r"cannot record memory-delete: .*:1: the record was changed"):
        record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY)
    assert git(repo, "rev-parse", STATE) == tip


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"maintainer": "@maint", "agent": "spec-author", "entry_sha256": "abc"}, "entry"),
        ({"maintainer": "@maint", "agent": "spec-author", "entry_sha256": ENTRY.upper()}, "entry"),
        ({"maintainer": "", "agent": "spec-author", "entry_sha256": ENTRY}, "maintainer"),
        ({"maintainer": "@maint", "agent": "../x", "entry_sha256": ENTRY}, "agent"),
        ({"maintainer": "@maint", "agent": "Spec", "entry_sha256": ENTRY}, "agent"),
    ],
)
def test_a_malformed_deletion_is_refused_before_anything_is_written(
    tmp_path: Path, fields: dict[str, Any], named: str
) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    tip = git(repo, "rev-parse", STATE)
    with pytest.raises(ValueError, match=named):
        record_memory_deletion(repo, **fields)
    assert git(repo, "rev-parse", STATE) == tip


def test_with_origin_each_writer_chains_on_the_tip_origin_holds(tmp_path: Path) -> None:
    repo, origin = onboarded(tmp_path)
    assert origin is not None
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    second = tmp_path / "second"
    git(tmp_path, "clone", "-q", str(origin), str(second))
    configure(second, "Other", "other@example.invalid")
    git(second, "fetch", "-q", "origin", f"{STATE}:{STATE}")
    git(second, "switch", "-q", "develop")
    record_memory_deletion(repo, maintainer="@maint", agent="critic", entry_sha256=ENTRY)
    # the second clone's local state branch is one record behind: the write fetches origin's tip and chains on it
    assert record_memory_deletion(second, maintainer="@other", agent="spec-author", entry_sha256=ENTRY) == 3
    held = git(tmp_path, "--git-dir", str(origin), "show", f"{STATE}:{MEMORY_LOG}").split("\n")
    assert [json.loads(line)["seq"] for line in held] == [1, 2, 3]
    assert audit_verify(repo).ok


def test_without_a_state_branch_or_config_nothing_is_written(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    git(repo, "branch", "-q", "-D", STATE)
    with pytest.raises(StateError, match="sdlc init"):
        record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY)
    assert audit_verify(repo).ok  # nothing recorded yet
    (repo / ".harness/config.yaml").unlink()
    with pytest.raises(UsageError, match="sdlc init"):
        record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY)


def test_a_memory_log_too_large_to_read_fails_verify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    monkeypatch.setattr("sdlc_state.audit.MAX_LOG_BYTES", 10)
    failures = audit_verify(repo).failures
    assert len(failures) == 1
    assert failures[0].startswith(f"{WHERE}: cannot be read")


# Review of PR 6a (critic)


def test_verify_reads_the_memory_log_from_a_subfolder_of_the_checkout(tmp_path: Path) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    (repo / "src").mkdir()
    r = audit_verify(repo / "src")
    assert (r.files, r.records) == (1, 1)


def test_a_write_that_loses_the_race_chains_on_the_winner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, origin = onboarded(tmp_path)
    assert origin is not None
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(origin), str(other))
    configure(other, "Other", "other@example.invalid")
    git(other, "fetch", "-q", "origin", f"{STATE}:{STATE}")
    git(other, "switch", "-q", "develop")
    raced: list[str] = []

    def racing(cwd: Path | str, branch: str, build: Callable[[str], Write[int]]) -> int:
        def before_push() -> None:
            if not raced:  # the other clone lands its record first, once (its own write passes through here too)
                raced.append("other")
                record_memory_deletion(other, maintainer="@other", agent="critic", entry_sha256=ENTRY)

        return write_state(cwd, branch, build, before_push=before_push)

    monkeypatch.setattr(audit, "write_state", racing)
    assert record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY) == 2
    held = [
        json.loads(line)
        for line in git(tmp_path, "--git-dir", str(origin), "show", f"{STATE}:{MEMORY_LOG}").split("\n")
    ]
    assert [(r["seq"], r["maintainer"]) for r in held] == [(1, "@other"), (2, "@maint")]
    assert held[1]["prevHash"] == held[0]["hash"]


def test_a_log_too_large_to_read_refuses_the_next_deletion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, _ = onboarded(tmp_path, remote=False)
    record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY, at=AT)
    tip = git(repo, "rev-parse", STATE)
    monkeypatch.setattr(audit, "MAX_LOG_BYTES", 10)
    with pytest.raises(RefusedError, match=f"cannot record memory-delete: {WHERE} cannot be read"):
        record_memory_deletion(repo, maintainer="@maint", agent="spec-author", entry_sha256=ENTRY)
    assert git(repo, "rev-parse", STATE) == tip
