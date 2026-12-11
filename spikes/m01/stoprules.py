"""Stop rules (S-04): when the agent ends a turn, each rule may say why it must not stop yet; the
plugin re-prompts with that reason through ``AfterInvocationEvent.resume``, at most ``max_resumes``
times per run, then records the exhaustion for the worker (which fails or pauses the run)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from strands.hooks import AfterInvocationEvent
from strands.plugins import Plugin, hook

Rule = Callable[[Any], str | None]


class StopRules(Plugin):
    name = "sdlc-stop-rules"
    STATE_KEY = "sdlc.stop_rules"

    def __init__(self, rules: list[Rule], *, max_resumes: int = 2) -> None:
        super().__init__()
        self._rules = rules
        self._max = max_resumes

    @hook
    def after_invocation(self, event: AfterInvocationEvent) -> None:
        if event.result is not None and event.result.stop_reason == "interrupt":
            return  # paused for a person: not a stop
        state = dict(event.agent.state.get(self.STATE_KEY) or {"resumes": 0, "exhausted": None})
        reasons = [reason for rule in self._rules if (reason := rule(event.agent))]
        if reasons and state["resumes"] < self._max:
            state["resumes"] += 1
            event.resume = "\n".join(reasons)
        elif reasons:
            state["exhausted"] = "; ".join(reasons)
        event.agent.state.set(self.STATE_KEY, state)
