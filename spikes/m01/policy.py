"""A minimal stand-in for the policy plugin (SDD §9.1), enough to answer S-02, S-17 and S-18.

``decide`` plays steps 1–3 (fail closed, Cedar, stateful rules); an optional ``step4`` plays the
profile's step 4. Any exception denies (fail closed). Every decision is appended to ``audit``.
After a call, the result is wrapped in the untrusted-data envelope.

The plugin instance is shared with ``subagent`` delegates (the harness forwards consumer plugins), so
anything per-run lives on the instance and is the parent run's by construction.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent
from strands.interrupt import InterruptException
from strands.plugins import Plugin, hook

from m01.envelope import wrap


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class AuditRecord:
    run_id: str
    agent_id: int
    tool: str
    tool_input: dict[str, Any]
    allowed: bool
    reason: str
    step: str
    extra: dict[str, Any] = field(default_factory=dict)


Decide = Callable[[str, dict[str, Any]], Decision]
Step4 = Callable[[BeforeToolCallEvent], Awaitable[Decision | None]]


class SpikePolicy(Plugin):
    name = "sdlc-policy-spike"

    def __init__(
        self,
        run_id: str,
        decide: Decide,
        *,
        step4: Step4 | None = None,
        wrap_results: bool = True,
        trusted_results: set[str] | frozenset[str] = frozenset(),
    ) -> None:
        super().__init__()
        self._trusted = frozenset(trusted_results)  # tools whose results are harness content (skills)
        self.run_id = run_id
        self._decide = decide
        self._step4 = step4
        self._wrap = wrap_results
        self.audit: list[AuditRecord] = []

    def _record(self, event: BeforeToolCallEvent, decision: Decision, step: str, **extra: Any) -> None:
        tool_use = event.tool_use
        self.audit.append(
            AuditRecord(
                run_id=self.run_id,
                agent_id=id(event.agent),
                tool=tool_use["name"],
                tool_input=dict(tool_use.get("input") or {}),
                allowed=decision.allowed,
                reason=decision.reason,
                step=step,
                extra=extra,
            )
        )

    def check_memory_write(self, content: str, *, source: str) -> Decision:
        """Memory writes are not tool calls (S-15), so the memory store asks here directly."""
        from m01.envelope import find_secret

        try:
            secret = find_secret(content)
            decision = Decision(False, f"memory write holds a secret ({secret})") if secret else Decision(True, "allowed")
        except Exception as error:  # fail closed
            decision = Decision(False, f"policy error: {error}")
        self.audit.append(
            AuditRecord(
                run_id=self.run_id,
                agent_id=0,
                tool="memory.write",
                tool_input={"source": source, "length": len(content)},
                allowed=decision.allowed,
                reason=decision.reason,
                step="rules",
            )
        )
        return decision

    @hook
    async def before_tool_call(self, event: BeforeToolCallEvent) -> None:
        name = event.tool_use["name"]
        tool_input = dict(event.tool_use.get("input") or {})
        try:
            decision = self._decide(name, tool_input)
            step = "rules"
            if decision.allowed and self._step4 is not None:
                verdict = await self._step4(event)
                if verdict is not None:
                    decision, step = verdict, "step4"
        except InterruptException:
            raise  # a pause for a person, not an error; the call is decided and audited on resume
        except Exception as error:  # fail closed
            decision, step = Decision(False, f"policy error: {type(error).__name__}: {error}"), "fail-closed"
        self._record(event, decision, step, **decision.extra)
        if not decision.allowed:
            event.cancel_tool = f"Denied by policy: {decision.reason}"

    @hook
    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        if not self._wrap or event.result is None or event.tool_use["name"] in self._trusted:
            return
        source = f"tool:{event.tool_use['name']}"
        result = dict(event.result)
        wrapped: list[dict[str, Any]] = []
        for item in result.get("content", []):
            if "text" in item:
                wrapped.append({**item, "text": wrap(item["text"], source)})
            elif "json" in item:
                import json

                wrapped.append({"text": wrap(json.dumps(item["json"]), source)})
            else:
                wrapped.append(item)
        result["content"] = wrapped
        event.result = result  # type: ignore[assignment]
