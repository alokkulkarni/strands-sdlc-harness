"""`RepoState`: what the stateful rules read from a run's worktree on the host, with sandbox paths (`/workspace/…`).
The freeze cases port sdlc-harness `21adf8c` `packages/hooks-runtime/test` (`file:line`)."""

import json
import os
from pathlib import Path

import pytest
from sdlc_policy.repo_state import RepoState


def change(
    root: Path, change_id: str, files: object = None, status: object = "active", plan: str | None = None
) -> None:
    folder = root / ".harness" / "changes" / change_id
    folder.mkdir(parents=True)
    if files is not None:
        (folder / "spec-freeze.json").write_text(json.dumps({"files": files, "inputs": {"docs/in.md": "h"}}))
    (folder / "plan.json").write_text(plan if plan is not None else json.dumps({"status": status}))


# --- frozen files ---------------------------------------------------------------------------------------------------


def test_a_freeze_binds_until_its_plan_is_complete_or_abandoned_and_binds_files_never_inputs(tmp_path: Path) -> None:
    """m04c.test.ts:245."""
    for n, status in enumerate(["active", "draft", "blocked", "complete", "abandoned"]):
        change(tmp_path, f"CHG-000{n}", {f"docs/specs/CHG-000{n}/sdd.md": "h"}, status)
    assert RepoState(tmp_path).frozen() == {
        "docs/specs/CHG-0000/sdd.md": "CHG-0000",
        "docs/specs/CHG-0001/sdd.md": "CHG-0001",
        "docs/specs/CHG-0002/sdd.md": "CHG-0002",
    }


def test_no_changes_or_no_freeze_freeze_nothing(tmp_path: Path) -> None:
    """edges.test.ts:82; a record with no files freezes nothing."""
    assert RepoState(tmp_path).frozen() == {}
    change(tmp_path, "CHG-0001")
    change(tmp_path, "CHG-0002", {})
    assert RepoState(tmp_path).frozen() == {}


@pytest.mark.parametrize("plan", ["null", "{", "[]"])
def test_an_unreadable_plan_leaves_its_freeze_binding(tmp_path: Path, plan: str) -> None:
    """m04c-review1.test.ts:175 (m1), m04c.test.ts:255; review.test.ts:144 (another change's broken plan binds only
    its own files)."""
    change(tmp_path, "CHG-0001", {"docs/specs/CHG-0001/sdd.md": "h"}, plan=plan)
    assert RepoState(tmp_path).frozen() == {"docs/specs/CHG-0001/sdd.md": "CHG-0001"}


@pytest.mark.parametrize("record", ['{"files": ["a"]}', '{"files": null}', "{", "[]"])
def test_an_unreadable_freeze_record_raises(tmp_path: Path, record: str) -> None:
    """m04c-review1.test.ts:175 (m2), m04c.test.ts:255, m04d.test.ts:106: the rule then denies every write."""
    change(tmp_path, "CHG-0001")
    (tmp_path / ".harness/changes/CHG-0001/spec-freeze.json").write_text(record)
    with pytest.raises(ValueError, match=r"CHG-0001's spec-freeze\.json cannot be read"):
        RepoState(tmp_path).frozen()


# --- resolve ---------------------------------------------------------------------------------------------------------


def test_a_path_with_no_links_resolves_to_itself(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    state = RepoState(tmp_path)
    assert state.resolve("/workspace/src/a.py") == "/workspace/src/a.py"  # a file not written yet
    assert state.resolve("/workspace") == "/workspace"


def test_links_are_followed_inside_the_worktree(tmp_path: Path) -> None:
    (tmp_path / "docs/specs").mkdir(parents=True)
    (tmp_path / "docs/specs/sdd.md").write_text("x")
    os.symlink("specs/sdd.md", tmp_path / "docs/relative.md")
    os.symlink("/workspace/docs/specs/sdd.md", tmp_path / "docs/absolute.md")
    os.symlink("specs", tmp_path / "docs/folder")
    os.symlink("nowhere/new.md", tmp_path / "docs/dangling.md")
    state = RepoState(tmp_path)
    assert state.resolve("/workspace/docs/relative.md") == "/workspace/docs/specs/sdd.md"
    assert state.resolve("/workspace/docs/absolute.md") == "/workspace/docs/specs/sdd.md"  # the sandbox's /workspace
    assert state.resolve("/workspace/docs/folder/sdd.md") == "/workspace/docs/specs/sdd.md"
    assert state.resolve("/workspace/docs/dangling.md") == "/workspace/docs/nowhere/new.md"  # where it would write


def test_a_link_out_of_the_worktree_resolves_to_none(tmp_path: Path) -> None:
    os.symlink("/etc/hosts", tmp_path / "hosts")
    os.symlink("../outside", tmp_path / "up")
    state = RepoState(tmp_path)
    assert state.resolve("/workspace/hosts") is None
    assert state.resolve("/workspace/up/x") is None
    assert state.resolve("/etc/passwd") is None


def test_a_link_loop_cannot_be_resolved(tmp_path: Path) -> None:
    os.symlink("b", tmp_path / "a")
    os.symlink("a", tmp_path / "b")
    with pytest.raises(ValueError, match="links too deep"):
        RepoState(tmp_path).resolve("/workspace/a")
