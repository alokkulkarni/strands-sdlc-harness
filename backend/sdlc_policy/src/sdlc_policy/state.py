"""What a stateful rule reads about its run (SDD §9.3). The runtime injects one reader per run; sdlc_state's adapter
reads the repository. The protocol grows with the rules that read it."""

from typing import NoReturn, Protocol, cast


class State(Protocol):
    def frozen_paths(self) -> frozenset[str]:
        """The worktree paths frozen by the change's open spec records."""
        ...


class _NoState:
    def __getattr__(self, name: str) -> NoReturn:
        raise RuntimeError(f"no run state: the engine was given no state reader ({name})")


NO_STATE = cast(State, _NoState())  # an engine given no reader: a rule that reads it raises, so the call denies
