"""`RepoState`: the run state the stateful rules read, from the run's worktree on the host, which the sandbox mounts at
`/workspace` (owner 2026-12-22: the runtime injects the resolver). Reads are lazy: building one does no I/O."""

import json
import os
import posixpath
import shutil
import subprocess
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from sdlc_policy.paths import WORKTREE

MAX_LINKS = 40  # as Linux's own limit on links followed in one path
MAX_ADDED = 8 * 1024 * 1024  # characters a commit may add for deny-secrets to read
_GIT = shutil.which("git") or "git"
_LITERAL = {"GIT_LITERAL_PATHSPECS": "1", "GIT_OPTIONAL_LOCKS": "0"}
_MISSING = object()


def _json(path: Path) -> object:
    """A file's JSON, `_MISSING` when there is no file; raises `ValueError` when it does not parse."""
    if not path.is_file():
        return _MISSING
    return json.loads(path.read_text(encoding="utf-8"))


class RepoState:
    def __init__(self, root: Path | str) -> None:
        self._root = Path(root)

    def frozen(self) -> dict[str, str]:
        """sdlc-harness spec-integrity's reading of `.harness/changes/*/spec-freeze.json`: a record binds its `files`
        (never its `inputs`) while its change's plan is neither complete nor abandoned; a plan it cannot read leaves
        the record binding; a record it cannot read raises."""
        changes = self._root / ".harness" / "changes"
        found: dict[str, str] = {}
        for folder in sorted(changes.iterdir()) if changes.is_dir() else ():
            try:
                record = _json(folder / "spec-freeze.json")
            except ValueError:
                record = None
            if record is _MISSING:
                continue
            files = record.get("files", {}) if isinstance(record, dict) else None
            if not isinstance(files, dict):
                raise ValueError(
                    f"{folder.name}'s spec-freeze.json cannot be read, so what it freezes is unknown: every write "
                    "waits until it is restored (git restore)"
                )
            try:
                plan = _json(folder / "plan.json")
            except ValueError:
                plan = None
            if isinstance(plan, dict) and plan.get("status") in ("complete", "abandoned"):
                continue
            found.update((name, folder.name) for name in files)
        return found

    def resolve(self, path: str) -> str | None:
        """`State.resolve`, component by component and never normalised first: each `..` applies to what the links
        before it reached; a link's absolute target is read in the sandbox (`/workspace/x` is the worktree's `x`, any
        other is outside); `..` above the worktree is outside."""
        rest = _sandbox(path)
        if rest is None:
            return None
        pending = deque(rest)
        done: list[str] = []
        links = 0
        while pending:
            name = pending.popleft()
            if name == "..":
                if not done:
                    return None
                done.pop()
                continue
            host = self._root.joinpath(*done, name)
            if not host.is_symlink():
                done.append(name)
                continue
            links += 1
            if links > MAX_LINKS:
                raise ValueError(f"{path} leads through links too deep to follow: name the file itself")
            target = os.readlink(host)
            if target.startswith("/"):
                inner = _sandbox(target)
                if inner is None:
                    return None
                done, parts = [], inner
            else:
                parts = [part for part in target.split("/") if part not in ("", ".")]
            pending.extendleft(reversed(parts))
        return posixpath.join(WORKTREE, *done)

    def committed(self, paths: Sequence[str]) -> dict[str, str]:
        """`State.committed`, from `git status` and `git diff HEAD` with literal pathspecs, and with nothing a
        repository's config could run (no external diff, textconv or fsmonitor). An untracked link adds its target,
        never what it points at: this runs on the host."""
        status = self._git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--", *paths)
        found: dict[str, str] = {}
        tracked: list[str] = []
        for entry in filter(None, status.split("\0")):
            code, name = entry[:2], entry[3:]
            if code == "??":
                found[name] = self._untracked(name)
            else:
                found[name] = ""
                tracked.append(name)
        if tracked:
            diff = self._git("diff", "--no-color", "--no-ext-diff", "--no-textconv", "-U0", "HEAD", "--", *tracked)
            current = ""
            for line in diff.splitlines(keepends=True):
                if line.startswith("+++ "):
                    header = line[4:].rstrip("\n")
                    if header.startswith('"'):
                        raise ValueError(f"git quotes the file name {header}: the commit cannot be read")
                    current = header[2:] if header.startswith("b/") else ""
                elif line.startswith("+") and current in found:
                    found[current] += line[1:]
        if sum(len(text) for text in found.values()) > MAX_ADDED:
            raise ValueError(f"the commit adds more than {MAX_ADDED} characters: commit fewer files at once")
        return found

    def _untracked(self, name: str) -> str:
        file = self._root / name
        if file.is_symlink():
            return os.readlink(file)
        with file.open("rb") as handle:
            data = handle.read(MAX_ADDED + 1)
        return data.decode("utf-8", "replace")

    def _git(self, *args: str) -> str:
        command = [_GIT, "-c", "core.quotePath=false", "-c", "core.fsmonitor=false", "-C", str(self._root), *args]
        done = subprocess.run(  # noqa: S603  (fixed arguments; paths after --, literal)
            command, capture_output=True, text=True, check=False, timeout=10, env={**os.environ, **_LITERAL}
        )
        if done.returncode != 0:
            raise ValueError(f"git {args[0]} failed: {done.stderr.strip()[:200]}")
        return done.stdout


def _sandbox(path: str) -> list[str] | None:
    """The components after `/workspace` of an absolute sandbox path, as written (`..` kept), or None for any other."""
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not path.startswith("/") or not parts or parts[0] != WORKTREE.strip("/"):
        return None
    return parts[1:]
