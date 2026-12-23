"""Paths as Cedar reads them (SDD §9.2, M01 S-07).

Cedar has no `like` over a set and no string concatenation, so a path rule cannot test "some path starts with X".
The engine therefore gives each request, for all of a call's paths together: the normalised paths, their roots (the
worktree, or the first folder of a path outside it), every ancestor (the path itself included) and every segment.
A relative path is taken from the worktree, the sandbox's working folder; `..` is resolved first. Symbolic links
cannot be resolved here, so the path rules are a first line: the read-only mounts and the sandbox are the second.
"""

import posixpath
import shutil
from collections.abc import Iterable
from dataclasses import dataclass

WORKTREE = "/workspace"
GIT = shutil.which("git") or "git"  # the host's git, which RepoState runs
MAX_PATH = 4096  # PATH_MAX: a longer path is refused, which also bounds the ancestors' work


class PathTooLongError(ValueError):
    """A path longer than `MAX_PATH`."""


@dataclass(frozen=True)
class PathFacts:
    paths: frozenset[str]
    roots: frozenset[str]
    ancestors: frozenset[str]
    segments: frozenset[str]


def _normalise(path: str) -> str:
    return posixpath.normpath(posixpath.join(WORKTREE, path))  # join keeps an absolute path as it is


def _root(path: str) -> str:
    if path == WORKTREE or path.startswith(WORKTREE + "/"):
        return WORKTREE
    first = path.split("/")[1]
    return "/" + first


def facts(paths: Iterable[str]) -> PathFacts:
    paths = list(paths)
    for path in paths:
        if len(path) > MAX_PATH:
            raise PathTooLongError(f"a path longer than {MAX_PATH} characters")
    normalised = frozenset(_normalise(p) for p in paths)
    ancestors: set[str] = set()
    segments: set[str] = set()
    for path in normalised:
        parts = [part for part in path.split("/") if part]
        segments.update(parts)
        ancestors.update("/" + "/".join(parts[: i + 1]) for i in range(len(parts)))
    return PathFacts(normalised, frozenset(_root(p) for p in normalised), frozenset(ancestors), frozenset(segments))
