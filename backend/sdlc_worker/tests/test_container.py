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
    run_args,
)


@dataclass
class FakeDocker:
    """Records every call; `fail` maps a subcommand to the exit code it returns."""

    calls: list[tuple[str, ...]] = field(default_factory=list)
    fail: dict[str, int] = field(default_factory=dict)

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        code = self.fail.get(args[0], 0)
        if code and check:
            raise DockerError(f"docker {args[0]} failed")
        return subprocess.CompletedProcess(list(args), code, "", "")

    def subcommands(self) -> list[str]:
        return [" ".join(c[:2]) if c[0] in {"network"} else c[0] for c in self.calls]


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
    }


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


def test_start_creates_an_internal_network_and_connects_the_proxy_before_the_container(tmp_path: Path) -> None:
    docker = FakeDocker()
    RunContainer(docker, spec(tmp_path)).start()
    assert docker.calls[0] == ("network", "create", "--internal", "--label", "sdlc.run=RUN-1", "sdlc-net-RUN-1")
    assert docker.calls[1] == ("network", "connect", "--alias", "egress-proxy", "sdlc-net-RUN-1", "egress-proxy")
    assert docker.calls[2][0] == "run" and len(docker.calls) == 3


def test_a_failed_start_removes_what_it_made_and_raises(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"run": 125})
    with pytest.raises(DockerError):
        RunContainer(docker, spec(tmp_path)).start()
    assert docker.calls[-3:] == [
        ("rm", "-f", "sdlc-run-RUN-1"),
        ("network", "disconnect", "-f", "sdlc-net-RUN-1", "egress-proxy"),
        ("network", "rm", "sdlc-net-RUN-1"),
    ]


def test_stop_processes_kills_the_run_users_processes(tmp_path: Path) -> None:
    docker = FakeDocker()
    RunContainer(docker, spec(tmp_path)).stop_processes()
    assert docker.calls == [("exec", "--user", RUN_USER, "sdlc-run-RUN-1", "kill", "-KILL", "-1")]


def test_stop_processes_restarts_the_container_when_exec_cannot_start(tmp_path: Path) -> None:
    """A full process table refuses `docker exec` itself (M01 S-06): the worker restarts the container instead."""
    docker = FakeDocker(fail={"exec": 126})
    RunContainer(docker, spec(tmp_path)).stop_processes()
    assert docker.calls[-1] == ("restart", "--time", "0", "sdlc-run-RUN-1")


def test_kill_ending_with_its_own_signal_is_no_failure(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"exec": 137})
    RunContainer(docker, spec(tmp_path)).stop_processes()
    assert [c[0] for c in docker.calls] == ["exec"]


def test_frozen_pauses_the_container_and_unpauses_it_even_when_the_write_fails(tmp_path: Path) -> None:
    docker = FakeDocker()
    container = RunContainer(docker, spec(tmp_path))
    with pytest.raises(RuntimeError, match="boom"), container.frozen() as held:
        assert docker.calls == [("pause", "sdlc-run-RUN-1")]
        assert held.held  # the git boundary's writes need this handle (SDD §6.6)
        raise RuntimeError("boom")
    assert docker.calls == [("pause", "sdlc-run-RUN-1"), ("unpause", "sdlc-run-RUN-1")]
    assert not held.held


def test_a_container_that_cannot_be_paused_refuses_the_write(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"pause": 1})
    container = RunContainer(docker, spec(tmp_path))
    ran = False
    with pytest.raises(DockerError), container.frozen():
        ran = True
    assert not ran


def test_remove_takes_away_the_container_and_its_network_even_when_a_step_fails(tmp_path: Path) -> None:
    docker = FakeDocker(fail={"rm": 1})
    RunContainer(docker, spec(tmp_path)).remove()
    assert docker.calls == [
        ("rm", "-f", "sdlc-run-RUN-1"),
        ("network", "disconnect", "-f", "sdlc-net-RUN-1", "egress-proxy"),
        ("network", "rm", "sdlc-net-RUN-1"),
    ]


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
