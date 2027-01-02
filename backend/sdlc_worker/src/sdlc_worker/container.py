"""The run container (SDD §6.5, REQ-RUN-004), ported from the M01 spike's ``spikes/m01/docker_run.py`` (S-06).

Each run gets a container of its own: a non-root user, no capabilities, ``no-new-privileges``, a read-only root with a
``tmpfs`` scratch area, CPU, memory and process limits, the worktree at ``/workspace`` (read-only for a read-only
agent) and the run's git directory read-only at ``/git``, and an internal network of its own whose only other member
is the egress proxy. No Docker socket, no other host path and no credential goes in. The worker drives Docker through
the ``Docker`` protocol, so CI checks every call against a fake; the tools run in the container through Strands'
``DockerSandbox`` in ``sdlc_runtime``, with the container's name.

Cancelling a ``docker exec`` stops only the client (M01 S-06), so at a pause, stop or cancel the worker restarts the
container, which replaces every process (the worktree is a bind mount and survives; the ``tmpfs`` does not). While
the worker writes through the git boundary it holds ``frozen()``: the container is paused, so nothing in it can change
the worktree between a check and git.
"""

from __future__ import annotations

import re
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, get_args

from sdlc_core.schemas.platform import Java

RUN_USER = "10001:10001"
"""The run user: a fixed non-root uid and gid that no host account needs to have."""
WORKSPACE = "/workspace"
GIT_MOUNT = "/git"
PROXY_ALIAS = "egress-proxy"
PROXY_PORT = 3128
ISOLATED = "com.docker.network.bridge.gateway_mode_ipv4=isolated"
"""The run network's bridge gets no host-side address: an internal network alone leaves its gateway, the host,
reachable from the container (security review, 2026-12-23; Docker Engine 28 or later)."""
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
JDKS = tuple(int(v) for v in get_args(Java.model_fields["version"].annotation))  # Pydantic drops the Annotated
"""The JDKs the runner image carries: the ones platform.yaml may name (D-71)."""
BUILDS = tuple(str(v) for v in get_args(get_args(Java.model_fields["build"].annotation)[0]))
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


@dataclass(frozen=True)
class Toolchain:
    """D-71: the JDK and build tool a node runs with, out of the runner image's pinned set; by default the image's
    own, Temurin 21 with Maven."""

    java: int = 21
    build: str = "maven"

    def __post_init__(self) -> None:
        if type(self.java) is not int or self.java not in JDKS or self.build not in BUILDS:
            raise DockerError(f"the runner image has no toolchain java {self.java!r} with {self.build!r}")

    def env(self) -> dict[str, str]:
        home = f"/opt/java/temurin-{self.java}"
        return {"JAVA_HOME": home, "PATH": f"{home}/bin:/opt/{self.build}/bin:{SYSTEM_PATH}"}


def toolchain_of(repo: Mapping[str, Any]) -> Toolchain:
    """The toolchain platform.yaml names for a repository, once the schema has passed the file, else the default."""
    java = (repo.get("toolchains") or {}).get("java")
    if not java:
        return Toolchain()
    version = java["version"]  # the schema's 21.0 is 21, as Ajv reads it
    return Toolchain(int(version) if type(version) is float else version, java.get("build") or Toolchain.build)


class DockerError(RuntimeError):
    """A Docker call failed or a run's container cannot be set up safely: the run does not start (fail closed)."""


def check_run_id(run_id: str) -> str:
    """The run ID, when it names a container and a folder of its own on the run volume; else DockerError."""
    if not _RUN_ID.fullmatch(run_id):
        raise DockerError(f"the run id {run_id!r} is no Docker name")
    return run_id


class Docker(Protocol):
    """``docker <args>``: returns the finished process; with ``check``, raises ``DockerError`` on a non-zero exit.
    ``binary`` is the command line it runs, for a process the worker does not start itself (an MCP client's)."""

    binary: str

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]: ...


class DockerCli:
    """The Docker command line, resolved once from the worker's PATH."""

    def __init__(self, binary: str | None = None, timeout: float = 60.0) -> None:
        self.binary = binary or shutil.which("docker") or "docker"
        self.timeout = timeout

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        """A call that times out answers 124 and one that cannot start 127, so no caller's cleanup is skipped."""
        try:
            done = subprocess.run(  # noqa: S603 - an argument list, never a shell
                [self.binary, *args],
                capture_output=True,
                text=True,
                stdin=subprocess.DEVNULL,
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            done = subprocess.CompletedProcess([self.binary, *args], 124, "", f"timed out after {self.timeout} s")
        except OSError as error:
            done = subprocess.CompletedProcess([self.binary, *args], 127, "", f"cannot run {self.binary}: {error}")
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
    toolchain: Toolchain = field(default_factory=Toolchain)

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


def run_args(spec: RunSpec, instance: str | None = None) -> list[str]:
    """The ``docker run`` arguments for the run's container (SDD §6.5); ``instance`` labels the one ``RunContainer``
    that starts it, so a failed start removes only its own container."""
    check_run_id(spec.run_id)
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
    } | spec.toolchain.env()
    limits = spec.limits
    readonly = ",readonly" if spec.read_only else ""
    return [
        "run",
        "--detach",
        "--name",
        spec.name,
        "--label",
        f"sdlc.run={spec.run_id}",
        *(["--label", f"sdlc.instance={instance}"] if instance else []),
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
    """One run's container and network, driven through ``docker``. It removes only what it made, by the IDs Docker
    gave it; ``recover`` finds a run the worker lost track of by the run's label, never by a name."""

    def __init__(
        self,
        docker: Docker,
        spec: RunSpec,
        *,
        clock: Callable[[], float] = time.monotonic,
        args: Callable[[RunSpec, str | None], list[str]] = run_args,
    ) -> None:
        """`args` makes the ``docker run`` arguments: the run container's, or a build host's (D-101)."""
        self.docker = docker
        self.spec = spec
        self._args = args
        self.instance = secrets.token_hex(8)
        self._clock = clock
        self._started: float | None = None
        self._network: str | None = None
        self._connected = False
        self._ran = False
        self._container: str | None = None
        self._freeze = threading.Lock()  # a restart unpauses: never inside a worker's freeze

    @property
    def name(self) -> str:
        return self.spec.name

    def start(self) -> None:
        """Create the run's isolated internal network, connect the proxy to it and start the container; on any
        failure, remove what this call made and raise."""
        args = self._args(self.spec, self.instance)
        label = f"sdlc.run={self.spec.run_id}"
        try:
            made = self.docker(
                "network", "create", "--internal", "--opt", ISOLATED, "--label", label, self.spec.network
            )
            self._network = made.stdout.strip() or self.spec.network
            self._check_isolated(self._network)
            self.docker("network", "connect", "--alias", PROXY_ALIAS, self._network, self.spec.proxy)
            self._connected = True
            self._ran = True
            self._container = self.docker(*args).stdout.strip() or None
        except DockerError:
            self._undo()
            raise
        self._started = self._clock()

    def _check_isolated(self, network: str) -> None:
        """An engine that ignores the isolated option (before Docker 28) leaves the bridge a gateway: refuse it."""
        shown = self.docker("network", "inspect", "--format", "{{range .IPAM.Config}}{{.Gateway}} {{end}}", network)
        gateways = [g for g in shown.stdout.split() if g not in ("invalid", "IP")]
        if gateways:
            raise DockerError(f"the run network kept a gateway ({', '.join(gateways)}): Docker 28 or later is needed")

    def _ids(self, *args: str) -> list[str]:
        return self.docker(*args, check=False).stdout.split()

    def _undo(self) -> None:
        if self._ran:
            label = f"label=sdlc.instance={self.instance}"
            ids = [self._container] if self._container else self._ids("ps", "--all", "--quiet", "--filter", label)
            for container in ids:
                self.docker("rm", "--force", container, check=False)
        if self._network and self._connected:
            self.docker("network", "disconnect", "--force", self._network, self.spec.proxy, check=False)
        if self._network:
            self.docker("network", "rm", self._network, check=False)

    def expired(self) -> bool:
        """True once the run has had its wall time; the worker then stops it."""
        return self._started is not None and self._clock() - self._started >= self.spec.limits.wall_seconds

    def stop_processes(self) -> None:
        """Stop every process of the run once its wall time has passed (D-88; a pause or the run's end removes the
        container instead; ``docker exec``'s cancel stops only the
        client, M01 S-06). A restart replaces them all, PID 1 included, which runs as the run user and so could be
        taken over by a tool process; no check from inside the sandbox proves they are gone (security review,
        2026-12-23). The worktree is a bind mount and survives; the ``tmpfs`` does not (SDD §6.5). A restart
        unpauses the container, so it waits for a worker's freeze to end (security review, 2026-12-29)."""
        with self._freeze:
            self.docker("restart", "--time", "0", self.name)

    @contextmanager
    def frozen(self) -> Iterator[Held]:
        """Pause the container for a worker write through the git boundary; a pause that fails refuses the write."""
        handle = Held()
        with self._freeze:
            self.docker("pause", self.name)
            handle.held = True
            try:
                yield handle
            finally:
                handle.held = False
                self.docker("unpause", self.name, check=False)

    def remove(self) -> None:
        """Remove what this instance made, by the IDs Docker gave it: the container, the proxy's connection and the
        network; each step runs even when one fails. An instance that never started removes nothing. The steps do not
        check, so it lists the containers again by the instance's label, as `recover` does: one still there, or a list
        that fails, raises (security review, 2026-12-29). A network or proxy connection left behind is not listed."""
        self._undo()
        if self._ran:
            label = f"label=sdlc.instance={self.instance}"
            left = self.docker("ps", "--all", "--quiet", "--filter", label, check=False)
            if left.returncode != 0 or left.stdout.split():
                raise DockerError(f"a container of run {self.spec.run_id} is still there after its removal")

    @staticmethod
    def recover(docker: Docker, spec: RunSpec) -> None:
        """After a worker restart, remove a run the worker lost track of, found by the run's label (never by a name):
        its containers, the proxy's connection and its networks; then list again, and fail if a container is left."""
        label = f"label=sdlc.run={spec.run_id}"
        for container in docker("ps", "--all", "--quiet", "--filter", label, check=False).stdout.split():
            docker("rm", "--force", container, check=False)
        for network in docker("network", "ls", "--quiet", "--filter", label, check=False).stdout.split():
            docker("network", "disconnect", "--force", network, spec.proxy, check=False)
            docker("network", "rm", network, check=False)
        left = docker("ps", "--all", "--quiet", "--filter", label, check=False)
        if left.returncode != 0 or left.stdout.split():  # fail closed: one still there could write the worktree
            raise DockerError(f"a container of run {spec.run_id} is still there after recovery")
