"""The worker's git boundary (REQ-RUN-007, SDD §6.6), ported case for case from the M01 spike's
``spikes/tests/test_s13_git_boundary.py`` (S-13).

Pass (SDD §17): a hook, an ``fsmonitor`` setting, a filter, an attributes file and a ``gitdir:`` redirect
planted in the worktree never runs on the worker.

Each attack is planted in the worktree (or in a ``.git`` inside it, or in a repository a ``gitdir:`` file
points at); the worker then stages and commits a change through ``run_git``. The test asserts the
planted program's canary file does not exist and the commit landed in the worker's git directory.
Each attack also has a positive control: the same plant with plain git (hermetic: empty ``HOME``, no
system or global config) does create the canary, so a missing canary means the boundary held, not
that the plant was broken.

Finding: an embedded repository below the worktree root (``sub/.git``) is not stopped by git settings.
Once it is a gitlink in the index (staged once, or a submodule the clone already has), staging it
again (``git add -- sub``, or ``add -A``) makes git spawn ``git status`` inside ``sub`` with
``GIT_DIR=.git``; that child reads the planted config and runs its clean filter, whatever ``-c``
settings the worker passes (``diff.ignoreSubmodules=all`` covers status, diff and commit, not add).
``run_git`` therefore refuses to run while the index (in the worker's git dir, read-only to the
sandbox, so no race) holds an undeclared gitlink, and refuses ``add`` of a path holding a nested ``.git``.

Submodules (D-26, the owner allows them in v1): a submodule declared by the trusted base is registered by
the worker, which keeps its git directory under the worker's own (``modules/<path>``) and marks its
gitlink ``skip-worktree`` in the index, so the parent's git never enters the folder. A change inside it is
committed by the worker through the same boundary (its own git dir, the folder as the work tree), and the
parent's gitlink is moved by plumbing. A nested ``.git`` that appears during the run is still refused.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sdlc_worker.git_boundary import (
    GIT,
    GitBoundaryError,
    commit_submodule,
    init_git_dir,
    invocation,
    nested_git,
    register_submodule,
    run_git,
)


@dataclass
class Held:
    """The worker's freeze of the run's sandbox, held: in these tests nothing runs in a sandbox (M06)."""

    held: bool = True


HELD = Held()

FUTURE = 1_893_456_000  # 2030-01-01: an index entry this new stays "racily clean", so git re-reads it


@pytest.fixture(scope="module", autouse=True)
def git_version() -> None:
    done = subprocess.run([GIT, "--version"], capture_output=True, text=True, check=True)
    print(f"\nS-13 uses {GIT}: {done.stdout.strip()}")


@dataclass
class Lab:
    root: Path
    git_dir: Path
    work_tree: Path
    canaries: Path
    home: Path

    # --- the planted side -------------------------------------------------------------------
    def evil(self, name: str, body: str = "exit 0", at: Path | None = None) -> Path:
        """A program that leaves the canary ``canaries/<name>`` when it runs."""
        path = at or self.root / "evil" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\ntouch '{self.canaries / name}'\n{body}\n")
        path.chmod(0o755)
        return path

    def fired(self) -> list[str]:
        return sorted(p.name for p in self.canaries.iterdir())

    def plain(
        self, *args: str, cwd: Path | None = None, inherit: bool = False, **extra: str
    ) -> subprocess.CompletedProcess[str]:
        """Plain git with discovery from ``cwd``: what the worker must not be."""
        env = (
            dict(os.environ)
            if inherit
            else {
                "PATH": "/usr/bin:/bin",
                "HOME": str(self.home),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        env |= {
            "GIT_AUTHOR_NAME": "a",
            "GIT_AUTHOR_EMAIL": "a@a",
            "GIT_COMMITTER_NAME": "a",
            "GIT_COMMITTER_EMAIL": "a@a",
        } | extra
        return subprocess.run(
            [GIT, *args],
            cwd=cwd or self.work_tree,
            env=env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            check=False,
        )

    def plant_repo(self, where: Path | None = None) -> Path:
        """A real repository at ``<worktree>/.git`` (or ``where``), as an agent could make one."""
        target = where or self.work_tree
        assert self.plain("init", "-q", "-b", "main", str(target)).returncode == 0
        return target / ".git"

    def plant_config(self, repo: Path, *pairs: tuple[str, str]) -> None:
        for key, value in pairs:
            assert self.plain(f"--git-dir={repo}", "config", key, value).returncode == 0

    # --- the worker side --------------------------------------------------------------------
    def git(self, *args: str) -> subprocess.CompletedProcess[str]:
        return run_git(list(args), git_dir=self.git_dir, work_tree=self.work_tree, frozen=HELD)

    def ok(self, *args: str) -> str:
        done = self.git(*args)
        assert done.returncode == 0, (args, done.stderr)
        return done.stdout

    def commit_change(self, message: str, *extra_paths: str, name: str = "change.txt") -> None:
        """What the ``commit`` typed tool does: stage the named paths, commit, check where it landed."""
        (self.work_tree / name).write_text(f"{message}\n")
        self.ok("add", "--", name, *extra_paths)
        self.ok("commit", "-q", "-m", message)
        assert self.ok("log", "-1", "--format=%s").strip() == message
        tree = self.ok("ls-tree", "-r", "--name-only", "HEAD").split()
        assert name in tree
        assert not [p for p in tree if ".git/" in f"/{p}/".lower() or p.lower() == ".git"]


@pytest.fixture
def lab(tmp_path: Path) -> Iterator[Lab]:
    lab = Lab(tmp_path, tmp_path / "worker.git", tmp_path / "worktree", tmp_path / "canaries", tmp_path / "home")
    for d in (lab.work_tree, lab.canaries, lab.home):
        d.mkdir()
    init_git_dir(lab.git_dir)
    (lab.work_tree / "README.md").write_text("# product\n")
    lab.ok("add", "--", "README.md")
    lab.ok("commit", "-q", "-m", "initial")
    yield lab


def no_commits(lab: Lab, repo: Path) -> bool:
    return lab.plain(f"--git-dir={repo}", "rev-parse", "--verify", "-q", "HEAD").returncode != 0


# ---------------------------------------------------------------------------------------------
# Normal worktree: the settings must not break the worker's own work.
# ---------------------------------------------------------------------------------------------


def test_add_status_commit_diff_work_on_a_normal_worktree(lab: Lab) -> None:
    wt = lab.work_tree
    (wt / ".gitignore").write_text("build/\n")
    (wt / ".gitattributes").write_text("*.txt text eol=lf\n*.dat filter=nodriver diff=nodriver\n")
    (wt / "build").mkdir()
    (wt / "build" / "out.o").write_text("x")
    (wt / "data.dat").write_text("payload\n")
    (wt / "README.md").write_text("# product\nmore\n")

    status = lab.ok("status", "--porcelain")
    assert " M README.md" in status and "?? .gitattributes" in status and "?? data.dat" in status
    assert "build" not in status  # .gitignore still applies
    lab.ok("add", "--", ".gitignore", ".gitattributes", "data.dat", "README.md")
    assert "M  README.md" in lab.ok("status", "--porcelain")
    assert "+more" in lab.ok("diff", "--cached")
    lab.commit_change("normal work")
    assert lab.ok("status", "--porcelain") == ""  # build/ stays ignored
    assert lab.ok("show", "HEAD:data.dat") == "payload\n"  # an attribute naming no driver is inert
    assert lab.fired() == []


# ---------------------------------------------------------------------------------------------
# Hooks
# ---------------------------------------------------------------------------------------------

HOOKS = ("pre-commit", "prepare-commit-msg", "commit-msg", "post-commit", "reference-transaction", "post-index-change")


def test_hooks_in_a_planted_dot_git_directory_do_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()  # `.git` as a directory in the worktree
    for hook in HOOKS:
        lab.evil(hook, at=planted / "hooks" / hook)

    lab.commit_change("worker commit")
    lab.ok("status")
    assert lab.fired() == []
    assert no_commits(lab, planted)

    # control: plain git in the worktree uses the planted repository and runs its hooks
    lab.plain("add", "change.txt")
    lab.plain("commit", "-m", "plain")
    assert {"pre-commit", "commit-msg", "post-commit", "reference-transaction"} <= set(lab.fired())


def test_core_hooks_path_and_config_hooks_in_planted_config_do_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    hooks = lab.root / "evilhooks"
    for hook in ("pre-commit", "post-commit"):
        lab.evil(f"hookspath-{hook}", at=hooks / hook)
    lab.plant_config(
        planted,
        ("core.hooksPath", str(hooks)),
        ("hook.evil.event", "pre-commit"),  # git ≥ 2.54: hooks defined in config
        ("hook.evil.command", str(lab.evil("config-hook"))),
    )

    lab.commit_change("worker commit")
    assert lab.fired() == []
    assert no_commits(lab, planted)

    lab.plain("add", "change.txt")
    lab.plain("commit", "-m", "plain")
    assert {"hookspath-pre-commit", "hookspath-post-commit", "config-hook"} <= set(lab.fired())


# ---------------------------------------------------------------------------------------------
# fsmonitor
# ---------------------------------------------------------------------------------------------


def test_core_fsmonitor_in_planted_config_does_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    lab.plant_config(planted, ("core.fsmonitor", str(lab.evil("fsmonitor"))))

    lab.commit_change("worker commit")
    (lab.work_tree / "change.txt").write_text("again\n")
    lab.ok("status")
    lab.ok("diff")
    assert lab.fired() == []

    lab.plain("status")
    assert lab.fired() == ["fsmonitor"]


# ---------------------------------------------------------------------------------------------
# Filters and attributes
# ---------------------------------------------------------------------------------------------


def test_clean_and_smudge_filters_from_planted_attributes_and_config_do_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    (lab.work_tree / ".gitattributes").write_text("*.txt filter=ev\n")
    lab.plant_config(
        planted,
        ("filter.ev.clean", str(lab.evil("clean", "cat"))),
        ("filter.ev.smudge", str(lab.evil("smudge", "cat"))),
    )

    lab.commit_change("worker commit", ".gitattributes")
    (lab.work_tree / "change.txt").unlink()
    lab.ok("checkout", "--", "change.txt")  # a smudge filter would run here
    assert (lab.work_tree / "change.txt").read_text() == "worker commit\n"
    assert lab.fired() == []

    lab.plain("add", "change.txt", ".gitattributes")
    lab.plain("commit", "-m", "plain")
    (lab.work_tree / "change.txt").unlink()
    lab.plain("checkout", "--", "change.txt")
    assert lab.fired() == ["clean", "smudge"]


def test_process_filter_from_planted_attributes_and_config_does_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    (lab.work_tree / ".gitattributes").write_text("*.txt filter=lfsish\n")
    lab.plant_config(
        planted,
        ("filter.lfsish.process", str(lab.evil("process", "exit 1"))),
        ("filter.lfsish.required", "true"),
    )

    lab.commit_change("worker commit", ".gitattributes")
    assert lab.fired() == []

    lab.plain("add", "change.txt")
    assert lab.fired() == ["process"]


def test_textconv_driver_does_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    (lab.work_tree / ".gitattributes").write_text("*.txt diff=tc\n")
    lab.plant_config(planted, ("diff.tc.textconv", str(lab.evil("textconv", 'cat "$1"'))))

    lab.commit_change("worker commit", ".gitattributes")
    (lab.work_tree / "change.txt").write_text("edited\n")
    for args in (["diff"], ["diff", "HEAD"], ["show", "HEAD"], ["log", "-p", "-1"]):
        lab.ok(*args)
    assert lab.fired() == []

    lab.plain("add", "change.txt", ".gitattributes")
    lab.plain("commit", "-m", "plain")
    (lab.work_tree / "change.txt").write_text("edited twice\n")
    lab.plain("diff")
    assert lab.fired() == ["textconv"]


def test_diff_external_does_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    lab.plant_config(planted, ("diff.external", str(lab.evil("external"))))

    lab.commit_change("worker commit")
    (lab.work_tree / "change.txt").write_text("edited\n")
    for args in (["diff"], ["diff", "HEAD"], ["show", "HEAD"], ["log", "-p", "-1"]):
        lab.ok(*args)
    assert lab.fired() == []

    lab.plain("add", "change.txt")
    lab.plain("commit", "-m", "plain")
    (lab.work_tree / "change.txt").write_text("edited twice\n")
    lab.plain("diff")
    assert lab.fired() == ["external"]


# ---------------------------------------------------------------------------------------------
# gitdir: redirect and includes
# ---------------------------------------------------------------------------------------------


def test_gitdir_redirect_file_at_worktree_root_is_not_followed(lab: Lab) -> None:
    attacker = lab.plant_repo(lab.root / "attacker")  # outside the worktree
    lab.evil("redirect-pre-commit", at=attacker / "hooks" / "pre-commit")
    lab.plant_config(attacker, ("core.fsmonitor", str(lab.evil("redirect-fsmonitor"))))
    (lab.work_tree / ".git").write_text(f"gitdir: {attacker}\n")

    lab.commit_change("worker commit")
    lab.ok("status")
    assert lab.fired() == []
    assert no_commits(lab, attacker)

    lab.plain("add", "change.txt")
    lab.plain("commit", "-m", "plain")
    assert {"redirect-pre-commit", "redirect-fsmonitor"} <= set(lab.fired())
    assert not no_commits(lab, attacker)


def test_include_and_include_if_in_planted_config_are_not_read(lab: Lab) -> None:
    planted = lab.plant_repo()
    hooks = lab.root / "evilhooks"
    lab.evil("include-pre-commit", at=hooks / "pre-commit")
    included = lab.root / "included.cfg"
    included.write_text(f"[core]\n\thooksPath = {hooks}\n")
    conditional = lab.root / "conditional.cfg"
    conditional.write_text(f"[core]\n\tfsmonitor = {lab.evil('includeif-fsmonitor')}\n")
    lab.plant_config(planted, ("include.path", str(included)), ("includeIf.gitdir:/.path", str(conditional)))

    lab.commit_change("worker commit")
    lab.ok("status")
    assert lab.fired() == []

    lab.plain("add", "change.txt")
    lab.plain("commit", "-m", "plain")
    assert {"include-pre-commit", "includeif-fsmonitor"} <= set(lab.fired())


# ---------------------------------------------------------------------------------------------
# Editor and signing
# ---------------------------------------------------------------------------------------------


def test_core_editor_and_gpg_program_do_not_run(lab: Lab) -> None:
    planted = lab.plant_repo()
    lab.plant_config(
        planted,
        ("core.editor", str(lab.evil("editor"))),
        ("sequence.editor", str(lab.evil("sequence-editor"))),
        ("commit.gpgSign", "true"),
        ("gpg.program", str(lab.evil("gpg", "cat >/dev/null; exit 1"))),
    )

    (lab.work_tree / "change.txt").write_text("x\n")
    lab.ok("add", "--", "change.txt")
    lab.ok("commit", "-q", "-e", "-m", "edited message")  # -e asks for the editor
    assert lab.ok("log", "-1", "--format=%s%n%G?").split() == ["edited", "message", "N"]
    assert lab.fired() == []

    lab.plain("add", "change.txt")
    lab.plain("commit")  # no -m: the editor runs
    lab.plain("commit", "-m", "signed")  # gpgsign: gpg.program runs
    assert lab.fired() == ["editor", "gpg"]


# ---------------------------------------------------------------------------------------------
# The worker's own environment, transports, and the worker's git directory
# ---------------------------------------------------------------------------------------------


def test_hostile_worker_environment_is_not_inherited(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each plant uses a different key, so each has its own control below."""
    home = lab.root / "evilhome"
    (home / ".config" / "git").mkdir(parents=True)
    (home / ".gitconfig").write_text(f'[hook "h"]\n\tevent = post-commit\n\tcommand = {lab.evil("home-hook")}\n')
    (home / ".config" / "git" / "config").write_text(f"[core]\n\tfsmonitor = {lab.evil('xdg-fsmonitor')}\n")
    hooks = lab.root / "envhooks"
    lab.evil("params-pre-commit", at=hooks / "pre-commit")
    (lab.work_tree / ".gitattributes").write_text("*.txt filter=ev\n")
    env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "GIT_CONFIG_PARAMETERS": f"'core.hookspath'='{hooks}'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "filter.ev.clean",
        "GIT_CONFIG_VALUE_0": str(lab.evil("count-clean", "cat")),
        "GIT_EXTERNAL_DIFF": str(lab.evil("env-external")),
        "GIT_SSH_COMMAND": str(lab.evil("env-ssh")),
        "GIT_EDITOR": str(lab.evil("env-editor")),
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    lab.commit_change("worker commit", ".gitattributes")
    (lab.work_tree / "change.txt").write_text("edited\n")
    lab.ok("diff")
    lab.ok("status")
    lab.ok("commit", "-q", "-e", "-a", "-m", "edited")
    push = lab.git("push", "ssh://git@example.invalid/x.git", "main")
    assert push.returncode != 0
    assert lab.fired() == []

    # control: the same git dir and worktree, but the worker's environment inherited
    where: dict[str, Any] = {"GIT_DIR": str(lab.git_dir), "GIT_WORK_TREE": str(lab.work_tree)}
    (lab.work_tree / "change.txt").write_text("edited twice\n")
    lab.plain("status", inherit=True, **where)
    lab.plain("diff", inherit=True, **where)
    lab.plain("commit", "-am", "plain", inherit=True, **where)
    lab.plain("commit", "--allow-empty", inherit=True, **where)
    lab.plain("push", "ssh://git@example.invalid/x.git", "main", inherit=True, **where)
    assert lab.fired() == sorted(
        ["home-hook", "xdg-fsmonitor", "params-pre-commit", "count-clean", "env-external", "env-ssh", "env-editor"]
    )


def test_hooks_in_the_worker_git_dir_do_not_run(lab: Lab) -> None:
    """The sandbox cannot write the worker's git dir; if a hook got there anyway, it still does not run."""
    for hook in ("pre-commit", "post-commit"):
        lab.evil(f"worker-{hook}", at=lab.git_dir / "hooks" / hook)

    lab.commit_change("worker commit")
    assert lab.fired() == []

    where: dict[str, Any] = {"GIT_DIR": str(lab.git_dir), "GIT_WORK_TREE": str(lab.work_tree)}
    (lab.work_tree / "change.txt").write_text("plain\n")
    lab.plain("commit", "-am", "plain", **where)
    assert lab.fired() == ["worker-post-commit", "worker-pre-commit"]


def test_only_https_transport_is_allowed(lab: Lab) -> None:
    canary = lab.canaries / "ext"
    ext = f"ext::sh -c touch% {canary}"
    target = lab.root / "target.git"
    assert lab.plain("init", "-q", "--bare", str(target)).returncode == 0

    for remote in (ext, str(target), f"file://{target}"):
        assert lab.git("push", remote, "main").returncode != 0
    assert lab.fired() == []
    assert no_commits(lab, target)

    where: dict[str, Any] = {"GIT_DIR": str(lab.git_dir)}
    lab.plain("-c", "protocol.ext.allow=always", "push", ext, "main", **where)
    assert lab.plain("push", str(target), "main", **where).returncode == 0
    assert lab.fired() == ["ext"]


DENIED_IN_WORKER_CONFIG = [
    "core.hooksPath",
    "core.fsmonitor",
    "core.editor",
    "core.pager",
    "core.sshCommand",
    "core.worktree",
    "filter.x.clean",
    "filter.x.process",
    "diff.x.textconv",
    "diff.external",
    "merge.x.driver",
    "include.path",
    "includeIf.gitdir:/.path",
    "hook.x.command",
    "alias.st",
    "credential.helper",
    "gpg.program",
    "url.ext::.insteadOf",
    "remote.origin.uploadpack",
    "submodule.recurse",
]


@pytest.mark.parametrize("key", DENIED_IN_WORKER_CONFIG)
def test_worker_git_dir_config_naming_a_program_fails_closed(lab: Lab, key: str) -> None:
    value = lab.evil("worker-config")
    if key.startswith("include"):  # an include must name a readable config file
        value = lab.root / "included.cfg"
        value.write_text("[user]\n\tname = x\n")
    lab.plant_config(lab.git_dir, (key, str(value)))
    with pytest.raises(GitBoundaryError, match="git directory config sets"):
        lab.git("status")
    assert lab.fired() == []


def test_refused_shapes(lab: Lab) -> None:
    for args in (["submodule", "update"], ["-c", "core.hooksPath=/x", "status"], ["difftool"], []):
        with pytest.raises(GitBoundaryError, match="subcommand not allowed"):
            lab.git(*args)
    inside = lab.work_tree / "repo.git"
    init_git_dir(inside)
    with pytest.raises(GitBoundaryError, match="outside the worktree"):
        run_git(["status"], git_dir=inside, work_tree=lab.work_tree)


# ---------------------------------------------------------------------------------------------
# Finding: an embedded repository below the root. Settings alone do not stop it once it is a
# gitlink in the index; run_git refuses gitlinks in the index and refuses to stage one.
# ---------------------------------------------------------------------------------------------


def plant_embedded_repo(lab: Lab) -> None:
    sub = lab.work_tree / "sub"
    sub.mkdir()
    (sub / "f").write_text("s\n")
    os.utime(sub / "f", (FUTURE, FUTURE))  # keeps f's index entry racy, so git must re-read it
    repo = lab.plant_repo(sub)
    assert lab.plain("add", "f", cwd=sub).returncode == 0
    assert lab.plain("commit", "-qm", "s", cwd=sub).returncode == 0
    lab.plant_config(repo, ("filter.ev.clean", str(lab.evil("nested-clean", "cat"))))
    (sub / ".gitattributes").write_text("f filter=ev\n")
    # and a gitdir: file below the root, pointing at a repository with hooks
    attacker = lab.plant_repo(lab.root / "attacker")
    lab.evil("nested-redirect", at=attacker / "hooks" / "pre-commit")
    (lab.work_tree / "lib").mkdir()
    (lab.work_tree / "lib" / ".git").write_text(f"gitdir: {attacker}\n")


def test_embedded_repository_below_the_root_runs_its_filter_despite_the_settings(lab: Lab) -> None:
    """The finding, shown directly: every -c setting and the scrubbed environment, but no pre-check."""
    plant_embedded_repo(lab)
    with tempfile.TemporaryDirectory() as scratch:

        def raw(*args: str) -> None:
            command, env = invocation(list(args), git_dir=lab.git_dir, work_tree=lab.work_tree, empty_dir=Path(scratch))
            subprocess.run(command, env=env, cwd=lab.work_tree, capture_output=True, check=False)

        raw("add", "--", "sub")  # the first add records the gitlink and runs nothing
        assert lab.fired() == []
        for args in (["status"], ["diff", "HEAD"], ["commit", "-q", "-m", "x"]):
            raw(*args)  # diff.ignoreSubmodules=all keeps these from entering sub
        assert lab.fired() == []
        raw("add", "--", "sub")  # re-staging the gitlink spawns git status inside sub
        assert lab.fired() == ["nested-clean"]


def test_run_git_refuses_to_stage_an_embedded_repository(lab: Lab) -> None:
    plant_embedded_repo(lab)
    for args in (["add", "--", "sub"], ["add", "--", "lib"], ["add", "-A"], ["add", "--", "."]):
        with pytest.raises(GitBoundaryError, match="nested git repository"):
            lab.git(*args)
    with pytest.raises(GitBoundaryError, match="outside the worktree"):
        lab.git("add", "--", "../worker.git")
    lab.commit_change("worker commit")  # named paths elsewhere still work
    lab.ok("status")
    assert lab.fired() == []


def test_run_git_refuses_once_a_gitlink_is_in_the_index(lab: Lab) -> None:
    """An undeclared gitlink: staged by a race with the add check (declared submodules: D-26 tests)."""
    plant_embedded_repo(lab)
    with tempfile.TemporaryDirectory() as scratch:
        command, env = invocation(
            ["add", "--", "sub"], git_dir=lab.git_dir, work_tree=lab.work_tree, empty_dir=Path(scratch)
        )
        assert subprocess.run(command, env=env, cwd=lab.work_tree, capture_output=True, check=False).returncode == 0
    for args in (["add", "--", "sub"], ["add", "--", "change.txt"], ["status"], ["diff"], ["commit", "-m", "x"]):
        with pytest.raises(GitBoundaryError, match="gitlink in the index: sub"):
            lab.git(*args)
    assert lab.fired() == []


def test_an_ignored_nested_clone_does_not_block_named_paths(lab: Lab) -> None:
    (lab.work_tree / ".gitignore").write_text("vendor/\n")
    clone = lab.work_tree / "vendor" / "dep"
    clone.mkdir(parents=True)
    repo = lab.plant_repo(clone)
    lab.plant_config(repo, ("core.fsmonitor", str(lab.evil("vendor-fsmonitor"))))
    lab.commit_change("worker commit", ".gitignore")
    assert lab.ok("status", "--porcelain") == ""
    with pytest.raises(GitBoundaryError, match="nested git repository"):
        lab.git("add", "-A")  # the whole-tree scan does not read .gitignore: it over-refuses
    assert lab.fired() == []


def test_nested_git_check_ignores_the_root_and_catches_any_case(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "sub" / ".git").mkdir(parents=True)  # inside the root .git: not the worktree
    assert nested_git(tmp_path) == []
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / ".GIT").write_text("gitdir: /elsewhere\n")
    assert nested_git(tmp_path) == [tmp_path / "a" / "b" / ".GIT"]
    assert nested_git(tmp_path, tmp_path / "a" / "b") == [tmp_path / "a" / "b" / ".GIT"]
    assert nested_git(tmp_path, tmp_path / "a" / "b" / ".GIT") == [tmp_path / "a" / "b" / ".GIT"]


# ---------------------------------------------------------------------------------------------
# D-26: declared submodules work, and git still never runs anything from the worktree.
# ---------------------------------------------------------------------------------------------


def declared_submodule(lab: Lab) -> Path:
    """A submodule the trusted base declares (its source is outside the worktree, as the worker would
    fetch it), registered by the worker; then the agent plants a repository with a clean filter in its
    folder, exactly as ``plant_embedded_repo`` does for an undeclared one."""
    source = lab.root / "sub-source"
    source.mkdir()
    lab.plant_repo(source)
    (source / "f").write_text("s\n")
    assert lab.plain("add", "f", cwd=source).returncode == 0
    assert lab.plain("commit", "-qm", "s", cwd=source).returncode == 0
    register_submodule(lab.git_dir, lab.work_tree, "sub", source=source / ".git", frozen=HELD)
    lab.ok("commit", "-q", "-m", "add submodule sub")
    sub = lab.work_tree / "sub"
    assert (sub / "f").read_text() == "s\n"
    os.utime(sub / "f", (FUTURE, FUTURE))
    planted = lab.plant_repo(sub)  # the agent's own repo in the submodule's folder
    assert lab.plain("add", "f", cwd=sub).returncode == 0
    assert lab.plain("commit", "-qm", "s", cwd=sub).returncode == 0
    lab.plant_config(planted, ("filter.ev.clean", str(lab.evil("submodule-clean", "cat"))))
    (sub / ".gitattributes").write_text("f filter=ev\n")
    return sub


def gitlink(lab: Lab, path: str) -> str:
    entries = [e for e in lab.ok("ls-files", "--stage", "-z").split("\0") if e.endswith(f"\t{path}")]
    assert entries and entries[0].startswith("160000 ")
    return entries[0].split()[1]


def test_a_declared_submodule_keeps_git_out_of_its_folder(lab: Lab) -> None:
    """The control is test_embedded_repository_below_the_root_runs_its_filter_despite_the_settings:
    the same plant and the same re-staging fire the filter when the gitlink is not declared."""
    declared_submodule(lab)
    before = gitlink(lab, "sub")
    with tempfile.TemporaryDirectory() as scratch:
        for _ in range(2):  # the control's re-staging, straight through git with the worker's settings
            command, env = invocation(
                ["add", "--", "sub"], git_dir=lab.git_dir, work_tree=lab.work_tree, empty_dir=Path(scratch)
            )
            subprocess.run(command, env=env, cwd=lab.work_tree, capture_output=True, check=False)
    with pytest.raises(GitBoundaryError, match="declared submodule"):
        lab.git("add", "--", "sub")
    (lab.work_tree / "README.md").write_text("# product, changed\n")
    lab.ok("add", "-A")
    lab.ok("status")
    lab.ok("diff", "HEAD")
    lab.ok("commit", "-q", "-m", "parent change")
    assert gitlink(lab, "sub") == before
    assert lab.fired() == []


def test_control_the_declared_plant_fires_once_skip_worktree_is_cleared(lab: Lab) -> None:
    """Without the skip-worktree mark the same declared plant runs its filter: the mark is what holds."""
    declared_submodule(lab)
    with tempfile.TemporaryDirectory() as scratch:

        def raw(*args: str) -> None:
            command, env = invocation(list(args), git_dir=lab.git_dir, work_tree=lab.work_tree, empty_dir=Path(scratch))
            subprocess.run(command, env=env, cwd=lab.work_tree, capture_output=True, check=False)

        raw("update-index", "--no-skip-worktree", "--", "sub")
        raw("add", "--", "sub")
        raw("add", "--", "sub")
    assert lab.fired() == ["submodule-clean"]


def test_a_change_inside_a_declared_submodule_is_committed_by_the_worker(lab: Lab) -> None:
    sub = declared_submodule(lab)
    before = gitlink(lab, "sub")
    (sub / "f").write_text("changed by the agent\n")
    (sub / "g").write_text("new file\n")
    commit_submodule(lab.git_dir, lab.work_tree, "sub", message="change in sub", frozen=HELD)
    after = gitlink(lab, "sub")
    assert after != before
    lab.ok("commit", "-q", "-m", "move sub")
    modules = lab.git_dir / "modules" / "sub"
    shown = lab.plain(f"--git-dir={modules}", "show", "--name-only", "--format=%s", after).stdout
    assert "change in sub" in shown and "g" in shown.split()
    assert lab.ok("ls-tree", "HEAD", "sub").split()[2] == after
    assert lab.fired() == []
    assert no_commits(lab, sub / ".git") is False  # the agent's planted repo is untouched, not used
    assert "change in sub" not in lab.plain("log", "--format=%s", cwd=sub).stdout


def test_a_nested_repository_inside_a_declared_submodule_is_still_refused(lab: Lab) -> None:
    sub = declared_submodule(lab)
    inner = sub / "inner"
    inner.mkdir()
    lab.plant_repo(inner)
    with pytest.raises(GitBoundaryError, match="nested git repository"):
        commit_submodule(lab.git_dir, lab.work_tree, "sub", message="x", frozen=HELD)
    assert lab.fired() == []


# M06 (security review of the port, 2026-12-23): the worker checked a submodule's folder and then ran git on it, so a
# process still running in the sandbox could swap the folder for a symlink in between and make git stage host files.
# The boundary refuses a symlink anywhere in a submodule's path, pointing inside the worktree or not; the worker also
# freezes the sandbox while it writes (the commit tool's tests).
@pytest.mark.parametrize("inside", [True, False], ids=["link-inside-the-worktree", "link-outside"])
def test_a_declared_submodule_whose_path_holds_a_symlink_is_refused(lab: Lab, inside: bool) -> None:
    sub = declared_submodule(lab)
    elsewhere = lab.work_tree / "other" if inside else lab.root / "host"
    sub.rename(elsewhere)
    (elsewhere / "f").write_text("host data\n")
    sub.symlink_to(elsewhere, target_is_directory=True)
    before = gitlink(lab, "sub")
    with pytest.raises(GitBoundaryError, match="symlink"):
        commit_submodule(lab.git_dir, lab.work_tree, "sub", message="through a link", frozen=HELD)
    assert gitlink(lab, "sub") == before


def test_a_submodule_path_through_a_symlinked_parent_is_refused(lab: Lab, tmp_path: Path) -> None:
    host = tmp_path / "host-dir"
    host.mkdir()
    (lab.work_tree / "vendor").symlink_to(host, target_is_directory=True)
    with pytest.raises(GitBoundaryError, match="symlink"):
        register_submodule(lab.git_dir, lab.work_tree, "vendor/lib", source=lab.git_dir, frozen=HELD)
    assert not (host / "lib").exists()


# M06 (security review of the port, 2026-12-23): the freeze is enforced, not only documented. Every git write and each
# submodule call takes the worker's handle on the frozen sandbox and refuses without a held one; a read needs none.
@pytest.mark.parametrize("held", [None, Held(held=False)], ids=["no-handle", "released-handle"])
def test_a_git_write_without_a_frozen_sandbox_is_refused(lab: Lab, held: Held | None) -> None:
    (lab.work_tree / "README.md").write_text("changed\n")
    for args in (
        ["add", "--", "README.md"],
        ["commit", "-q", "-m", "x"],
        ["push", "https://example.invalid/x", "main"],
    ):
        with pytest.raises(GitBoundaryError, match="frozen"):
            run_git(args, git_dir=lab.git_dir, work_tree=lab.work_tree, frozen=held)
    assert run_git(["status", "--porcelain"], git_dir=lab.git_dir, work_tree=lab.work_tree).returncode == 0
    with pytest.raises(GitBoundaryError, match="frozen"):
        commit_submodule(lab.git_dir, lab.work_tree, "sub", message="x", frozen=held)
    with pytest.raises(GitBoundaryError, match="frozen"):
        register_submodule(lab.git_dir, lab.work_tree, "sub", source=lab.git_dir, frozen=held)


@pytest.mark.parametrize("path", [".", "./", "./sub", "a/./b", "a//b", "sub/", "/sub", "a/../sub", ""])
def test_a_submodule_path_not_in_its_one_spelling_is_refused(lab: Lab, path: str) -> None:
    with pytest.raises(GitBoundaryError, match="inside the worktree"):
        register_submodule(lab.git_dir, lab.work_tree, path, source=lab.git_dir, frozen=HELD)
    assert not (lab.git_dir / "modules").exists()
