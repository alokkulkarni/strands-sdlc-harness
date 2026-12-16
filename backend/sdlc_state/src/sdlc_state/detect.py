"""The module finder `plan extend` reads its module roots from (REQ-ORC-010, REQ-ORC-003; carried owner decision 44).

Ported from sdlc-harness `21adf8c` `packages/cli/src/detect.ts` as a library function only: D-51 lists no `sdlc
detect` command, so its printed table and `--json` output are not carried. `CODERS` is upstream's `init-fix.ts` table
(the same as detect's own). Departure: modules sort by path and marker without case, then as written (upstream's
`localeCompare` follows the locale's collation); the stack list sorts as upstream's does.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sdlc_core.load import DataError, parse_json

# Each coder stack's coder agent (carried SDD 01 §1); the other stacks have none.
CODERS: dict[str, str] = {
    "java": "java-engineer",
    "dotnet": "dotnet-engineer",
    "swift": "swift-engineer",
    "kotlin": "kotlin-engineer",
    "react": "react-engineer",
    "react-native": "react-native-engineer",
    "flutter": "flutter-engineer",
}

# Folders never walked: dependencies, build output, VCS and harness scratch.
SKIP = frozenset(
    {
        ".git",
        "node_modules",
        "build",
        "dist",
        "target",
        "out",
        "bin",
        "obj",
        ".gradle",
        ".dart_tool",
        "Pods",
        "DerivedData",
        "vendor",
        ".harness",
        ".venv",
    }
)


@dataclass(frozen=True)
class Module:
    path: str
    marker: str
    stack: str
    agent: str | None


@dataclass(frozen=True)
class Detected:
    modules: list[Module]
    stacks: list[str]


MAX_MARKER_BYTES = 1 << 20


def _marker_text(file: Path) -> str:
    """A marker's text, or "" unless it is a regular file of at most 1 MiB (fails closed: a FIFO never blocks the
    finder, a link never reads outside the repository)."""
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return ""
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_MARKER_BYTES:
        os.close(fd)
        return ""
    with os.fdopen(fd, "rb") as f:
        return f.read(MAX_MARKER_BYTES + 1).decode("utf-8", "replace")


def _package_stack(file: Path) -> str:
    """A package.json's stack: react-native or react by its dependencies, else other (also when it is not JSON)."""
    try:
        pkg = parse_json(_marker_text(file))
    except DataError:
        return "other"
    deps: dict[str, object] = {}
    if isinstance(pkg, dict):
        for key in ("dependencies", "devDependencies"):
            if isinstance(pkg.get(key), dict):
                deps.update(pkg[key])
    if "react-native" in deps:
        return "react-native"
    return "react" if "react" in deps else "other"


def _stack_of(folder: Path, file: str, present: Sequence[str] | None = None) -> str | None:
    """The stack of one build marker file, or None when the file is not a marker."""
    if present is not None and file not in present:
        return None
    if file == "pom.xml":
        return "java"
    if file.endswith(".csproj"):
        return "dotnet"
    if file == "Package.swift":
        return "swift"
    if file == "pubspec.yaml":
        return "flutter"
    if file in ("build.gradle", "build.gradle.kts"):
        text = _marker_text(folder / file)
        return "kotlin" if "com.android.application" in text or "com.android.library" in text else "java"
    if file == "package.json":
        return _package_stack(folder / file)
    return None


def _own_git(folder: Path) -> bool:
    """Whether `folder` holds a `.git` entry of its own (a file or a directory, never followed)."""
    try:
        os.lstat(folder / ".git")
    except OSError:
        return False
    return True


def detect(root: Path | str) -> Detected:
    """Walks the tree from `root` and maps build markers to stacks and coder agents, one per marker. Links are never
    followed. A directory below the root that holds its own `.git` entry is another checkout (a linked worktree such as
    Claude Code's `.claude/worktrees/agent-*`, a nested clone, a submodule), never one of this repository's modules
    (carried DEV-199); the native android/ and ios/ folders of a React Native or Flutter app belong to that app."""
    top = Path(root)
    modules: list[Module] = []

    def walk(folder: Path) -> None:
        names = sorted(os.listdir(folder))
        for name in names:
            full = folder / name
            try:
                mode = os.lstat(full).st_mode
            except OSError:  # pragma: no cover - listed a moment ago; gone in between
                continue
            if stat.S_ISLNK(mode):
                continue  # never follow links: no loops, no escaping the repo
            if stat.S_ISDIR(mode):
                native = name in ("android", "ios") and (
                    _stack_of(folder, "pubspec.yaml", names) or _stack_of(folder, "package.json", names) or ""
                ) in ("flutter", "react-native")
                if name not in SKIP and not native and not _own_git(full):
                    walk(full)
                continue
            found = _stack_of(folder, name)
            if found:
                path = Path(os.path.relpath(folder, top)).as_posix()
                modules.append(Module(path, name, found, CODERS.get(found)))

    walk(top)
    modules.sort(key=lambda m: (m.path.lower(), m.path, m.marker.lower(), m.marker))
    stacks = sorted({m.stack for m in modules if m.stack in CODERS})
    return Detected(modules, stacks)
