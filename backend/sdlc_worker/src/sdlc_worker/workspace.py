"""The run's workspace on Docker (SDD §6.1 step 3, §6.5, §6.6; REQ-RUN-004, REQ-RUN-007, NFR-015), the `Workspace`
port of `run_node`, and its git, the `GitPort` of the `commit` and `push` typed tools.

- **Prepare.** A new run gets a git directory of its own on the run volume (`git/<run>.git`, so it sees no other
  run's branches), fetched from the run's repository, and its worktree (`worktrees/<run>`) checked out on the run's
  branch; the git directory stays outside the worktree. A resume finds both and reuses them as they are: it never
  fetches or resets, so the agent's work in progress is there (§6.1 5a). The run's container is started after
  removing any the worker lost track of (`RunContainer.recover`). A prepare that fails removes what it made.
- **Git port.** `commit` goes through the git boundary while the container is frozen, and the policy decides again
  on what it staged before git commits it; `push` sends the run's branch,
  and only it, to its repository. The worker's own fetch and push are the only git calls that reach the repository;
  they get the transport the repository needs (`file` for a local bare repository, `https` otherwise) and the
  remote's auth (a test GitHub App token's header for a test-organisation repository, owner 2026-12-24) as git
  config for that one call, in its environment: never in argv, never in the run's git directory, which the
  container sees read-only.
- **Node.** Every commit ends with the node's `Harness-Node` line (carried: a node's commits carry it, `pr_levels`);
  a message with a line of its own is refused. A resume whose git directory holds a rebase a killed worker left aborts
  it first.
- **End.** `stop` removes the container and keeps the worktree and git directory for the resume; `discard` removes
  all three.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Literal

from sdlc_policy.state import PUSHED
from sdlc_runtime.sandbox import run_sandbox
from sdlc_state.node_trailer import nodes_named
from sdlc_tools import ToolError

from sdlc_worker.container import (
    RUN_USER,
    WORKSPACE,
    Docker,
    Held,
    Limits,
    RunContainer,
    RunSpec,
    Toolchain,
    check_run_id,
)
from sdlc_worker.git_boundary import GitBoundaryError, init_git_dir, invocation, run_git
from sdlc_worker.run import Prepared, Pushed

TRANSFER_SECONDS = 600.0
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # every control character but tab and newline
PREPARED = "sdlc-prepared"
"""Written in the run's git directory once its branch is checked out: a git directory without it is a prepare that
did not finish (a killed worker), made again, never resumed into a worktree it never filled."""


def _remote(branch: str) -> str:
    """Where the run's git directory keeps a branch as its repository has it: the policy reads the base's config
    there (`RepoState.branches`), and the push rebases onto the run's own."""
    return f"refs/remotes/origin/{branch}"


def _no_auth() -> Mapping[str, str]:
    return {}


@dataclass(frozen=True)
class Remote:
    """The run's repository as the worker fetches from and pushes to it; `auth` gives the git config one call needs
    (asked per call: an installation token expires)."""

    url: str
    protocol: Literal["file", "https"]
    auth: Callable[[], Mapping[str, str]] = field(default=_no_auth)

    @staticmethod
    def local(path: Path) -> Remote:
        return Remote(str(path.resolve(strict=True)), "file")


DOCKER_ENV = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")
"""The worker's variables a `docker` it does not start itself needs to reach the same daemon."""


class DockerWorkspace:
    """One run's workspace; `prepare` once per process, then `stop` or `discard`."""

    def __init__(
        self,
        docker: Docker,
        *,
        volume: Path,
        remote: Remote,
        image: str,
        proxy: str,
        read_only: bool,
        limits: Limits | None = None,
        toolchain: Toolchain | None = None,
    ) -> None:
        self.docker, self.volume, self.remote = docker, volume, remote
        self.image, self.proxy, self.read_only = image, proxy, read_only
        self.limits = limits or Limits()
        self.toolchain = toolchain or Toolchain()
        self._container: RunContainer | None = None
        self._paths: tuple[Path, Path] | None = None  # (git directory, worktree), once prepare names them
        self._branch = self._node = ""

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        check_run_id(run_id)  # before any folder is named from it
        git_dir, worktree = self.volume / "git" / f"{run_id}.git", self.volume / "worktrees" / run_id
        self._paths, self._branch, self._node = (git_dir, worktree), branch, str(node["id"])
        fresh = not (git_dir / PREPARED).is_file()
        try:
            if fresh:
                shutil.rmtree(git_dir, ignore_errors=True)  # what a prepare that did not finish left
                shutil.rmtree(worktree, ignore_errors=True)
                git_dir.parent.mkdir(parents=True, exist_ok=True)
                worktree.mkdir(parents=True)
                init_git_dir(git_dir)
                own, config = f"+refs/heads/{branch}:refs/heads/{branch}", f"+refs/heads/{base}:{_remote(base)}"
                self._transfer(["fetch", "--no-tags", self.remote.url, own, config])
                self._git(["symbolic-ref", "HEAD", f"refs/heads/{branch}"])
                self._git(["checkout", "-q", "-f", branch])
                self._git(["update-ref", PUSHED, f"refs/heads/{branch}"])  # what origin has (critic M1)
                (git_dir / PREPARED).write_text(f"{branch}\n")
            spec = RunSpec(
                run_id, self.image, worktree, git_dir, self.read_only, self.proxy, self.limits, self.toolchain
            )
            RunContainer.recover(self.docker, spec)  # raises unless no container of the run is left
            if any((git_dir / d).exists() for d in ("rebase-merge", "rebase-apply")):
                gone = Held()
                gone.held = True  # no sandbox runs: recover left none, and this one has not started
                done = run_git(["rebase", "--abort"], git_dir=git_dir, work_tree=worktree, frozen=gone)
                if done.returncode != 0:  # a worker killed in push's rebase: its work and autostash back
                    raise GitBoundaryError(f"git rebase --abort failed: {done.stderr.strip()}")
            container = self._start(spec)
        except BaseException:
            if fresh:
                shutil.rmtree(git_dir, ignore_errors=True)
                shutil.rmtree(worktree, ignore_errors=True)
            raise
        self._container = container
        return self._prepared(container, worktree, git_dir)

    def _start(self, spec: RunSpec) -> RunContainer:
        """Start the run's container; one that fails removes what it made and raises."""
        container = RunContainer(self.docker, spec)
        container.start()
        return container

    def _prepared(self, container: RunContainer, worktree: Path, git_dir: Path) -> Prepared:
        sandbox = run_sandbox(container.name, user=RUN_USER)
        code_intel = None if self.read_only else partial(self._code_intel, container.name)
        return Prepared(worktree.resolve(), sandbox, git=self, git_dir=git_dir.resolve(), code_intel=code_intel)

    def _code_intel(self, container: str) -> dict[str, Any]:
        """SDD §6.8: the run's code graph, built by `extract` in its container as the run user (a failure raises: a
        required server's failure fails the run, owner 2026-12-25), then its server's `mcpServers` entry: `docker exec
        -i` from the worktree, its root. The MCP client starts it with a short safe environment; only the variables
        that reach the daemon are added, never the worker's own. What `extract` writes under `.harness/re/` stays in
        `git status`, where `spec-integrity` judges a commit: no agent commits it."""
        at = ("--user", RUN_USER, "--workdir", WORKSPACE, container)
        self.docker("exec", *at, "code-intel-extract")
        env = {name: os.environ[name] for name in DOCKER_ENV if name in os.environ}
        return {"command": self.docker.binary, "args": ["exec", "-i", *at, "harness-code-intel-mcp"], "env": env}

    def commit(self, paths: Sequence[str], message: str, *, check: Callable[[], None]) -> str:
        """Commit `paths` while the container is frozen: the index made HEAD's, the paths staged, then `check` (the
        policy's decision on this call, made again now that nothing in the sandbox can change the files: SDD §6.6),
        then the commit. A refusal or a failure commits nothing and leaves the index as HEAD has it."""
        container, (git_dir, worktree) = self._started()
        if _CONTROL.search(message):  # git's cleanup would change what was checked (a trailing \r, say)
            raise ToolError("the commit message holds a control character: only newlines and tabs")
        if nodes_named(message):
            raise ToolError("the worker writes the commit's Harness-Node line: leave it out of the message")
        message = f"{message.rstrip()}\n\nHarness-Node: {self._node}"  # carried: a node's commits carry it

        def git(args: list[str]) -> None:
            done = run_git(args, git_dir=git_dir, work_tree=worktree, frozen=held)
            if done.returncode != 0:
                raise ToolError(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()}")

        with container.frozen() as held:
            git(["reset", "-q"])  # nothing staged before rides along: git commits the whole index
            try:
                git(["add", "--", *paths])
                try:
                    check()
                except Exception as refused:  # fail closed: an error in the check refuses too (rule 21)
                    raise ToolError(f"the policy refused the commit: {refused}") from None
                git(["commit", "-q", "-m", message])
            except BaseException:
                git(["reset", "-q"])
                raise
        return run_git(["rev-parse", "HEAD"], git_dir=git_dir, work_tree=worktree).stdout.strip()

    def push(self, record: Callable[[str, str], None] | None = None) -> Pushed:
        """Push the run's branch, never forced. A state write may have moved it since the run fetched it (a one-branch
        plan's heartbeat): the tip is fetched and the run's own commits rebased onto it while the container is frozen,
        uncommitted work stashed and restored; commits that do not rebase refuse the push and change nothing. The move
        (the tip as fetched, the commit to push) goes to `record` before anything is sent, so a record that fails
        sends nothing (security review of 7fc6a1f); it is returned too."""
        container, (git_dir, worktree) = self._started()
        ref, tip = f"refs/heads/{self._branch}", _remote(self._branch)
        with container.frozen() as held:
            try:
                self._transfer(["fetch", "--no-tags", self.remote.url, f"+{ref}:{tip}"])
                done = run_git(["rebase", "-q", "--autostash", tip], git_dir=git_dir, work_tree=worktree, frozen=held)
                if done.returncode != 0:
                    run_git(["rebase", "--abort"], git_dir=git_dir, work_tree=worktree, frozen=held)
                    raise ToolError(f"the run's commits do not rebase onto {self._branch} as it is now: {done.stdout}")
                start, to = (  # both exist here: the fetch made the tip, the rebase moved HEAD onto it
                    run_git(["rev-parse", r], git_dir=git_dir, work_tree=worktree, frozen=held).stdout.strip()
                    for r in (tip, "HEAD")
                )
                if record:
                    record(start, to)
                self._transfer(["push", "--porcelain", self.remote.url, f"{ref}:{ref}"])
                # origin has it now; a write that fails leaves the ref behind, which only holds the finish again
                self._git(["update-ref", PUSHED, to])
            except GitBoundaryError as error:
                raise ToolError(str(error)) from None
        return Pushed(self._branch, start, to)

    def push_key(self) -> str:
        """The push's operation key (ADR-0014 decision 1): its branch and the run's head before the fetch and rebase,
        which neither the key's own state commit nor a moved branch changes."""
        self._started()
        return f"push:{self._branch}:{self._git(['rev-parse', 'HEAD']).strip()}"

    def landed(self) -> str | None:
        """A push reconciled (ADR-0014 decision 1): the branch fetched and the run's commits rebased onto it while the
        container is frozen, as push does. Nothing left to push means the push landed: the remote head, now `PUSHED`,
        is its result. None while the run has commits the branch lacks; a rebase that fails changes nothing."""
        container, (git_dir, worktree) = self._started()
        ref, tip = f"refs/heads/{self._branch}", _remote(self._branch)
        with container.frozen() as held:
            try:
                self._transfer(["fetch", "--no-tags", self.remote.url, f"+{ref}:{tip}"])
                done = run_git(["rebase", "-q", "--autostash", tip], git_dir=git_dir, work_tree=worktree, frozen=held)
                if done.returncode != 0:
                    run_git(["rebase", "--abort"], git_dir=git_dir, work_tree=worktree, frozen=held)
                    return None
                remote, local = (
                    run_git(["rev-parse", r], git_dir=git_dir, work_tree=worktree, frozen=held).stdout.strip()
                    for r in (tip, "HEAD")
                )
                if local != remote:  # rebased onto the remote head: anything else is still to push
                    return None
                self._git(["update-ref", PUSHED, remote])
            except GitBoundaryError as error:
                raise ToolError(str(error)) from None
        return remote

    def stop(self) -> None:
        if self._container is not None:
            self._container.remove()  # raises while it is still there: kept, so the next stop or discard tries again
            self._container = None

    def expired(self) -> bool:
        return self._container is not None and self._container.expired()

    def stop_processes(self) -> None:
        if self._container is not None:
            self._container.stop_processes()

    def unpushed(self) -> bool:
        """True while the branch has commits past `PUSHED`, or they cannot be counted (critic M1): the worker keeps
        such a workspace. Nothing prepared: nothing to keep."""
        if self._paths is None:
            return False
        try:
            return int(self._git(["rev-list", "--count", f"{PUSHED}..HEAD"]).strip()) > 0
        except (GitBoundaryError, OSError, ValueError, subprocess.TimeoutExpired):
            return True

    def discard(self) -> None:
        self.stop()
        if self._paths is not None:  # nothing named before a prepare: never the working directory
            for path in self._paths:
                shutil.rmtree(path, ignore_errors=True)

    def _started(self) -> tuple[RunContainer, tuple[Path, Path]]:
        if self._container is None or self._paths is None:
            raise ToolError("the run's workspace is not prepared")
        return self._container, self._paths

    def _transfer(self, args: list[str]) -> None:
        """A fetch or push of the run's repository: its transport allowed for this call only, its auth with it."""
        protocol = self.remote.protocol
        self._git(["-c", f"protocol.{protocol}.allow=always", *args], protocol=protocol, auth=self.remote.auth())

    def _git(self, args: list[str], *, protocol: str | None = None, auth: Mapping[str, str] | None = None) -> str:
        """A worker-side git call with the boundary's settings and environment (nothing runs a program)."""
        assert self._paths is not None  # noqa: S101 - prepare names them before any call
        git_dir, worktree = self._paths
        with tempfile.TemporaryDirectory(prefix="sdlc-git-") as scratch:
            empty_dir = Path(scratch)
            command, env = invocation(args, git_dir=git_dir, work_tree=worktree, empty_dir=empty_dir)
            if protocol is not None:
                env["GIT_ALLOW_PROTOCOL"] = protocol
            pairs = list((auth or {}).items())
            if pairs:
                env["GIT_CONFIG_COUNT"] = str(len(pairs))
                for i, (key, value) in enumerate(pairs):
                    env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = key, value
            done = subprocess.run(  # noqa: S603 - an argument list, never a shell
                command,
                env=env,
                cwd=empty_dir,
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=TRANSFER_SECONDS,
                check=False,
            )
        verb = next(a for a in args if not a.startswith("-") and "=" not in a)
        if done.returncode != 0:
            raise GitBoundaryError(f"git {verb} failed: {done.stderr.strip()}")
        return done.stdout
