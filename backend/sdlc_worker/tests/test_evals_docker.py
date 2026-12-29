"""The Java stack case on the worker's own Docker workspace and the runner image (owner 2026-12-28; REQ-QA-003).
Marked `docker`: local only. Kept from the case's dry run, which found what the unit tests' workspace hid: the
worker's prepare fetches the run's branch from origin (the seed holds the node's branch at red), and verify.sh runs
in the run's container, its git directory read-only. Maven's route through the proxy is the runner image's tests'."""

from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

import pytest
from sdlc_core.evals import load_suite
from sdlc_worker.container import DockerCli
from sdlc_worker.evals import docker_workspaces, scratch_branch
from sdlc_worker.local import LocalConfig
from test_container_docker import egress, proxy  # noqa: F401 - the module's egress proxy fixtures
from test_runner_image import ROOT
from test_runner_image_docker import image  # noqa: F401 - the module's runner image

pytestmark = pytest.mark.docker


def test_the_java_case_prepares_on_its_node_branch_and_verify_runs_in_the_run_container(
    tmp_path: Path,
    proxy: str,  # noqa: F811 - the fixture imported above
    image: str,  # noqa: F811 - the fixture imported above
) -> None:
    [java] = [c for c in load_suite(ROOT / "evals") if c.stack is not None]
    assert java.stack is not None
    config = LocalConfig("http://gateway.test", "key", image, proxy, tmp_path / "volume", tmp_path / "memory")
    port = docker_workspaces(config, DockerCli())(java, tmp_path / "run-1")
    prepared = port.prepare({"id": java.stack.node.id}, "evaljava1", scratch_branch(java.stack.node), "main")
    [verify] = [g for g in java.graders if g.type == "verify"]
    try:
        head = asyncio.run(prepared.sandbox.execute("git log --format=%s", timeout=60))
        done = asyncio.run(prepared.sandbox.execute(f"bash -c {shlex.quote(verify.program or '')}", timeout=300))
    finally:
        port.stop()
    assert head.exit_code == 0 and head.stdout.split("\n")[0].startswith("test(api): failing tests")
    # untouched red: every check before the build passes but the node's own commit, so Maven is never reached
    assert done.exit_code == 1 and done.stdout.strip().splitlines()[-1] == "no commit names N09-build-java"
