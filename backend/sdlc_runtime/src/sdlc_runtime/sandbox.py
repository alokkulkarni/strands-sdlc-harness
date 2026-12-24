"""The run sandbox (SDD §6.2 `run_sandbox`, §6.5; M01 S-06): the agent's shell and file tools run in the run's
container through `docker exec`, in `/workspace`, as the run user. The worker starts the container and names it and
the user; this module only builds the Strands sandbox, as only `sdlc_runtime` imports Strands."""

from __future__ import annotations

from strands.sandbox import Sandbox
from strands.sandbox.docker import DockerSandbox

WORKSPACE = "/workspace"  # the worktree's mount in the run container


def run_sandbox(container: str, *, user: str) -> Sandbox:
    return DockerSandbox(container, working_dir=WORKSPACE, user=user)
