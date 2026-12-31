"""The run's sandboxes (SDD §6.2 `run_sandbox`, §6.5): only `sdlc_runtime` imports Strands, so only this module builds
them; the worker starts the container or the host and names it.

- **Run container** (M01 S-06): the agent's shell and file tools run in the run's container through `docker exec`, in
  `/workspace`, as the run user.
- **Build host** (REQ-RUN-005; D-101, from M07's run of S-01's SSH half, `docs/spikes/M07.md`): a macOS node's tools
  run over SSH as the run's own user on a build host, through a narrow subclass of the Strands SSH sandbox. ssh reads
  no configuration but the subclass's (`-F none`), accepts only the pinned host key (`StrictHostKeyChecking=yes`, a
  known-hosts file holding that key alone, `HostKeyAlgorithms` its type), offers only the worker's key, and gets a
  file's content and a code call's code on its standard input. The stock class's `accept-new` trusts a host with no
  entry or a wrongly written one, and its heredocs put file contents on the remote command line, where other users on
  the host see them and Linux refuses one argument over 128 KiB. A per-run host is reached through a proxy command
  (`docker exec -i <host> /usr/sbin/sshd -i`), so it needs no route to the worker. The override rests on Strands'
  `_stream_process`, which the upgrade playbook checks.
"""

from __future__ import annotations

import re
import shlex
import threading
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.schemas.build_hosts import HOST_KEY, HOSTNAME, USER
from strands.sandbox import Sandbox
from strands.sandbox.constants import LANGUAGE_PATTERN
from strands.sandbox.docker import DockerSandbox
from strands.sandbox.posix_shell import build_shell_env_prefix
from strands.sandbox.ssh import SshSandbox
from strands.sandbox.stream_process import _stream_process  # private: see the module docstring
from strands.sandbox.types import ExecutionResult, StreamChunk

WORKSPACE = "/workspace"  # the worktree's mount in the run container

# HostKeyAlgorithms for a pinned key's type: an RSA key signs with SHA-2 only (OpenSSH has refused ssh-rsa's SHA-1)
_ALGORITHMS = {
    "ssh-ed25519": "ssh-ed25519",
    "ecdsa-sha2-nistp256": "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384": "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521": "ecdsa-sha2-nistp521",
    "ssh-rsa": "rsa-sha2-512,rsa-sha2-256",
}
_PROXY_ARG = re.compile(r"[A-Za-z0-9._/:=@+-]+")  # no quoting, `%` token or control character ssh or sh would read


def run_sandbox(container: str, *, user: str) -> Sandbox:
    return DockerSandbox(container, working_dir=WORKSPACE, user=user)


def _plain_key(key: str) -> str:
    if not re.fullmatch(HOST_KEY, key):
        raise ValueError("a host key is one `<type> <base64>` OpenSSH public key, nothing more")
    return key


def known_hosts_line(host: str, port: int, key: str) -> str:
    """The one line of a run's known-hosts file: the host as ssh looks it up for the port, `[host]:port` unless 22."""
    if not re.fullmatch(HOSTNAME, host):
        raise ValueError(f"not a host name: {host!r}")
    name = host if port == 22 else f"[{host}]:{port}"
    return f"{name} {_plain_key(key)}\n"


@dataclass(frozen=True)
class SshTarget:
    """Where a run's tools go: the host (its name in the known-hosts file), the run's user, the worker's key for it,
    the known-hosts file holding the host's pinned key, that key, and, for a per-run host, the proxy command that
    reaches its sshd."""

    host: str
    user: str
    identity_file: Path
    known_hosts: Path
    host_key: str
    port: int = 22
    proxy: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if not re.fullmatch(HOSTNAME, self.host):
            raise ValueError(f"not a host name: {self.host!r}")
        if not re.fullmatch(USER, self.user) or self.user == "root":
            raise ValueError(f"not a run user: {self.user!r}")
        if not 1 <= self.port <= 65535:
            raise ValueError(f"not a port: {self.port}")
        _plain_key(self.host_key)
        if self.proxy is not None and (not self.proxy or not all(_PROXY_ARG.fullmatch(a) for a in self.proxy)):
            raise ValueError("a proxy command is plain words")

    @property
    def algorithms(self) -> str:
        return _ALGORITHMS[self.host_key.split(" ", 1)[0]]


class PinnedSshSandbox(SshSandbox):
    """The Strands SSH sandbox with ssh's arguments and the file channel overridden (D-101); see the module docstring.
    Everything else, its tools and its `read_file` (contents come back on standard output), is the stock class's."""

    def __init__(self, target: SshTarget, *, working_dir: str, env: Mapping[str, str] | None = None) -> None:
        """`env` is the run's own environment, sent with every command (sshd starts a session with a clean one); a
        call's own variables win."""
        super().__init__(
            f"{target.user}@{target.host}", working_dir=working_dir, identity_file=str(target.identity_file),
            port=target.port,
        )  # fmt: skip
        self.target = target
        self.env = dict(env or {})

    def _ssh_args(self, remote_command: str) -> list[str]:
        target = self.target
        options = {
            "StrictHostKeyChecking": "yes",
            "UserKnownHostsFile": str(target.known_hosts),
            "GlobalKnownHostsFile": "/dev/null",
            "HostKeyAlgorithms": target.algorithms,
            "UpdateHostKeys": "no",
            "IdentitiesOnly": "yes",
            "BatchMode": "yes",
            "LogLevel": "ERROR",
        }
        if target.proxy is not None:
            options["ProxyCommand"] = f"exec {shlex.join(target.proxy)}"
        args = ["-F", "none"]
        for name, value in options.items():
            args += ["-o", f"{name}={value}"]
        # `--` ends ssh's options, so the destination is never read as one (as the stock class does)
        return [*args, "-i", str(target.identity_file), "-p", str(target.port), "--", self.host, remote_command]

    async def _stream(
        self,
        command: str,
        *,
        timeout: float | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        cancel_signal: threading.Event | None = None,
        stdin: str | None = None,
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        folder = shlex.quote(cwd if cwd is not None else self.working_dir)
        remote = f"cd {folder} && {build_shell_env_prefix(self.env | (env or {}))}{command}"
        async for chunk in _stream_process(
            "ssh",
            self._ssh_args(remote),
            timeout=timeout,
            enoent_message="ssh is not installed or not on PATH",
            input=stdin,
            cancel_signal=cancel_signal,
        ):
            yield chunk

    async def execute_streaming(
        self,
        command: str,
        *,
        timeout: float | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        cancel_signal: threading.Event | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        async for chunk in self._stream(command, timeout=timeout, cwd=cwd, env=env, cancel_signal=cancel_signal):
            yield chunk

    async def execute_code_streaming(
        self,
        code: str,
        language: str,
        *,
        timeout: float | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        cancel_signal: threading.Event | None = None,
        **kwargs: Any,
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        """The interpreter reads the code from standard input, as the stock class's pipe gives it."""
        if not LANGUAGE_PATTERN.fullmatch(language):
            raise ValueError(f"language parameter contains invalid characters: {language}")
        async for chunk in self._stream(
            language, timeout=timeout, cwd=cwd, env=env, cancel_signal=cancel_signal, stdin=code
        ):
            yield chunk

    async def write_file(self, path: str, content: bytes, **kwargs: Any) -> None:
        import base64

        quoted = shlex.quote(path)
        command = f'mkdir -p "$(dirname {quoted})" && base64 -d > {quoted}'
        result: ExecutionResult | None = None
        async for chunk in self._stream(command, stdin=base64.b64encode(content).decode("ascii")):
            if isinstance(chunk, ExecutionResult):
                result = chunk
        if result is None or result.exit_code != 0:
            raise OSError((result.stderr if result else "") or f"Failed to write file: {path}")


def ssh_sandbox(target: SshTarget, *, working_dir: str, env: Mapping[str, str] | None = None) -> Sandbox:
    return PinnedSshSandbox(target, working_dir=working_dir, env=env)
