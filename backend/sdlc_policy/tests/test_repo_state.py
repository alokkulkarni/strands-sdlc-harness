"""`RepoState`: what the stateful rules read from a run's worktree on the host, with sandbox paths (`/workspace/…`).
The freeze cases port sdlc-harness `21adf8c` `packages/hooks-runtime/test` (`file:line`)."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sdlc_policy import rules
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import compile_bundle
from sdlc_policy.engine import Allow, Call, PolicyEngine, Run
from sdlc_policy.repo_state import MAX_TEXT, RepoState
from sdlc_policy.state import PUSHED, Branches, Limit, Node, Spend

REPO = Path(__file__).resolve().parents[3]

GIT = shutil.which("git") or "git"


def change(
    root: Path, change_id: str, files: object = None, status: object = "active", plan: str | None = None
) -> None:
    folder = root / ".harness" / "changes" / change_id
    folder.mkdir(parents=True)
    if files is not None:
        (folder / "spec-freeze.json").write_text(json.dumps({"files": files, "inputs": {"docs/in.md": "h"}}))
    (folder / "plan.json").write_text(plan if plan is not None else json.dumps({"status": status}))


# --- frozen files ---------------------------------------------------------------------------------------------------


def records(root: Path) -> RepoState:
    """A RepoState whose change records are the ones `change` writes under `root` (critic F-4: the worker gives the
    coordination repository's records, never the worktree's)."""
    return RepoState(root, changes=lambda: root / ".harness" / "changes")


def test_a_freeze_binds_until_its_plan_is_complete_or_abandoned_and_binds_files_never_inputs(tmp_path: Path) -> None:
    """m04c.test.ts:245."""
    for n, status in enumerate(["active", "draft", "blocked", "complete", "abandoned"]):
        change(tmp_path, f"CHG-000{n}", {f"docs/specs/CHG-000{n}/sdd.md": "h"}, status)
    assert records(tmp_path).frozen() == {
        "docs/specs/CHG-0000/sdd.md": "CHG-0000",
        "docs/specs/CHG-0001/sdd.md": "CHG-0001",
        "docs/specs/CHG-0002/sdd.md": "CHG-0002",
    }


def test_no_changes_or_no_freeze_freeze_nothing(tmp_path: Path) -> None:
    """edges.test.ts:82; a record with no files freezes nothing."""
    (tmp_path / ".harness" / "changes").mkdir(parents=True)
    assert records(tmp_path).frozen() == {}
    change(tmp_path, "CHG-0001")
    change(tmp_path, "CHG-0002", {})
    assert records(tmp_path).frozen() == {}


@pytest.mark.parametrize("plan", ["null", "{", "[]"])
def test_an_unreadable_plan_leaves_its_freeze_binding(tmp_path: Path, plan: str) -> None:
    """m04c-review1.test.ts:175 (m1), m04c.test.ts:255; review.test.ts:144 (another change's broken plan binds only
    its own files)."""
    change(tmp_path, "CHG-0001", {"docs/specs/CHG-0001/sdd.md": "h"}, plan=plan)
    assert records(tmp_path).frozen() == {"docs/specs/CHG-0001/sdd.md": "CHG-0001"}


@pytest.mark.parametrize("record", ['{"files": ["a"]}', '{"files": null}', "{", "[]"])
def test_an_unreadable_freeze_record_raises(tmp_path: Path, record: str) -> None:
    """m04c-review1.test.ts:175 (m2), m04c.test.ts:255, m04d.test.ts:106: the rule then denies every write."""
    change(tmp_path, "CHG-0001")
    (tmp_path / ".harness/changes/CHG-0001/spec-freeze.json").write_text(record)
    with pytest.raises(ValueError, match=r"CHG-0001's spec-freeze\.json cannot be read"):
        records(tmp_path).frozen()


def test_freezes_come_from_the_change_records_the_runtime_gives_never_the_worktree(tmp_path: Path) -> None:
    """Critic F-4 (owner 2026-12-22): a node branch cut before a freeze landed has no record of it; the coordination
    repository's change branch does. A worktree's own record is not read."""
    worktree, coordination = tmp_path / "wt", tmp_path / "coordination"
    change(coordination, "CHG-0001", {"docs/specs/CHG-0001/sdd.md": "h"})
    change(worktree, "CHG-0002", {"docs/specs/CHG-0002/sdd.md": "h"})
    state = RepoState(worktree, changes=lambda: coordination / ".harness" / "changes")
    assert state.frozen() == {"docs/specs/CHG-0001/sdd.md": "CHG-0001"}


def test_with_no_change_records_what_is_frozen_is_unknown(tmp_path: Path) -> None:
    """Security review: a records directory that is not there is no proof that nothing is frozen."""
    change(tmp_path, "CHG-0001", {"docs/specs/CHG-0001/sdd.md": "h"})
    for reader in (lambda: None, lambda: tmp_path / "coordination" / ".harness" / "changes"):
        with pytest.raises(ValueError, match="change records cannot be read"):
            RepoState(tmp_path, changes=reader).frozen()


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


def test_dotdot_is_applied_after_the_links_before_it(tmp_path: Path) -> None:
    """Security review of d2f0c5a: lexically `l/../x` is `x`; through the link it is `docs/x`."""
    (tmp_path / "docs/specs").mkdir(parents=True)
    os.symlink("docs/specs", tmp_path / "l")
    assert RepoState(tmp_path).resolve("/workspace/l/../x") == "/workspace/docs/x"


def test_an_absolute_link_target_is_walked_not_normalised(tmp_path: Path) -> None:
    (tmp_path / ".harness/changes/C").mkdir(parents=True)
    os.symlink(".harness/changes/C", tmp_path / "l")
    os.symlink("/workspace/l/../C2", tmp_path / "x")
    assert RepoState(tmp_path).resolve("/workspace/x/plan.json") == "/workspace/.harness/changes/C2/plan.json"
    os.symlink("/workspace/../etc", tmp_path / "up")
    assert RepoState(tmp_path).resolve("/workspace/up/passwd") is None


def git(root: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.invalid")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("one\n")
    (tmp_path / "gone.md").write_text("x\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "c")
    return tmp_path


def test_committed_names_each_file_a_commit_records_and_its_whole_new_text(repo: Path) -> None:
    """The whole text, read from the worktree, never a patch parsed (security review of f654fdb): attributes, NUL
    bytes and headers cannot hide what a commit records."""
    (repo / "docs/a.md").write_text("one\ntwo\n")
    (repo / "docs/new.md").write_text("fresh\n")
    (repo / "gone.md").unlink()
    (repo / ".gitignore").write_text("*.log\n")
    (repo / "x.log").write_text("ignored\n")
    state = RepoState(repo)
    assert state.committed(["."]) == {
        ".gitignore": "*.log\n",
        "docs/a.md": "one\ntwo\n",
        "docs/new.md": "fresh\n",
        "gone.md": "",
    }
    assert state.committed(["docs"]) == {"docs/a.md": "one\ntwo\n", "docs/new.md": "fresh\n"}
    assert state.committed(["src"]) == {}


def test_an_untracked_link_adds_its_target_never_what_it_points_at(repo: Path) -> None:
    os.symlink("/etc/hosts", repo / "hosts")
    assert RepoState(repo).committed(["hosts"]) == {"hosts": "/etc/hosts"}


def test_a_name_git_would_quote_is_read(repo: Path) -> None:
    """Replaces the quoted-name refusal: `git status -z` names files unquoted, and no patch is parsed."""
    (repo / "docs/a\tb.md").write_text("x\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "c")
    (repo / "docs/a\tb.md").write_text("y\n")
    assert RepoState(repo).committed(["docs"]) == {"docs/a\tb.md": "y\n"}


def test_attributes_and_nul_bytes_hide_nothing(repo: Path) -> None:
    (repo / ".gitattributes").write_text("*.md -diff binary\n")
    git(repo, "add", ".gitattributes")
    git(repo, "commit", "-q", "-m", "attributes")
    (repo / "docs/a.md").write_bytes(b"one\x00\nsecret\n")
    (text,) = RepoState(repo).committed(["docs"]).values()
    assert text.startswith("one\x00\nsecret\n")  # then its UTF-16 readings, for the NUL bytes


def test_a_commit_past_the_bound_cannot_be_read(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sdlc_policy.repo_state.MAX_TEXT", 4)
    (repo / "docs/a.md").write_text("one\ntwo three\n")
    with pytest.raises(ValueError, match="records more than 4 bytes"):
        RepoState(repo).committed(["docs"])


def test_a_file_past_the_bound_in_bytes_denies_however_few_characters_it_decodes_to(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Security review: 40 two-byte characters are 80 bytes; a read capped at 65 bytes would scan 32 characters and
    leave the rest, where a secret could sit, unread."""
    monkeypatch.setattr("sdlc_policy.repo_state.MAX_TEXT", 64)
    (repo / "docs/a.md").write_text("é" * 40, encoding="utf-8")
    with pytest.raises(ValueError, match="records more than 64 bytes"):
        RepoState(repo).committed(["docs"])


def test_a_commit_reads_no_more_than_the_bound_across_its_files(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review: the bound is a running total, so the reader stops one byte past it, before the next file."""
    monkeypatch.setattr("sdlc_policy.repo_state.MAX_TEXT", 64)
    for name in ("a", "b", "c"):
        (repo / f"docs/{name}.md").write_text("x" * 50)
    real, opened = os.open, []

    def tracked(path: Any, flags: int, *rest: Any) -> int:
        opened.append(Path(path).name)
        return real(path, flags, *rest)

    monkeypatch.setattr("sdlc_policy.repo_state.os.open", tracked)
    with pytest.raises(ValueError, match="records more than 64 bytes"):
        RepoState(repo).committed(["docs"])
    assert [name for name in opened if name.endswith(".md")] == ["a.md", "b.md"]


def test_a_file_is_read_whole_however_short_each_read(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    read = os.read
    monkeypatch.setattr("sdlc_policy.repo_state.os.read", lambda fd, n: read(fd, min(n, 3)))
    (repo / "docs/a.md").write_text("one two three four\n")
    assert RepoState(repo).committed(["docs"]) == {"docs/a.md": "one two three four\n"}


def test_outside_a_repository_git_fails_and_so_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="git status failed"):
        RepoState(tmp_path / "none").committed(["."])


# --- security review of 6beb26e ---------------------------------------------------------------------------------------


def test_a_name_with_a_carriage_return_is_read_as_git_names_it(repo: Path) -> None:
    (repo / "docs/a\rb.md").write_text("x\n")
    assert RepoState(repo).committed(["docs"]) == {"docs/a\rb.md": "x\n"}


def test_a_replaced_directory_is_its_link_and_its_deleted_files_never_read_through_it(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (outside / "a.md").write_text("host file\n")
    (repo / "docs/a.md").unlink()
    (repo / "docs").rmdir()
    os.symlink(outside, repo / "docs")
    assert RepoState(repo).committed(["."]) == {"docs/a.md": "", "docs": str(outside)}


def fake_status(monkeypatch: pytest.MonkeyPatch, entries: str) -> None:
    real = RepoState._git

    def git(self: RepoState, *args: str) -> str:
        return entries if args[0] == "status" else real(self, *args)

    monkeypatch.setattr(RepoState, "_git", git)


def test_an_entry_that_is_not_deleted_and_not_there_raises(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_status(monkeypatch, "?? docs/gone.md\0")
    with pytest.raises(ValueError, match=r"docs/gone\.md is not in the worktree"):
        RepoState(repo).committed(["docs"])


def test_an_entry_under_a_linked_directory_raises(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (outside / "f.md").write_text("host file\n")
    os.symlink(outside, repo / "link")
    fake_status(monkeypatch, "?? link/f.md\0")
    with pytest.raises(ValueError, match="through a link"):
        RepoState(repo).committed(["link"])


def test_an_entry_that_is_not_a_regular_file_raises(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    os.mkfifo(repo / "pipe")
    fake_status(monkeypatch, "?? pipe\0")
    with pytest.raises(ValueError, match="not a regular file"):
        RepoState(repo).committed(["pipe"])


def test_a_file_git_converts_on_commit_cannot_be_read(repo: Path) -> None:
    (repo / ".gitattributes").write_text("*.txt working-tree-encoding=UTF-16\n")
    (repo / "a.txt").write_bytes("hello\n".encode("utf-16"))
    with pytest.raises(ValueError, match="working-tree-encoding"):
        RepoState(repo).committed(["a.txt"])


def test_text_with_nul_bytes_is_read_as_utf16_too(repo: Path) -> None:
    (repo / "u.bin").write_bytes("token here\n".encode("utf-16-le"))
    assert "token here" in RepoState(repo).committed(["u.bin"])["u.bin"]


# --- branches and the node (deny-default-branch) -------------------------------------------------------------------

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def planned(base: str = "main", **node: object) -> Callable[[], Mapping[str, Any] | None]:
    entry = {"id": "N01-api", "agent": "java-engineer", "status": "running", **node}
    entry.setdefault("claim", {"leaseUntil": "2026-12-22T13:00:00Z"})
    return lambda: {"baseBranch": base, "branch": "feature/CHG-0001-x", "branching": "three-level", "nodes": [entry]}


def test_branch_is_the_checked_out_branch_or_none_when_detached(repo: Path) -> None:
    assert RepoState(repo).branch() == "main"
    git(repo, "checkout", "-q", "--detach")
    assert RepoState(repo).branch() is None


def test_with_no_config_on_the_base_the_defaults_are_protected(repo: Path) -> None:
    """round9.test.ts:126."""
    assert RepoState(repo, plan=planned()).branches() == Branches(("develop", "main", "release/*"), ("harness-state",))


def test_the_base_branchs_committed_config_adds_to_the_defaults_and_the_worktree_cannot_shrink_it(repo: Path) -> None:
    """guards.test.ts:47, m16-hooks.test.ts:36, round6.test.ts:71, round7.test.ts:87."""
    (repo / ".harness").mkdir()
    config = "git:\n  protectedBranches: [trunk, 'hotfix/*']\n  stateBranch: team-state\n  integrationBranch: dev\n"
    (repo / ".harness/config.yaml").write_text(config)
    git(repo, "add", ".harness/config.yaml")
    git(repo, "commit", "-q", "-m", "config")
    git(repo, "checkout", "-q", "-b", "feature/CHG-0001-x--N01-api")
    (repo / ".harness/config.yaml").write_text("git:\n  protectedBranches: []\n  stateBranch: other\n")
    git(repo, "commit", "-q", "-am", "shrink")
    assert RepoState(repo, plan=planned()).branches() == Branches(
        ("dev", "develop", "hotfix/*", "main", "release/*", "trunk"), ("harness-state", "team-state")
    )


PLATFORM = {
    "repos": [
        {"name": "payments-api", "url": "https://github.com/example/payments-api.git"},
        {"name": "payments-web", "url": "git@github.com:example/payments-web.git"},
    ]
}


def test_a_squads_repos_are_qualified_by_the_platform_file(repo: Path) -> None:
    """Security review (owner 2026-12-22): a squad names repositories bare; platform.yaml's URLs give their owner."""
    squad = {
        "id": "cards",
        "mcpScope": {"github": {"repos": ["payments-api", "payments-web"]}, "aws": {"accounts": ["1"]}},
    }
    state = RepoState(repo, squad=lambda: squad, platform=lambda: PLATFORM)
    assert state.scope() == {
        "github": {"repos": ["example/payments-api", "example/payments-web"]},
        "aws": {"accounts": ["1"]},
    }


@pytest.mark.parametrize(
    "platform",
    [
        None,  # no platform file
        {"repos": [{"name": "payments-web", "url": "https://github.com/example/payments-web.git"}]},  # not listed
        {"repos": [{"name": "payments-api", "url": "https://github.com/payments-api"}]},  # no owner in the URL
        {"repos": "payments-api"},
        # critic (5b review): the host is github.com itself, and one name gives one owner
        {"repos": [{"name": "payments-api", "url": "https://notgithub.com/example/payments-api"}]},
        {
            "repos": [
                {"name": "payments-api", "url": "https://github.com/example/payments-api"},
                {"name": "payments-api", "url": "https://github.com/other/payments-api"},
            ]
        },
    ],
)
def test_a_squads_repo_the_platform_cannot_qualify_raises(repo: Path, platform: Mapping[str, Any] | None) -> None:
    squad = {"id": "cards", "mcpScope": {"github": {"repos": ["payments-api"]}}}
    with pytest.raises(ValueError, match="platform"):
        RepoState(repo, squad=lambda: squad, platform=lambda: platform).scope()


def test_a_scope_without_repos_never_reads_the_platform(repo: Path) -> None:
    def unread() -> Mapping[str, Any] | None:
        raise AssertionError("the platform was read")

    squad = {"id": "cards", "mcpScope": {"atlassian": {"projects": ["ACC"]}}}
    assert RepoState(repo, squad=lambda: squad, platform=unread).scope() == {"atlassian": {"projects": ["ACC"]}}


def test_a_live_draft_claim_on_a_re_freeze_branch_is_a_draft(repo: Path) -> None:
    """m20c-hooks.test.ts:731: plan reopen --refreeze leaves the spec node complete, its claim live on `-s<n>`."""
    claim = {"leaseUntil": "2026-12-22T13:00:00Z"}
    draft = planned(status="complete", branch="feature/CHG-0001-x--N01-api-s2", claim=claim)
    assert RepoState(repo, plan=draft, now=lambda: NOW).node("N01-api") == Node(
        "complete", "java-engineer", "feature/CHG-0001-x--N01-api-s2", live=True, draft=True
    )
    merged = planned(status="complete", branch="feature/CHG-0001-x--N01-api", claim=claim)
    node = RepoState(repo, plan=merged, now=lambda: NOW).node("N01-api")
    assert node is not None and not node.draft


def test_a_base_that_cannot_be_read_raises(repo: Path) -> None:
    with pytest.raises(ValueError, match="base branch nowhere"):
        RepoState(repo, plan=planned(base="nowhere")).branches()
    (repo / ".harness").mkdir()
    (repo / ".harness/config.yaml").write_text("git: [unclosed\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "broken")
    with pytest.raises(ValueError, match=r"config\.yaml on main"):
        RepoState(repo, plan=planned()).branches()


def test_node_reads_the_plan_the_runtime_gives(repo: Path) -> None:
    """m20c-hooks.test.ts:209, :296: the plan the worker holds; one it cannot read raises."""
    state = RepoState(repo, plan=planned(), now=lambda: NOW)
    assert state.node("N01-api") == Node("running", "java-engineer", "feature/CHG-0001-x--N01-api", True)
    assert state.node("N02-ui") is None
    ended = RepoState(repo, plan=planned(claim={"leaseUntil": "2026-12-22T11:00:00Z"}), now=lambda: NOW)
    assert ended.node("N01-api") == Node("running", "java-engineer", "feature/CHG-0001-x--N01-api", False)
    named = RepoState(repo, plan=planned(branch="feature/own"), now=lambda: NOW)
    assert named.node("N01-api") is not None and named.node("N01-api").branch == "feature/own"  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="plan cannot be read"):
        RepoState(repo).node("N01-api")


def test_a_one_branch_plans_node_works_on_the_change_branch(repo: Path) -> None:
    """Carried D-48: a plan that is not three-level has one change branch for every writer, the branch the worker
    checks out (agent-git.ts:8 keeps the node-branch rule to three-level changes); a node's own branch still wins."""
    one = {"baseBranch": "main", "branch": "feature/CHG-0001-x", "nodes": [{"id": "N01-api", "status": "running"}]}
    assert RepoState(repo, plan=lambda: one, now=lambda: NOW).node("N01-api").branch == "feature/CHG-0001-x"  # type: ignore[union-attr]
    one["nodes"][0]["branch"] = "feature/own"  # type: ignore[index]
    assert RepoState(repo, plan=lambda: one, now=lambda: NOW).node("N01-api").branch == "feature/own"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("config", "match"),
    [
        ("git: [a]\n", "no readable git settings"),
        ("git:\n  protectedBranches: trunk\n", "not a list of branch names"),
        ("git:\n  protectedBranches: [3]\n", "not a list of branch names"),
    ],
)
def test_git_settings_of_the_wrong_shape_raise(repo: Path, config: str, match: str) -> None:
    (repo / ".harness").mkdir()
    (repo / ".harness/config.yaml").write_text(config)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "config")
    with pytest.raises(ValueError, match=match):
        RepoState(repo, plan=planned()).branches()


@pytest.mark.parametrize("config", ["", "# nothing yet\n", "git:\n"])
def test_an_empty_config_or_git_section_leaves_the_defaults(repo: Path, config: str) -> None:
    (repo / ".harness").mkdir()
    (repo / ".harness/config.yaml").write_text(config)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "config")
    assert RepoState(repo, plan=planned()).branches() == Branches(("develop", "main", "release/*"), ("harness-state",))


def test_the_release_prefix_is_protected_and_a_plan_without_a_base_raises(repo: Path) -> None:
    (repo / ".harness").mkdir()
    (repo / ".harness/config.yaml").write_text("git:\n  releaseBranchPrefix: rel-\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "config")
    assert "rel-*" in RepoState(repo, plan=planned()).branches().protected
    with pytest.raises(ValueError, match="names no base branch"):
        RepoState(repo, plan=lambda: {"nodes": []}).branches()


# --- the squad's mcpScope (mcp-allowlist) -------------------------------------------------------------------------


def test_scope_is_the_squads_mcp_scope_from_the_reader_the_runtime_gives(repo: Path) -> None:
    """m16-hooks.test.ts:153, :276: the run's squad file of record, as the worker holds it; none narrows nothing.
    m04b-review1.test.ts:107, :114: never read from the change's branch, tags or replace objects."""
    scope = {"atlassian": {"projects": ["ACC"]}}
    assert RepoState(repo, squad=lambda: {"id": "cards", "mcpScope": scope}).scope() == scope
    assert RepoState(repo, squad=lambda: {"id": "cards"}).scope() == {}


@pytest.mark.parametrize(
    "squad",
    [
        None,  # m16-hooks.test.ts:164: no squad file for the run's squad
        {"mcpScope": ["atlassian"]},  # m16-hooks.test.ts:251: of the wrong shape
        {"mcpScope": {"atlassian": ["ACC"]}},
        {"mcpScope": {"atlassian": {"projects": "ACC"}}},
        {"mcpScope": {"atlassian": {"projects": [3]}}},
    ],
)
def test_a_squad_that_cannot_be_read_raises(repo: Path, squad: Mapping[str, Any] | None) -> None:
    with pytest.raises(ValueError, match="squad"):
        RepoState(repo, squad=lambda: squad).scope()
    with pytest.raises(ValueError, match="squad"):
        RepoState(repo).scope()


def test_spend_is_what_the_runtime_tallies(repo: Path) -> None:
    """The run's tally from the plugin now; the plan's spend joins in M06 (owner 2026-12-22)."""
    assert RepoState(repo).spend() == ()
    tally = (Spend("run", 2.5, 10.0),)
    assert RepoState(repo, spend=lambda: tally).spend() == tally


def test_limits_are_the_counts_the_runtime_keeps(repo: Path) -> None:
    """The run's turn and tool-call counts against its limits, from the policy plugin (SDD §6.7, D-56)."""
    assert RepoState(repo).limits() == ()
    counts = (Limit("turn", 3, 150), Limit("tool-call", 9, 500))
    assert RepoState(repo, limits=lambda: counts).limits() == counts


def test_statuses_and_the_plan_status_come_from_the_plan(repo: Path) -> None:
    """require-verdict reads the plan the worker holds."""
    state = RepoState(repo, plan=lambda: {"status": "active", "nodes": [{"id": "N01", "status": "running"}, {"id": 3}]})
    assert state.statuses() == {"N01": "running"}
    assert state.plan_status() == "active"
    assert RepoState(repo, plan=lambda: {"nodes": []}).plan_status() == ""
    with pytest.raises(ValueError, match="plan cannot be read"):
        RepoState(repo).statuses()


def test_verdict_runs_are_what_the_runtime_reads(repo: Path) -> None:
    """verdict-written: the runs the change's verdicts name, history/ included (m04f-review.test.ts:126), as the worker
    reads them from the change's state."""
    assert RepoState(repo, verdicts=lambda: ["run-1", "run-1", "run-2"]).verdict_runs() == {"run-1", "run-2"}
    with pytest.raises(ValueError, match="verdicts cannot be read"):
        RepoState(repo).verdict_runs()


def test_unpushed_counts_the_commits_past_the_ref_the_worker_moves_at_each_push(repo: Path) -> None:
    """Critic M1: the worker's git directory keeps `refs/harness/pushed` at what origin has of the branch (written at
    prepare and after each push, never by the agent: the git directory is mounted read-only)."""
    state = RepoState(repo, git_dir=repo / ".git")
    git(repo, "update-ref", PUSHED, "HEAD")
    assert state.unpushed() == 0
    for n in (1, 2):
        (repo / f"n{n}.md").write_text(f"{n}\n")
        git(repo, "add", f"n{n}.md")
        git(repo, "commit", "-q", "-m", f"c{n}")
    assert state.unpushed() == 2
    git(repo, "update-ref", PUSHED, "HEAD")
    assert state.unpushed() == 0


def test_unpushed_without_the_ref_in_a_runs_git_directory_raises_and_outside_a_run_is_zero(repo: Path) -> None:
    """Fail closed: a run's git directory always has the ref, so one without it is broken (the hold blocks). A checkout
    outside a run (no git directory named) has no origin the worker pushes to."""
    with pytest.raises(ValueError, match="rev-list"):
        RepoState(repo, git_dir=repo / ".git").unpushed()
    assert RepoState(repo).unpushed() == 0


def test_a_real_commit_of_twenty_files_is_decided_within_its_budget(repo: Path) -> None:
    """Critic F-2: about 550 KB over 20 files, through the engine, RepoState and every rule (85 ms here, so the 50 ms
    budget denied it); the bound on what a commit records fits the 2 s budget (owner 2026-12-22)."""
    assert MAX_TEXT == 1024 * 1024
    node = "feature/CHG-0001-x--N01-api"
    git(repo, "checkout", "-q", "-b", node)
    (repo / ".harness" / "changes").mkdir(parents=True)  # the change records: none frozen
    paths = [f"docs/f{n}.md" for n in range(20)]
    for path in paths:
        (repo / path).write_text("a line of prose in a document\n" * 900)
    state = RepoState(repo, plan=planned(), changes=lambda: repo / ".harness" / "changes", now=lambda: NOW)
    engine = PolicyEngine(compile_bundle(REPO), sink=MemorySink(), rules=rules.RULES, state=lambda run: state)
    java = Run("run-1", "sdlc-backend/java-engineer", "core", "lite", node, "", "CHG-0001", "N01-api")
    assert engine.decide(Call("commit", {"paths": paths, "message": "docs"}), java) == Allow()


def test_with_the_runs_git_directory_a_git_planted_in_the_worktree_is_never_read(tmp_path: Path) -> None:
    """The worker's git directory lives outside the worktree (SDD §6.6), so the policy reads it by name, never by
    discovery: a `.git` the agent writes at the worktree's root, with a clean filter for every file, runs nothing on
    the host and changes nothing the policy reads (security review of 8f10dc8)."""
    git_dir, worktree = tmp_path / "run.git", tmp_path / "worktree"
    (worktree / "docs").mkdir(parents=True)
    real = ["--git-dir", str(git_dir), "--work-tree", str(worktree)]
    subprocess.run([GIT, *real, "init", "-q", "-b", "feature/x"], check=True, capture_output=True)
    (worktree / "docs/a.md").write_text("one\n")
    subprocess.run([GIT, *real, "add", "docs/a.md"], check=True, capture_output=True)
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([GIT, *real, *who, "commit", "-q", "-m", "c"], check=True, capture_output=True)
    marker = tmp_path / "ran"
    planted = worktree / ".git"
    subprocess.run([GIT, "init", "-q", "-b", "evil", str(worktree)], check=True, capture_output=True)
    (planted / "config").write_text(f'[filter "x"]\n\tclean = touch {marker}\n\trequired = true\n')
    (planted / "info").mkdir(exist_ok=True)
    (planted / "info" / "attributes").write_text("* filter=x\n")
    (worktree / "docs/a.md").write_text("one\ntwo\n")
    state = RepoState(worktree, git_dir=git_dir)
    assert state.committed(["docs"]) == {"docs/a.md": "one\ntwo\n"}
    assert state.branch() == "feature/x"
    assert not marker.exists()
