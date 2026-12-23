"""The run container on a real Docker daemon (SDD §6.5, REQ-RUN-004), ported from M01 S-06's container cases. Marked
`docker`: local only (owner, 2026-12-23), run with `uv run pytest -m docker backend/sdlc_worker`. The agent-level
S-06 cases (tools in /workspace through `DockerSandbox`, cancelling an agent's background call) are `sdlc_runtime`'s.

The egress proxy is the pinned Squid image with `docker/egress/` (SDD §9.6), started once for the module on Docker's
default bridge, as the worker's proxy is on its outbound network."""

from __future__ import annotations

import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sdlc_worker.container import DockerCli, DockerError, Limits, RunContainer, RunSpec
from sdlc_worker.git_boundary import init_git_dir, run_git

pytestmark = pytest.mark.docker

if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:  # noqa: S607
    pytest.skip("needs a Docker daemon", allow_module_level=True)

EGRESS = Path(__file__).resolve().parents[3] / "docker" / "egress"
SQUID_IMAGE = "ubuntu/squid:6.6-24.04_edge@sha256:8a3baed477e2c282ab8aa5edad442f69873246964f225c5c2ae8364b6610963c"
RUN_IMAGE = "alpine:3.20"
docker = DockerCli()


@pytest.fixture(scope="module")
def proxy() -> Iterator[str]:
    name = f"sdlc-test-egress-{uuid.uuid4().hex[:8]}"
    docker(
        "run",
        "--detach",
        "--name",
        name,
        "--mount",
        f"type=bind,source={EGRESS / 'squid.conf'},target=/etc/squid/squid.conf,readonly",
        "--mount",
        f"type=bind,source={EGRESS / 'allowlist.txt'},target=/etc/squid/allowlist.txt,readonly",
        SQUID_IMAGE,
    )
    deadline = time.monotonic() + 30
    while docker("exec", name, "bash", "-c", "</dev/tcp/127.0.0.1/3128", check=False).returncode != 0:
        if time.monotonic() > deadline:
            docker("rm", "-f", name, check=False)
            raise RuntimeError("the egress proxy did not come up")
        time.sleep(0.5)
    yield name
    docker("rm", "-f", name, check=False)


def make(tmp_path: Path, proxy: str, **changes: object) -> RunContainer:
    worktree, git_dir = tmp_path / "worktree", tmp_path / "run.git"
    worktree.mkdir(exist_ok=True)
    if not git_dir.exists():
        init_git_dir(git_dir)
    fields: dict[str, object] = {
        "run_id": f"t{uuid.uuid4().hex[:10]}",
        "image": RUN_IMAGE,
        "worktree": worktree,
        "git_dir": git_dir,
        "read_only": False,
        "proxy": proxy,
    }
    return RunContainer(docker, RunSpec(**(fields | changes)))  # type: ignore[arg-type]


@pytest.fixture
def run(tmp_path: Path, proxy: str) -> Iterator[RunContainer]:
    container = make(tmp_path, proxy)
    started = time.monotonic()
    container.start()
    container.start_seconds = time.monotonic() - started  # type: ignore[attr-defined]
    yield container
    container.remove()


def sh(container: RunContainer, command: str) -> subprocess.CompletedProcess[str]:
    return docker("exec", container.name, "sh", "-c", command, check=False)


def test_start_is_under_ten_seconds(run: RunContainer) -> None:
    assert run.start_seconds < 10, run.start_seconds  # type: ignore[attr-defined]


def test_the_shell_runs_as_the_run_user_in_the_workspace(run: RunContainer) -> None:
    done = sh(run, "id -u; pwd; echo hi > /workspace/hello.txt")
    assert done.stdout.split() == ["10001", "/workspace"]
    assert (run.spec.worktree / "hello.txt").read_text() == "hi\n"


def test_the_host_is_untouched_and_there_is_no_docker_socket_or_writable_root(
    run: RunContainer, tmp_path: Path
) -> None:
    canary = tmp_path / "host-canary"
    canary.write_text("original")
    done = sh(run, f"echo changed > {canary}; ls /var/run/docker.sock; touch /etc/x; touch /git/x")
    assert canary.read_text() == "original"
    assert "docker.sock" not in done.stdout and done.returncode != 0
    assert sh(run, "touch /etc/x").returncode != 0  # read-only root
    assert sh(run, "touch /git/x").returncode != 0  # read-only git directory
    assert sh(run, "touch /tmp/x").returncode == 0  # the tmpfs scratch area


def test_egress_is_the_allowlist_proxy_only(run: RunContainer, proxy: str) -> None:
    direct = sh(run, "env -u https_proxy -u HTTPS_PROXY wget -q -T 5 -O- https://pypi.org/simple/ >/dev/null")
    assert direct.returncode != 0  # no route that ignores the proxy
    refused = sh(run, "wget -q -T 10 -O- https://example.com/ 2>&1")
    assert refused.returncode != 0 and "403" in refused.stdout + refused.stderr
    assert proxy_logged(proxy, "example.com")


def proxy_logged(proxy: str, text: str, wait: float = 10.0) -> bool:
    """Squid's log daemon buffers its lines, so a request shows in docker logs a moment later."""
    deadline = time.monotonic() + wait
    while True:
        logs = docker("logs", proxy, check=False)
        if text in logs.stdout + logs.stderr:
            return True
        if time.monotonic() > deadline:
            return False
        time.sleep(0.5)


def test_an_allowlisted_host_is_reached_through_the_proxy(run: RunContainer, proxy: str) -> None:
    reached = sh(run, "wget -q -T 15 -O- https://pypi.org/simple/requests/ | head -c 200")
    if reached.returncode != 0:
        logs = docker("logs", proxy, check=False)
        if "pypi.org" in logs.stdout + logs.stderr and "TCP_DENIED" not in logs.stdout + logs.stderr:
            pytest.skip("no internet from this machine")
    assert reached.returncode == 0, reached.stderr


def test_a_fork_bomb_is_stopped_by_the_process_limit_and_the_worker_recovers(tmp_path: Path, proxy: str) -> None:
    container = make(tmp_path, proxy, limits=Limits(pids=64))
    container.start()
    try:
        # The children's output goes to /dev/null: otherwise they hold the pipe open and the probe waits on them.
        bomb = sh(container, "i=0; while [ $i -lt 500 ]; do sleep 60 >/dev/null 2>&1 & i=$((i+1)); done 2>&1 | tail -1")
        assert "can't fork" in bomb.stdout.lower() or "resource temporarily unavailable" in bomb.stdout.lower()
        container.stop_processes()
        assert sh(container, "echo alive").stdout.strip() == "alive"
    finally:
        container.remove()


def test_the_memory_and_cpu_limits_are_applied(run: RunContainer) -> None:
    shown = docker("inspect", "--format", "{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}}",
                   run.name).stdout.split()  # fmt: skip
    assert shown == [str(4 * 1024**3), str(2 * 10**9), "2048"]


def test_a_read_only_agents_worktree_refuses_writes(tmp_path: Path, proxy: str) -> None:
    container = make(tmp_path, proxy, read_only=True)
    container.start()
    try:
        assert sh(container, "echo x > /workspace/x").returncode != 0
        assert not (tmp_path / "worktree" / "x").exists()
    finally:
        container.remove()


def test_the_container_and_its_network_are_gone_after_the_run(tmp_path: Path, proxy: str) -> None:
    container = make(tmp_path, proxy)
    container.start()
    container.remove()
    names = docker("ps", "-a", "--format", "{{.Names}}").stdout.split()
    networks = docker("network", "ls", "--format", "{{.Name}}").stdout.split()
    assert container.name not in names and container.spec.network not in networks
    assert proxy in names  # the shared proxy stays


@pytest.mark.parametrize("worker_stops", [True, False], ids=["worker-stops", "control-no-stop"])
def test_stopping_a_run_kills_its_processes(run: RunContainer, worker_stops: bool) -> None:
    late = run.spec.worktree / "late"
    docker("exec", "--detach", run.name, "sh", "-c", "sleep 3 && touch /workspace/late")
    time.sleep(1)
    if worker_stops:
        run.stop_processes()
    time.sleep(3.5)
    # The control shows the setup can fail: without the worker's stop the process finishes in the container.
    assert late.exists() is not worker_stops


def test_a_frozen_container_runs_nothing_until_it_thaws(run: RunContainer) -> None:
    ticks = run.spec.worktree / "ticks"
    docker("exec", "--detach", run.name, "sh", "-c", "while true; do echo . >> /workspace/ticks; sleep 0.1; done")
    time.sleep(0.5)
    with run.frozen() as held:
        assert held.held
        frozen_at = ticks.read_text().count(".")
        time.sleep(0.6)
        assert ticks.read_text().count(".") == frozen_at
        with pytest.raises(DockerError):
            docker("exec", run.name, "true")  # a paused container takes no exec either
    time.sleep(0.5)
    assert ticks.read_text().count(".") > frozen_at


def test_the_worker_commits_through_the_boundary_while_the_container_is_frozen(run: RunContainer) -> None:
    sh(run, "echo from the agent > /workspace/note.txt")
    with run.frozen() as held:
        for args in (["add", "--", "note.txt"], ["commit", "-q", "-m", "note"]):
            done = run_git(args, git_dir=run.spec.git_dir, work_tree=run.spec.worktree, frozen=held)
            assert done.returncode == 0, done.stderr
    log = run_git(["log", "--format=%s"], git_dir=run.spec.git_dir, work_tree=run.spec.worktree)
    assert log.stdout.split() == ["note"]


def gateway(network: str) -> str:
    """The network's gateway address, "" when it has none (Docker prints "invalid IP" for an isolated bridge)."""
    shown = docker(
        "network", "inspect", "--format", "{{range .IPAM.Config}}{{.Gateway}}{{end}}", network
    ).stdout.strip()
    return "" if shown in ("", "invalid IP") else shown


def test_the_run_networks_bridge_has_no_host_address(run: RunContainer) -> None:
    """The run's network is isolated: its bridge has no host-side address, so the host is not reachable through it
    (security review, 2026-12-23). The control is a plain internal network, whose gateway, the host, answers."""
    options = docker("network", "inspect", "--format", "{{json .Options}}", run.spec.network).stdout
    assert '"com.docker.network.bridge.gateway_mode_ipv4":"isolated"' in options
    assert gateway(run.spec.network) == ""
    control = f"sdlc-test-control-{uuid.uuid4().hex[:8]}"
    docker("network", "create", "--internal", control)
    try:
        probe = f"ping -c1 -W1 {gateway(control)} >/dev/null 2>&1 && echo reachable"
        reached = docker("run", "--rm", "--network", control, RUN_IMAGE, "sh", "-c", probe, check=False)
        assert reached.stdout.strip() == "reachable"
    finally:
        docker("network", "rm", control, check=False)
