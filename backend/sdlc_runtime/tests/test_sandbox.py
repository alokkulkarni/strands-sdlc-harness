"""The run sandbox (SDD §6.2, §6.5; M01 S-06): the run container's tools through `docker exec`, in `/workspace`, as
the run user. The worker names the container and the user; only `sdlc_runtime` builds the Strands sandbox."""

from __future__ import annotations

from strands.sandbox.docker import DockerSandbox


def test_the_run_sandbox_runs_in_the_named_container_in_the_workspace_as_the_run_user() -> None:
    from sdlc_runtime.sandbox import WORKSPACE, run_sandbox

    sandbox = run_sandbox("sdlc-run-r1", user="10001:10001")
    assert isinstance(sandbox, DockerSandbox)
    assert (sandbox.container, sandbox.working_dir, sandbox._user) == ("sdlc-run-r1", "/workspace", "10001:10001")
    assert WORKSPACE == "/workspace"
