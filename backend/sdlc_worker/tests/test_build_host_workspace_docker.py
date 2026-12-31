"""A macOS node's workspace against real Docker (SDD §6.5, REQ-RUN-005; D-101): the build host image in its per-run
mode, started with exactly `host_args` on the run's internal network, the helper run as root through `docker exec`,
the sandbox through ssh with the pinned key and the `docker exec … sshd -i` proxy. Marked `docker`: local only
(owner, 2026-12-23). A stand-in for the egress proxy is a sleeping container of the same image; git is real, with a
local bare remote. The ssh client reads no configuration of the machine's (`-F none`, the run's own known-hosts)."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sdlc_worker.build_host import BuildHostWorkspace
from sdlc_worker.container import DockerCli, Limits
from sdlc_worker.workspace import Remote
from test_runner_image import ROOT

pytestmark = pytest.mark.docker

if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:  # noqa: S607
    pytest.skip("needs a Docker daemon", allow_module_level=True)

TAG = "sdlc-build-host:test"
BRANCH = "feature/CHG-0001-ios--N05-ios"


def run(*args: str, cwd: Path | None = None) -> str:
    done = subprocess.run(list(args), cwd=cwd, capture_output=True, text=True, check=False)
    assert done.returncode == 0, (args, done.stdout, done.stderr)
    return done.stdout.strip()


@pytest.fixture(scope="module")
def proxy() -> Iterator[str]:
    run(str(ROOT / "docker" / "build-host" / "build.sh"), TAG, "harness-admin", "--quiet")
    name = f"sdlc-test-proxy-{uuid.uuid4().hex[:8]}"
    run("docker", "network", "create", "--internal", name)  # its own, reaching nothing: `none` joins no other
    run("docker", "run", "--detach", "--name", name, "--network", name, "--entrypoint", "sleep", TAG, "infinity")
    yield name
    subprocess.run(["docker", "rm", "--force", name], capture_output=True, check=False)  # noqa: S607
    subprocess.run(["docker", "network", "rm", name], capture_output=True, check=False)  # noqa: S607


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    seed.mkdir()
    run("git", "init", "-q", "-b", "develop", cwd=seed)
    (seed / "Package.swift").write_text("// swift-tools-version:5.9\n")
    run("git", "add", "Package.swift", cwd=seed)
    run("git", "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "init", cwd=seed)
    run("git", "branch", BRANCH, cwd=seed)
    bare = tmp_path / "origin.git"
    run("git", "clone", "-q", "--bare", str(seed), str(bare))
    return bare


@pytest.fixture
def run_key(tmp_path: Path) -> Path:
    key = tmp_path / "secrets" / "build-host-run"
    key.parent.mkdir()
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key))
    return key


def workspace(tmp_path: Path, origin: Path, run_key: Path, proxy: str, **over: Any) -> BuildHostWorkspace:
    fields: dict[str, Any] = {
        "volume": tmp_path / "volume",
        "remote": Remote.local(origin),
        "image": TAG,
        "proxy": proxy,
        "read_only": False,
        "run_key": run_key,
        "limits": Limits(cpus="1", memory="1g", pids=256),
    }
    return BuildHostWorkspace(DockerCli(), **(fields | over))


def execute(sandbox: Any, command: str) -> tuple[int, str]:
    result = asyncio.run(sandbox.execute(command, timeout=30))
    return result.exit_code, result.stdout + result.stderr


def allow() -> None:
    """The policy's decision: here, allowed."""


@pytest.fixture
def space(tmp_path: Path, origin: Path, run_key: Path, proxy: str) -> Iterator[BuildHostWorkspace]:
    made = workspace(tmp_path, origin, run_key, proxy)
    yield made
    made.discard()


def test_a_run_works_commits_and_pushes_on_its_own_host(space: BuildHostWorkspace, origin: Path) -> None:
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    prepared = space.prepare({"id": "N05-ios"}, run_id, BRANCH, "develop")
    code, out = execute(prepared.sandbox, "id -un; pwd; cat Package.swift")
    assert code == 0 and out.splitlines()[1:] == [prepared.sandbox.working_dir, "// swift-tools-version:5.9"]
    asyncio.run(prepared.sandbox.write_file("Sources/App/main.swift", b"print(1)\n"))
    code, out = execute(prepared.sandbox, "git status --porcelain; echo $https_proxy")
    assert (code, out) == (0, "?? Sources/\nhttp://egress-proxy:3128\n")  # its git copy, read-only, and the proxy
    space.commit(["Sources/App/main.swift"], "feat(ios): main", check=allow)
    code, out = execute(prepared.sandbox, "git status --porcelain; git log -1 --format=%s")
    assert (code, out) == (0, "feat(ios): main\n")  # the host's git copy has the commit
    pushed = space.push()
    shown = run("git", f"--git-dir={origin}", "show", "--name-only", "--format=", pushed.to)
    assert shown == "Sources/App/main.swift"


def test_the_host_runs_with_only_its_capabilities_and_no_listening_sshd(space: BuildHostWorkspace) -> None:
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    prepared = space.prepare({"id": "N05-ios"}, run_id, BRANCH, "develop")
    name = f"sdlc-run-{run_id}"
    shown = run("docker", "inspect", "--format", "{{.HostConfig.CapDrop}} {{.HostConfig.SecurityOpt}}", name)
    assert "ALL" in shown and "no-new-privileges" in shown
    _, out = execute(prepared.sandbox, "ps -eo user=,args= | grep -c '[s]shd -D' || true; sudo -n true; echo $?")
    assert out.split()[0] == "0" and out.split()[-1] != "0"  # nothing listens; the run user has no sudo


def test_two_runs_never_share_a_host_and_a_pause_keeps_the_work(
    tmp_path: Path, origin: Path, run_key: Path, proxy: str
) -> None:
    one, two = (workspace(tmp_path / n, origin, run_key, proxy) for n in ("a", "b"))
    try:
        a, b = (f"run-{uuid.uuid4().hex[:8]}" for _ in range(2))
        first = one.prepare({"id": "N05-ios"}, a, BRANCH, "develop")
        second = two.prepare({"id": "N05-ios"}, b, BRANCH, "develop")
        execute(first.sandbox, "echo mine > wip.txt")
        mine = first.sandbox.target.user
        assert mine != second.sandbox.target.user
        assert execute(second.sandbox, f"id -u {mine}")[0] != 0  # no user of the other run on this host
        assert execute(second.sandbox, "cat wip.txt")[0] != 0
        one.stop()
        assert (first.worktree / "wip.txt").read_text() == "mine\n"  # copied back at the pause
        again = workspace(tmp_path / "a", origin, run_key, proxy)
        resumed = again.prepare({"id": "N05-ios"}, a, BRANCH, "develop")
        assert execute(resumed.sandbox, "cat wip.txt") == (0, "mine\n")
        again.discard()
    finally:
        one.discard()
        two.discard()


def test_the_run_users_process_limit_leaves_room_and_its_processes_stop(space: BuildHostWorkspace) -> None:
    """Under the per-run host's own capabilities: the user's limit is 64 below the host's (here 256), and the helper's
    kill, as root through docker exec, stops what the user left running."""
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    prepared = space.prepare({"id": "N05-ios"}, run_id, BRANCH, "develop")
    assert execute(prepared.sandbox, "ulimit -u") == (0, "192\n")
    # the sandbox sends `cd <work> && <command>`: the shell's own output goes first, so only `sleep` is left behind
    execute(prepared.sandbox, "exec >/dev/null 2>&1 </dev/null; setsid sleep 300 &")
    assert execute(prepared.sandbox, "pgrep -c -u $(id -un) -x sleep")[1].strip() == "1"
    space.stop_processes()
    assert execute(prepared.sandbox, "pgrep -c -u $(id -un) -x sleep")[1].strip() == "0"
