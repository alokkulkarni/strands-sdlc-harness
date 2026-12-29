"""The run's spend tally (SDD §6.7, D-33; owner 2026-12-23: prices from LiteLLM's map at its exact pin).

Each model call is priced at the model that served it when the gateway reported one LiteLLM can price, else at the
dearest model of the run's route's chain, so a call is never under-priced. The tally keeps the run's spend for the
budgets `cost-guard` reads (the run's, with its earlier turns, and the plan's), hands each turn's served models and
spend over once (`take`), and says whether the run worked at its budget: the tally at a budget before its last call
(owner 2026-12-23: a last call that takes it there lets a finished turn finish).
"""

import threading
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from sdlc_policy.engine import Run
from sdlc_policy.state import Spend
from strands.models import Model

from sdlc_runtime.gateway import Served
from sdlc_runtime.routes import BUNDLED

PRICES: Mapping[str, Mapping[str, Any]] = BUNDLED
"""The price map bundled in LiteLLM at its exact pin; a run's tally takes `routes.prices(rules)`, which adds the router
rules' reviewed overrides (owner 2026-12-24)."""

_RATES = (
    ("inputTokens", "input_cost_per_token"),
    ("outputTokens", "output_cost_per_token"),
    ("cacheReadInputTokens", "cache_read_input_token_cost"),
    ("cacheWriteInputTokens", "cache_creation_input_token_cost"),
)


def _cost(price: Mapping[str, Any], usage: Mapping[str, int]) -> float:
    return sum(usage.get(tokens, 0) * float(price.get(rate) or 0.0) for tokens, rate in _RATES)


@dataclass(frozen=True)
class Taken:
    """A turn's served models, as the run record names them, and their spend in USD."""

    served: list[dict[str, Any]]
    usd: float


@dataclass
class PricedTally:
    """One run's tally. `chain` is its route's models, best first; `earlier` what its record's earlier turns spent;
    `plan_spent` the plan's `spentUsd` when the run started (its earlier turns included)."""

    chain: Sequence[str]
    run_budget: float | None
    plan_spent: float
    plan_budget: float | None
    earlier: float = 0.0
    prices: Mapping[str, Mapping[str, Any]] = field(default_factory=lambda: PRICES)
    _calls: list[tuple[str, str, Mapping[str, int], float, bool]] = field(default_factory=list, init=False)
    _taken: int = field(default=0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def __post_init__(self) -> None:
        missing = [m for m in self.chain if m not in self.prices]
        if missing or not self.chain:
            raise ValueError(f"the price map has no price for {', '.join(missing) or 'an empty chain'}")

    def add(
        self, run: Run, alias: str, usage: Mapping[str, int], served: Served | None = None, *, side: bool = False
    ) -> None:
        """`side`: a call no policy plugin sees (`Tallied`), never the run's own last call for `at_budget`."""
        if served is not None and served.model is not None and served.model in self.prices:
            entry = (served.provider or "gateway", served.model, usage, _cost(self.prices[served.model], usage), side)
        else:  # not reported, or not priced: the dearest of the chain (D-33)
            dearest = max(_cost(self.prices[m], usage) for m in self.chain)
            named = served.model if served is not None and served.model is not None else alias
            entry = ((served.provider if served else None) or "gateway", named, usage, dearest, side)
        with self._lock:
            self._calls.append(entry)

    def total(self) -> float:
        """What this tally has priced, in USD."""
        with self._lock:
            return sum(call[3] for call in self._calls)

    def spend(self) -> tuple[Spend, ...]:
        """The run's and the plan's spend against their budgets, for `State.spend`."""
        total = self.total()
        return Spend("run", self.earlier + total, self.run_budget), Spend(
            "plan", self.plan_spent + total, self.plan_budget
        )

    def at_budget(self, *, refused: bool = False) -> bool:
        """The run's or the plan's tally was at its budget before the run's last call: its own last call this tally
        priced (side calls after it, such as the memory extractor's, are not its last call), or, when the gateway
        `refused` the last call, one that priced nothing."""
        with self._lock:
            own = [i for i, call in enumerate(self._calls) if not call[4]]
            calls = self._calls if refused or not own else self._calls[: own[-1]]
            before = sum(call[3] for call in calls)
        reached = [
            (self.earlier + before, self.run_budget),
            (self.plan_spent + before, self.plan_budget),
        ]
        return any(budget is not None and spent >= budget for spent, budget in reached)

    def served(self) -> list[dict[str, Any]]:
        """Every call this tally priced, by provider and model, as the run record's `served` names them."""
        with self._lock:
            return _served(self._calls)

    def take(self) -> Taken:
        """The served models and spend added since the last take: each call reaches the record and the plan once."""
        with self._lock:
            calls, self._taken = self._calls[self._taken :], len(self._calls)
        return Taken(_served(calls), sum(call[3] for call in calls))


def _served(calls: Sequence[tuple[str, str, Mapping[str, int], float, bool]]) -> list[dict[str, Any]]:
    by: dict[tuple[str, str], dict[str, Any]] = {}
    for provider, model, usage, usd, _ in calls:
        s = by.setdefault(
            (provider, model),
            {"provider": provider, "model": model, "calls": 0, "inputTokens": 0, "outputTokens": 0, "costUsd": 0.0},
        )
        s["calls"] += 1
        s["inputTokens"] += usage.get("inputTokens", 0)
        s["outputTokens"] += usage.get("outputTokens", 0)
        if "cacheReadInputTokens" in usage:
            s["cacheReadTokens"] = s.get("cacheReadTokens", 0) + usage["cacheReadInputTokens"]
        s["costUsd"] += usd
    return [{**s, "costUsd": round(s["costUsd"], 6)} for _, s in sorted(by.items())]


def usage_of(usage: Mapping[str, object]) -> tuple[dict[str, int], Served | None]:
    """A call's token counts and, when the gateway named it in the usage, the model that served it."""
    tokens = {key: value for key, value in usage.items() if isinstance(value, int) and not isinstance(value, bool)}
    model, provider = usage.get("servedModel"), usage.get("servedProvider")
    served = Served(None, model, provider if isinstance(provider, str) else None) if isinstance(model, str) else None
    return tokens, served


class Tally(Protocol):
    """The run's spend tally: each model call's token counts, the alias it used and, when the gateway reported it, the
    model that served it (SDD §6.7, D-33)."""

    def add(
        self, run: Run, alias: str, usage: Mapping[str, int], served: Served | None = None, *, side: bool = False
    ) -> None: ...


class Tallied(Model):
    """A model whose every streamed call adds its usage to the run's tally, for calls on the run's gateway key that no
    policy plugin sees (owner 2026-12-24): the memory extractor's and the `web_fetch` summarizer's. Neither asks for
    structured output, which passes through untallied."""

    def __init__(self, model: Model, tally: Tally, run: Run, alias: str) -> None:
        self.model, self.tally, self.run, self.alias = model, tally, run, alias

    def update_config(self, **model_config: Any) -> None:
        self.model.update_config(**model_config)

    def get_config(self) -> Any:
        return self.model.get_config()

    def structured_output(self, *args: Any, **kwargs: Any) -> Any:
        return self.model.structured_output(*args, **kwargs)

    async def stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        async for event in self.model.stream(*args, **kwargs):
            if isinstance(event, Mapping) and "metadata" in event:
                self.tally.add(self.run, self.alias, *usage_of(event["metadata"].get("usage") or {}), side=True)
            yield event
