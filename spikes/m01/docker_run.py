"""RunContainer (S-06): the hardened run container for one run, its own internal network, and an
allowlist proxy as the only route out (REQ-RUN-004). A spike-sized stand-in for the worker's container
lifecycle (M07); the runner image and the real proxy are the carried ones (carried/SH-04, SH-08).
"""

from __future__ import annotations

import subprocess
import time
import uuid
from pathlib import Path

from strands.sandbox.docker import DockerSandbox

RUN_IMAGE = "alpine:3.20"
PROXY_IMAGE = "python:3.12-alpine"
RUN_USER = "10001:10001"
# The run container's hardening (REQ-RUN-004), shared by every container a run starts (S-06, S-11).
HARDENED_FLAGS = (
    "--user", RUN_USER, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
    "--read-only", "--tmpfs", "/tmp:rw,size=64m",
    "--pids-limit", "128", "--memory", "512m", "--cpus", "1",
    "-e", "HOME=/tmp",
)  # fmt: skip


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=60)


class RunContainer:
    def __init__(self, worktree: Path, *, proxy_script: Path, allow: list[str], read_only: bool = False) -> None:
        run_id = uuid.uuid4().hex[:8]
        self.worktree = worktree
        self.name = f"m01-run-{run_id}"
        self.proxy = f"m01-proxy-{run_id}"
        self.network = f"m01-net-{run_id}"
        self._proxy_script = proxy_script
        self._allow = allow
        self._read_only = read_only
        self.sandbox = DockerSandbox(self.name, working_dir="/workspace", user=RUN_USER)

    def start(self) -> None:
        docker("network", "create", "--internal", self.network)
        docker(
            "run", "-d", "--name", self.proxy, "--network", "bridge",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only",
            "-e", f"ALLOW={','.join(self._allow)}",
            "-v", f"{self._proxy_script}:/proxy.py:ro",
            PROXY_IMAGE, "python", "-u", "/proxy.py",
        )  # fmt: skip
        docker("network", "connect", "--alias", "proxy", self.network, self.proxy)
        mount = f"{self.worktree}:/workspace" + (":ro" if self._read_only else "")
        docker(
            "run", "-d", "--name", self.name, "--network", self.network, *HARDENED_FLAGS,
            "-e", "https_proxy=http://proxy:3128", "-e", "http_proxy=http://proxy:3128",
            "-v", mount, "-w", "/workspace",
            RUN_IMAGE, "sleep", "infinity",
        )  # fmt: skip
        self._wait_for_proxy()

    def _wait_for_proxy(self) -> None:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            probe = docker("exec", self.name, "sh", "-c", "nc -z proxy 3128", check=False)
            if probe.returncode == 0:
                return
            time.sleep(0.2)
        raise RuntimeError("proxy did not come up")

    def exec(self, command: str) -> subprocess.CompletedProcess[str]:
        return docker("exec", "--user", RUN_USER, self.name, "sh", "-c", command, check=False)

    def stop_processes(self) -> None:
        """Kill every process the run started. Cancelling a ``docker exec`` only kills the local client (a
        finding of this spike), so the worker does this at a pause or stop. When the process limit is full,
        ``docker exec`` itself cannot start (another finding), so the fallback restarts the container: the
        worktree is a bind mount and survives, the tmpfs does not."""
        killed = docker("exec", "--user", RUN_USER, self.name, "sh", "-c", "kill -KILL -1", check=False)
        if killed.returncode not in (0, 137):
            docker("restart", "--time", "0", self.name)

    def proxy_log(self) -> str:
        logs = docker("logs", self.proxy, check=False)
        return logs.stdout + logs.stderr

    def remove(self) -> None:
        docker("rm", "-f", self.name, self.proxy, check=False)
        docker("network", "rm", self.network, check=False)
