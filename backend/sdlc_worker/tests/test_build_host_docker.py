"""The build host image on a real Docker daemon (SDD §6.5, REQ-RUN-005; D-89, D-100): the sshd container M07 tests the
macOS build host's run users against. Marked `docker`: local only (owner, 2026-12-23).

The admin (`harness-admin` here, a host's `adminUser`) runs only the helper, `sdlc-runuser`, through sudo; the helper
creates one user per run, derived from the run ID, under a root-owned folder only that user can read: its `home/`,
its `work/` copy of the worktree and a read-only `git/` copy of the run's git directory. The user can rename or replace
none of them, its authorized key is outside its folders, its files are its own (umask 077), its UID is never reused,
and `remove` leaves nothing of it anywhere. Two runs' users cannot read each other's folders.
Logins are by key only, never as root; this test's own `ssh` calls read no configuration and no known hosts but the
container's pinned key, so they touch nothing of the machine's."""

from __future__ import annotations

import io
import shutil
import subprocess
import tarfile
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from test_runner_image import ROOT

pytestmark = pytest.mark.docker

if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:  # noqa: S607
    pytest.skip("needs a Docker daemon", allow_module_level=True)

TAG = "sdlc-build-host:test"
ADMIN = "harness-admin"
HELPER = "/usr/local/sbin/sdlc-runuser"
MakeRun = Callable[[], str]
SHARED = ("/tmp", "/var/tmp", "/dev/shm")  # noqa: S108 - the build host container's own, where any user writes


@dataclass(frozen=True)
class Host:
    name: str
    port: int
    host_key: str
    admin_key: Path
    run_key: Path
    known_hosts: Path


def keypair(directory: Path, name: str) -> Path:
    key = directory / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)  # noqa: S607
    return key


def docker(*args: str, stdin: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    done = subprocess.run(["docker", *args], input=stdin, capture_output=True, check=False)  # noqa: S607
    if check and done.returncode != 0:
        raise AssertionError((args, done.stdout, done.stderr))
    return done


@pytest.fixture(scope="module")
def image() -> str:
    build = ROOT / "docker" / "build-host" / "build.sh"
    subprocess.run([str(build), TAG, ADMIN, "--quiet"], check=True, capture_output=True)
    return TAG


@pytest.fixture(scope="module")
def host(image: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Host]:
    keys = tmp_path_factory.mktemp("keys")
    admin, run = keypair(keys, "admin"), keypair(keys, "run")
    secrets = tmp_path_factory.mktemp("secrets")
    shutil.copy(admin.with_suffix(".pub"), secrets / "build-host-admin.pub")
    (secrets / "build-host-admin.pub").chmod(0o644)
    name = f"sdlc-test-build-host-{uuid.uuid4().hex[:8]}"
    docker(
        "run", "--detach", "--name", name, "--publish", "127.0.0.1::22",
        "--volume", f"{secrets}:/run/secrets:ro", image,
    )  # fmt: skip
    try:
        port = int(docker("port", name, "22/tcp").stdout.decode().strip().rsplit(":", 1)[1])
        for _ in range(50):
            done = docker("exec", name, "cat", "/etc/ssh/ssh_host_ed25519_key.pub", check=False)
            if done.returncode == 0 and docker("exec", name, "pgrep", "-x", "sshd", check=False).returncode == 0:
                break
            subprocess.run(["sleep", "0.2"], check=True)  # noqa: S607
        host_key = " ".join(done.stdout.decode().split()[:2])
        known = keys / "known_hosts"
        known.write_text(f"[127.0.0.1]:{port} {host_key}\n")
        yield Host(name, port, host_key, admin, run, known)
    finally:
        docker("rm", "--force", name, check=False)


def helper(
    host: Host, *args: str, stdin: bytes | None = None, check: bool = True
) -> subprocess.CompletedProcess[bytes]:
    return docker("exec", "-i", "-u", ADMIN, host.name, "sudo", "-n", HELPER, *args, stdin=stdin, check=check)


def ssh(host: Host, user: str, key: Path, command: str) -> subprocess.CompletedProcess[bytes]:
    args = [
        "ssh", "-F", "none", "-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={host.known_hosts}",
        "-o", "GlobalKnownHostsFile=/dev/null", "-p", str(host.port), f"{user}@127.0.0.1", command,
    ]  # fmt: skip
    return subprocess.run(args, capture_output=True, check=False, timeout=30)


def user_of(host: Host, run_id: str) -> str:
    return helper(host, "user", run_id).stdout.decode().strip()


@pytest.fixture
def make_run(host: Host) -> Iterator[MakeRun]:
    made: list[str] = []

    def make() -> str:
        run_id = f"run-{uuid.uuid4().hex[:12]}"
        helper(host, "create", run_id, "64", stdin=host.run_key.with_suffix(".pub").read_bytes())
        made.append(run_id)
        return run_id

    yield make
    for run_id in made:
        helper(host, "remove", run_id, check=False)


def tar_of(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_the_run_user_is_derived_from_the_run_id_within_32_characters(host: Host) -> None:
    long_id = "r" + "x" * 127
    first, again, other = user_of(host, long_id), user_of(host, long_id), user_of(host, "run-2")
    assert first == again != other
    assert first.startswith("sdlc-r-") and len(first) <= 32


@pytest.mark.parametrize("run_id", ["", "-rf", "../x", "a b", "a;id", "x" * 129])
def test_the_helper_refuses_a_run_id_the_run_record_would(host: Host, run_id: str) -> None:
    assert helper(host, "user", run_id, check=False).returncode != 0


def test_the_admin_may_run_only_the_helper(host: Host) -> None:
    listed = docker("exec", "-u", ADMIN, host.name, "sudo", "-n", "-l").stdout.decode()
    assert HELPER in listed
    for command in (["id"], ["/bin/sh", "-c", "id"], ["cat", "/etc/shadow"]):
        assert docker("exec", "-u", ADMIN, host.name, "sudo", "-n", *command, check=False).returncode != 0, command


def test_a_run_user_logs_in_with_the_run_key_in_its_own_folder(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    user = user_of(host, run_id)
    command = "id -un; pwd; stat -c '%U %a' .. $HOME ../work ../git"
    done = ssh(host, user, host.run_key, command)
    assert done.returncode == 0, done.stderr
    name, home, base, own, work, git = done.stdout.decode().split("\n")[:6]
    assert name == user and home == f"/home/runs/{user}/home"
    assert base == "root 750"  # root's: the user can rename or replace nothing in it
    assert own == f"{user} 700" and work == f"{user} 700"
    assert git == "root 750"  # readable by the run user's group, writable by no one but root


def test_logins_are_by_key_only_never_as_root_nor_crossed(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    assert ssh(host, "root", host.admin_key, "true").returncode != 0
    assert ssh(host, user_of(host, run_id), host.admin_key, "true").returncode != 0
    assert ssh(host, ADMIN, host.run_key, "true").returncode != 0
    assert ssh(host, ADMIN, host.admin_key, "true").returncode == 0


def test_two_runs_users_cannot_read_each_others_folders(host: Host, make_run: MakeRun) -> None:
    first, second = make_run(), make_run()
    helper(host, "copy-in", first, "work", stdin=tar_of({"secret.txt": b"first run's work\n"}))
    other_home = f"/home/runs/{user_of(host, first)}"
    for command in (f"ls {other_home}", f"cat {other_home}/work/secret.txt", f"ls {other_home}/git"):
        done = ssh(host, user_of(host, second), host.run_key, command)
        assert done.returncode != 0 and b"first run" not in done.stdout, command


def test_a_run_user_cannot_change_its_keys_or_git_copy(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    helper(host, "copy-in", run_id, "git", stdin=tar_of({"HEAD": b"ref: refs/heads/main\n"}))
    user = user_of(host, run_id)
    assert ssh(host, user, host.run_key, "cat ../git/HEAD").stdout == b"ref: refs/heads/main\n"
    keys = f"/etc/ssh/authorized_keys/{user}"
    for command in (
        f"echo x >> {keys}", f"mv {keys} x", "echo x > ../git/HEAD", "rm -rf ../git", "chmod 777 ../git",
        "mv ../git ../g", "mv ../work ../w", "ln -s /etc ../g", "mkdir -p .ssh && cp ~/../git/HEAD .ssh/authorized_keys"
        " && test -e /home/runs/$(id -un)/.ssh",
    ):  # fmt: skip
        assert ssh(host, user, host.run_key, command).returncode != 0, command


def test_copy_in_git_never_follows_a_link_the_user_made(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    user = user_of(host, run_id)
    # what the user can do to a folder it owns: move the root-owned copy away and leave a link in its place
    ssh(host, user, host.run_key, "cd ~; mv git g; ln -s /etc git; mv ../git ../g; ln -s /etc ../git")
    helper(host, "copy-in", run_id, "git", stdin=tar_of({"planted": b"x"}))
    assert docker("exec", host.name, "test", "-e", "/etc/planted", check=False).returncode != 0


def test_copy_in_then_copy_back_round_trips_the_work_folder(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    helper(host, "copy-in", run_id, "work", stdin=tar_of({"a.txt": b"a\n", "src/b.txt": b"b\n"}))
    assert ssh(host, user_of(host, run_id), host.run_key, "echo c > ../work/src/c.txt").returncode == 0
    whole = tarfile.open(fileobj=io.BytesIO(helper(host, "copy-back", run_id).stdout))
    assert {m.name.removeprefix("./") for m in whole.getmembers() if m.isfile()} == {"a.txt", "src/b.txt", "src/c.txt"}
    named = tarfile.open(fileobj=io.BytesIO(helper(host, "copy-back", run_id, "src/c.txt", "gone.txt").stdout))
    assert [m.name for m in named.getmembers()] == ["src/c.txt"]  # a named path that is gone is left out


@pytest.mark.parametrize("path", ["/etc/passwd", "../x", "src/../../x", "-rf", "--to-command=id"])
def test_copy_back_refuses_a_path_outside_the_work_folder(host: Host, make_run: MakeRun, path: str) -> None:
    run_id = make_run()
    assert helper(host, "copy-back", run_id, path, check=False).returncode != 0


def test_copy_in_refuses_an_archive_that_leaves_the_folder(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    assert helper(host, "copy-in", run_id, "work", stdin=tar_of({"../escape.txt": b"x"}), check=False).returncode != 0
    escaped = f"/home/runs/{user_of(host, run_id)}/escape.txt"
    assert docker("exec", host.name, "test", "-e", escaped, check=False).returncode != 0


def test_kill_stops_every_process_of_the_run_user(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    user = user_of(host, run_id)
    assert ssh(host, user, host.run_key, "nohup sleep 600 >/dev/null 2>&1 &").returncode == 0
    assert docker("exec", host.name, "pgrep", "-u", user, check=False).returncode == 0
    helper(host, "kill", run_id)
    assert docker("exec", host.name, "pgrep", "-u", user, check=False).returncode != 0


def test_the_run_users_process_limit_holds(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    done = ssh(host, user_of(host, run_id), host.run_key, "ulimit -Hu")
    assert done.returncode == 0 and done.stdout.decode().strip() == "64"


def test_remove_deletes_the_user_its_folder_and_its_processes(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    user = user_of(host, run_id)
    ssh(host, user, host.run_key, "nohup sleep 600 >/dev/null 2>&1 &")
    helper(host, "remove", run_id)
    assert docker("exec", host.name, "id", user, check=False).returncode != 0
    assert docker("exec", host.name, "test", "-e", f"/home/runs/{user}", check=False).returncode != 0
    assert docker("exec", host.name, "pgrep", "-u", user, check=False).returncode != 0
    assert helper(host, "remove", run_id).returncode == 0  # removing twice is not an error (a resumed removal)


def test_create_refuses_a_key_that_is_not_one_public_key_line(host: Host) -> None:
    run_id = f"run-{uuid.uuid4().hex[:12]}"
    good = host.run_key.with_suffix(".pub").read_bytes()
    for key in (b"", b"not a key\n", good * 2, b'command="id" ' + good):
        assert helper(host, "create", run_id, "64", stdin=key, check=False).returncode != 0, key
        helper(host, "remove", run_id, check=False)


def test_a_run_users_files_are_its_own(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    done = ssh(host, user_of(host, run_id), host.run_key, f"umask; touch /tmp/{run_id}; stat -c %a /tmp/{run_id}")
    assert done.stdout.decode().split() == ["0077", "600"]


def test_remove_leaves_nothing_of_the_user_in_shared_folders(host: Host, make_run: MakeRun) -> None:
    run_id = make_run()
    user = user_of(host, run_id)
    shared = [f"{folder}/{run_id}" for folder in SHARED]
    ssh(host, user, host.run_key, f"touch {' '.join(shared)}")
    helper(host, "remove", run_id)
    for left in shared:
        assert docker("exec", host.name, "test", "-e", left, check=False).returncode != 0, left


def test_a_uid_is_never_given_to_a_second_run(host: Host, make_run: MakeRun) -> None:
    first = make_run()
    first_uid = int(docker("exec", host.name, "id", "-u", user_of(host, first)).stdout)
    helper(host, "remove", first)
    second = make_run()
    assert int(docker("exec", host.name, "id", "-u", user_of(host, second)).stdout) > first_uid
