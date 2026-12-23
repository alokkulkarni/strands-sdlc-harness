"""The run container (SDD §6.5, REQ-RUN-004), ported from the M01 spike's ``spikes/m01/docker_run.py`` (S-06).

Each run gets a container of its own: a non-root user, no capabilities, ``no-new-privileges``, a read-only root with a
``tmpfs`` scratch area, CPU, memory and process limits, the worktree at ``/workspace`` (read-only for a read-only
agent) and the run's git directory read-only at ``/git``, and an internal network of its own whose only other member
is the egress proxy. No Docker socket, no other host path and no credential goes in. The worker drives Docker through
the ``Docker`` protocol, so CI checks every call against a fake; the tools run in the container through Strands'
``DockerSandbox`` in ``sdlc_runtime``, with the container's name.

Cancelling a ``docker exec`` stops only the client (M01 S-06), so at a pause, stop or cancel the worker kills the run
user's processes; when the process table is full ``docker exec`` cannot start, and the worker restarts the container
(the worktree is a bind mount and survives; the ``tmpfs`` does not). While the worker writes through the git boundary
it holds ``frozen()``: the container is paused, so nothing in it can change the worktree between a check and git.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

RUN_USER = "10001:10001"
"""The run user: a fixed non-root uid and gid that no host account needs to have."""
WORKSPACE = "/workspace"
GIT_MOUNT = "/git"
PROXY_ALIAS = "egress-proxy"
PROXY_PORT = 3128
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")


class DockerError(RuntimeError):
    """A Docker call failed or a run's container cannot be set up safely: the run does not start (fail closed)."""


class Docker(Protocol):
    """``docker <args>``: returns the finished process; with ``check``, raises ``DockerError`` on a non-zero exit."""

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]: ...


class DockerCli:
    """The Docker command line, resolved once from the worker's PATH."""

    def __init__(self, binary: str | None = None, timeout: float = 60.0) -> None:
        self.binary = binary or shutil.which("docker") or "docker"
        self.timeout = timeout

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(  # noqa: S603 - an argument list, never a shell
            [self.binary, *args],
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=self.timeout,
            check=False,
        )
        if check and done.returncode != 0:
            raise DockerError(f"docker {args[0] if args else ''} failed ({done.returncode}): {done.stderr.strip()}")
        return done


@dataclass(frozen=True)
class Limits:
    """A run container's limits (owner, 2026-12-23): each is a worker setting."""

    cpus: str = "2"
    memory: str = "4g"
    pids: int = 2048
    tmpfs: str = "1g"
    wall_seconds: int = 7200


@dataclass(frozen=True)
class RunSpec:
    """What one run's container is made of."""

    run_id: str
    image: str
    worktree: Path
    git_dir: Path
    read_only: bool
    proxy: str
    """The egress proxy's container, connected to the run's network under the alias ``egress-proxy``."""
    limits: Limits = field(default_factory=Limits)

    @property
    def name(self) -> str:
        return f"sdlc-run-{self.run_id}"

    @property
    def network(self) -> str:
        return f"sdlc-net-{self.run_id}"


def _mountable(path: Path, what: str) -> Path:
    resolved = path.resolve(strict=True)
    if "," in str(resolved) or "=" in str(resolved):
        raise DockerError(f"the {what} {resolved} cannot be mounted: --mount cannot carry ',' or '=' in a path")
    return resolved


def run_args(spec: RunSpec) -> list[str]:
    """The ``docker run`` arguments for the run's container (SDD §6.5)."""
    if not _RUN_ID.fullmatch(spec.run_id):
        raise DockerError(f"the run id {spec.run_id!r} is no Docker name")
    worktree, git_dir = _mountable(spec.worktree, "worktree"), _mountable(spec.git_dir, "git directory")
    if git_dir == worktree or worktree in git_dir.parents:
        raise DockerError("the run's git directory must live outside the worktree")
    proxy = f"http://{PROXY_ALIAS}:{PROXY_PORT}"
    env = {
        "HOME": "/tmp",  # noqa: S108 - the container's own tmpfs
        "http_proxy": proxy,
        "https_proxy": proxy,
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        # git status, diff, log and show in the sandbox read the read-only git directory; its owner is the worker
        "GIT_DIR": GIT_MOUNT,
        "GIT_WORK_TREE": WORKSPACE,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": "*",
    }
    limits = spec.limits
    readonly = ",readonly" if spec.read_only else ""
    return [
        "run",
        "--detach",
        "--name",
        spec.name,
        "--label",
        f"sdlc.run={spec.run_id}",
        "--network",
        spec.network,
        "--user",
        RUN_USER,
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        f"/tmp:rw,exec,nosuid,size={limits.tmpfs},mode=1777",  # noqa: S108 - the container's own tmpfs
        "--cpus",
        limits.cpus,
        "--memory",
        limits.memory,
        "--memory-swap",
        limits.memory,
        "--pids-limit",
        str(limits.pids),
        "--mount",
        f"type=bind,source={worktree},target={WORKSPACE}{readonly}",
        "--mount",
        f"type=bind,source={git_dir},target={GIT_MOUNT},readonly",
        "--workdir",
        WORKSPACE,
        *[arg for key, value in env.items() for arg in ("--env", f"{key}={value}")],
        spec.image,
        "sleep",
        "infinity",
    ]


class Held:
    """``RunContainer.frozen``'s handle: ``held`` while the container is paused (the git boundary's ``Frozen``)."""

    def __init__(self) -> None:
        self.held = False


class RunContainer:
    """One run's container and network, driven through ``docker``."""

    def __init__(self, docker: Docker, spec: RunSpec, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.docker = docker
        self.spec = spec
        self._clock = clock
        self._started: float | None = None

    @property
    def name(self) -> str:
        return self.spec.name

    def start(self) -> None:
        """Create the run's internal network, connect the proxy to it and start the container; on any failure,
        remove what was made and raise."""
        args = run_args(self.spec)
        try:
            self.docker("network", "create", "--internal", "--label", f"sdlc.run={self.spec.run_id}", self.spec.network)
            self.docker("network", "connect", "--alias", PROXY_ALIAS, self.spec.network, self.spec.proxy)
            self.docker(*args)
        except DockerError:
            self.remove()
            raise
        self._started = self._clock()

    def expired(self) -> bool:
        """True once the run has had its wall time; the worker then stops it."""
        return self._started is not None and self._clock() - self._started >= self.spec.limits.wall_seconds

    def stop_processes(self) -> None:
        """Kill every process of the run user. ``kill -KILL -1`` kills the exec's own shell too (137); any other
        failure means ``docker exec`` could not start, so the container is restarted."""
        killed = self.docker("exec", "--user", RUN_USER, self.name, "kill", "-KILL", "-1", check=False)
        if killed.returncode not in (0, 137):
            self.docker("restart", "--time", "0", self.name)

    @contextmanager
    def frozen(self) -> Iterator[Held]:
        """Pause the container for a worker write through the git boundary; a pause that fails refuses the write."""
        handle = Held()
        self.docker("pause", self.name)
        handle.held = True
        try:
            yield handle
        finally:
            handle.held = False
            self.docker("unpause", self.name, check=False)

    def remove(self) -> None:
        """Remove the container, the proxy's connection and the network; each step runs even when one fails."""
        self.docker("rm", "-f", self.name, check=False)
        self.docker("network", "disconnect", "-f", self.spec.network, self.spec.proxy, check=False)
        self.docker("network", "rm", self.spec.network, check=False)
