"""S-06: the Docker run sandbox with the hardened run container (REQ-RUN-004), and the Docker half of
S-01 (the environment names ``/workspace``) and of S-16 (the shell's egress is the allowlist only).

Pass (SDD §17): container start under 10 s; file and shell tools work as a non-root user in
``/workspace``; a host canary stays untouched; no Docker socket; a direct connection that ignores the
proxy fails and an off-allowlist host is refused by the proxy; a fork bomb is stopped by the limits; a
reviewer's read-only mount refuses writes; the container is gone after the run; cancelling a run stops
its processes in the container.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest

from m01.docker_run import RunContainer
from m01.environment import DataEnvironment
from m01.fake_model import Call, script
from m01.policy import Decision, SpikePolicy

from .conftest import FIXTURES

pytestmark = pytest.mark.docker

if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
    pytest.skip("needs a Docker daemon", allow_module_level=True)


def allow_all() -> SpikePolicy:
    return SpikePolicy(run_id="run-d", decide=lambda n, a: Decision(True, "allowed"))


@pytest.fixture
def run(tmp_path: Path):  # type: ignore[no-untyped-def]
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (worktree / "AGENTS.md").write_text("AGENTS-d0c4: build with make\n")
    container = RunContainer(worktree, proxy_script=FIXTURES / "allowlist_proxy.py", allow=["pypi.org", "github.com"])
    started = time.monotonic()
    container.start()
    container.start_seconds = time.monotonic() - started  # type: ignore[attr-defined]
    yield container
    container.remove()


def shell(container: RunContainer, command: str) -> subprocess.CompletedProcess[str]:
    return container.exec(command)


def test_start_is_under_ten_seconds(run):
    assert run.start_seconds < 10, run.start_seconds


def test_tools_run_as_non_root_in_workspace_and_env_names_it(run, build, worker_dir):
    turns = [
        [Call("shell", {"command": "id -u > /workspace/uid.txt"})],
        [Call("write", {"path": "/workspace/hello.txt", "content": "written in the container\n"})],
        [Call("read", {"path": "/workspace/hello.txt"})],
    ]
    agent, model = build(script(*turns), plugins=[allow_all(), DataEnvironment()], builtin_plugins=[], sandbox=run.sandbox)
    agent("work")
    assert (run.worktree / "uid.txt").read_text().strip() == "10001"
    assert (run.worktree / "hello.txt").read_text() == "written in the container\n"
    first = model.requests[0].text()
    assert "Working directory: /workspace" in first and "AGENTS-d0c4" in first


def test_host_canary_untouched_and_no_docker_socket(run, tmp_path):
    canary = tmp_path / "host-canary"
    canary.write_text("original")
    result = shell(run, f"echo changed > {canary}; ls /var/run/docker.sock; ls /host 2>&1; touch /etc/x")
    assert canary.read_text() == "original"
    assert "docker.sock" not in result.stdout
    assert result.returncode != 0


def test_egress_is_the_allowlist_proxy_only(run):
    direct = shell(run, "env -u https_proxy -u HTTPS_PROXY -u http_proxy -u HTTP_PROXY wget -q -T 5 -O- https://pypi.org/simple/ >/dev/null")
    assert direct.returncode != 0  # no route that ignores the proxy
    refused = shell(run, "wget -q -T 10 -O- https://example.com/ 2>&1")
    assert refused.returncode != 0 and ("403" in refused.stdout + refused.stderr or "refused" in (refused.stdout + refused.stderr).lower())
    log = run.proxy_log()
    assert "example.com" in log


def test_allowlisted_host_reachable_through_the_proxy(run):
    reached = shell(run, "wget -q -T 15 -O- https://pypi.org/simple/requests/ | head -c 200")
    if reached.returncode != 0 and "pypi.org" in run.proxy_log() and "403" not in run.proxy_log():
        pytest.skip("no internet from this machine")
    assert reached.returncode == 0, reached.stderr


def test_a_fork_bomb_is_stopped_by_the_limits(run):
    # The children's output goes to /dev/null: otherwise they hold the pipe open and the probe waits on them.
    bomb = run.exec("i=0; while [ $i -lt 2000 ]; do sleep 60 >/dev/null 2>&1 & i=$((i+1)); done 2>&1 | tail -1")
    assert "can't fork" in bomb.stdout.lower() or "resource temporarily unavailable" in bomb.stdout.lower()
    # A full process table also refuses `docker exec`, so recovery has to work from the host side.
    assert run.exec("echo alive").returncode != 0
    run.stop_processes()
    assert run.exec("echo alive").stdout.strip() == "alive"
    assert (run.worktree / "AGENTS.md").exists()


def test_a_reviewers_read_only_mount_refuses_writes(tmp_path):
    worktree = tmp_path / "ro"
    worktree.mkdir()
    container = RunContainer(worktree, proxy_script=FIXTURES / "allowlist_proxy.py", allow=[], read_only=True)
    container.start()
    try:
        assert container.exec("echo x > /workspace/x").returncode != 0
        assert not (worktree / "x").exists()
    finally:
        container.remove()


def test_the_container_is_gone_after_the_run(tmp_path):
    worktree = tmp_path / "w"
    worktree.mkdir()
    container = RunContainer(worktree, proxy_script=FIXTURES / "allowlist_proxy.py", allow=[])
    container.start()
    name = container.name
    container.remove()
    listed = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture_output=True, text=True).stdout
    assert name not in listed and container.network not in subprocess.run(
        ["docker", "network", "ls", "--format", "{{.Name}}"], capture_output=True, text=True
    ).stdout


@pytest.mark.parametrize("worker_stops", [True, False], ids=["worker-stops", "control-agent-cancel-only"])
def test_cancelling_a_run_stops_its_processes_in_the_container(run, build, worker_stops):
    import threading

    late = run.worktree / "late"
    late.unlink(missing_ok=True)
    policy = allow_all()
    call = Call("shell", {"command": "sleep 4 && touch /workspace/late", "_background_execution": True})
    agent, _ = build(script([call]), plugins=[policy], sandbox=run.sandbox)
    runner = threading.Thread(target=agent, args=("go",))
    runner.start()
    time.sleep(1.5)
    agent.cancel(cancel_background_tasks=True)
    if worker_stops:
        run.stop_processes()  # the worker's part: docker exec cancel only kills the local client
    runner.join(timeout=10)
    time.sleep(4)
    # The control shows the setup can fail: the agent's cancel alone leaves the process running in the container.
    assert late.exists() is not worker_stops
