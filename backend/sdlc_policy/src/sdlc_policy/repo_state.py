"""`RepoState`: the run state the stateful rules read, from the run's worktree on the host, which the sandbox mounts at
`/workspace` (owner 2026-12-22: the runtime injects the resolver). Reads are lazy: building one does no I/O."""

import json
import os
import posixpath
from collections import deque
from pathlib import Path

from sdlc_policy.paths import WORKTREE

MAX_LINKS = 40  # as Linux's own limit on links followed in one path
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
        """`State.resolve`, component by component: a link's absolute target is read in the sandbox, so `/workspace/x`
        is the worktree's `x` and any other is outside; `..` above the worktree is outside."""
        path = posixpath.normpath(path)
        if path != WORKTREE and not path.startswith(WORKTREE + "/"):
            return None
        pending = deque(path[len(WORKTREE) :].split("/"))
        done: list[str] = []
        links = 0
        while pending:
            name = pending.popleft()
            if name in ("", "."):
                continue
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
                target = posixpath.normpath(target)
                if target != WORKTREE and not target.startswith(WORKTREE + "/"):
                    return None
                done, target = [], target[len(WORKTREE) :]
            pending.extendleft(reversed(target.split("/")))
        return posixpath.join(WORKTREE, *done)
