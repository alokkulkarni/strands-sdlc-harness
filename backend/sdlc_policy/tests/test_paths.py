"""Paths normalised for Cedar (SDD §9.2, M01 S-07): Cedar has no `like` over a set and no string concatenation, so the
engine gives each request the roots, ancestors and segments of every path, relative paths taken from the worktree."""

import pytest
from sdlc_policy.paths import WORKTREE, PathFacts, PathTooLongError, facts


def test_the_worktree_is_the_sandboxs_working_folder() -> None:
    assert WORKTREE == "/workspace"


def test_a_relative_path_is_taken_from_the_worktree() -> None:
    assert facts(["src/a.py"]) == PathFacts(
        paths=frozenset({"/workspace/src/a.py"}),
        roots=frozenset({"/workspace"}),
        ancestors=frozenset({"/workspace", "/workspace/src", "/workspace/src/a.py"}),
        segments=frozenset({"workspace", "src", "a.py"}),
    )


def test_a_path_outside_the_worktree_has_its_own_root() -> None:
    result = facts(["/etc/passwd", "/workspace-other/x", "/"])
    assert result.roots == frozenset({"/etc", "/workspace-other", "/"})


def test_dot_dot_is_resolved_before_the_root_is_taken() -> None:
    assert facts(["src/../../etc/passwd"]).roots == frozenset({"/etc"})
    assert facts(["/workspace/./a//b/.."]).paths == frozenset({"/workspace/a"})


def test_the_worktree_itself_is_inside() -> None:
    assert facts(["."]).roots == frozenset({"/workspace"})


def test_no_paths_gives_empty_sets() -> None:
    assert facts([]) == PathFacts(frozenset(), frozenset(), frozenset(), frozenset())


def test_a_path_past_path_max_is_refused() -> None:
    with pytest.raises(PathTooLongError):
        facts(["/".join(["a"] * 2100)])
