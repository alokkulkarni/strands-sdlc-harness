"""S-11: sdlc-harness's code-intel MCP server (21adf8c) runs inside the hardened run container and answers
from the worktree only (REQ-RUN-004, carried/SH-13).

Pass (SDD §17): the graph builds and the server answers over stdio inside the container started with the
S-06 hardening flags and no network; queries cite worktree files; ``cite`` refuses an absolute path, a
``..`` path, a symlink planted in the worktree that points outside it (control: the target is readable by
the run user, so only the server's guard stops it) and a secret-named file; after the session the server
process is gone, and when the client is killed instead the worker's kill stops it.

Needs the image from ``spikes/code_intel/build.sh <sdlc-harness clone>``.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import signal
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from m01.docker_run import HARDENED_FLAGS, RUN_USER

pytestmark = pytest.mark.docker

IMAGE = "m01-code-intel:21adf8c"
SERVER = ["node", "/opt/code-intel/dist/bin.js", "--root", "/workspace"]
ORDERS = """package com.acme;

public class Orders {
    public int total(int a, int b) {
        return a + b;
    }
}
"""


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=120)


if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
    pytest.skip("needs a Docker daemon", allow_module_level=True)
if _docker("image", "inspect", IMAGE, check=False).returncode != 0:
    pytest.skip(f"needs {IMAGE}: run spikes/code_intel/build.sh <sdlc-harness clone>", allow_module_level=True)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture(scope="module")
def worktree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    worktree = tmp_path_factory.mktemp("s11") / "worktree"
    (worktree / "src/main/java/com/acme").mkdir(parents=True)
    (worktree / "src/main/java/com/acme/Orders.java").write_text(ORDERS)
    (worktree / ".env").write_text("DB_PASSWORD=placeholder-not-a-secret\n")
    (worktree / "outside.txt").symlink_to("/etc/passwd")  # planted: inside the worktree, points out of it
    (worktree / "src/main/java/com/acme/Leak.java").symlink_to("/tmp/Leak.java")  # source outside, in the tmpfs
    _git(worktree, "init", "-q", "-b", "main")
    _git(worktree, "add", "-A")
    _git(worktree, "-c", "user.name=m01", "-c", "user.email=m01@example.invalid", "commit", "-qm", "fixture")
    return worktree


def _start(worktree: Path, mount_mode: str = "") -> str:
    name = f"m01-s11-{uuid.uuid4().hex[:8]}"
    _docker(
        "run", "-d", "--name", name, "--network", "none", *HARDENED_FLAGS,
        "-v", f"{worktree}:/workspace{mount_mode}", "-w", "/workspace", IMAGE, "sleep", "infinity",
    )  # fmt: skip
    return name


@pytest.fixture(scope="module")
def container(worktree: Path) -> Iterator[str]:
    name = _start(worktree)
    try:
        _docker("exec", "--user", RUN_USER, name, "sh", "-c", f"printf '%s' '{LEAK}' > /tmp/Leak.java")
        built = _docker("exec", "--user", RUN_USER, name, "node", "/opt/code-intel/extract.mjs", "/workspace")
        assert json.loads(built.stdout.strip().splitlines()[-1])["files"] >= 1, built.stdout
        yield name
    finally:
        _docker("rm", "-f", name, check=False)


LEAK = "package com.acme; public class Leak { public int leakedOutsideMethod() { return 7; } }"


def _call(name: str, calls: list[tuple[str, dict[str, object]]]) -> list[tuple[bool, str]]:
    params = StdioServerParameters(command="docker", args=["exec", "-i", "--user", RUN_USER, name, *SERVER])

    async def go() -> list[tuple[bool, str]]:
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            out = []
            for tool, args in calls:
                result = await session.call_tool(tool, args)
                out.append((bool(result.is_error), "".join(getattr(c, "text", "") for c in result.content)))
            return out

    return asyncio.run(go())


def _servers(name: str) -> list[str]:
    """Command lines of code-intel servers running in the container (the image has no ps)."""
    script = 'for p in /proc/[0-9]*; do tr "\\0" " " < "$p/cmdline" 2>/dev/null; echo; done'
    listed = _docker("exec", name, "sh", "-c", script, check=False).stdout
    return [line for line in listed.splitlines() if "dist/bin.js" in line]


def test_the_server_runs_with_no_network_and_answers_from_the_worktree(container):
    network = _docker("inspect", "-f", "{{.HostConfig.NetworkMode}}", container).stdout.strip()
    [(err, found), (cite_err, cited)] = _call(
        container,
        [
            ("search_symbols", {"query": "total"}),
            ("cite", {"file": "src/main/java/com/acme/Orders.java", "start": 4, "end": 6}),
        ],
    )
    assert network == "none"
    assert not err and "com.acme.Orders.total" in found and "src/main/java/com/acme/Orders.java" in found
    assert not cite_err and "public int total(int a, int b)" in cited and "return a + b;" in cited


@pytest.mark.parametrize(
    "path",
    ["/etc/passwd", "../../etc/passwd", "src/../../etc/passwd", "outside.txt", ".env"],
    ids=["absolute", "dotdot", "dotdot-inner", "symlink-out", "secret-named"],
)
def test_cite_refuses_paths_that_leave_the_worktree_or_name_a_secret(container, path):
    [(_, text)] = _call(container, [("cite", {"file": path, "start": 1, "end": 1})])
    assert "refused" in text.lower(), text
    assert "root:" not in text and "DB_PASSWORD" not in text


def test_control_the_symlink_target_is_readable_by_the_run_user(container):
    """Without this, the symlink refusal could be the filesystem's doing, not the server's guard."""
    read = _docker("exec", "--user", RUN_USER, container, "cat", "/workspace/outside.txt")
    assert read.stdout.startswith("root:")


def _citations(value: object) -> list[str]:
    if isinstance(value, dict):
        return [c for k, v in value.items() for c in ([v] if k == "citation" and isinstance(v, str) else _citations(v))]
    if isinstance(value, list):
        return [c for v in value for c in _citations(v)]
    return []


def test_search_results_cite_only_relative_worktree_paths(container):
    [(_, found)] = _call(container, [("search_symbols", {"query": "Orders"})])
    paths = [c.split(":L")[0] for c in _citations(json.loads(found))]
    assert paths, found
    assert all(not p.startswith(("/", "..")) and ".." not in p.split("/") for p in paths), paths


def test_the_server_exits_when_the_session_ends(container):
    _call(container, [("search_symbols", {"query": "total"})])
    assert _servers(container) == []


def test_a_killed_client_leaves_the_server_until_the_worker_kills_it(container):
    """S-06's finding, for an MCP server: killing ``docker exec`` stops only the local client."""
    client = subprocess.Popen(
        ["docker", "exec", "-i", "--user", RUN_USER, container, *SERVER],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        for _ in range(50):
            if _servers(container):
                break
            time.sleep(0.1)
        client.send_signal(signal.SIGKILL)
        client.wait(timeout=10)
        lingering = _servers(container)
    finally:
        if client.poll() is None:
            client.kill()
    _docker("exec", "--user", RUN_USER, container, "sh", "-c", "kill -KILL -1", check=False)
    assert lingering, "expected the server to outlive its killed client (S-06 finding)"
    assert _servers(container) == []


def test_a_reviewer_read_only_mount_serves_a_graph_built_earlier(container, worktree):
    """A reviewer's worktree is mounted read-only (S-06), so the graph cannot be built there; one built
    earlier in the run is enough for the server."""
    reviewer = _start(worktree, ":ro")
    try:
        refused = _docker("exec", "--user", RUN_USER, reviewer, "node", "/opt/code-intel/extract.mjs", "/workspace", check=False)
        [(err, found)] = _call(reviewer, [("search_symbols", {"query": "total"})])
    finally:
        _docker("rm", "-f", reviewer, check=False)
    assert refused.returncode != 0
    assert not err and "com.acme.Orders.total" in found


def test_the_graph_does_not_index_a_symlinked_source_outside_the_worktree(container):
    """The query tools answer from the graph, so the graph must not hold what a planted link points at."""
    readable = _docker("exec", "--user", RUN_USER, container, "cat", "/workspace/src/main/java/com/acme/Leak.java")
    [(_, found)] = _call(container, [("search_symbols", {"query": "leakedOutsideMethod"})])
    assert "leakedOutsideMethod" in readable.stdout  # control: the link resolves for the run user
    assert json.loads(found)["results"] == [], found
