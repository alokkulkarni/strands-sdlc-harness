"""The run container (SDD §6.5, REQ-RUN-004): the `docker` calls the worker makes, against a fake Docker client, so CI
checks every hardening flag without a daemon. `test_container_docker.py` runs the same container on a real daemon
(marked `docker`, local only, ported from M01 S-06)."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from sdlc_worker.container import (
    GIT_MOUNT,
    RUN_USER,
    WORKSPACE,
    DockerCli,
    DockerError,
    Limits,
    RunContainer,
    RunSpec,
    Toolchain,
    run_args,
    toolchain_of,
)


def key(args: Sequence[str]) -> str:
    return " ".join(args[:2]) if args[0] == "network" else args[0]


OUT = {"network create": "net-id\n", "run": "ctr-id\n", "top": "PID\n4242\n", "ps": ""}
"""What the fake answers by default: the IDs Docker prints, and `top` showing only the container's own `sleep`."""


@dataclass
class FakeDocker:
    """Records every call; `fail` maps a subcommand to the exit code it returns, `out` to what it prints."""

    calls: list[tuple[str, ...]] = field(default_factory=list)
    fail: dict[str, int] = field(default_factory=dict)
    out: dict[str, str] = field(default_factory=dict)
    binary: str = "/usr/local/bin/docker"

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        code = self.fail.get(key(args), 0)
        if code and check:
            raise DockerError(f"docker {key(args)} failed")
        return subprocess.CompletedProcess(list(args), code, "" if code else (OUT | self.out).get(key(args), ""), "")


def spec(tmp_path: Path, **changes: object) -> RunSpec:
    (tmp_path / "worktree").mkdir(exist_ok=True)
    (tmp_path / "run.git").mkdir(exist_ok=True)
    base: dict[str, object] = {
        "run_id": "RUN-1",
        "image": "sdlc-runner:test",
        "worktree": tmp_path / "worktree",
        "git_dir": tmp_path / "run.git",
        "read_only": False,
        "proxy": "egress-proxy",
    }
    return RunSpec(**(base | changes))  # type: ignore[arg-type]


def flag(args: Sequence[str], name: str) -> list[str]:
    return [args[i + 1] for i, a in enumerate(args) if a == name]


def test_the_default_limits_are_the_owners() -> None:
    limits = Limits()
    assert (limits.cpus, limits.memory, limits.pids, limits.tmpfs, limits.wall_seconds) == ("2", "4g", 2048, "1g", 7200)


def test_the_container_runs_non_root_without_capabilities_on_a_read_only_root(tmp_path: Path) -> None:
    args = run_args(spec(tmp_path))
    assert flag(args, "--user") == [RUN_USER] and not RUN_USER.startswith("0")
    assert flag(args, "--cap-drop") == ["ALL"]
    assert flag(args, "--security-opt") == ["no-new-privileges"]
    assert "--read-only" in args and "--privileged" not in args
    assert flag(args, "--tmpfs") == ["/tmp:rw,exec,nosuid,size=1g,mode=1777"]  # noqa: S108 - the container's own tmpfs


def test_every_limit_is_set(tmp_path: Path) -> None:
    args = run_args(spec(tmp_path, limits=Limits(cpus="1", memory="512m", pids=64, tmpfs="64m", wall_seconds=60)))
    assert flag(args, "--cpus") == ["1"]
    assert flag(args, "--memory") == ["512m"] and flag(args, "--memory-swap") == ["512m"]
    assert flag(args, "--pids-limit") == ["64"]
    assert flag(args, "--tmpfs") == ["/tmp:rw,exec,nosuid,size=64m,mode=1777"]  # noqa: S108 - the container's own tmpfs


def test_only_the_worktree_and_the_read_only_git_directory_are_mounted(tmp_path: Path) -> None:
    s = spec(tmp_path)
    args = run_args(s)
    assert flag(args, "--mount") == [
        f"type=bind,source={s.worktree.resolve()},target={WORKSPACE}",
        f"type=bind,source={s.git_dir.resolve()},target={GIT_MOUNT},readonly",
    ]
    assert "-v" not in args and "--volume" not in args
    assert not [a for a in args if "docker.sock" in a]
    assert flag(args, "--workdir") == [WORKSPACE]


def test_a_read_only_agent_gets_a_read_only_worktree(tmp_path: Path) -> None:
    args = run_args(spec(tmp_path, read_only=True))
    assert f"type=bind,source={(tmp_path / 'worktree').resolve()},target={WORKSPACE},readonly" in flag(args, "--mount")


def test_the_environment_names_the_proxy_and_git_and_carries_no_credential(tmp_path: Path) -> None:
    env = dict(e.split("=", 1) for e in flag(run_args(spec(tmp_path)), "--env"))
    proxy = "http://egress-proxy:3128"
    assert env == {
        "HOME": "/tmp",  # noqa: S108 - the container's own tmpfs
        "http_proxy": proxy,
        "https_proxy": proxy,
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "GIT_DIR": GIT_MOUNT,
        "GIT_WORK_TREE": WORKSPACE,
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": "*",
        "JAVA_HOME": "/opt/java/temurin-21",
        "PATH": "/opt/java/temurin-21/bin:/opt/maven/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    }


# D-71: a repository's JDK and build tool on the container's JAVA_HOME and PATH; Temurin 21 with Maven by default
def test_a_repositorys_toolchain_is_the_containers_java_home_and_path(tmp_path: Path) -> None:
    env = dict(e.split("=", 1) for e in flag(run_args(spec(tmp_path, toolchain=Toolchain(17, "gradle"))), "--env"))
    assert env["JAVA_HOME"] == "/opt/java/temurin-17"
    assert env["PATH"].split(":")[:2] == ["/opt/java/temurin-17/bin", "/opt/gradle/bin"]
    assert "/opt/maven/bin" not in env["PATH"]


@pytest.mark.parametrize(
    ("repo", "expected"),
    [
        ({"name": "app", "stacks": ["java"]}, Toolchain(21, "maven")),
        ({"name": "app", "stacks": ["java"], "toolchains": {"java": {"version": 25}}}, Toolchain(25, "maven")),
        (
            {"name": "app", "stacks": ["kotlin"], "toolchains": {"java": {"version": 17, "build": "gradle"}}},
            Toolchain(17, "gradle"),
        ),
        ({"name": "web", "stacks": ["react"]}, Toolchain(21, "maven")),
        # the schema reads 21.0 as 21, as Ajv does (the project's convention)
        ({"name": "app", "stacks": ["java"], "toolchains": {"java": {"version": 21.0}}}, Toolchain(21, "maven")),
    ],
)
def test_the_toolchain_is_the_repositorys_else_the_images_default(repo: dict[str, object], expected: Toolchain) -> None:
    assert toolchain_of(repo) == expected


@pytest.mark.parametrize(("java", "build"), [(11, "maven"), (21, "ant"), (True, "maven")])
def test_a_toolchain_the_image_does_not_carry_is_refused(java: object, build: str) -> None:
    with pytest.raises(DockerError, match="toolchain"):
        Toolchain(java, build)  # type: ignore[arg-type]


def test_the_run_is_on_its_own_network_and_labelled(tmp_path: Path) -> None:
    args = run_args(spec(tmp_path))
    assert flag(args, "--network") == ["sdlc-net-RUN-1"]
    assert flag(args, "--name") == ["sdlc-run-RUN-1"]
    assert flag(args, "--label") == ["sdlc.run=RUN-1"]
    assert args[-3:] == ["sdlc-runner:test", "sleep", "infinity"]


@pytest.mark.parametrize("bad", ["a,b", "a=b"], ids=["comma", "equals"])
def test_a_mount_path_the_mount_syntax_cannot_carry_is_refused(tmp_path: Path, bad: str) -> None:
    odd = tmp_path / bad
    odd.mkdir()
    with pytest.raises(DockerError, match="cannot be mounted"):
        run_args(spec(tmp_path, worktree=odd))


def test_a_git_directory_inside_the_worktree_is_refused(tmp_path: Path) -> None:
    inner = tmp_path / "worktree" / ".git"
    inner.mkdir(parents=True)
    with pytest.raises(DockerError, match="outside the worktree"):
        run_args(spec(tmp_path, git_dir=inner))


@pytest.mark.parametrize("bad", ["", "../x", "RUN 1", "-x"], ids=["empty", "dots", "space", "dash"])
def test_a_run_id_that_is_no_docker_name_is_refused(tmp_path: Path, bad: str) -> None:
    with pytest.raises(DockerError, match="run id"):
        run_args(spec(tmp_path, run_id=bad))


ISOLATED = "com.docker.network.bridge.gateway_mode_ipv4=isolated"


def test_start_creates_an_isolated_internal_network_and_connects_the_proxy_before_the_container(tmp_path: Path) -> None:
    """Isolated: the bridge gets no address on the host side, so the container cannot reach the host through it (an
    internal network alone leaves the gateway reachable; security review, 2026-12-23)."""
    docker = FakeDocker()
    container = RunContainer(docker, spec(tmp_path))
    container.start()
    assert docker.calls[0] == (
        "network", "create", "--internal", "--opt", ISOLATED, "--label", "sdlc.run=RUN-1", "sdlc-net-RUN-1",
    )  # fmt: skip
    assert docker.calls[1] == ("network", "inspect", "--format", "{{range .IPAM.Config}}{{.Gateway}} {{end}}", "net-id")
    assert docker.calls[2] == ("network", "connect", "--alias", "egress-proxy", "net-id", "egress-proxy")
    assert docker.calls[3][0] == "run" and f"sdlc.instance={container.instance}" in docker.calls[3]
    assert len(docker.calls) == 4


@pytest.mark.parametrize("shown", ["172.20.0.1", "fd00::1"], ids=["ipv4", "ipv6"])
def test_a_network_that_kept_a_gateway_is_refused_and_removed(tmp_path: Path, shown: str) -> None:
    """An engine that ignores the isolated option (before Docker 28) leaves the gateway: the start fails closed."""
    docker = FakeDocker(out={"network inspect": f"{shown}\n"})
    with pytest.raises(DockerError, match="gateway"):
        RunContainer(docker, spec(tmp_path)).start()
    assert docker.calls[-1] == ("network", "rm", "net-id")
    assert "run" not in [key(c) for c in docker.calls]


def test_a_failed_network_create_undoes_nothing_it_did_not_make(tmp_path: Path) -> None:
    """A name taken by another run is not this run's to remove (security review, 2026-12-23)."""
    docker = FakeDocker(fail={"network create": 1})
    with pytest.raises(DockerError):
        RunContainer(docker, spec(tmp_path)).start()
    assert [key(c) for c in docker.calls] == ["network create"]


def test_a_failed_connect_removes_only_the_network_it_made(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"network connect": 1})
    with pytest.raises(DockerError):
        RunContainer(docker, spec(tmp_path)).start()
    assert docker.calls[-1] == ("network", "rm", "net-id")
    assert [key(c) for c in docker.calls] == ["network create", "network inspect", "network connect", "network rm"]


def test_a_failed_run_removes_only_its_own_container_by_its_instance_label(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"run": 125}, out={"ps": "made-by-this-call\n"})
    container = RunContainer(docker, spec(tmp_path))
    with pytest.raises(DockerError):
        container.start()
    assert docker.calls[4:] == [
        ("ps", "--all", "--quiet", "--filter", f"label=sdlc.instance={container.instance}"),
        ("rm", "--force", "made-by-this-call"),
        ("network", "disconnect", "--force", "net-id", "egress-proxy"),
        ("network", "rm", "net-id"),
    ]


def test_each_container_gets_an_instance_label_of_its_own(tmp_path: Path) -> None:
    a, b = RunContainer(FakeDocker(), spec(tmp_path)), RunContainer(FakeDocker(), spec(tmp_path))
    assert a.instance != b.instance and len(a.instance) >= 16


def test_stop_processes_restarts_the_container(tmp_path: Path) -> None:
    """A restart replaces every process, PID 1 included, which runs as the run user and so could be taken over by a
    tool process: no check from inside the sandbox, nor a process count, proves the processes are gone (security
    review, 2026-12-23). The worktree is a bind mount and survives; the tmpfs does not (SDD §6.5)."""
    docker = FakeDocker()
    RunContainer(docker, spec(tmp_path)).stop_processes()
    assert docker.calls == [("restart", "--time", "0", "sdlc-run-RUN-1")]


def test_a_restart_that_fails_raises(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"restart": 1})
    with pytest.raises(DockerError):
        RunContainer(docker, spec(tmp_path)).stop_processes()


def test_frozen_pauses_the_container_and_unpauses_it_even_when_the_write_fails(tmp_path: Path) -> None:
    docker = FakeDocker()
    container = RunContainer(docker, spec(tmp_path))
    with pytest.raises(RuntimeError, match="boom"), container.frozen() as held:
        assert docker.calls == [("pause", "sdlc-run-RUN-1")]
        assert held.held  # the git boundary's writes need this handle (SDD §6.6)
        raise RuntimeError("boom")
    assert docker.calls == [("pause", "sdlc-run-RUN-1"), ("unpause", "sdlc-run-RUN-1")]
    assert not held.held


def test_a_stop_of_processes_waits_for_a_freeze_to_end(tmp_path: Path) -> None:
    """Security review 2026-12-29: a restart unpauses the container, so one inside a worker's freeze would let the
    sandbox change files between the policy's check and the git write. It waits for the freeze to end."""
    import threading

    docker = FakeDocker()
    container = RunContainer(docker, spec(tmp_path))
    stopper = threading.Thread(target=container.stop_processes)
    with container.frozen():
        stopper.start()
        stopper.join(0.3)
        assert stopper.is_alive()  # still waiting: the freeze holds
        assert ("restart", "--time", "0", "sdlc-run-RUN-1") not in docker.calls
    stopper.join(5)
    assert [c[0] for c in docker.calls] == ["pause", "unpause", "restart"]


def test_a_container_that_cannot_be_paused_refuses_the_write(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"pause": 1})
    container = RunContainer(docker, spec(tmp_path))
    ran = False
    with pytest.raises(DockerError), container.frozen():
        ran = True
    assert not ran


def test_remove_after_a_start_takes_away_what_the_start_made_even_when_a_step_fails(tmp_path: Path) -> None:
    docker = FakeDocker()
    container = RunContainer(docker, spec(tmp_path))
    container.start()
    docker.fail = {"rm": 1}
    container.remove()
    assert docker.calls[4:] == [
        ("rm", "--force", "ctr-id"),
        ("network", "disconnect", "--force", "net-id", "egress-proxy"),
        ("network", "rm", "net-id"),
        ("ps", "--all", "--quiet", "--filter", f"label=sdlc.instance={container.instance}"),
    ]


def test_remove_of_an_instance_that_never_started_removes_nothing(tmp_path: Path) -> None:
    """remove() deletes only what this instance made (security review, 2026-12-23)."""
    docker = FakeDocker()
    RunContainer(docker, spec(tmp_path)).remove()
    assert docker.calls == []


def test_remove_after_a_failed_network_create_removes_nothing(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"network create": 1})
    container = RunContainer(docker, spec(tmp_path))
    with pytest.raises(DockerError):
        container.start()
    container.remove()
    assert [key(c) for c in docker.calls] == ["network create"]


@dataclass
class Removing(FakeDocker):
    """A daemon whose `rm` removes the container from what `ps` lists, unless `stays`."""

    stays: bool = False

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = super().__call__(*args, check=check)
        if args[0] == "rm" and not self.stays:
            self.out["ps"] = ""
        return done


def test_recover_after_a_worker_restart_finds_the_run_by_its_run_label(tmp_path: Path) -> None:
    """The explicit recovery of a run the worker lost track of: found by the run's label, never by name; then listed
    again, so a container that did not go is never taken as gone."""
    docker = Removing(out={"ps": "old-ctr\n", "network ls": "old-net\n"})
    RunContainer.recover(docker, spec(tmp_path))
    assert docker.calls == [
        ("ps", "--all", "--quiet", "--filter", "label=sdlc.run=RUN-1"),
        ("rm", "--force", "old-ctr"),
        ("network", "ls", "--quiet", "--filter", "label=sdlc.run=RUN-1"),
        ("network", "disconnect", "--force", "old-net", "egress-proxy"),
        ("network", "rm", "old-net"),
        ("ps", "--all", "--quiet", "--filter", "label=sdlc.run=RUN-1"),
    ]


def test_a_container_that_recover_cannot_remove_fails_it(tmp_path: Path) -> None:
    """Security review of 0ca6036: recover's removals do not check, so it lists again; one still there could write the
    worktree while the worker works on it (fail closed)."""
    with pytest.raises(DockerError, match="still there"):
        RunContainer.recover(Removing(out={"ps": "old-ctr\n"}, stays=True), spec(tmp_path))


@pytest.mark.parametrize("docker", [Removing(stays=True), Removing(fail={"ps": 1})])
def test_a_container_that_remove_cannot_take_away_or_cannot_list_fails_it(tmp_path: Path, docker: Removing) -> None:
    """Security review 2026-12-29: remove's steps do not check, so it lists again by the instance's label, as recover
    does; one still there, or a list that fails, is never taken as gone (fail closed)."""
    container = RunContainer(docker, spec(tmp_path))
    container.start()
    docker.out["ps"] = "ctr-id\n"
    with pytest.raises(DockerError, match="still there"):
        container.remove()


def test_the_wall_time_runs_from_the_start(tmp_path: Path) -> None:
    now = [100.0]
    container = RunContainer(FakeDocker(), spec(tmp_path, limits=Limits(wall_seconds=60)), clock=lambda: now[0])
    assert not container.expired()  # not started: nothing to stop
    container.start()
    now[0] = 159.0
    assert not container.expired()
    now[0] = 160.0
    assert container.expired()


def test_the_docker_cli_passes_arguments_as_a_list_and_fails_closed(tmp_path: Path) -> None:
    fake = tmp_path / "docker"
    fake.write_text('#!/bin/sh\nprintf "%s|" "$@"\n[ "$1" = ok ] || { echo nope >&2; exit 3; }\n')
    fake.chmod(0o755)
    docker = DockerCli(binary=str(fake))
    assert docker("ok", "a b", "$(x)").stdout == "ok|a b|$(x)|"  # no shell: each argument stays whole
    assert docker("bad", check=False).returncode == 3
    with pytest.raises(DockerError, match=r"docker bad failed \(3\): nope"):
        docker("bad")


def test_a_docker_call_that_times_out_fails_closed(tmp_path: Path) -> None:
    """A hung daemon must not skip the cleanup or the restart behind it (security review, 2026-12-23)."""
    slow = tmp_path / "docker"
    slow.write_text("#!/bin/sh\nsleep 5\n")
    slow.chmod(0o755)
    docker = DockerCli(binary=str(slow), timeout=0.3)
    assert docker("ps", check=False).returncode == 124
    with pytest.raises(DockerError, match="timed out"):
        docker("ps")


def test_a_missing_docker_binary_fails_closed(tmp_path: Path) -> None:
    docker = DockerCli(binary=str(tmp_path / "no-docker"))
    assert docker("ps", check=False).returncode == 127
    with pytest.raises(DockerError, match="cannot run"):
        docker("ps")
