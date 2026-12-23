"""The policy plugin: the Strands-free engine adapted into one Strands `Plugin` (SDD §9.1, REQ-RUN-001).

| Event | The plugin |
|-------|------------|
| `BeforeToolCallEvent` | decides the call; a deny cancels it with the reason the agent sees; an ask goes to step 4 |
| `AfterToolCallEvent` | audits the result by its hash; wraps it as untrusted data (§9.6), skill text excepted (§6.2) |
| `AfterModelCallEvent` | hands the call's usage to the run's spend tally (§6.7; pricing is M06's) |
| `AfterInvocationEvent` | stop rules: re-prompt with the reason up to the bound, then record the block (§9.1) |

Step 4 (§9.4): in lite and regulated the call pauses for a person through a Strands interrupt; in smart the classifier
looks first and only a flagged call pauses (D-24). On resume Strands runs the hook again: steps 1 to 3 decide again,
the classifier is not asked again, and the person's answer must echo the digest of the call as it is now (owner
2026-12-22). Which calls were asked is kept in the agent's state, so a pending ask survives a worker restart.

The plugin is shared with delegates (M01 S-02): the run is the instance's, never the event's agent, and only the
run's own agent finishes the run. Any error around a decision denies (fail closed), recorded through the engine.
"""

import asyncio
import json
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from opentelemetry.trace import Tracer, get_tracer
from sdlc_policy import rules
from sdlc_policy.audit import Sink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import (
    Allow,
    Answered,
    Asked,
    AskPerson,
    Block,
    Call,
    Classified,
    ClassifierFailed,
    Deny,
    Finish,
    Pause,
    PolicyEngine,
    Resume,
    Run,
    call_digest,
)
from sdlc_policy.state import State
from strands.hooks import AfterInvocationEvent, AfterModelCallEvent, AfterToolCallEvent, BeforeToolCallEvent
from strands.interrupt import InterruptException
from strands.plugins import Plugin, hook

from sdlc_runtime.classifier import Classifier, ClassifierRequest, Verdict
from sdlc_runtime.envelope import source_of, wrap

STATE_KEY = "sdlc.policy"
INTERRUPT = "sdlc-approval"
CLASSIFIER_TIMEOUT = 10.0  # seconds (M01 S-18)
# Not a finish: a pause for a person or a checkpoint, a worker's cancel, a limit. Any other end, a structured-output
# `tool_use` and a reason Strands adds later included, is judged by the stop rules (fail closed).
NOT_FINISHES = frozenset({"interrupt", "checkpoint", "cancelled"})
# Results that are reviewed harness content, so not wrapped: the skills tool's text comes from `definitions/skills`
# (SDD §6.2, M01 S-08). Matched on the engine's name, so a tool mapped to an `mcp:` name is never trusted.
TRUSTED_RESULTS = frozenset({"skills"})


def policy_engine(bundle: Bundle | None, *, sink: Sink, state: Callable[[Run], State]) -> PolicyEngine:
    """The engine a run uses: the bundle with the ported stateful rules and stop rules (SDD §9.3), reading the run's
    state through the runtime's reader."""
    return PolicyEngine(bundle, sink=sink, rules=rules.RULES, stop_rules=rules.STOP_RULES, state=state)


class Tally(Protocol):
    """The run's spend tally: each model call's usage and the alias it used (SDD §6.7; pricing is M06's, D-33)."""

    def add(self, run: Run, alias: str, usage: Mapping[str, int]) -> None: ...


class PolicyPlugin(Plugin):
    name = "sdlc-policy"

    def __init__(
        self,
        engine: PolicyEngine,
        run: Run,
        *,
        alias: str,
        tool_names: Mapping[str, str] | None = None,
        classifier: Classifier | None = None,
        classifier_timeout: float = CLASSIFIER_TIMEOUT,
        tally: Tally | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        """`tool_names` maps a Strands tool name to the engine's (`mcp:<server>:<tool>` for MCP); a name it does not
        hold is passed as it is, and so denied unless granted."""
        super().__init__()
        self.engine, self.run = engine, run
        self._alias, self._names = alias, {} if tool_names is None else tool_names
        self._classifier, self._timeout, self._tally = classifier, classifier_timeout, tally
        self._tracer = tracer or get_tracer("sdlc.policy")
        self._root: object | None = None  # the run's own agent: the first the plugin is attached to

    def init_agent(self, agent: Any) -> None:
        if self._root is None:
            self._root = agent

    # --- before the call -------------------------------------------------------------------------------------------

    @hook
    async def before_tool_call(self, event: BeforeToolCallEvent) -> None:
        tool_use = event.tool_use
        call = Call(str(tool_use.get("name", "")), {}, str(tool_use.get("toolUseId", "")))
        try:
            call = Call(self._names.get(call.tool, call.tool), _arguments(tool_use.get("input")), call.span_id)
            decision = self.engine.decide(call, self.run)
            if isinstance(decision, AskPerson):
                decision = await self._step4(event, call, decision)
            else:
                self._forget(event.agent, call.span_id)
        except InterruptException:
            raise  # a pause for a person, not an error: the call is decided when it resumes
        except Exception as error:  # fail closed (REQ-POL-006)
            decision = self.engine.refuse(call, self.run, f"the policy plugin failed: {type(error).__name__}")
        self._span("tool_call", call.tool, "deny" if isinstance(decision, Deny) else "allow")
        if isinstance(decision, Deny):
            event.cancel_tool = f"Denied by policy: {decision.reason}"

    async def _step4(self, event: BeforeToolCallEvent, call: Call, ask: AskPerson) -> Allow | Deny:
        ask_id = call.span_id
        pending = self._state(event.agent)["asked"].get(ask_id)
        if pending is None:  # the first pass: the person, or in smart the classifier first
            settled, shown = await self._ask(call, ask)
            if not isinstance(settled, Pause):
                return settled
            pending = {"classifier_reason_untrusted": shown} if shown else {}
            state = self._state(event.agent)  # read again after the await: a turn's calls run concurrently
            state["asked"][ask_id] = pending
            self._save(event.agent, state)
        reason = {
            "tool": call.tool,
            "arguments": dict(call.arguments),  # shown to the person in full
            "digest": call_digest(call, self.run.run_id, ask_id),  # the approval must echo it
            "rule": ask.rule,
            "agent": self.run.agent,
            "profile": self.run.profile,
            **pending,
        }
        answer = event.interrupt(INTERRUPT, reason=reason)  # raises on the first pass
        self._forget(event.agent, ask_id)
        decision = self.engine.settle(call, self.run, Answered(answer, ask_id))
        return Deny(decision.reason, "fail-closed") if isinstance(decision, Pause) else decision

    async def _ask(self, call: Call, ask: AskPerson) -> tuple[Allow | Deny | Pause, str]:
        """Step 4's first look: a person in lite and regulated; in smart, the classifier's verdict."""
        if self.run.profile != "smart":
            return self.engine.settle(call, self.run, Asked()), ""
        model = self._classifier.model if self._classifier is not None else ""
        try:
            if self._classifier is None:
                raise LookupError("no classifier for the smart profile")
            request = ClassifierRequest.of(call.tool, dict(call.arguments), ask.rule, self.run.agent, self.run.profile)
            verdict = await asyncio.wait_for(self._classifier.classify(request), self._timeout)
            if not isinstance(verdict, Verdict) or not isinstance(verdict.flagged, bool):
                raise TypeError("the classifier gave no verdict")
            outcome: Classified | ClassifierFailed = Classified(verdict.flagged, str(verdict.reason), model)
        except Exception as error:  # an error, a timeout or no verdict denies (REQ-POL-010)
            outcome = ClassifierFailed(error, model)
        settled = self.engine.settle(call, self.run, outcome)
        return settled, outcome.reason if isinstance(outcome, Classified) else ""

    # --- after the call --------------------------------------------------------------------------------------------

    @hook
    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        tool_use = event.tool_use
        name = str(tool_use.get("name", ""))
        given = tool_use.get("input")
        tool, arguments = name, dict(given) if isinstance(given, Mapping) else {}
        result: dict[str, Any] = dict(event.result)
        content = list(result.get("content", []))
        try:
            tool = self._names.get(name, name)
            if event.cancel_message is None:  # it ran: audit what it returned (SDD §9.1)
                call = Call(tool, arguments, str(tool_use["toolUseId"]))
                kept = self.engine.after_call(call, self.run, json.dumps(content, sort_keys=True, default=repr))
                if isinstance(kept, Deny):  # an unaudited result does not reach the model
                    result["status"], content = "error", [{"text": f"Result withheld by policy: {kept.reason}"}]
        except Exception as error:  # fail closed: the result does not reach the model, the run goes on
            withheld = f"Result withheld by policy: the policy plugin failed: {type(error).__name__}"
            result["status"], content = "error", [{"text": withheld}]
        if tool in TRUSTED_RESULTS:  # audited above, but reviewed harness content, not data
            result["content"] = content
            event.result = result  # type: ignore[assignment]
            return
        try:
            source = source_of(tool, arguments)
        except Exception:  # pragma: no cover - source_of is total; the bare tool name if it ever is not
            source = name
        result["content"] = wrap(content, source)
        event.result = result  # type: ignore[assignment]  # a ToolResult with its content wrapped

    @hook
    def after_model_call(self, event: AfterModelCallEvent) -> None:
        if self._tally is None or event.stop_response is None:
            return
        usage: Mapping[str, object] = event.stop_response.message.get("metadata", {}).get("usage") or {}
        tokens = {key: value for key, value in usage.items() if isinstance(value, int)}
        if tokens:
            self._tally.add(self.run, self._alias, tokens)

    # --- after the turn --------------------------------------------------------------------------------------------

    @hook
    def after_invocation(self, event: AfterInvocationEvent) -> None:
        if event.agent is not self._root:
            return  # a delegate's turn ends; the run goes on
        if event.result is None or _not_a_finish(str(event.result.stop_reason)):
            return  # failed, paused, cancelled or at a limit: the worker ends it, not the stop rules
        state = self._state(event.agent)
        decision = self.engine.after_turn(self.run, state["resumes"])
        if isinstance(decision, Resume):
            state["resumes"] += 1
            event.resume = decision.reason
        elif isinstance(decision, Block):
            state["blocked"] = decision.reason  # the worker ends the run `blocked`
        self._save(event.agent, state)
        if isinstance(decision, Finish | Block):
            self.engine.end_run(self.run)
        kind: Literal["finish", "resume", "block"] = (
            "finish" if isinstance(decision, Finish) else "resume" if isinstance(decision, Resume) else "block"
        )
        self._span("turn", "after_turn", kind)

    # --- helpers ---------------------------------------------------------------------------------------------------

    def _state(self, agent: Any) -> dict[str, Any]:
        """The plugin's part of the agent's state, which the session keeps: pending asks, resumes, a block."""
        stored = agent.state.get(STATE_KEY) or {}
        return {
            "asked": dict(stored.get("asked", {})),
            "resumes": int(stored.get("resumes", 0)),
            "blocked": stored.get("blocked"),
        }

    def _save(self, agent: Any, state: Mapping[str, Any]) -> None:
        agent.state.set(STATE_KEY, dict(state))

    def _forget(self, agent: Any, ask_id: str) -> None:
        state = self._state(agent)
        if state["asked"].pop(ask_id, None) is not None:
            self._save(agent, state)

    def _span(self, event: str, tool: str, decision: str) -> None:
        """One span per decision, with no reason or input (the 5b ledger's carried telemetry cases)."""
        attributes = {
            "harness.run": self.run.run_id,
            "harness.agent": self.run.agent,
            "harness.event": event,
            "harness.tool": tool,
            "harness.decision": decision,
        }
        with self._tracer.start_as_current_span("sdlc.policy.decision", attributes=attributes):
            pass


def _arguments(given: object) -> dict[str, object]:
    """A tool call's input as the engine reads it: a mapping, or the call is refused (fail closed)."""
    if not isinstance(given, Mapping):
        raise TypeError(f"the tool input is a {type(given).__name__}, not a mapping")
    return dict(given)


def _not_a_finish(stop_reason: str) -> bool:
    return stop_reason in NOT_FINISHES or stop_reason.startswith("limit_")
