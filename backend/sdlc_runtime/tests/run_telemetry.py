"""pytest plugin (`-p run_telemetry`): the process's tracer provider is the runtime's, installed before any test,
as `sdlc run` installs it at start-up (SDD §14). Strands takes its tracer from the global provider once, so a
test of the run's trace needs the runtime's provider to be that one; a test that wants spans adds its own
processor. It installs at `pytest_configure`, not on import: a `-p` plugin is imported before pytest-cov starts,
and importing the runtime then would leave every module it loads unmeasured."""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    from sdlc_runtime.telemetry import install

    install({})
