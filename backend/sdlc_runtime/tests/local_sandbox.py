"""Strands' local environment, for the worker's offline tests: only `sdlc_runtime` imports `strands` (CLAUDE.md rule
14; validator F-9), so the worker's tests take it from here, as they take `scripted_model`."""

from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment

__all__ = ["NotASandboxLocalEnvironment"]
