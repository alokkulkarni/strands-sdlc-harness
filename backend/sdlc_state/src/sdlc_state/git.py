"""git for the state library, ported from sdlc-harness `21adf8c` `packages/cli/src/git.ts` and `base.ts`.

Every call passes an argument list (no shell). `commit_files` builds a commit without touching the working tree or
the index. `safe_git` reads a repository whose config an agent or a PR may have edited (carried rule (c)): no hooks,
fsmonitor, pager, external diff, signature programs, alternate-refs command or attribute files, and none of the
inherited variables that would point git at another repository.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, cast

_GIT = shutil.which("git") or "git"
# Every githooks(5) event, each turned off with hook.<event>.enabled=false: core.hooksPath does not reach hooks defined
# in config (hook.<name>.command). Older git ignores the keys.
_HOOK_EVENTS = (
    "applypatch-msg", "pre-applypatch", "post-applypatch", "pre-commit", "pre-merge-commit", "prepare-commit-msg",
    "commit-msg", "post-commit", "pre-rebase", "post-checkout", "post-merge", "pre-push", "pre-receive", "update",
    "proc-receive", "post-receive", "post-update", "reference-transaction", "push-to-checkout", "pre-auto-gc",
    "post-rewrite", "sendemail-validate", "fsmonitor-watchman", "p4-changelist", "p4-prepare-changelist",
    "p4-post-changelist", "p4-pre-submit", "post-index-change",
)  # fmt: skip
_HOOKS_OFF = tuple(arg for event in _HOOK_EVENTS for arg in ("-c", f"hook.{event}.enabled=false"))
# State writes (fetch, push, update-ref) run none of the repository's hooks, fsmonitor or alternate-refs command; the
# state library's fetch and push name their pack programs (UPLOAD_PACK, RECEIVE_PACK). The person's own config
# otherwise applies: their credential helper, SSH command and commit signing are how D-50 pushes.
_NO_HOOKS = (
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "core.fsmonitor=false"),
    *("-c", "core.alternateRefsCommand="),
    *_HOOKS_OFF,
)
UPLOAD_PACK = "--upload-pack=git-upload-pack"
RECEIVE_PACK = "--receive-pack=git-receive-pack"


class GitError(Exception):
    """A git command failed; `stderr` carries git's message."""

    def __init__(self, args: Sequence[str], stderr: str) -> None:
        super().__init__(f"git {' '.join(args)}: {stderr.strip()}")
        self.args_ = tuple(args)
        self.stderr = stderr


def git(cwd: Path | str, args: Sequence[str], *, input: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Runs git in `cwd` and returns trimmed stdout; raises GitError on a non-zero exit."""
    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *_NO_HOOKS, *args],
        cwd=cwd,
        input=input,
        env={**_own_env(), **(env or {})},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    if done.returncode != 0:
        raise GitError(args, done.stderr)
    return done.stdout.strip()


def git_ok(cwd: Path | str, args: Sequence[str]) -> bool:
    """True when the command exits 0."""
    try:
        git(cwd, args)
    except GitError:
        return False
    return True


def has_remote(cwd: Path | str, remote: str = "origin") -> bool:
    return remote in git(cwd, ["remote"]).split("\n")


def ref_exists(cwd: Path | str, ref: str) -> bool:
    return git_ok(cwd, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])


def commit_files(cwd: Path | str, files: Mapping[str, str], message: str, parent: str | None = None) -> str:
    """A commit of path → content on top of `parent` (or a root commit), built in a temporary index."""
    # --git-path is relative to the repository, not to this process: resolve it against cwd.
    index = Path(git(cwd, ["rev-parse", "--path-format=absolute", "--git-path", "index"]))
    index = index.with_name(f"{index.name}.harness-{os.getpid()}-{secrets.token_hex(6)}")
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        git(cwd, ["read-tree", parent] if parent else ["read-tree", "--empty"], env=env)
        for path, content in files.items():
            blob = git(cwd, ["hash-object", "-w", "--stdin"], input=content)
            git(cwd, ["update-index", "--add", "--cacheinfo", f"100644,{blob},{path}"], env=env)
        tree = git(cwd, ["write-tree"], env=env)
    finally:
        index.unlink(missing_ok=True)
    return git(cwd, ["commit-tree", tree, "-m", message, *(["-p", parent] if parent else [])])


SAFE_GIT = (
    "--no-pager",
    "--no-optional-locks",
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "core.fsmonitor=false"),
    *("-c", "core.pager=cat"),
    *("-c", "diff.external="),
    *("-c", "gpg.program=false"),
    *("-c", "gpg.ssh.program=false"),
    *("-c", "gpg.x509.program=false"),
    *("-c", "core.attributesFile=/dev/null"),
    *("-c", "log.showSignature=false"),
    # a fetch with an alternate object store would run this shell command; empty means for-each-ref
    *("-c", "core.alternateRefsCommand="),
    *_HOOKS_OFF,
)

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
# git's default merge, whatever the person's config: the merge the branching check recomputes and merge_request makes
# (SDD 02 §6). Attributes are read from the empty tree, so no .gitattributes names a merge driver (which would run a
# program) or changes how a file merges; the merge settings a config could change are given.
CLEAN_MERGE = (
    f"--attr-source={EMPTY_TREE}",
    *("-c", "merge.renames=true"),
    *("-c", "merge.directoryRenames=conflict"),
    *("-c", "merge.conflictStyle=merge"),
    *("-c", "merge.renormalize=false"),
)


def clean_merge(root: Path | str, ours: str, theirs: str) -> tuple[str, list[str], bool]:
    """git's automatic merge of `ours` and `theirs` as `CLEAN_MERGE merge-tree` writes it: its tree (conflict markers in
    place), the paths it conflicts on, and whether it is clean. Clean is merge-tree's exit status alone, never an empty
    list of paths (fails closed); an exit other than 0 or 1 raises.

    It runs in an empty git directory that shares only the repository's objects (its tree is written there, so it is
    kept): no config of the repository's or the person's, and no info/attributes, names a merge driver (which runs a
    program) or a merge.default, so it is the same merge on every machine."""
    commits = [safe_git(root, ["rev-parse", "--verify", "--end-of-options", f"{x}^{{commit}}"]) for x in (ours, theirs)]
    objects = safe_git(root, ["rev-parse", "--path-format=absolute", "--git-path", "objects"])
    object_format = safe_git(root, ["rev-parse", "--show-object-format"])
    args = [*CLEAN_MERGE, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", *commits]
    with tempfile.TemporaryDirectory(prefix="clean-merge-") as empty:
        alone = {"GIT_CONFIG_GLOBAL": os.devnull}
        safe_git_bytes(empty, ["init", "-q", "--bare", "--template=", f"--object-format={object_format}"], env=alone)
        alone |= {"GIT_DIR": empty, "GIT_OBJECT_DIRECTORY": objects}
        try:
            out, clean = safe_git_bytes(empty, args, env=alone), True
        except GitError:
            out, clean = safe_git_bytes(empty, args, ok=(0, 1), env=alone), False
    tree, *conflicted = [x for x in out.decode("utf-8", "replace").split("\0") if x]
    return tree, conflicted, clean


_INHERITED = re.compile(
    r"^GIT_(DIR|WORK_TREE|INDEX_FILE|OBJECT_DIRECTORY|ALTERNATE_OBJECT_DIRECTORIES|COMMON_DIR|NAMESPACE"
    r"|CEILING_DIRECTORIES|DISCOVERY_ACROSS_FILESYSTEM|REPLACE_REF_BASE|GRAFT_FILE|SHALLOW_FILE|CONFIG"
    r"|CONFIG_PARAMETERS|CONFIG_COUNT|CONFIG_KEY_\d+|CONFIG_VALUE_\d+|EXEC_PATH|EXTERNAL_DIFF)$"
)


def _own_env() -> dict[str, str]:
    """The environment without the inherited variables that would point git at another repository or index."""
    return {k: v for k, v in os.environ.items() if not _INHERITED.match(k)}


def safe_env() -> dict[str, str]:
    """The environment of safe reads: no system config or attributes, no replace objects, no redirecting variables."""
    return {
        **_own_env(),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_PAGER": "cat",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1",  # a promisor remote would fetch a missing object (as D-47 for code-intel)
    }


# upstream safeGit's maxBuffer: the most output a safe read holds, unless its caller passes its own limit
MAX_SAFE_READ = 8 * 1024 * 1024


def safe_git_bytes(
    root: Path | str,
    args: Sequence[str],
    *,
    limit: int = MAX_SAFE_READ,
    ok: Sequence[int] = (0,),
    env: Mapping[str, str] | None = None,
) -> bytes:
    """git with SAFE_GIT and safe_env() (`env` set over it); stdout as bytes, untrimmed (a blob as committed, byte for
    byte). Raises GitError on an exit not in `ok`, and when git prints more than `limit` bytes (git is stopped; no more
    is read)."""
    with (
        tempfile.TemporaryFile() as err,
        subprocess.Popen(  # noqa: S603 - an argument list, never a shell
            [_GIT, *SAFE_GIT, *args], cwd=root, env={**safe_env(), **(env or {})}, stdout=subprocess.PIPE, stderr=err
        ) as child,
    ):
        out = cast("IO[bytes]", child.stdout).read(limit + 1)  # stdout=PIPE: always a pipe
        if len(out) > limit:
            child.kill()
            child.wait()
            raise GitError(args, f"git printed more than {limit} bytes")
        if child.wait() not in ok:
            err.seek(0)
            raise GitError(args, err.read().decode("utf-8", "replace"))
    return out


def cat_blobs(root: Path | str, specs: Sequence[str], *, limit: int = MAX_SAFE_READ) -> list[bytes | None]:
    """Each `<rev>:<path>` in `specs` as committed, byte for byte, in one `git cat-file --batch` (no textconv, no
    filter): None where git has no such object. Raises GitError when a spec names anything but a blob, holds a line
    break, names a blob over `limit` bytes, or git fails."""
    if not specs:
        return []
    args = ["cat-file", "--batch"]
    if any("\n" in x or "\r" in x for x in specs):
        raise GitError(args, "an object name holds a line break")
    out: list[bytes | None] = []
    with (
        tempfile.TemporaryFile() as given,
        tempfile.TemporaryFile() as err,
    ):
        given.write("".join(f"{x}\n" for x in specs).encode("utf-8"))
        given.seek(0)
        with subprocess.Popen(  # noqa: S603 - an argument list, never a shell
            [_GIT, *SAFE_GIT, *args], cwd=root, env=safe_env(), stdin=given, stdout=subprocess.PIPE, stderr=err
        ) as child:
            pipe = cast("IO[bytes]", child.stdout)  # stdout=PIPE: always a pipe
            try:
                for spec in specs:
                    head = pipe.readline(4096).decode("utf-8", "replace").rstrip("\n").split(" ")
                    if head[-1] == "missing":
                        out.append(None)
                        continue
                    if len(head) != 3 or not head[2].isdigit():
                        raise GitError(args, f"{spec}: {' '.join(head) or 'no answer'}")
                    if head[1] != "blob":
                        raise GitError(args, f"{spec} is a {head[1]}, not a blob")
                    if int(head[2]) > limit:
                        raise GitError(args, f"{spec} is more than {limit} bytes")
                    body = pipe.read(int(head[2]) + 1)
                    if len(body) != int(head[2]) + 1:
                        raise GitError(args, f"{spec}: git stopped part way through")
                    out.append(body[:-1])
            except GitError:
                child.kill()
                child.wait()
                raise
            if child.wait() != 0:
                err.seek(0)
                raise GitError(args, err.read().decode("utf-8", "replace"))
    return out


def safe_git(root: Path | str, args: Sequence[str], *, limit: int = MAX_SAFE_READ) -> str:
    """git with SAFE_GIT and safe_env(); trimmed stdout as text, \r\n and \r read as \n (as a text-mode read does).
    Raises GitError on a non-zero exit, and when git prints more than `limit` bytes."""
    text = safe_git_bytes(root, args, limit=limit).decode("utf-8")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()
