"""The state branch (carried ADR-0003, sdlc-harness D-28): `ids/next-change-id` and `features/<change-id>.json`.

Ported from sdlc-harness `21adf8c` `packages/cli/src/state.ts`. Writes never touch the working tree: commits are built
with plumbing and pushed without force, so a concurrent writer makes the push fail and the writer re-reads and
retries. Without a remote, the local ref is compared and swapped instead.
"""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from sdlc_state.git import (
    RECEIVE_PACK,
    UPLOAD_PACK,
    GitError,
    commit_files,
    git,
    git_ok,
    has_remote,
    ref_exists,
    safe_git,
)

MAX_ATTEMPTS = 8
_REJECTED = re.compile(r"rejected|non-fast-forward|fetch first|stale info")


class StateError(Exception):
    """The state branch is missing or holds something the library cannot use."""


@dataclass(frozen=True)
class StateBranch:
    """What `ensure_state_branch` did: made the branch, pushed it to origin, both or neither."""

    created: bool
    pushed: bool


@dataclass(frozen=True)
class Write[T]:
    """One state write built on a tip: the files to commit, its message and its result."""

    files: Mapping[str, str]
    message: str
    result: T


def _remote_ref(branch: str) -> str:
    return f"refs/remotes/origin/{branch}"


def on_origin(cwd: Path | str, branch: str) -> bool:
    """True when origin has the branch (an explicit refspec works in a single-branch clone too)."""
    return git(cwd, ["ls-remote", UPLOAD_PACK, "--heads", "origin", f"refs/heads/{branch}"]) != ""


def fetch_branch(cwd: Path | str, branch: str) -> None:
    """Fetches one branch from origin into `refs/remotes/origin/<branch>`."""
    git(cwd, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:{_remote_ref(branch)}"])


def _missing(branch: str) -> StateError:
    return StateError(f"state branch {branch} is missing; run sdlc init")


def _check_branch(cwd: Path | str, name: str) -> None:
    """Refuses a state branch name git would not take as a branch, before it reaches a refspec (fail closed)."""
    if not name or name.startswith("-") or not git_ok(cwd, ["check-ref-format", "--branch", name]):
        raise StateError(f"{name!r} is not a valid branch name")


def ensure_state_branch(cwd: Path | str, state_branch: str) -> StateBranch:
    """Creates the orphan state branch with the counter at 1, locally and on origin; takes origin's when it has one."""
    _check_branch(cwd, state_branch)
    remote = has_remote(cwd)
    remote_has = remote and on_origin(cwd, state_branch)
    if remote_has:
        fetch_branch(cwd, state_branch)
    local = f"refs/heads/{state_branch}"
    if ref_exists(cwd, local):
        if remote and not remote_has:
            git(cwd, ["push", "-q", RECEIVE_PACK, "origin", f"{local}:{local}"])
            return StateBranch(created=False, pushed=True)
        return StateBranch(created=False, pushed=False)
    if remote_has:
        git(cwd, ["update-ref", local, _remote_ref(state_branch), ""])
        return StateBranch(created=False, pushed=False)
    commit = commit_files(
        cwd,
        {"ids/next-change-id": "1\n", "features/.gitkeep": ""},
        "chore(harness): initialise harness-state (D-28)",
    )
    git(cwd, ["update-ref", local, commit, ""])
    if remote:
        git(cwd, ["push", "-q", RECEIVE_PACK, "origin", f"{local}:{local}"])
    return StateBranch(created=True, pushed=remote)


def _push_unless_rejected(cwd: Path | str, spec: str) -> str | None:
    """Pushes; None when it landed, git's reason when origin rejected it (someone else may have written first).
    Other failures raise."""
    try:
        git(cwd, ["push", "-q", RECEIVE_PACK, "origin", spec])
    except GitError as err:
        if _REJECTED.search(err.stderr):
            return err.stderr.strip()
        raise
    return None


def write_state[T](
    cwd: Path | str,
    state_branch: str,
    build: Callable[[str], Write[T]],
    before_push: Callable[[], None] | None = None,
) -> T:
    """One optimistic write: read the tip, build a commit, land it. Only a rejected push is retried, so a write that
    reached origin is never repeated. `before_push` is a test seam for forcing a race."""
    _check_branch(cwd, state_branch)
    remote = has_remote(cwd)
    target = f"refs/heads/{state_branch}"
    tip_ref = _remote_ref(state_branch) if remote else target
    reason = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if remote:
            try:
                fetch_branch(cwd, state_branch)
            except GitError:
                if not on_origin(cwd, state_branch):
                    raise _missing(state_branch) from None
                raise
        if not ref_exists(cwd, tip_ref):
            raise _missing(state_branch)
        tip = git(cwd, ["rev-parse", tip_ref])
        w = build(tip)
        commit = commit_files(cwd, w.files, w.message, tip)
        if before_push:
            before_push()
        if remote:
            rejected = _push_unless_rejected(cwd, f"{commit}:{target}")
        else:
            rejected = None if git_ok(cwd, ["update-ref", target, commit, tip]) else f"{target} moved"
        if rejected is None:
            if remote:
                git(cwd, ["update-ref", target, commit])
            return w.result
        reason = rejected
        time.sleep((20 * attempt + random.randrange(30)) / 1000)  # noqa: S311 - jitter, not a secret
    raise StateError(f"could not write {state_branch} after {MAX_ATTEMPTS} attempts: {reason}")


def state_tip(cwd: Path | str, state_branch: str, *, fetch: bool = True) -> str | None:
    """The state branch's tip, fetched from origin when there is one (`fetch=False`: the last fetched copy); None when
    there is no state branch."""
    remote = has_remote(cwd)
    if fetch and remote and on_origin(cwd, state_branch):
        fetch_branch(cwd, state_branch)
    ref = _remote_ref(state_branch) if remote else f"refs/heads/{state_branch}"
    return git(cwd, ["rev-parse", ref]) if ref_exists(cwd, ref) else None


def state_file(cwd: Path | str, tip: str, path: str) -> str | None:
    """A file on the state branch at `tip` (trimmed), read without the repository's git config; None when absent or
    not UTF-8 (state files are JSON text, so such a file is unreadable)."""
    try:
        return safe_git(cwd, ["show", f"{tip}:{path}"])
    except (GitError, UnicodeDecodeError):
        return None


def _change_id(n: int) -> str:
    return f"CHG-{n:04d}"


def allocate_change_id(
    cwd: Path | str,
    *,
    state_branch: str,
    feature: Callable[[str], object],
    before_push: Callable[[], None] | None = None,
) -> str:
    """Allocates the next change ID and writes its index entry in the same commit on the state branch."""

    def build(tip: str) -> Write[str]:
        text = state_file(cwd, tip, "ids/next-change-id") or ""
        if not re.fullmatch(r"[1-9][0-9]*", text):
            raise StateError("ids/next-change-id is not a positive integer")
        n = int(text)
        change = _change_id(n)
        return Write(
            files={
                "ids/next-change-id": f"{n + 1}\n",
                f"features/{change}.json": f"{json.dumps(feature(change), indent=2, ensure_ascii=False)}\n",
            },
            message=f"chore(harness): allocate {change}",
            result=change,
        )

    return write_state(cwd, state_branch, build, before_push)


def set_feature_status(
    cwd: Path | str,
    state_branch: str,
    change_id: str,
    status: str,
    extra: Mapping[str, str] | None = None,
    links: Mapping[str, str] | None = None,
) -> bool:
    """Sets a change's index entry's status, with the fields of `extra` and the `links` added to its links (upstream's
    `setFeatureStatus`); False when it already had that status and those links (nothing written)."""
    path = f"features/{change_id}.json"
    tip = state_tip(cwd, state_branch)
    now = state_file(cwd, tip, path) if tip else None
    if now is not None:
        was = json.loads(now)
        had = was.get("links") if isinstance(was.get("links"), dict) else {}
        if was.get("status") == status and all(had.get(k) == v for k, v in (links or {}).items()):
            return False

    def build(tip: str) -> Write[bool]:
        text = state_file(cwd, tip, path)
        if text is None:
            raise StateError(f"{path} is not on {state_branch}")
        record = {**json.loads(text), "status": status, **(extra or {})}
        if links:
            had = record.get("links")
            record["links"] = {**(had if isinstance(had, dict) else {}), **links}
        return Write(
            files={path: f"{json.dumps(record, indent=2, ensure_ascii=False)}\n"},
            message=f"chore(harness): {change_id} {status}",
            result=True,
        )

    return write_state(cwd, state_branch, build)


def abandon_change(cwd: Path | str, state_branch: str, change_id: str, reason: str) -> None:
    """Marks a change's index entry abandoned (carried SH-02 §6; D-52 ports it for `plan create`'s rollback). Upstream
    also frees the change's intent; intents are M13 (carried REQ-ORC-012)."""
    path = f"features/{change_id}.json"

    def build(tip: str) -> Write[None]:
        text = state_file(cwd, tip, path)
        if text is None:
            raise StateError(f"{path} is not on {state_branch}")
        record = {**json.loads(text), "status": "abandoned"}
        return Write(
            files={path: f"{json.dumps(record, indent=2, ensure_ascii=False)}\n"},
            message=f"chore(harness): abandon {change_id} ({reason})",
            result=None,
        )

    write_state(cwd, state_branch, build)
