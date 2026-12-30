"""S-01's SSH half (D-34; M07's entry spike, D-89): does ``create_harness`` pass the Strands SSH sandbox through
unchanged, and what does the sandbox, as Strands ships it, do with a pinned host key?

Run by ``spikes/m07/ssh_spike.sh`` only: the ``ssh`` client runs in a container of its own, never on the developer's
machine, because ``SshSandbox`` passes no ``-F`` and no known-hosts file, so it reads and writes the client user's
own ``~/.ssh``. The build host is ``docker/build-host`` (M07's sshd container), once on port 22 and once on 2222.

Pass (SDD §6.5, §17): the built agent's shell and file tools work as the run's user in its ``work/`` folder, and its
environment text names that folder; a host key other than the pinned one is refused. Recorded either way, as findings:
what the stock sandbox does with no known-hosts entry, whether a file's content travels on the remote command line
(where another user on the host sees it), how large a file it writes, and whether a cancelled call's remote process
outlives the client.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from strands.sandbox.ssh import SshSandbox

from m01.environment import DataEnvironment
from m01.fake_model import Call, script
from m01.policy import Decision, SpikePolicy

if "SPIKE_SSH_HOST" not in os.environ:
    pytest.skip("run by spikes/m07/ssh_spike.sh, in its client container", allow_module_level=True)

HOST = os.environ["SPIKE_SSH_HOST"]  # the port-22 host's name on the spike's network
HOST_2222 = os.environ["SPIKE_SSH_HOST_2222"]
HOST_KEY = os.environ["SPIKE_HOST_KEY"]  # its ed25519 key, `type base64`
HOST_KEY_2222 = os.environ["SPIKE_HOST_KEY_2222"]
KEYS = Path(os.environ["SPIKE_KEYS"])  # admin and run private keys
ADMIN = os.environ["SPIKE_ADMIN"]
KNOWN = Path.home() / ".ssh" / "known_hosts"  # the file the stock sandbox's ssh reads
PINNED = Path("/tmp/spike-pinned")  # noqa: S108 - the admin calls' own file, in the client container


def allow_all() -> SpikePolicy:
    return SpikePolicy(run_id="run-ssh", decide=lambda name, args: Decision(True, "allowed"))


def admin(host: str, port: int, *args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """The worker's own admin call: no configuration, only the pinned key."""
    PINNED.write_text(f"{host} {HOST_KEY}\n[{HOST_2222}]:2222 {HOST_KEY_2222}\n")
    command = [
        "ssh", "-F", "none", "-i", str(KEYS / "admin"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={PINNED}", "-o", "GlobalKnownHostsFile=/dev/null",
        "-p", str(port), f"{ADMIN}@{host}", "sudo", "-n", "/usr/local/sbin/sdlc-runuser", *args,
    ]  # fmt: skip
    return subprocess.run(command, input=stdin, capture_output=True, check=True, timeout=60)  # noqa: S603


@dataclass(frozen=True)
class RunUser:
    host: str
    port: int
    run_id: str
    user: str

    @property
    def work(self) -> str:
        return f"/home/runs/{self.user}/work"

    def sandbox(self) -> SshSandbox:
        return SshSandbox(
            f"{self.user}@{self.host}", working_dir=self.work, identity_file=str(KEYS / "run"), port=self.port,
            ssh_options=["IdentitiesOnly=yes"],
        )  # fmt: skip


def make_user(host: str, port: int) -> RunUser:
    run_id = f"spike-{uuid.uuid4().hex[:10]}"
    admin(host, port, "create", run_id, "64", stdin=(KEYS / "run.pub").read_bytes())
    user = admin(host, port, "user", run_id).stdout.decode().strip()
    return RunUser(host, port, run_id, user)


@pytest.fixture
def run() -> Iterator[RunUser]:
    made = make_user(HOST, 22)
    yield made
    admin(HOST, 22, "remove", made.run_id)


@pytest.fixture
def other() -> Iterator[RunUser]:
    made = make_user(HOST, 22)
    yield made
    admin(HOST, 22, "remove", made.run_id)


@pytest.fixture(autouse=True)
def known_hosts() -> Iterator[None]:
    KNOWN.parent.mkdir(mode=0o700, exist_ok=True)
    KNOWN.unlink(missing_ok=True)
    yield
    KNOWN.unlink(missing_ok=True)


def execute(sandbox: SshSandbox, command: str) -> tuple[int, str]:
    result = asyncio.run(sandbox.execute(command, timeout=30))
    return result.exit_code, result.stdout + result.stderr


def random_key(kind: str) -> str:
    path = Path(f"/tmp/spike-{uuid.uuid4().hex[:8]}")  # noqa: S108
    subprocess.run(["ssh-keygen", "-q", "-t", kind, "-N", "", "-f", str(path)], check=True)  # noqa: S607
    return " ".join(path.with_suffix(".pub").read_text().split()[:2])


# --- the pin -------------------------------------------------------------------------------------------------------


def test_the_pinned_key_connects(run: RunUser) -> None:
    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    assert execute(run.sandbox(), "id -un") == (0, f"{run.user}\n")


def test_finding_with_no_entry_the_stock_sandbox_trusts_the_host_on_first_use(run: RunUser) -> None:
    code, _ = execute(run.sandbox(), "true")
    assert code == 0  # StrictHostKeyChecking=accept-new: an unknown host is trusted and its key written
    assert HOST_KEY in KNOWN.read_text()


def test_another_key_of_the_same_type_is_refused(run: RunUser) -> None:
    KNOWN.write_text(f"{HOST} {random_key('ed25519')}\n")
    code, output = execute(run.sandbox(), "true")
    assert code != 0 and "HOST IDENTIFICATION HAS CHANGED" in output.upper(), output


@pytest.mark.parametrize("kind", ["ecdsa", "rsa"])
def test_a_pinned_key_of_another_type_the_host_also_has_refuses_a_wrong_key(run: RunUser, kind: str) -> None:
    KNOWN.write_text(f"{HOST} {random_key(kind)}\n")
    code, output = execute(run.sandbox(), "true")
    assert code != 0, output


def test_finding_a_pinned_key_of_a_type_the_host_does_not_offer(run: RunUser) -> None:
    """The host has ed25519, ecdsa-nistp256 and rsa keys; none of nistp384. What does accept-new do?"""
    KNOWN.write_text(f"{HOST} {random_key_384()}\n")
    code, output = execute(run.sandbox(), "true")
    record("pin of a type the host does not offer", code, output + " | known_hosts now: " + KNOWN.read_text())


def random_key_384() -> str:
    path = Path(f"/tmp/spike-{uuid.uuid4().hex[:8]}")  # noqa: S108
    subprocess.run(["ssh-keygen", "-q", "-t", "ecdsa", "-b", "384", "-N", "", "-f", str(path)], check=True)  # noqa: S607
    return " ".join(path.with_suffix(".pub").read_text().split()[:2])


def test_host_key_algorithms_pinned_to_the_keys_type_refuses_a_host_without_it(run: RunUser) -> None:
    KNOWN.write_text(f"{HOST} {random_key_384()}\n")
    sandbox = SshSandbox(
        f"{run.user}@{HOST}", working_dir=run.work, identity_file=str(KEYS / "run"),
        ssh_options=["IdentitiesOnly=yes", "HostKeyAlgorithms=ecdsa-sha2-nistp384"],
    )  # fmt: skip
    code, output = execute(sandbox, "true")
    assert code != 0, output


def test_a_port_other_than_22_is_pinned_in_the_bracketed_form() -> None:
    made = make_user(HOST_2222, 2222)
    try:
        KNOWN.write_text(f"[{HOST_2222}]:2222 {HOST_KEY_2222}\n")
        assert execute(made.sandbox(), "id -un") == (0, f"{made.user}\n")
        KNOWN.write_text(f"[{HOST_2222}]:2222 {random_key('ed25519')}\n")
        assert execute(made.sandbox(), "true")[0] != 0
        KNOWN.write_text(f"{HOST_2222} {HOST_KEY_2222}\n")  # the port-22 form names another host
        code, _ = execute(made.sandbox(), "true")
        record("unbracketed entry for port 2222", code, KNOWN.read_text())
        KNOWN.write_text(f"{HOST_2222} {random_key('ed25519')}\n")  # the same form, with a wrong key
        code, _ = execute(made.sandbox(), "true")
        record("unbracketed entry for port 2222 with a wrong key", code, KNOWN.read_text().replace("\n", " | "))
    finally:
        admin(HOST_2222, 2222, "remove", made.run_id)


# --- create_harness passes it through ------------------------------------------------------------------------------


def test_create_harness_passes_the_ssh_sandbox_through_and_names_the_work_folder(run: RunUser, build) -> None:  # type: ignore[no-untyped-def]
    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    sandbox = run.sandbox()
    turns = [
        [Call("shell", {"command": "id -un > who.txt"})],
        [Call("write", {"path": f"{run.work}/hello.txt", "content": "written over ssh\n"})],
        [Call("read", {"path": f"{run.work}/hello.txt"})],
    ]
    agent, model = build(script(*turns), plugins=[allow_all(), DataEnvironment()], builtin_plugins=[], sandbox=sandbox)
    assert agent.sandbox is sandbox  # passed through, not wrapped or replaced
    agent("work")
    assert execute(sandbox, "cat who.txt hello.txt") == (0, f"{run.user}\nwritten over ssh\n")
    assert f"Working directory: {run.work}" in model.requests[0].text()


# --- what travels on the command line ------------------------------------------------------------------------------


def test_finding_another_run_user_sees_a_running_commands_line(run: RunUser, other: RunUser) -> None:
    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    marker = f"MARKER{uuid.uuid4().hex[:8]}"
    holder = threading.Thread(target=execute, args=(run.sandbox(), f"sleep 3; echo {marker} >/dev/null"))
    holder.start()
    time.sleep(1.0)
    code, seen = execute(other.sandbox(), "ps -eo user,args")
    holder.join()
    record("another user's command line in ps", code, str(marker in seen))


def test_finding_a_written_files_content_is_on_the_remote_command_line(run: RunUser, other: RunUser) -> None:
    import base64

    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    sandbox = run.sandbox()
    content = b"SECRETCONTENT" * 10
    watched: list[str] = []

    def watch() -> None:  # from another run's user
        for _ in range(40):
            watched.append(execute(other.sandbox(), "ps -eo args")[1])

    watcher = threading.Thread(target=watch)
    watcher.start()
    for _ in range(20):
        asyncio.run(sandbox.write_file(f"{run.work}/w.txt", content))
    watcher.join()
    encoded = base64.b64encode(content).decode()[:40]
    record("write_file content in ps", 0, str(any(encoded in seen for seen in watched)))


@pytest.mark.parametrize("size", [64 * 1024, 200 * 1024, 2 * 1024 * 1024])
def test_finding_how_large_a_file_write_file_writes(run: RunUser, size: int) -> None:
    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    sandbox = run.sandbox()
    data = os.urandom(size)
    try:
        asyncio.run(sandbox.write_file(f"{run.work}/big.bin", data))
        back = asyncio.run(sandbox.read_file(f"{run.work}/big.bin"))
        record(f"write_file {size} bytes", 0, str(back == data))
    except Exception as error:  # noqa: BLE001 - a finding either way
        record(f"write_file {size} bytes", 1, f"{type(error).__name__}: {str(error)[:200]}")


# --- cancel ---------------------------------------------------------------------------------------------------------


def test_finding_a_cancelled_calls_remote_process_outlives_the_client(run: RunUser, build) -> None:  # type: ignore[no-untyped-def]
    KNOWN.write_text(f"{HOST} {HOST_KEY}\n")
    sandbox = run.sandbox()
    call = Call("shell", {"command": "sleep 4 && touch late", "_background_execution": True})
    agent, _ = build(script([call]), plugins=[allow_all()], sandbox=sandbox)
    runner = threading.Thread(target=agent, args=("go",))
    runner.start()
    time.sleep(1.5)
    agent.cancel(cancel_background_tasks=True)
    runner.join(timeout=10)
    time.sleep(4)
    code, _ = execute(sandbox, "test -e late")
    record("cancelled call's remote process ran on", 0, str(code == 0))
    admin(HOST, 22, "kill", run.run_id)  # the worker's part, as in S-06


def record(what: str, code: int, detail: str) -> None:
    with open("/out/findings.txt", "a", encoding="utf-8") as out:
        out.write(f"{what}\t{code}\t{detail.strip()[:300]}\n")
