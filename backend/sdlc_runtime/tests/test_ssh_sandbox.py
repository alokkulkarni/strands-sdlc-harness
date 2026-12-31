"""The build host's sandbox (SDD §6.5, REQ-RUN-005; D-101): the Strands SSH sandbox through a narrow subclass, from
M07's run of S-01's SSH half (`docs/spikes/M07.md`). ssh reads no configuration but the subclass's own, accepts only
the pinned host key, offers only the worker's key, and gets file contents and code on its standard input, never on
the command line. The stock class's `StrictHostKeyChecking=accept-new` trusts a host with no entry or a wrongly
written one, and its heredocs put file contents where other users on the host see them and Linux refuses them over
128 KiB. ssh itself is replaced here by a recorder; the subclass against a real sshd is
`test_ssh_sandbox_docker.py`'s."""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from sdlc_runtime import sandbox as module
from sdlc_runtime.sandbox import SshTarget, known_hosts_line, ssh_sandbox
from strands.sandbox.posix_shell import build_shell_env_prefix
from strands.sandbox.ssh import SshSandbox
from strands.sandbox.types import ExecutionResult, StreamChunk

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE"
WORK = "/home/runs/sdlc-r-0123456789abcdef0123/work"


class Recorded:
    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str], str | None]] = []
        self.exit_code = 0

    async def __call__(
        self, program: str, args: list[str], *, input: str | None = None, **_: Any
    ) -> AsyncGenerator[StreamChunk | ExecutionResult, None]:
        self.calls.append((program, list(args), input))
        yield ExecutionResult(exit_code=self.exit_code, stdout="", stderr="refused" if self.exit_code else "")


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> Recorded:
    recorder = Recorded()
    monkeypatch.setattr(module, "_stream_process", recorder)
    return recorder


def target(tmp_path: Path, **overrides: Any) -> SshTarget:
    known = tmp_path / "known_hosts"
    known.write_text(known_hosts_line("sdlc-host-r1", 22, KEY))
    fields: dict[str, Any] = {
        "host": "sdlc-host-r1",
        "user": "sdlc-r-0123456789abcdef0123",
        "identity_file": tmp_path / "run-key",
        "known_hosts": known,
        "host_key": KEY,
    }
    return SshTarget(**(fields | overrides))


def options(args: list[str]) -> dict[str, str]:
    pairs = [args[i + 1] for i, arg in enumerate(args) if arg == "-o"]
    return dict(pair.split("=", 1) for pair in pairs)


def test_it_is_the_strands_ssh_sandbox_and_passes_through_create_harness_as_one(tmp_path: Path) -> None:
    sandbox = ssh_sandbox(target(tmp_path), working_dir=WORK)
    assert isinstance(sandbox, SshSandbox)
    assert (sandbox.host, sandbox.working_dir) == ("sdlc-r-0123456789abcdef0123@sdlc-host-r1", WORK)


def test_ssh_reads_no_configuration_and_accepts_only_the_pinned_key(tmp_path: Path, recorded: Recorded) -> None:
    sandbox = ssh_sandbox(target(tmp_path), working_dir=WORK)
    asyncio.run(sandbox.execute("id -un"))
    program, args, stdin = recorded.calls[0]
    assert program == "ssh" and args[:2] == ["-F", "none"] and stdin is None
    assert options(args) == {
        "StrictHostKeyChecking": "yes",
        "UserKnownHostsFile": str(tmp_path / "known_hosts"),
        "GlobalKnownHostsFile": "/dev/null",
        "HostKeyAlgorithms": "ssh-ed25519",
        "UpdateHostKeys": "no",
        "IdentitiesOnly": "yes",
        "BatchMode": "yes",
        "LogLevel": "ERROR",
    }
    assert args[args.index("-i") + 1] == str(tmp_path / "run-key")
    assert args[args.index("-p") + 1] == "22"
    assert args[-3:] == ["--", "sdlc-r-0123456789abcdef0123@sdlc-host-r1", f"cd {WORK} && id -un"]
    assert "accept-new" not in " ".join(args)


@pytest.mark.parametrize(
    ("key", "algorithms"),
    [
        ("ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBEXAMPLE=", "ecdsa-sha2-nistp256"),
        ("ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQEXAMPLE", "rsa-sha2-512,rsa-sha2-256"),
    ],
)
def test_host_key_algorithms_are_the_pins_type_only(
    tmp_path: Path, recorded: Recorded, key: str, algorithms: str
) -> None:
    asyncio.run(ssh_sandbox(target(tmp_path, host_key=key), working_dir=WORK).execute("true"))
    assert options(recorded.calls[0][1])["HostKeyAlgorithms"] == algorithms


def test_the_proxy_command_reaches_a_per_run_hosts_own_sshd_through_docker_exec(
    tmp_path: Path, recorded: Recorded
) -> None:
    proxy = ("docker", "exec", "-i", "sdlc-host-r1", "/usr/sbin/sshd", "-i")
    asyncio.run(ssh_sandbox(target(tmp_path, proxy=proxy), working_dir=WORK).execute("true"))
    assert options(recorded.calls[0][1])["ProxyCommand"] == "exec docker exec -i sdlc-host-r1 /usr/sbin/sshd -i"


def test_no_proxy_command_without_one(tmp_path: Path, recorded: Recorded) -> None:
    asyncio.run(ssh_sandbox(target(tmp_path), working_dir=WORK).execute("true"))
    assert "ProxyCommand" not in options(recorded.calls[0][1])


def test_a_file_is_written_from_standard_input_never_the_command_line(tmp_path: Path, recorded: Recorded) -> None:
    content = b"SECRET\x00\xffbinary" * 50_000  # 700 KB: far past Linux's 128 KiB for one argument
    asyncio.run(ssh_sandbox(target(tmp_path), working_dir=WORK).write_file(f"{WORK}/a b.bin", content))
    _, args, stdin = recorded.calls[0]
    assert stdin is not None and base64.b64decode(stdin) == content
    assert args[-1] == f"cd {WORK} && mkdir -p \"$(dirname '{WORK}/a b.bin')\" && base64 -d > '{WORK}/a b.bin'"
    assert all(len(arg) < 1024 for arg in args)


def test_a_failed_write_raises(tmp_path: Path, recorded: Recorded) -> None:
    recorded.exit_code = 1
    with pytest.raises(OSError, match="refused"):
        asyncio.run(ssh_sandbox(target(tmp_path), working_dir=WORK).write_file(f"{WORK}/x", b"x"))


def test_code_runs_from_standard_input_never_the_command_line(tmp_path: Path, recorded: Recorded) -> None:
    code = "print('SECRET')\n" * 20_000
    asyncio.run(ssh_sandbox(target(tmp_path), working_dir=WORK).execute_code(code, "python3"))
    _, args, stdin = recorded.calls[0]
    assert stdin == code and args[-1] == f"cd {WORK} && python3"


def test_a_language_that_is_not_one_word_is_refused(tmp_path: Path, recorded: Recorded) -> None:
    with pytest.raises(ValueError, match="language"):
        asyncio.run(ssh_sandbox(target(tmp_path), working_dir=WORK).execute_code("x", "python3; id"))
    assert recorded.calls == []


def test_the_environment_and_folder_are_as_the_stock_class_sends_them(tmp_path: Path, recorded: Recorded) -> None:
    sandbox = ssh_sandbox(target(tmp_path), working_dir=WORK)
    asyncio.run(sandbox.execute("make", cwd=f"{WORK}/app", env={"CI": "1"}))
    assert recorded.calls[0][1][-1] == f"cd {WORK}/app && {build_shell_env_prefix({'CI': '1'})}make"


def test_the_runs_own_environment_goes_with_every_command_and_a_calls_own_wins(
    tmp_path: Path, recorded: Recorded
) -> None:
    """sshd starts a session with a clean environment, so the run's (its proxy, its git directory) goes with each
    command, as the run container's goes with its own (SDD §6.5)."""
    sandbox = ssh_sandbox(target(tmp_path), working_dir=WORK, env={"GIT_DIR": "/g", "CI": "0"})
    asyncio.run(sandbox.execute("make", env={"CI": "1"}))
    asyncio.run(sandbox.execute_code("print(1)", "python3"))
    expected = build_shell_env_prefix({"GIT_DIR": "/g", "CI": "1"})
    assert recorded.calls[0][1][-1] == f"cd {WORK} && {expected}make"
    assert recorded.calls[1][1][-1] == f"cd {WORK} && {build_shell_env_prefix({'GIT_DIR': '/g', 'CI': '0'})}python3"


@pytest.mark.parametrize(
    ("host", "port", "line"),
    [
        ("sdlc-host-r1", 22, f"sdlc-host-r1 {KEY}\n"),
        ("mac-build-1.example.internal", 2222, f"[mac-build-1.example.internal]:2222 {KEY}\n"),
    ],
)
def test_the_known_hosts_line_has_the_form_ssh_looks_up_for_the_port(host: str, port: int, line: str) -> None:
    assert known_hosts_line(host, port, KEY) == line


@pytest.mark.parametrize(
    ("host", "key"),
    [
        ("bad host", KEY),
        ("-oProxyCommand=id", KEY),
        ("host", "ssh-dss AAAAB3NzaC1kc3M="),
        ("host", KEY + "\nsdlc-host-r2 " + KEY),
        ("host", KEY + " comment"),
    ],
)
def test_a_host_or_key_that_is_not_one_plain_entry_is_refused(host: str, key: str) -> None:
    with pytest.raises(ValueError):
        known_hosts_line(host, 22, key)


@pytest.mark.parametrize(
    "field",
    [
        {"user": "root"},
        {"user": "-x"},
        {"host": "-oProxyCommand=id"},
        {"port": 0},
        {"host_key": "ssh-dss AAAA"},
        {"proxy": ()},
    ],
)
def test_a_target_the_worker_could_not_have_meant_is_refused(tmp_path: Path, field: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        target(tmp_path, **field)
