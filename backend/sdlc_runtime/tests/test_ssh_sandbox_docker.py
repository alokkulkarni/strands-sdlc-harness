"""The build host's sandbox against a real sshd (SDD §6.5, REQ-RUN-005; D-101): the build host image, started with no
network at all, reached the way the worker reaches a per-run host, through `docker exec -i <host> /usr/sbin/sshd -i`.
Marked `docker`: local only (owner, 2026-12-23). The subclass reads no ssh configuration and no known-hosts file but
the test's own, so it touches nothing of the machine's."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from sdlc_runtime.sandbox import SshTarget, known_hosts_line, ssh_sandbox

pytestmark = pytest.mark.docker

if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:  # noqa: S607
    pytest.skip("needs a Docker daemon", allow_module_level=True)

ROOT = Path(__file__).resolve().parents[3]
TAG = "sdlc-build-host:test"
ADMIN = "harness-admin"


def docker(*args: str, stdin: bytes | None = None) -> bytes:
    done = subprocess.run(["docker", *args], input=stdin, capture_output=True, check=False)  # noqa: S607
    assert done.returncode == 0, (args, done.stderr)
    return done.stdout


def keypair(directory: Path, name: str) -> Path:
    key = directory / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)  # noqa: S607
    return key


@dataclass(frozen=True)
class Run:
    target: SshTarget
    work: str


@pytest.fixture(scope="module")
def host(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[str, str, Path]]:
    subprocess.run([str(ROOT / "docker/build-host/build.sh"), TAG, ADMIN, "--quiet"], check=True, capture_output=True)
    keys = tmp_path_factory.mktemp("keys")
    run_key, admin = keypair(keys, "run"), keypair(keys, "admin")
    secrets = tmp_path_factory.mktemp("secrets")
    shutil.copy(admin.with_suffix(".pub"), secrets / "build-host-admin.pub")
    (secrets / "build-host-admin.pub").chmod(0o644)
    name = f"sdlc-test-host-{uuid.uuid4().hex[:8]}"
    docker("run", "--detach", "--name", name, "--network", "none", "--volume", f"{secrets}:/run/secrets:ro", TAG)
    try:
        for _ in range(50):
            if subprocess.run(["docker", "exec", name, "test", "-d", "/run/sshd"], check=False).returncode == 0:  # noqa: S607
                break
            subprocess.run(["sleep", "0.2"], check=True)  # noqa: S607
        key = " ".join(docker("exec", name, "cat", "/etc/ssh/ssh_host_ed25519_key.pub").decode().split()[:2])
        yield name, key, run_key
    finally:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True, check=False)  # noqa: S607


@pytest.fixture
def run(host: tuple[str, str, Path], tmp_path: Path) -> Iterator[Run]:
    name, key, run_key = host
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    helper = ["exec", "-i", "-u", ADMIN, name, "sudo", "-n", "/usr/local/sbin/sdlc-runuser"]
    docker(*helper, "create", run_id, "64", stdin=run_key.with_suffix(".pub").read_bytes())
    user = docker(*helper, "user", run_id).decode().strip()
    known = tmp_path / "known_hosts"
    known.write_text(known_hosts_line(name, 22, key))
    proxy = ("docker", "exec", "-i", name, "/usr/sbin/sshd", "-i")
    target = SshTarget(host=name, user=user, identity_file=run_key, known_hosts=known, host_key=key, proxy=proxy)
    yield Run(target, f"/home/runs/{user}/work")
    docker(*helper, "remove", run_id)


def execute(target: SshTarget, work: str, command: str) -> tuple[int, str]:
    result = asyncio.run(ssh_sandbox(target, working_dir=work).execute(command, timeout=30))
    return result.exit_code, result.stdout + result.stderr


def test_the_pinned_host_runs_the_command_as_the_run_user_in_its_work_folder(run: Run) -> None:
    assert execute(run.target, run.work, "id -un; pwd") == (0, f"{run.target.user}\n{run.work}\n")


def test_a_two_mebibyte_binary_file_is_written_and_read_back(run: Run) -> None:
    sandbox = ssh_sandbox(run.target, working_dir=run.work)
    data = os.urandom(2 * 1024 * 1024)
    asyncio.run(sandbox.write_file(f"{run.work}/deep/big.bin", data))
    assert asyncio.run(sandbox.read_file(f"{run.work}/deep/big.bin")) == data


def test_code_runs_from_standard_input(run: Run) -> None:
    result = asyncio.run(ssh_sandbox(run.target, working_dir=run.work).execute_code("echo $((6 * 7))\n" * 3, "bash"))
    assert (result.exit_code, result.stdout) == (0, "42\n42\n42\n")


def other_key() -> str:
    path = Path(f"/tmp/sdlc-other-{uuid.uuid4().hex[:8]}")  # noqa: S108 - a throwaway key's files, removed below
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(path)], check=True)  # noqa: S607
    key = " ".join(path.with_suffix(".pub").read_text().split()[:2])
    path.unlink()
    path.with_suffix(".pub").unlink()
    return key


@pytest.mark.parametrize("entry", ["wrong key", "no entry", "wrong form", "another host"])
def test_any_host_key_but_the_pinned_one_refuses_and_nothing_is_learned(run: Run, entry: str) -> None:
    host, key = run.target.host, run.target.host_key
    known = run.target.known_hosts
    lines = {
        "wrong key": known_hosts_line(host, 22, other_key()),
        "no entry": "",
        "wrong form": f"[{host}]:22 {key}\n",  # the form ssh looks up for another port
        "another host": known_hosts_line("sdlc-test-host-other", 22, key),
    }
    known.write_text(lines[entry])
    code, _ = execute(run.target, run.work, "true")
    assert code != 0
    assert known.read_text() == lines[entry]  # StrictHostKeyChecking=yes: no key is ever added


def test_the_pin_holds_for_the_key_type_alone(run: Run) -> None:
    rsa = replace(run.target, host_key="ssh-rsa " + run.target.host_key.split()[1])  # its type and the base64 differ
    run.target.known_hosts.write_text(known_hosts_line(rsa.host, 22, rsa.host_key))
    assert execute(rsa, run.work, "true")[0] != 0
