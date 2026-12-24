"""How a run's policy engine reads its state (SDD §9.3, §6.7): one function, so the worker's run and its tests share it.

`cost-guard` reads the run's own tally (`PricedTally.spend`), `limit-guard` the policy plugin's counts, and the rest
the readers the worker holds from the coordination repository; every decision goes on the run's own chain. The plugin
is made by `build`, after the engine it decides with, so `Wired.bind` gives it to the engine's state afterwards; until
then the limits cannot be read, and the engine denies (fail closed), never reading them as no limits.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from sdlc_policy.compile import Bundle
from sdlc_policy.engine import PolicyEngine, Run
from sdlc_policy.repo_state import RepoState
from sdlc_policy.state import Limit
from sdlc_state.audit import RunChain

from sdlc_runtime.audit import ChainSink
from sdlc_runtime.plugin import policy_engine
from sdlc_runtime.tally import PricedTally


@dataclass(frozen=True)
class Readers:
    """What the worker holds from the coordination repository, as `RepoState` reads it; None denies what needs it."""

    plan: Callable[[], Mapping[str, Any] | None] = lambda: None
    squad: Callable[[], Mapping[str, Any] | None] = lambda: None
    platform: Callable[[], Mapping[str, Any] | None] = lambda: None
    changes: Callable[[], Path | None] = lambda: None
    verdicts: Callable[[], Iterable[str] | None] = lambda: None
    now: Callable[[], datetime] = lambda: datetime.now(UTC)


class Counted(Protocol):
    def limits(self) -> Sequence[Limit]: ...


class Wired:
    """A run's engine, and the plugin whose counts it reads once bound."""

    def __init__(
        self,
        bundle: Bundle | None,
        *,
        run: Run,
        worktree: Path,
        git_dir: Path | None,
        chain: RunChain,
        squad_session_id: str,
        change_id: str,
        tally: PricedTally,
        readers: Readers,
    ) -> None:
        if chain.agent_run_id != run.run_id:
            raise ValueError(f"run {run.run_id} cannot write the chain of run {chain.agent_run_id}")
        self._counts: Counted | None = None

        def state(_: Run) -> RepoState:
            return RepoState(
                worktree,
                git_dir=git_dir,
                plan=readers.plan,
                squad=readers.squad,
                platform=readers.platform,
                changes=readers.changes,
                spend=tally.spend,
                limits=self.limits,
                verdicts=readers.verdicts,
                now=readers.now,
            )

        self.engine: PolicyEngine = policy_engine(
            bundle, sink=ChainSink(chain, squad_session_id, change_id), state=state
        )

    def bind(self, plugin: Counted) -> None:
        self._counts = plugin

    def limits(self) -> Sequence[Limit]:
        if self._counts is None:
            raise RuntimeError("the run's limits were read before its policy plugin was bound")
        return self._counts.limits()


wire = Wired
