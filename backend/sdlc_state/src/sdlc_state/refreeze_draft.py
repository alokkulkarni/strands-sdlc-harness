"""A re-freeze from a draft (carried D-45, SDD 02 §7, §13; REQ-ORC-002, REQ-GOV-010).

Ported from sdlc-harness `21adf8c` `packages/cli/src/refreeze-draft.ts`, with `strictFrontmatter` from `intent.ts`.
The authors write the new version of the frozen files they change under `docs/proposals/<change-id>/supersede-<n>/`,
at each file's path relative to `docs/specs/<change-id>/`; a fresh critic reviews the commit that holds it, a listed
approver approves that commit, and `freeze(..., supersede=True)` copies the draft, as committed, into the spec folder
byte for byte. An edit in place is never re-frozen: each refusal names the draft path to use instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_yaml
from sdlc_core.schemas import validate_schema

from sdlc_state.errors import RefusedError
from sdlc_state.git import GitError, git, safe_git, safe_git_bytes
from sdlc_state.plan_dag import CHANGES
from sdlc_state.repo_files import MAX_FILE_BYTES, NOT_REGULAR, read_regular
from sdlc_state.solution_arch import SOLUTION_DOC

_FRONT_OPENS = re.compile(r"---[ \t]*\n")
_FRONT = re.compile(r"---[ \t]*\n(?:([\s\S]*?)\n)?---[ \t]*(?:\n|\Z)")
_ARCHIVED = re.compile(r"spec-freeze-([0-9]+)\.json")
_SHA = re.compile(r"[0-9a-f]{40}")
# the largest draft file read (a spec file is kilobytes) and the most entries a draft may hold
MAX_BLOB = 16 * 1024 * 1024
MAX_ENTRIES = 1000


def draft_root(change_id: str) -> str:
    return f"docs/proposals/{change_id}"


def draft_target(change_id: str, path: str) -> tuple[str, str] | None:
    """A re-freeze draft's file: its folder (`docs/proposals/<id>/supersede-<n>`) and the spec file it stands for, or
    None when `path` is not in a draft folder."""
    root = f"{draft_root(change_id)}/"
    if not path.startswith(root):
        return None
    folder, _, rest = path[len(root) :].partition("/")
    if not re.fullmatch(r"supersede-[1-9][0-9]*", folder) or not rest:
        return None
    return f"{root}{folder}", f"docs/specs/{change_id}/{rest}"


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


@dataclass(frozen=True)
class DraftFile:
    path: str
    target: str
    data: bytes


@dataclass(frozen=True)
class Draft:
    folder: str
    commit: str  # the approval's reviewed commit: the draft as the person approved it
    files: list[DraftFile]


@dataclass(frozen=True)
class _Entry:
    mode: str
    kind: str
    oid: str
    path: str


def _entries(raw: bytes) -> list[_Entry]:
    """`git ls-tree -z` output: `<mode> <type> <oid>\t<path>` per entry, NUL-separated; a path's bytes kept."""
    out: list[_Entry] = []
    for line in raw.decode("utf-8", "surrogateescape").split("\0"):
        meta, tab, path = line.partition("\t")
        if tab:
            mode, kind, oid = [*meta.split(" "), "", ""][:3]
            out.append(_Entry(mode, kind, oid, path))
    return out


def _current(root: Path, rel: str) -> bytes | None:
    """A repository file's bytes as it is now, or None when it is not there; refused when it is a link, not a regular
    file or over the size limit (read as data, CLAUDE.md rules 19, 21)."""
    try:
        data = read_regular(root / rel, MAX_FILE_BYTES, root=root)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as err:
        raise RefusedError(f"{rel} {NOT_REGULAR}") from err
    if data is None:
        raise RefusedError(f"{rel} is over {MAX_FILE_BYTES} bytes: a spec file is kilobytes")
    return data


def link_on_path(root: Path, target: str) -> str | None:
    """What stops a copy to `target`: a symbolic link, a file in place of a folder or a folder in place of the file, on
    any part from `docs/` down; None when nothing does (a part not there yet, the copy creates it)."""
    parts = target.split("/")
    for i in range(1, len(parts) + 1):
        p = "/".join(parts[:i])
        try:
            mode = os.lstat(root / p).st_mode
        except FileNotFoundError:
            return None
        if stat.S_ISLNK(mode):
            return f"{p} is a symbolic link"
        if i < len(parts) and not stat.S_ISDIR(mode):
            return f"{p} is not a folder"
        if i == len(parts) and not stat.S_ISREG(mode):
            return f"{p} is not a regular file"
    return None


def _tree(root: Path, rev: str, folder: str) -> str:
    try:
        return safe_git(root, ["rev-parse", "--verify", "--quiet", f"{rev}:{folder}"])
    except GitError:
        return ""


def _unbound(root: Path, commit: str | None, folder: str, frozen_set: list[str], who: str) -> str | None:
    """Why `commit` does not bind the draft (carried D-45), or None: it is in this branch, holds HEAD's draft tree, and
    no later commit changed the draft or the frozen files."""
    try:
        if not commit or not _SHA.fullmatch(commit):
            raise GitError([], "no commit")
        safe_git(root, ["merge-base", "--is-ancestor", commit, "HEAD"])
    except GitError:
        return f"{who} names no commit of this branch that holds the draft {folder}/"
    then = _tree(root, commit, folder)
    if not then:
        return (
            f"{who} (commit {commit[:7]}) does not hold the draft {folder}/: ask for it again on the head that holds it"
        )
    changed = then != _tree(root, "HEAD", folder) or safe_git(
        root, ["rev-list", f"{commit}..HEAD", "--", folder, *frozen_set]
    )
    return f"the draft or the spec changed after {who}: ask for it again on the head" if changed else None


def draft_to_apply(
    root: Path,
    *,
    change_id: str,
    spec_node: str | None,
    approval: Mapping[str, Any],
    critic: Mapping[str, Any] | None,
    critic_issues: list[str],
    record: Mapping[str, str],
    frozen_set: list[str],
    is_spec_file: Callable[[str], bool],
) -> Draft | None:
    """The draft a re-freeze applies (carried D-45), every check made before anything is written; None when the change
    has no draft folder (then an edit in place is refused, D-45 (5)). `critic_issues` are the critic review's problems
    under the verdict rules."""
    base = draft_root(change_id)
    spec = f"docs/specs/{change_id}"
    tracked = [
        e
        for e in _entries(safe_git_bytes(root, ["ls-tree", "-z", "HEAD", "--", f"{base}/"]))
        if e.path[len(base) + 1 :].startswith("supersede-")
    ]
    expected = f"supersede-{next_supersede(root, change_id)}"
    folder = f"{base}/{expected}"
    # A draft is what HEAD holds; anything in a supersede-* folder not yet committed is refused, and an empty folder
    # (which git does not hold) or a file elsewhere in docs/proposals/<id>/ is no draft. -z: `XY <path>` per entry.
    status = safe_git_bytes(root, ["status", "--porcelain", "-z", "--untracked-files=all", "--", f"{base}/"])
    if any(e[3:].startswith(f"{base}/supersede-") for e in status.decode("utf-8", "surrogateescape").split("\0")):
        raise RefusedError(f"commit {base}/ (the draft {folder}/) before freezing it")
    names = sorted(e.path[len(base) + 1 :] for e in tracked)
    if not names:
        return None
    if names != [expected]:
        raise RefusedError(
            f"this re-freeze's draft is {folder}/; {base}/ holds {', '.join(names)}: keep only that folder"
        )
    if tracked[0].kind != "tree":
        raise RefusedError(f"{folder} is not a folder")

    listing = _entries(safe_git_bytes(root, ["ls-tree", "-r", "-z", "HEAD", "--", f"{folder}/"]))
    if len(listing) > MAX_ENTRIES:
        raise RefusedError(f"the draft {folder}/ holds more than {MAX_ENTRIES} entries")
    spec_files = spec_files_at_head(root, change_id)
    problems: list[str] = []
    picked: list[_Entry] = []
    for e in listing:
        rel = e.path[len(folder) + 1 :]
        target = f"{spec}/{rel}"
        twin = next((p for p in spec_files if p != target and p.lower() == target.lower()), None)
        if any(seg.lower() in ("", ".", "..", ".git") for seg in rel.split("/")) or "\\" in rel:
            problems.append(f"{rel} is not a plain path: a draft path has no empty, ., .. or .git segment")
        elif e.mode == "120000":
            problems.append(f"{rel} is a symbolic link: a draft holds regular files")
        elif e.mode != "100644" or e.kind != "blob":
            problems.append(f"{rel} is not a regular file (mode {e.mode}): a draft holds regular files")
        elif rel == "intent.md":
            problems.append(
                "intent.md is accepted on its own PR (intent-accepted): a draft never holds it; a changed intent is a "
                "new intent and change"
            )
        elif not is_spec_file(target):
            problems.append(
                f"{rel} is not a spec file: a draft holds requirements.md, sdd.md, contracts/ and adr/ only"
            )
        elif twin:
            problems.append(
                f"{rel} differs from {twin[len(spec) + 1 :]} only in case: name the draft file as the spec file is "
                "named"
            )
        elif link := link_on_path(root, target):
            problems.append(f"{link}: the draft is not copied through it")
        else:
            picked.append(e)
    if problems:
        raise RefusedError(f"the draft {folder}/: {'; '.join(problems)}")

    # a draft and an edit in place at once: an edit in place is never re-frozen (D-45 (5))
    in_place = in_place_problems(root, change_id, record, spec_files, is_spec_file)
    if in_place:
        raise RefusedError("; ".join(in_place))

    binding = [_unbound(root, approval.get("reviewedCommit"), folder, frozen_set, "the approval")]
    if not critic or critic["verdict"] != "pass":
        binding.append(f"{spec_node}'s passing critic review is missing")
    elif critic_issues:
        binding.append(f"{spec_node}'s critic review does not count: {'; '.join(critic_issues)}")
    else:
        who = f"{spec_node}'s critic review"
        binding.append(_unbound(root, critic.get("reviewedCommit"), folder, frozen_set, who))
    stale = [b for b in binding if b]
    if stale:
        raise RefusedError("; ".join(stale))

    files: list[DraftFile] = []
    for p in picked:
        if int(safe_git(root, ["cat-file", "-s", p.oid])) > MAX_BLOB:
            raise RefusedError(
                f"{p.path} is larger than 16 MB: a draft file is a spec file, kilobytes; keep large material out of "
                "the spec"
            )
        files.append(
            DraftFile(
                p.path,
                f"{spec}/{p.path[len(folder) + 1 :]}",
                safe_git_bytes(root, ["cat-file", "blob", p.oid], limit=MAX_BLOB),
            )
        )
    chain = _chain_problems(root, change_id, files)
    if chain:
        raise RefusedError("; ".join(chain))
    if _depends_on_changed(root, files, spec):
        raise RefusedError(
            "the draft changes requirements.md's dependsOn, which the freeze resolves before it applies a draft: a "
            "changed dependsOn is a new change"
        )
    return Draft(folder, str(approval["reviewedCommit"]), files)


def _front(data: bytes, path: str) -> dict[str, Any] | None:
    try:
        return strict_frontmatter(data.decode("utf-8", "replace"), path)
    except RefusedError:
        return None


def _chain_problems(root: Path, change_id: str, files: list[DraftFile]) -> list[str]:
    """The chain artifacts that would not hold once the draft is applied (SDD 02 §13): a drafted `requirements.md` or
    `sdd.md` keeps the chain metadata the file it replaces carries, and each of them and the solution architecture
    whose `upstream` names a drafted file matches it, read as it would be after the copy. Upstream's `harness chain
    stamp` hints are dropped (D-51 gives it no `sdlc` command)."""
    spec = f"docs/specs/{change_id}"
    drafted = {f.target: f.data for f in files}

    def after(p: str) -> bytes | None:
        return drafted[p] if p in drafted else _current(root, p)

    out: list[str] = []
    for path in (f"{spec}/requirements.md", f"{spec}/sdd.md", SOLUTION_DOC):
        data = after(path)
        if data is None:
            continue
        fm = _front(data, path)
        if fm is None:
            out.append(f"{path} has invalid frontmatter once the draft is applied")
            continue
        was = _current(root, path) if path in drafted else None
        if was is not None and (_front(was, path) or {}).get("stage") is not None:
            if not validate_schema("artifact-frontmatter", fm).ok:
                out.append(
                    f"{path} carries no valid chain metadata in the draft, while the frozen file does: stamp it in the "
                    "draft"
                )
                continue
        upstream = fm.get("upstream")
        if upstream is None:
            continue
        if not isinstance(upstream, list) or any(
            not isinstance(u, dict) or not isinstance(u.get("path"), str) or not isinstance(u.get("sha256"), str)
            for u in upstream
        ):
            out.append(f"{path} has an invalid upstream once the draft is applied: stamp it")
            continue
        for u in upstream:
            if path not in drafted and u["path"] not in drafted:
                continue
            named = after(u["path"])
            if named is not None and sha256(named) == u["sha256"]:
                continue
            if path == SOLUTION_DOC:
                fix = "stamp it with the draft in place, commit it, have the solution-arch node reviewed again"
            elif path in drafted:
                fix = "stamp it again in the draft"
            else:
                fix = f"put {path[len(spec) + 1 :]} in the draft and stamp it there"
            out.append(
                f"once the draft is applied, {path} would name {u['path']} at a stale upstream hash: {fix}, then have "
                "the draft reviewed and approved again"
            )
    return out


def _depends_on_changed(root: Path, files: list[DraftFile], spec: str) -> bool:
    """Whether the draft changes requirements.md's `dependsOn`: the freeze resolves it before it applies anything."""
    path = f"{spec}/requirements.md"
    drafted = next((f.data for f in files if f.target == path), None)
    if drafted is None:
        return False

    def deps(data: bytes | None) -> str:
        front = _front(data, path) if data is not None else {}
        return "invalid" if front is None else json.dumps(front.get("dependsOn"))

    return deps(drafted) != deps(_current(root, path))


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


def apply_draft(root: Path, draft: Draft, change_id: str) -> Callable[[], None]:
    """Copies the draft into the spec folder and removes it (carried D-45); returns the undo, which puts both back.
    Every target was checked for a link on its path by `draft_to_apply`."""
    before = [(f.target, _current(root, f.target)) for f in draft.files]

    def undo() -> None:
        for target, data in before:
            if data is not None:
                (root / target).write_bytes(data)
            else:
                (root / target).unlink(missing_ok=True)
        for f in draft.files:
            (root / f.path).parent.mkdir(parents=True, exist_ok=True)
            (root / f.path).write_bytes(f.data)
        # a commit that failed after staging: the index goes back to HEAD for these paths too
        unstage(root, [*(t for t, _ in before), draft.folder])

    try:
        for f in draft.files:
            (root / f.target).parent.mkdir(parents=True, exist_ok=True)
            (root / f.target).write_bytes(f.data)
        shutil.rmtree(root / draft.folder)
        base = root / draft_root(change_id)
        if not any(base.iterdir()):
            base.rmdir()
    except BaseException:  # pragma: no cover - a write the checks above did not foresee (a full disk)
        undo()
        raise
    return undo
