"""A macOS node's workspace (SDD §6.5, REQ-RUN-005; D-62, D-86, D-89, D-100, D-101): the `Workspace` port and git port
of `run_node` for a node whose repository's `stacks` include `swift`.

- **Host.** On M07's Linux stand-in each run gets a build host container of its own (D-101), made like the run
  container (`RunContainer`: the run's internal network whose only other member is the egress proxy, its limits, its
  labels and recovery) from `host_args`: root inside, with only the capabilities sshd and the helper need, no
  mount and no daemon listening. The worker reads its new host key through Docker and pins it for the run in a
  known-hosts file of the run's own; ssh reaches the host's sshd through `docker exec -i <host> /usr/sbin/sshd -i`.
  The helper runs as root through `docker exec` (no sudo: `no-new-privileges` holds it; the admin over SSH is a real
  host's way, D-100).
- **Copies.** The worktree and git directory stay on the run volume, as for any run. At prepare the helper makes the
  run user and copies both in; the agent's tools run there. A commit copies back only the paths it names; a push
  and a pause copy back the whole worktree (the host's processes stopped first, since the folder is replaced under
  them), and a push copies the rebased worktree in again. What comes back is extracted by the worker into a scratch
  folder with tarfile's data filter, so a link that leaves the folder, an absolute name or a device is refused, and
  a hard link, a `.git` name or (for a commit) a path it did not ask for is refused too, before the worktree is
  touched. A named path is never placed through a link the worktree holds.
- **Git.** The worker's git directory is the only one that reaches the repository: `DockerWorkspace` commits and
  pushes, as for a Linux run. The host's copy of it is root's, read-only for the run user, for `git status`.
- **End.** A pause stops the user's processes, copies the work back and removes the host; a resume gets a new host,
  user and key pin, and the work in progress in its copy-in. A copy-back that fails keeps the host, whose work is
  only there, for the next stop. A worker killed mid-run loses what the host held since its last copy-back: the
  resume's recovery removes the lost host (restart recovery is batch 5's). A read-only agent's work folder is
  writable on the host, but nothing of it comes back.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from functools import partial
from pathlib import Path, PurePosixPath
from typing import IO, Any, Literal, Protocol

from sdlc_core.schemas.build_hosts import HOST_KEY
from sdlc_runtime.sandbox import SshTarget, known_hosts_line, ssh_sandbox
from sdlc_tools import ToolError

from sdlc_worker.container import (
    PROXY_ALIAS,
    PROXY_PORT,
    Docker,
    DockerError,
    Limits,
    RunContainer,
    RunSpec,
    check_run_id,
)
from sdlc_worker.run import Prepared, Pushed
from sdlc_worker.workspace import TRANSFER_SECONDS, DockerWorkspace, Remote

HELPER = "/usr/local/sbin/sdlc-runuser"
SSHD = "/usr/sbin/sshd"
HOST_KEY_FILE = "/etc/ssh/ssh_host_ed25519_key.pub"
HOST_ALIAS = "build-host"
"""The host's name in the run's known-hosts file and ssh's destination: the proxy command ignores it."""
HOST_CAPS = ("CHOWN", "DAC_OVERRIDE", "FOWNER", "SETUID", "SETGID", "KILL", "SYS_CHROOT", "AUDIT_WRITE")
"""What sshd (privilege separation, the user switch, the login record) and the helper (users, ownership, kill)
need; every other capability is dropped."""
MACOS_STACKS = frozenset({"swift"})
"""D-62, D-86: the stacks whose nodes run on a build host."""
RUNS = "/home/runs"
PID_HEADROOM = 64
"""Processes the host keeps beyond the run user's limit, so root's `docker exec` (the helper's kill) can always start
(security review of 1ced74b)."""
MAX_COPY_BYTES = 4 * 2**30
"""The most a copy-back may bring: what the helper sends, and the archive's files in total."""
MAX_COPY_MEMBERS = 500_000
"""The most files, folders and links a copy-back may hold."""
MAX_NAME_BYTES, MAX_DEPTH = 4096, 256
"""Linux's longest path, and the deepest a copied-back name may go."""
MAX_HEADER_BYTES = 65536
"""The largest pax or long-name header a copy-back may hold: tarfile reads one whole before any check."""
MAX_HEADER_TOTAL = 16 * 2**20
"""All the extended headers a copy-back may hold: tarfile keeps each member's."""
MAX_ERROR_BYTES = 65536
"""What the worker keeps of a helper call's error output: enough to say why."""


class BuildHostError(RuntimeError):
    """The build host or its helper refused, failed or timed out; or what it sent back is refused."""


def needs_macos(repo: Mapping[str, Any]) -> bool:
    """True when the repository's `stacks` (platform.yaml) name one that builds only on macOS."""
    return any(stack in MACOS_STACKS for stack in repo.get("stacks") or ())


def _proxy_env() -> dict[str, str]:
    proxy = f"http://{PROXY_ALIAS}:{PROXY_PORT}"
    return {"http_proxy": proxy, "https_proxy": proxy, "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy}


def host_args(spec: RunSpec, instance: str | None = None) -> list[str]:
    """The ``docker run`` arguments for the run's build host container (D-101)."""
    check_run_id(spec.run_id)
    limits = spec.limits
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
        "--init",  # PID 1 reaps a run user's orphans: a zombie would outlive the helper's kill
        "--cap-drop",
        "ALL",
        *[arg for cap in HOST_CAPS for arg in ("--cap-add", cap)],
        "--security-opt",
        "no-new-privileges",
        "--cpus",
        limits.cpus,
        "--memory",
        limits.memory,
        "--memory-swap",
        limits.memory,
        "--pids-limit",
        str(limits.pids),
        *[arg for key, value in _proxy_env().items() for arg in ("--env", f"{key}={value}")],
        spec.image,
        "per-run",
    ]


def wait_ready(
    docker: Docker, container: str, *, tries: int = 150, sleep: Callable[[float], None] = time.sleep
) -> None:
    """Wait for the host's entrypoint: it makes `/run/sshd` once the host keys are there (30 s by default)."""
    for attempt in range(tries):
        if docker("exec", container, "test", "-d", "/run/sshd", check=False).returncode == 0:
            return
        if attempt + 1 < tries:
            sleep(0.2)
    raise BuildHostError(f"the build host {container} is not ready: no host keys")


def read_host_key(docker: Docker, container: str) -> str:
    """The host's ed25519 key as its container has it, its comment dropped: one plain key, else refused."""
    shown = docker("exec", container, "cat", HOST_KEY_FILE).stdout
    lines = [line for line in shown.splitlines() if line.strip()]
    key = " ".join(lines[0].split()[:2]) if len(lines) == 1 else ""
    if not re.fullmatch(HOST_KEY, key):
        raise BuildHostError(f"the build host {container} gave no single plain host key")
    return key


# --- the helper -----------------------------------------------------------------------------------------------------


class HostUsers(Protocol):
    """The host's helper, `sdlc-runuser`, for one run's user."""

    def user(self, run_id: str) -> str: ...
    def create(self, run_id: str, pids: int, public_key: str) -> None: ...
    def copy_in(self, run_id: str, folder: Literal["work", "git"], archive: Path) -> None: ...
    def copy_back(self, run_id: str, paths: Sequence[str] | None, into: Path) -> None: ...
    def kill(self, run_id: str) -> None: ...
    def remove(self, run_id: str) -> None: ...


Runner = Callable[..., "subprocess.CompletedProcess[bytes]"]


def _run(
    argv: list[str],
    *,
    stdin: bytes | Path | None,
    stdout: Path | None,
    timeout: float,
    max_bytes: int = MAX_COPY_BYTES,
) -> subprocess.CompletedProcess[bytes]:
    """One `docker exec`: standard input from bytes or a file, standard output to a file or captured. Output to a
    file stops at `max_bytes`: the process is killed and the call fails."""
    if stdout is not None:
        return _run_to_file(argv, stdin, stdout, timeout, max_bytes)
    with ExitStack() as files:
        given: dict[str, Any] = {}
        if isinstance(stdin, Path):
            given["stdin"] = files.enter_context(stdin.open("rb"))
        elif stdin is None:
            given["stdin"] = subprocess.DEVNULL
        else:
            given["input"] = stdin
        out = files.enter_context(stdout.open("wb")) if stdout is not None else subprocess.PIPE
        return subprocess.run(  # noqa: S603 - an argument list, never a shell
            argv, stdout=out, stderr=subprocess.PIPE, timeout=timeout, check=False, **given
        )


def _keep_first(stream: IO[bytes] | None, kept: bytearray) -> None:
    """Read `stream` to its end, keeping only its first `MAX_ERROR_BYTES`: nothing of the rest is stored."""
    if stream is None:
        return
    with stream:
        while chunk := os.read(stream.fileno(), 65536):
            kept += chunk[: MAX_ERROR_BYTES - len(kept)]


def _run_to_file(
    argv: list[str], stdin: bytes | Path | None, stdout: Path, timeout: float, max_bytes: int
) -> subprocess.CompletedProcess[bytes]:
    if isinstance(stdin, bytes):
        raise BuildHostError("a call whose output goes to a file reads its input from a file")
    expired = threading.Event()
    with ExitStack() as files:
        feed = files.enter_context(stdin.open("rb")) if stdin is not None else subprocess.DEVNULL
        out = files.enter_context(stdout.open("wb"))
        process = subprocess.Popen(  # noqa: S603 - an argument list, never a shell
            argv, stdin=feed, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        kept = bytearray()
        drain = threading.Thread(target=_keep_first, args=(process.stderr, kept), daemon=True)
        drain.start()

        def expire() -> None:
            expired.set()
            process.kill()

        timer = threading.Timer(timeout, expire)
        timer.start()
        total, over = 0, False
        try:
            assert process.stdout is not None  # noqa: S101 - PIPE gives one
            while chunk := os.read(process.stdout.fileno(), 65536):  # what is there, never a full buffer
                total += len(chunk)
                if total > max_bytes:
                    over = True
                    process.kill()
                    break
                out.write(chunk)
            code = process.wait()
        finally:
            timer.cancel()
            if process.stdout is not None:
                process.stdout.close()
        drain.join(timeout=5)
        if expired.is_set():
            raise subprocess.TimeoutExpired(argv, timeout)
        said = bytes(kept)
    if over:
        return subprocess.CompletedProcess(argv, code or 1, b"", said + f"over the {max_bytes}-byte cap".encode())
    return subprocess.CompletedProcess(argv, code, b"", said)


class RunUsers:
    """The helper as root in the run's host container, through `docker exec` (D-101)."""

    def __init__(
        self, binary: str, container: str, *, runner: Runner | None = None, timeout: float = TRANSFER_SECONDS
    ) -> None:
        self.binary, self.container = binary, container
        self.runner = runner or partial(_run, timeout=timeout)

    def _call(
        self, verb: str, run_id: str, *args: str, stdin: bytes | Path | None = None, stdout: Path | None = None
    ) -> bytes:
        argv = [self.binary, "exec", "-i", "-u", "root", self.container, HELPER, verb, run_id, *args]
        try:
            done = self.runner(argv, stdin=stdin, stdout=stdout)
        except subprocess.TimeoutExpired:
            raise BuildHostError(f"the build host's {verb} timed out") from None
        except OSError as error:
            raise BuildHostError(f"the build host's {verb} could not run: {error}") from None
        if done.returncode != 0:
            said = (done.stderr or b"").decode("utf-8", "replace").strip()
            raise BuildHostError(f"the build host's {verb} failed ({done.returncode}): {said}")
        return bytes(done.stdout or b"")

    def user(self, run_id: str) -> str:
        return self._call("user", run_id).decode("ascii").strip()

    def create(self, run_id: str, pids: int, public_key: str) -> None:
        self._call("create", run_id, str(pids), stdin=f"{public_key}\n".encode("ascii"))

    def copy_in(self, run_id: str, folder: Literal["work", "git"], archive: Path) -> None:
        if folder not in ("work", "git"):
            raise BuildHostError(f"the helper copies into work or git, never {folder!r}")
        self._call("copy-in", run_id, folder, stdin=archive)

    def copy_back(self, run_id: str, paths: Sequence[str] | None, into: Path) -> None:
        self._call("copy-back", run_id, *(paths or ()), stdout=into)

    def kill(self, run_id: str) -> None:
        self._call("kill", run_id)

    def remove(self, run_id: str) -> None:
        self._call("remove", run_id)


# --- the copies -----------------------------------------------------------------------------------------------------


def pack_tree(folder: Path, archive: Path) -> None:
    """Archive what `folder` holds, names relative to it; a link is archived as a link, its target never read."""
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT) as tar:
        for child in sorted(folder.iterdir()):
            tar.add(child, arcname=child.name)


def _parts(name: str, what: str) -> tuple[str, ...]:
    """A relative name's parts; one that is absolute, climbs or names git's folder is refused."""
    if not name or name.startswith("/") or "\x00" in name:
        raise BuildHostError(f"the {what} {name!r} is not a relative path in the worktree")
    parts = tuple(part for part in PurePosixPath(name).parts if part != ".")
    if not parts:
        raise BuildHostError(f"the {what} {name!r} names the worktree itself")
    if any(part == ".." for part in parts):
        raise BuildHostError(f"the {what} {name!r} leaves the worktree")
    if any(part.casefold() == ".git" for part in parts):
        raise BuildHostError(f"the {what} {name!r} is in a .git folder")
    return parts


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _check_members(
    members: Iterable[tarfile.TarInfo], named: list[tuple[str, ...]] | None, max_bytes: int, max_members: int
) -> None:
    """Every member a plain file, folder or link in the worktree, none beneath a link, within the caps; read as a
    stream, so an archive past its member cap is refused before the rest is read."""
    links: set[tuple[str, ...]] = set()
    seen: list[tuple[str, ...]] = []
    total = 0
    for count, member in enumerate(members, start=1):
        if count > max_members:
            raise BuildHostError(f"the copy-back holds more than {max_members} members")
        if len(member.name.encode("utf-8", "surrogateescape")) > MAX_NAME_BYTES:
            raise BuildHostError("the copy-back holds a name too long")
        parts = tuple(p for p in PurePosixPath(member.name).parts if p != ".")
        if len(parts) > MAX_DEPTH:
            raise BuildHostError(f"the copy-back holds a name too long: deeper than {MAX_DEPTH} folders")
        if not parts:
            continue  # the archive's own folder
        _parts(member.name, "copied-back path")
        if not (member.isreg() or member.isdir() or member.issym()):
            raise BuildHostError(f"the copy-back holds {member.name!r}, neither a file, a folder nor a link")
        if member.size < 0:
            raise BuildHostError(f"the copy-back holds {member.name!r} with a negative size")
        if member.sparse is not None:
            raise BuildHostError(f"the copy-back holds {member.name!r} as a sparse file")
        if named is not None and not any(
            parts[: len(p)] == p or (member.isdir() and p[: len(parts)] == parts) for p in named
        ):
            raise BuildHostError(f"the copy-back holds {member.name!r}, which the commit did not name")
        total += member.size if member.isreg() else 0
        if total > max_bytes:
            raise BuildHostError(f"the copy-back is over its {max_bytes}-byte cap")
        if member.issym():
            links.add(parts)
        seen.append(parts)
    for parts in seen:  # each member's own prefixes only: linear in the names' depth
        if any(parts[:depth] in links for depth in range(1, len(parts))):
            raise BuildHostError(f"the copy-back holds {'/'.join(parts)} beneath a link, which is never followed")


class _BoundedInfo(tarfile.TarInfo):
    """A member whose pax or long-name header is over `MAX_HEADER_BYTES`, or that takes the archive's extended
    headers past their budget, is refused before tarfile reads it; so is a global header or a GNU sparse member,
    which the helper's tar never writes. The error is ours, never a `HeaderError`: past the first member tarfile
    reads one as the archive's end."""

    budget = MAX_HEADER_TOTAL

    def _proc_member(self, tarfile_: tarfile.TarFile) -> tarfile.TarInfo:
        if self.size < 0:  # base-256 allows it; it would lower the running total
            raise BuildHostError("the copy-back holds a header with a negative size")
        if self.type in (tarfile.XGLTYPE, tarfile.GNUTYPE_SPARSE):
            raise BuildHostError("the copy-back holds a global header or a sparse member")
        extended = (tarfile.XHDTYPE, tarfile.SOLARIS_XHDTYPE, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK)
        if self.type in extended:
            if self.size > MAX_HEADER_BYTES:
                raise BuildHostError(f"the copy-back holds an extended header over {MAX_HEADER_BYTES} bytes")
            spent = getattr(tarfile_, "_sdlc_header_bytes", 0) + self.size
            if spent > getattr(tarfile_, "_sdlc_header_budget", self.budget):
                raise BuildHostError("the copy-back's extended headers are over their budget")
            tarfile_._sdlc_header_bytes = spent  # type: ignore[attr-defined]  # one archive's running total
        return super()._proc_member(tarfile_)  # type: ignore[misc, no-any-return]

    def _sparse(self, *_: Any) -> None:
        """PAX sparse members (GNU 0.0, 0.1 and 1.0): refused before tarfile reads a map as long as it says."""
        raise BuildHostError("the copy-back holds a sparse member")

    _proc_gnusparse_00 = _proc_gnusparse_01 = _proc_gnusparse_10 = _sparse


def _no_link_above(worktree: Path, parts: tuple[str, ...]) -> None:
    for depth in range(1, len(parts)):
        if worktree.joinpath(*parts[:depth]).is_symlink():
            raise BuildHostError(f"{'/'.join(parts)} is under a link in the worktree, which is never followed")


def unpack_back(
    archive: Path,
    worktree: Path,
    paths: Sequence[str] | None,
    *,
    scratch: Path,
    max_bytes: int = MAX_COPY_BYTES,
    max_members: int = MAX_COPY_MEMBERS,
    max_header_total: int = MAX_HEADER_TOTAL,
) -> None:
    """Place what the host copied back: `paths` replaced (one gone on the host is removed), or with None the whole
    worktree. All of it is checked, and extracted into `scratch` with the data filter, before the worktree changes;
    anything refused leaves the worktree as it was."""
    named = None if paths is None else [_parts(p, "named path") for p in paths]
    for parts in named or ():
        _no_link_above(worktree, parts)
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    try:
        try:
            with tarfile.open(archive, "r:", tarinfo=_BoundedInfo) as tar:  # never decompressed
                tar._sdlc_header_budget = max_header_total  # type: ignore[attr-defined]
                _check_members(tar, named, max_bytes, max_members)
                tar.extractall(scratch, filter="data")
        except (tarfile.TarError, OSError, ValueError, RecursionError) as error:
            raise BuildHostError(f"the copy-back is refused: {error}") from None
        try:
            if named is None:
                for child in list(worktree.iterdir()):
                    _remove(child)
                for child in scratch.iterdir():
                    os.replace(child, worktree / child.name)
                return
            for parts in named:
                target, source = worktree.joinpath(*parts), scratch.joinpath(*parts)
                _no_link_above(worktree, parts)  # again: a path placed before could have made one
                _remove(target)
                if source.is_symlink() or source.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(source, target)
        except OSError as error:
            raise BuildHostError(f"the copy-back could not be placed: {error}") from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# --- the workspace --------------------------------------------------------------------------------------------------


class BuildHostWorkspace(DockerWorkspace):
    """One macOS node's workspace: a build host container per run (D-101); `prepare` once per process, then `stop`
    or `discard`. `run_key` is the worker's private key for run users (its `.pub` beside it); `users` makes the
    helper for a host container (a test's fake)."""

    def __init__(
        self,
        docker: Docker,
        *,
        volume: Path,
        remote: Remote,
        image: str,
        proxy: str,
        read_only: bool,
        run_key: Path,
        limits: Limits | None = None,
        users: Callable[[str], HostUsers] | None = None,
    ) -> None:
        super().__init__(
            docker, volume=volume, remote=remote, image=image, proxy=proxy, read_only=read_only, limits=limits
        )
        self.run_key = run_key
        self._users_of: Callable[[str], HostUsers] = users or (lambda name: RunUsers(docker.binary, name))
        self._users: HostUsers | None = None
        self._target: SshTarget | None = None
        self._run = ""

    def _known(self, run_id: str) -> Path:
        return self.volume / "hosts" / f"{run_id}.known"

    @contextmanager
    def _transfer_dir(self) -> Iterator[Path]:
        (self.volume / "hosts").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="copy-", dir=self.volume / "hosts") as scratch:
            yield Path(scratch)

    def _start(self, spec: RunSpec) -> RunContainer:
        container = RunContainer(self.docker, spec, args=host_args)
        container.start()
        try:
            self._setup(container.name, spec)
        except BaseException:
            with suppress(DockerError):
                container.remove()
            self._known(spec.run_id).unlink(missing_ok=True)
            raise
        return container

    def _setup(self, name: str, spec: RunSpec) -> None:
        users, run_id = self._users_of(name), spec.run_id
        wait_ready(self.docker, name)
        key = read_host_key(self.docker, name)
        known = self._known(run_id)
        known.parent.mkdir(parents=True, exist_ok=True)
        known.write_text(known_hosts_line(HOST_ALIAS, 22, key), encoding="utf-8")
        known.chmod(0o600)
        public = Path(f"{self.run_key}.pub").read_text(encoding="ascii").strip()
        if spec.limits.pids <= PID_HEADROOM:
            raise BuildHostError(f"a build host needs more than {PID_HEADROOM} processes")
        users.create(run_id, spec.limits.pids - PID_HEADROOM, public)
        with self._transfer_dir() as scratch:
            for folder, source in (("work", spec.worktree), ("git", spec.git_dir)):
                archive = scratch / f"{folder}.tar"
                pack_tree(source, archive)
                users.copy_in(run_id, folder, archive)  # type: ignore[arg-type]
        user = users.user(run_id)
        proxy = (self.docker.binary, "exec", "-i", name, SSHD, "-i")
        self._target = SshTarget(HOST_ALIAS, user, self.run_key, known, key, proxy=proxy)
        self._users, self._run = users, run_id

    def _prepared(self, container: RunContainer, worktree: Path, git_dir: Path) -> Prepared:
        assert self._target is not None  # noqa: S101 - _start set it
        base = f"{RUNS}/{self._target.user}"
        env = _proxy_env() | {
            "GIT_DIR": f"{base}/git",
            "GIT_WORK_TREE": f"{base}/work",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "safe.directory",
            "GIT_CONFIG_VALUE_0": "*",
        }
        sandbox = ssh_sandbox(self._target, working_dir=f"{base}/work", env=env)
        return Prepared(worktree.resolve(), sandbox, git=self, git_dir=git_dir.resolve(), code_intel=None)

    def _host(self) -> HostUsers:
        if self._users is None or self._paths is None:
            raise ToolError("the run's workspace is not prepared")
        return self._users

    def _copy_back(self, paths: Sequence[str] | None) -> None:
        users = self._host()
        assert self._paths is not None  # noqa: S101 - _host checked it
        with self._transfer_dir() as scratch:
            archive = scratch / "back.tar"
            users.copy_back(self._run, paths, archive)
            unpack_back(archive, self._paths[1], paths, scratch=scratch / "unpacked")

    def _copy_in(self, folder: Literal["work", "git"]) -> None:
        users = self._host()
        assert self._paths is not None  # noqa: S101 - _host checked it
        git_dir, worktree = self._paths
        with self._transfer_dir() as scratch:
            pack_tree(worktree if folder == "work" else git_dir, scratch / f"{folder}.tar")
            users.copy_in(self._run, folder, scratch / f"{folder}.tar")

    def commit(self, paths: Sequence[str], message: str, *, check: Callable[[], None]) -> str:
        """The named paths copied back from the host, then committed as for any run (`DockerWorkspace.commit`)."""
        if not self.read_only:
            try:
                self._copy_back(list(paths))
            except BuildHostError as error:
                raise ToolError(str(error)) from None
        sha = super().commit(paths, message, check=check)
        try:
            self._copy_in("git")  # the agent's git status and log see the commit
        except BuildHostError as error:
            raise ToolError(f"committed {sha}, but the build host's git copy is not refreshed: {error}") from None
        return sha

    def _halt(self) -> None:
        """Stop the run user's processes; when root cannot exec (the user used up the host's processes, say), restart
        the host from outside, which stops every process and keeps its files (security review of 1ced74b)."""
        assert self._container is not None and self._users is not None  # noqa: S101 - callers checked
        try:
            self._users.kill(self._run)
        except BuildHostError:
            self._container.stop_processes()

    @contextmanager
    def _synced(self) -> Iterator[None]:
        """The host's processes stopped and its whole worktree copied back, then, whatever the git work did, the
        worktree and git directory copied in again, so a later commit never undoes what a rebase brought."""
        self._host()
        try:
            self._halt()
            if not self.read_only:
                self._copy_back(None)
        except BuildHostError as error:
            raise ToolError(str(error)) from None
        try:
            yield
        finally:
            try:
                self._copy_in("work")
                self._copy_in("git")
            except BuildHostError as error:
                raise ToolError(str(error)) from None

    def push(self, record: Callable[[str, str], None] | None = None) -> Pushed:
        """Pushed as for any run, with the host's work synced around it (`_synced`)."""
        with self._synced():
            return super().push(record)

    def landed(self) -> str | None:
        """A push reconciled as for any run (ADR-0014 decision 1), its fetch and rebase synced as a push's are."""
        with self._synced():
            return super().landed()

    def stop(self) -> None:
        """Stop the user's processes and copy its work back, then remove the host; a copy-back that fails raises and
        keeps the host, whose work is only there."""
        if self._container is not None and self._users is not None:
            self._halt()
            if not self.read_only:
                self._copy_back(None)
        super().stop()

    def stop_processes(self) -> None:
        if self._container is not None and self._users is not None:
            self._halt()

    def discard(self) -> None:
        """Remove the host without copying anything back, then the run's folders and key pin."""
        if self._container is not None:
            if self._users is not None:
                with suppress(BuildHostError):
                    self._users.kill(self._run)
            DockerWorkspace.stop(self)
        super().discard()
        if self._run:
            self._known(self._run).unlink(missing_ok=True)
