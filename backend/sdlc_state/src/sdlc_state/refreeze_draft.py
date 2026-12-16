"""A re-freeze from a draft (carried D-45, SDD 02 §7, §13; REQ-ORC-002, REQ-GOV-010).

Ported from sdlc-harness `21adf8c` `packages/cli/src/refreeze-draft.ts`, with `strictFrontmatter` from `intent.ts`.
The authors write the new version of the frozen files they change under `docs/proposals/<change-id>/supersede-<n>/`,
at each file's path relative to `docs/specs/<change-id>/`; a fresh critic reviews the commit that holds it, a listed
approver approves that commit, and `freeze(..., supersede=True)` copies the draft, as committed, into the spec folder
byte for byte. An edit in place is never re-frozen: each refusal names the draft path to use instead.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_yaml

from sdlc_state.errors import RefusedError
from sdlc_state.git import GitError, git, safe_git
from sdlc_state.plan_dag import CHANGES
from sdlc_state.repo_files import MAX_FILE_BYTES, read_regular

_FRONT_OPENS = re.compile(r"---[ \t]*\n")
_FRONT = re.compile(r"---[ \t]*\n(?:([\s\S]*?)\n)?---[ \t]*(?:\n|\Z)")
_ARCHIVED = re.compile(r"spec-freeze-([0-9]+)\.json")


def draft_root(change_id: str) -> str:
    return f"docs/proposals/{change_id}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha256(root: Path, rel: str) -> str | None:
    """A repository file's SHA-256; None when there is no file, "" (never a hash) when it cannot be read as a regular
    file of the repository (a link, in a linked folder, a FIFO, over the size limit)."""
    try:
        data = read_regular(root / rel, MAX_FILE_BYTES, root=root)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return ""
    return "" if data is None else sha256(data)


def strict_frontmatter(text: str, path: str) -> dict[str, Any]:
    """Chain metadata read strictly (SDD 02 §13): CRLF read as LF; no frontmatter is {}; a block that is unclosed, not
    valid YAML or not a mapping is refused, never read as empty."""
    lf = re.sub(r"\r\n?", "\n", text.removeprefix("﻿"))
    if not _FRONT_OPENS.match(lf):
        return {}
    m = _FRONT.match(lf)
    parsed: object = None
    try:
        parsed = parse_yaml(m.group(1) or "") if m else None
        parsed = {} if m and parsed is None else parsed
    except DataError:
        parsed = None
    if not isinstance(parsed, dict):
        raise RefusedError(f"{path} has invalid frontmatter: fix the block between the --- lines")
    return parsed


def next_supersede(root: Path, change_id: str) -> int:
    """The next re-freeze's number: one more than the freeze records archived in the change's `history/`."""
    history = root / CHANGES / change_id / "history"
    taken = [
        int(m.group(1)) for f in (history.iterdir() if history.is_dir() else ()) if (m := _ARCHIVED.fullmatch(f.name))
    ]
    return max(taken, default=0) + 1


def spec_files_at_head(root: Path, change_id: str) -> list[str]:
    """The spec folder's files at HEAD."""
    out = safe_git(root, ["ls-tree", "-r", "-z", "--name-only", "HEAD", "--", f"docs/specs/{change_id}/"])
    return [p for p in out.split("\0") if p]


def in_place_problems(
    root: Path,
    change_id: str,
    record: Mapping[str, str],
    spec_files: list[str],
    is_spec_file: Callable[[str], bool],
) -> list[str]:
    """Frozen files changed, and spec files added, in place since the freeze (carried D-45 (5)): never re-frozen; each
    names the draft path to use instead. `spec_files` are the spec folder's files at HEAD."""
    spec = f"docs/specs/{change_id}"
    folder = f"{draft_root(change_id)}/supersede-{next_supersede(root, change_id)}"
    out: list[str] = []
    for path, expected in record.items():
        now = file_sha256(root, path)
        if now is None:
            out.append(
                f"{path} was removed in place: restore it; a re-freeze never removes a frozen file (supersede an ADR "
                "with a new one in the draft); removing one is a new change"
            )
        elif path == f"{spec}/intent.md" and now != expected:
            out.append(
                f"{path} was changed in place: restore it; the intent is accepted on its own PR, and a changed intent "
                "is a new intent and change"
            )
        elif now != expected:
            out.append(
                f"{path} was changed in place since the freeze: restore it as frozen and put the new version in the "
                f"draft {folder}/{path[len(spec) + 1 :]}, which the re-freeze (--supersede) applies once it is "
                "reviewed and approved"
            )
    for path in spec_files:
        if is_spec_file(path) and path not in record:
            out.append(
                f"{path} is not in the freeze record: a spec file added in place; move it into the draft "
                f"{folder}/{path[len(spec) + 1 :]}"
            )
    return out


def unstage(root: Path, paths: list[str]) -> None:
    """The index back to HEAD for `paths`, best effort: a failed commit staged them."""
    try:
        git(root, ["reset", "-q", "--", *paths])
    except GitError:
        pass  # nothing staged, or the index is what failed: the files are back either way
