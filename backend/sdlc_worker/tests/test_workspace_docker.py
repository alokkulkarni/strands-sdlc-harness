"""The run's workspace on a real daemon (marked `docker`, local only): the agent's sandbox writes the worktree as the
run user in `/workspace`, sees the git directory read-only at `/git`, and the worker commits and pushes what it
wrote to a local bare repository. `test_workspace.py` checks the same port against the fake Docker."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sdlc_worker.container import DockerCli
from sdlc_worker.run import Pushed
from sdlc_worker.workspace import DockerWorkspace, Remote
from test_container_docker import RUN_IMAGE, egress, proxy  # noqa: F401 - the module's egress proxy fixtures
from test_workspace import BRANCH, allow, git, origin  # noqa: F401 - the seeded bare repository fixture

pytestmark = pytest.mark.docker


def test_the_sandbox_writes_as_the_run_user_and_the_worker_commits_and_pushes_it(
    tmp_path: Path,
    origin: Path,  # noqa: F811 - the fixture imported above
    proxy: str,  # noqa: F811 - the fixture imported above
) -> None:
    space = DockerWorkspace(
        DockerCli(),
        volume=tmp_path / "volume",
        remote=Remote.local(origin),
        image=RUN_IMAGE,
        proxy=proxy,
        read_only=False,
    )
    prepared = space.prepare({"id": "N02-requirements"}, "run-ws-1", BRANCH, "develop")
    try:
        sandbox = prepared.sandbox
        asyncio.run(sandbox.write_text("/workspace/requirements.md", "# Requirements\n"))
        who = asyncio.run(sandbox.execute("id -u; pwd; ls /workspace; touch /git/x 2>&1 || echo read-only"))
        assert who.stdout.split("\n")[:2] == ["10001", "/workspace"]
        assert "README.md" in who.stdout and "requirements.md" in who.stdout
        assert "read-only" in who.stdout.lower()
        sha = space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
        tip = git(origin, "rev-parse", BRANCH)
        assert space.push() == Pushed(BRANCH, tip, sha)  # the move the hook records keep
        assert git(origin, "rev-parse", BRANCH) == sha
        assert git(origin, "show", f"{BRANCH}:requirements.md") == "# Requirements"
    finally:
        space.discard()
    assert not prepared.worktree.exists()
