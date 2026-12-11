"""The worker's git boundary (S-13, REQ-RUN-007, SDD §6.6).

The agent edits files in a worktree inside the run sandbox; the worker, outside the sandbox, runs git
for the typed tools (``commit``, ``push``). Everything in the worktree is untrusted, so ``run_git``:

- uses the worker's own git directory, passed explicitly, never one found in the worktree;
- refuses to run while the index holds a gitlink (mode 160000): git spawns a child git inside an
  embedded repository it re-stages, with ``GIT_DIR=<path>/.git``, and that child reads the planted
  repo's config (its clean filter runs even with every setting below; the S-13 test shows it). The
  index lives in the worker's git directory, which the sandbox sees read-only, so this check cannot race;
- refuses ``add`` of a path holding a nested ``.git`` (the first add of an embedded repository runs
  nothing but records the gitlink; refusing it early gives the agent a clear error);
- refuses to run when the worker's own config names a program (it should never; fail closed);
- runs git from an absolute path, with an environment built from scratch and ``-c`` settings that
  turn off everything that executes a program.

Paths a typed tool passes must come after ``--``; the worker stages only paths policy has checked.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path

GIT = shutil.which("git") or "/usr/bin/git"
"""Resolved once from the worker's PATH; the child's PATH is fixed below."""

IDENTITY = ("sdlc-worker", "sdlc-worker@invalid")

SUBCOMMANDS = frozenset(
    {"add", "rm", "commit", "status", "diff", "show", "log", "rev-parse", "ls-files", "ls-tree",
     "cat-file", "checkout", "restore", "reset", "push", "fetch"}
)
"""What the typed tools need; anything else (aliases, ``submodule``, ``difftool``, …) is refused."""

DIFF_FAMILY = frozenset({"diff", "show", "log"})
"""Subcommands that can run ``diff.external`` or a textconv driver; they always get ``--no-ext-diff
--no-textconv`` too, so a driver could not run even if one were configured."""

HOOK_EVENTS = (
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit",
    "prepare-commit-msg", "commit-msg", "post-commit", "pre-rebase", "post-checkout", "post-merge",
    "pre-push", "pre-receive", "update", "proc-receive", "post-receive", "post-update",
    "reference-transaction", "push-to-checkout", "pre-auto-gc", "post-rewrite", "sendemail-validate",
    "fsmonitor-watchman", "p4-changelist", "p4-prepare-changelist", "p4-post-changelist",
    "p4-pre-submit", "post-index-change",
)
"""Every hook event git documents (githooks(5)); git ≥ 2.54 also runs hooks defined in config."""

DENIED_KEYS = tuple(
    re.compile(p)
    for p in (
        r"include\..*", r"includeif\..*",          # pulls in another config file
        r"core\.(hookspath|fsmonitor|editor|pager|askpass|sshcommand|gitproxy)",
        r"core\.(alternaterefscommand|worktree|attributesfile)",
        r"sequence\.editor", r"pager\..*", r"alias\..*", r"hook\..*",
        r"filter\..*", r"diff\.external", r"diff\..*\.(textconv|command)", r"merge\..*\.driver",
        r"interactive\.difffilter", r"credential\..*helper", r"gpg\.(.*\.)?program",
        r"gpg\.ssh\.defaultkeycommand", r"remote\..*\.(uploadpack|receivepack|vcs|proxy)",
        r"url\..*\.(pushinsteadof|insteadof)", r"protocol\..*", r"submodule\..*",
        r"uploadpack\.packobjectshook", r"gc\.recentobjectshook", r"trailer\..*\.(cmd|command)",
        r"(difftool|mergetool|browser|man|guitool)\..*", r"(web|help|instaweb)\.browser",
        r"sendemail\..*cmd", r"diff\.(tool|guitool)", r"merge\.(tool|guitool)",
    )
)
"""Keys in the worker's own git config that name a program, pull in other config, redirect the
worktree or the remote, or turn submodule recursion on. The worker never sets them; finding one means
the git directory was tampered with, so ``run_git`` refuses."""


class GitBoundaryError(RuntimeError):
    """``run_git`` refused: the run's git directory or worktree is not safe to run git on."""


def settings(empty_dir: Path) -> list[str]:
    """The ``-c`` settings for every git call; command-line config wins over every config file."""
    pairs = [
        ("core.hooksPath", str(empty_dir)),        # hooks resolve in an empty folder: none run
        ("core.fsmonitor", "false"),               # no fsmonitor hook or daemon
        ("core.editor", ":"),                      # ":" is git's no-op editor
        ("sequence.editor", ":"),                  # same for rebase todo lists
        ("core.pager", "cat"),                     # no pager program (and --no-pager below)
        ("core.askPass", ""),                      # empty: git asks no helper for a password
        ("credential.helper", ""),                 # empty resets the helper list: no helper runs
        ("core.attributesFile", "/dev/null"),      # no per-user attributes file
        ("commit.gpgSign", "false"),               # gpg.program never runs on commit
        ("tag.gpgSign", "false"),                  # … nor on tag
        ("push.gpgSign", "false"),                 # … nor on push
        ("log.showSignature", "false"),            # … nor to verify signatures in log/show
        ("merge.verifySignatures", "false"),       # … nor on merge
        ("diff.ignoreSubmodules", "all"),          # status/diff/commit spawn no child git in a gitlink
        ("status.submoduleSummary", "false"),      # no submodule summary (another child git)
        ("submodule.recurse", "false"),            # no recursion into submodules
        ("fetch.recurseSubmodules", "false"),      # … on fetch
        ("push.recurseSubmodules", "no"),          # … on push
        ("protocol.allow", "never"),               # no transport unless listed below
        ("protocol.https.allow", "always"),        # https only: no ext::, file://, ssh, git://
        ("gc.auto", "0"),                          # no background gc or its hook
        ("maintenance.auto", "false"),             # no background maintenance
    ]
    pairs += [(f"hook.{event}.enabled", "false") for event in HOOK_EVENTS]  # config-defined hooks off
    return [arg for key, value in pairs for arg in ("-c", f"{key}={value}")]


def environment(empty_dir: Path, *, git_dir: Path, work_tree: Path) -> dict[str, str]:
    """The child's whole environment, built from nothing: no inherited ``GIT_*``, ``HOME`` or ``SSH_*``."""
    name, email = IDENTITY
    return {
        "PATH": "/usr/bin:/bin",                   # git runs by absolute path; sh for nothing we allow
        "LC_ALL": "C",                             # stable output for the worker to parse
        "HOME": str(empty_dir),                    # no ~/.gitconfig, ~/.config/git, ~/.ssh
        "XDG_CONFIG_HOME": str(empty_dir),         # no $XDG_CONFIG_HOME/git/{config,attributes}
        "GIT_CONFIG_NOSYSTEM": "1",                # no system config
        "GIT_CONFIG_SYSTEM": "/dev/null",          # … belt and braces
        "GIT_CONFIG_GLOBAL": "/dev/null",          # no global config
        "GIT_ATTR_NOSYSTEM": "1",                  # no system attributes file
        "GIT_DIR": str(git_dir),                   # the worker's git dir: no discovery, no .git file
        "GIT_WORK_TREE": str(work_tree),           # the agent's worktree, as files only
        "GIT_EDITOR": ":",                         # no editor, whatever the config says
        "GIT_SEQUENCE_EDITOR": ":",
        "GIT_PAGER": "cat",                        # no pager
        "PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",                # never prompt
        "GIT_ALLOW_PROTOCOL": "https",             # overrides protocol.* config: https only
        "GIT_PROTOCOL_FROM_USER": "0",             # "user"-policy protocols refused too
        "GIT_NO_REPLACE_OBJECTS": "1",             # refs/replace cannot swap what the worker commits
        "GIT_LITERAL_PATHSPECS": "1",              # a path means that path: no globs or :(magic)
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }


def invocation(
    args: Sequence[str], *, git_dir: Path, work_tree: Path, empty_dir: Path
) -> tuple[list[str], dict[str, str]]:
    """The argv and environment ``run_git`` uses, without its checks (the tests use it to show why the
    checks are needed)."""
    argv = list(args)
    if argv and argv[0] in DIFF_FAMILY:
        argv[1:1] = ["--no-ext-diff", "--no-textconv"]
    command = [GIT, "--no-pager", "--no-replace-objects", *settings(empty_dir), *argv]
    return command, environment(empty_dir, git_dir=git_dir, work_tree=work_tree)


def nested_git(work_tree: Path, under: Path | None = None) -> list[Path]:
    """Every ``.git`` (folder, file or link, any case) below the worktree root, within ``under`` if
    given. The one at the root is ignored by ``GIT_DIR``; one below it would become a gitlink."""
    found: list[Path] = []
    start = under or work_tree
    if start.name.casefold() == ".git" and start.parent != work_tree:
        return [start]
    for root, dirs, files in os.walk(start, followlinks=False):
        here = Path(root)
        for name in (*dirs, *files):
            if name.casefold() == ".git" and here != work_tree:
                found.append(here / name)
        dirs[:] = [d for d in dirs if not (here == work_tree and d.casefold() == ".git")]
    return found


def _query(args: list[str], git_dir: Path, work_tree: Path, empty_dir: Path, what: str) -> str:
    command, env = invocation(args, git_dir=git_dir, work_tree=work_tree, empty_dir=empty_dir)
    done = subprocess.run(command, env=env, cwd=empty_dir, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=30, check=False)
    if done.returncode != 0:  # fail closed
        raise GitBoundaryError(f"cannot read the git directory's {what}: {done.stderr.strip()}")
    return done.stdout


def _check_index(git_dir: Path, work_tree: Path, empty_dir: Path) -> None:
    """Fail closed if the index holds a gitlink: git would run a child git inside it."""
    out = _query(["ls-files", "--stage", "-z"], git_dir, work_tree, empty_dir, "index")
    for entry in filter(None, out.split("\0")):
        if entry.startswith("160000 "):
            path = entry.split("\t", 1)[-1]
            raise GitBoundaryError(f"gitlink in the index: {path}")


def _check_add_paths(args: Sequence[str], work_tree: Path) -> None:
    """Refuse ``add`` of a path that holds a nested ``.git``; no ``--`` paths means the whole tree."""
    paths = list(args[args.index("--") + 1:]) if "--" in args else []
    targets = [(work_tree / p).resolve() for p in paths] or [work_tree]
    for target in targets:
        if target != work_tree and work_tree not in target.parents:
            raise GitBoundaryError(f"path outside the worktree: {target}")
        if target.exists() and (nested := nested_git(work_tree, target)):
            raise GitBoundaryError(f"nested git repository in the worktree: {nested[0]}")


def _check_config(git_dir: Path, work_tree: Path, empty_dir: Path) -> None:
    """Fail closed if the worker's config (with its includes, as git will read it) names a program."""
    out = _query(["config", "--list", "--show-scope", "--includes", "-z"],
                 git_dir, work_tree, empty_dir, "config")
    tokens = out.split("\0")
    for scope, entry in zip(tokens[0::2], tokens[1::2], strict=False):
        key = entry.split("\n", 1)[0].lower()
        if scope != "command" and any(p.fullmatch(key) for p in DENIED_KEYS):
            raise GitBoundaryError(f"git directory config sets {key} ({scope}); refusing to run git")


def run_git(
    args: Sequence[str], *, git_dir: Path, work_tree: Path, timeout: float = 120.0
) -> subprocess.CompletedProcess[str]:
    """Run ``git <args>`` for a typed tool against the worker's ``git_dir`` and the agent's
    ``work_tree``. Raises ``GitBoundaryError`` when the call is not safe; returns the finished
    process otherwise (the caller checks ``returncode``)."""
    if not args or args[0].startswith("-") or args[0] not in SUBCOMMANDS:
        raise GitBoundaryError(f"git subcommand not allowed: {args[:1]}")
    git_dir, work_tree = git_dir.resolve(strict=True), work_tree.resolve(strict=True)
    if git_dir == work_tree or work_tree in git_dir.parents:
        raise GitBoundaryError("the git directory must live outside the worktree")
    with tempfile.TemporaryDirectory(prefix="sdlc-git-") as scratch:
        empty_dir = Path(scratch)
        _check_config(git_dir, work_tree, empty_dir)
        _check_index(git_dir, work_tree, empty_dir)
        if args[0] == "add":
            _check_add_paths(args, work_tree)
        command, env = invocation(args, git_dir=git_dir, work_tree=work_tree, empty_dir=empty_dir)
        return subprocess.run(command, env=env, cwd=work_tree, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=timeout, check=False)


def init_git_dir(git_dir: Path) -> None:
    """Create the run's git directory (outside any worktree), with no template hooks."""
    with tempfile.TemporaryDirectory(prefix="sdlc-git-") as scratch:
        empty_dir = Path(scratch)
        env = environment(empty_dir, git_dir=git_dir, work_tree=empty_dir)
        del env["GIT_DIR"], env["GIT_WORK_TREE"]
        for argv in (
            [GIT, "init", "-q", "--bare", f"--template={empty_dir}", "-b", "main", str(git_dir)],
            [GIT, f"--git-dir={git_dir}", "config", "core.bare", "false"],
        ):
            subprocess.run(argv, env=env, cwd=empty_dir, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=30, check=True)
