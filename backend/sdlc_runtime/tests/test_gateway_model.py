"""`GatewayModel` (SDD §12, D-33), ported from M01's `spikes/m01/gateway.py` (S-05, S-19) against a fake gateway.

Ported: the run tags and the trace on every call (the main loop, the memory extractor, a helper agent); what served
each call, reported after the call; one logger for every model past LiteLLM's callback cap; a failed call reports
nothing; concurrent calls each get their own record; the call id's restore. The key cases (an out-of-grant model or
MCP tool, the budget, a revoked key, bursts) need the key broker and a live gateway: M07 (owner 2026-12-23)."""

from __future__ import annotations

import asyncio
import contextvars
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fake_gateway import FakeGateway
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel
from sdlc_runtime import gateway
from sdlc_runtime.gateway import BudgetRefused, GatewayModel, Served
from strands import Agent, ModelRetryStrategy
from strands.hooks import AfterModelCallEvent
from strands.types.exceptions import ModelThrottledException

# Without an SDK provider the global one is a no-op and `propagate.inject` writes no `traceparent` (M01 S-05). The
# worker installs one at start-up; this module installs one for the process, once.
SPANS = InMemorySpanExporter()
if not isinstance(trace.get_tracer_provider(), TracerProvider):
    _provider = TracerProvider()
    _provider.add_span_processor(SimpleSpanProcessor(SPANS))
    trace.set_tracer_provider(_provider)
else:  # pragma: no cover - another module installed one first
    trace.get_tracer_provider().add_span_processor(SimpleSpanProcessor(SPANS))  # type: ignore[attr-defined]

KEY = "sk-run-placeholder"  # a fake run key; the fake gateway checks nothing


@pytest.fixture
def fake() -> Iterator[FakeGateway]:
    gateway_ = FakeGateway(served={"harness/coding": ("eu.anthropic.claude-sonnet-5-5", "bedrock")}).start()
    try:
        yield gateway_
    finally:
        gateway_.stop()


def model(fake: FakeGateway, agent_id: str = "sdlc-core/critic", alias: str = "harness/coding") -> GatewayModel:
    return GatewayModel(alias, base_url=fake.url, key=KEY, run_id="run-g1", agent_id=agent_id)


def ask(m: GatewayModel, prompt: str = "hi") -> None:
    Agent(model=m, callback_handler=None)(prompt)


def trace_id(traceparent: str) -> str:
    return traceparent.split("-")[1]


def test_every_call_carries_the_run_tags_its_call_id_and_its_trace(fake: FakeGateway) -> None:
    SPANS.clear()
    for agent_id in ("sdlc-core/critic", "memory-extractor", "web-fetch-summarizer"):
        ask(model(fake, agent_id))
    chats = fake.chats()
    assert {c.headers["x-harness-agent-id"] for c in chats} == {
        "sdlc-core/critic",
        "memory-extractor",
        "web-fetch-summarizer",
    }
    for call in chats:
        assert call.headers["x-harness-run-id"] == "run-g1"
        assert call.headers["authorization"] == f"Bearer {KEY}"
        assert call.body["model"] == "harness/coding"  # the alias, never a provider model ID
        assert len(call.headers["x-harness-call-id"]) == 32
        assert call.headers.get("traceparent", "").startswith("00-")
    local = {format(s.context.trace_id, "032x") for s in SPANS.get_finished_spans()}
    assert {trace_id(c.headers["traceparent"]) for c in chats} <= local, "the traceparent names a Strands span"
    assert len({c.headers["traceparent"] for c in chats}) == len(chats), "each call has its own parent span"
    assert len({c.headers["x-harness-call-id"] for c in chats}) == len(chats)


def test_a_run_in_a_change_tags_every_call_with_its_change_node_and_squad(fake: FakeGateway) -> None:
    """REQ-MDL-003 (sdlc-harness run.test.ts:155): the gateway's logs name the agent, change, node and run; `jira.key`
    is M13's. A run outside a change (an eval's host) sends none of the three."""
    tagged = GatewayModel(
        "harness/coding",
        base_url=fake.url,
        key=KEY,
        run_id="run-g1",
        agent_id="sdlc-core/critic",
        change_id="CHG-0001",
        node_id="n-spec",
        squad="core",
    )
    ask(tagged)
    ask(model(fake))
    first, second = fake.chats()
    assert {k: first.headers[k] for k in gateway.TAG_HEADERS} == {
        "x-harness-run-id": "run-g1",
        "x-harness-agent-id": "sdlc-core/critic",
        "x-harness-change-id": "CHG-0001",
        "x-harness-node-id": "n-spec",
        "x-harness-squad": "core",
    }
    assert tagged.tags == {k: first.headers[k] for k in gateway.TAG_HEADERS}
    assert not {"x-harness-change-id", "x-harness-node-id", "x-harness-squad"} & set(second.headers)


def test_the_model_reports_what_served_each_call_after_the_call(fake: FakeGateway) -> None:
    m = model(fake)
    assert m.served is None
    ask(m)
    assert m.wait_served(timeout=5) == Served("harness/coding", "eu.anthropic.claude-sonnet-5-5", "bedrock")
    assert m.served == m.wait_served(timeout=0)


def test_each_model_hears_only_its_own_calls_past_litellms_callback_cap(fake: FakeGateway) -> None:
    """LiteLLM's per-call callbacks join one process-wide list capped at 30; one logger routes by call id."""
    fake.served["harness/economy"] = ("eu.anthropic.claude-haiku-5-5", "bedrock")
    models = [model(fake, f"a{i}") for i in range(40)]
    other = model(fake, "other", alias="harness/economy")
    for m in models[:35]:
        ask(m)
    ask(other)
    ask(models[-1])
    last, mine = models[-1].wait_served(timeout=5), other.wait_served(timeout=5)
    assert last is not None and last.alias == "harness/coding"
    assert mine is not None and (mine.alias, mine.model) == ("harness/economy", "eu.anthropic.claude-haiku-5-5")
    assert models[36].wait_served(timeout=0.2) is None, "a model that made no call heard another model's call"


def test_a_failed_call_reports_nothing_rather_than_the_previous_calls_model(fake: FakeGateway) -> None:
    """A call that fails must not read back the earlier call's model: the tally would misprice it."""
    m = model(fake)
    ask(m)
    assert m.wait_served(timeout=5) is not None
    fake.failing.add("harness/coding")
    with pytest.raises(Exception):  # noqa: B017 - whichever error Strands raises for a 500
        ask(m)
    assert m.wait_served(timeout=0.5) is None
    assert not [cid for cid, w in gateway._router()._waiting.items() if w is m], "a failed call left a waiter"


def test_each_calls_usage_names_the_model_that_served_that_call(fake: FakeGateway) -> None:
    """D-33: the tally prices each call at the model that served it. Delegates share a model, so the served model rides
    in the call's own usage, never read back from the model's last call."""
    agent = Agent(model=model(fake), callback_handler=None)
    usages: list[dict[str, object]] = []
    agent.hooks.add_callback(
        AfterModelCallEvent,
        lambda e: usages.append(dict(e.stop_response.message["metadata"]["usage"])) if e.stop_response else None,
    )
    agent("hi")
    assert usages and usages[-1]["servedModel"] == "eu.anthropic.claude-sonnet-5-5"
    assert usages[-1]["servedProvider"] == "bedrock"
    assert usages[-1]["inputTokens"] == 3


def test_a_call_the_gateway_refuses_over_budget_is_retried_then_raised_as_budget_refused(fake: FakeGateway) -> None:
    """SDD §6.7, D-33: a budget refusal can be only other calls' reservations, so it is retried; the worker ends the
    run paused-budget only when the run's own tally is at its budget (S-14)."""
    fake.over_budget.add("harness/coding")
    agent = Agent(
        model=model(fake), callback_handler=None, retry_strategy=ModelRetryStrategy(max_attempts=2, initial_delay=0)
    )
    with pytest.raises(BudgetRefused) as refused:
        agent("hi")
    assert isinstance(refused.value, ModelThrottledException)  # what Strands' retry strategy retries
    assert len(fake.chats()) == 2
    assert "budget_exceeded" in str(refused.value)


def test_structured_output_refused_over_budget_is_budget_refused(fake: FakeGateway) -> None:
    class Answer(BaseModel):
        text: str

    fake.over_budget.add("harness/coding")
    agent = Agent(
        model=model(fake), callback_handler=None, retry_strategy=ModelRetryStrategy(max_attempts=1, initial_delay=0)
    )
    with pytest.raises(BudgetRefused):
        agent("hi", structured_output_model=Answer)


def test_other_refusals_are_not_budget_refusals(fake: FakeGateway) -> None:
    fake.failing.add("harness/coding")
    with pytest.raises(Exception) as raised:  # whichever error Strands raises for a 500
        ask(model(fake))
    assert not isinstance(raised.value, BudgetRefused)


def test_concurrent_calls_on_one_model_each_get_their_own_record_and_leave_nothing_waiting(fake: FakeGateway) -> None:
    """Strands reads `client_args` several times per request; only real calls are expected, each recorded once."""
    m = model(fake)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: ask(m), range(4)))
    deadline = time.monotonic() + 5
    while len(m.served_calls) < 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(m.served_calls) == 4 and len(fake.chats()) == 4
    assert set(m.served_calls) == {c.headers["x-harness-call-id"] for c in fake.chats()}
    assert not [cid for cid, w in gateway._router()._waiting.items() if w is m], "phantom or unrecorded calls"


class Answer(BaseModel):
    answer: str


def test_structured_output_carries_its_own_call_id_and_reports_what_served_it(fake: FakeGateway) -> None:
    """A non-streaming call's success logging is a task on the agent's loop, so the loop must outlive the call (as
    the worker's does) and the waiting must not block it."""
    m = model(fake)

    async def call() -> tuple[Answer, Served | None]:
        result = await Agent(model=m, callback_handler=None).structured_output_async(Answer, "answer")
        return result, await asyncio.to_thread(m.wait_served, 5)

    result, served = asyncio.run(call())
    assert result == Answer(answer="done")
    [request] = fake.chats()
    assert served is not None and served.model == "eu.anthropic.claude-sonnet-5-5"
    assert set(m.served_calls) == {request.headers["x-harness-call-id"]}


def test_a_model_names_only_an_alias() -> None:
    """Agents name `harness/<alias>`, never a provider model ID (CLAUDE.md 17)."""
    with pytest.raises(ValueError, match="harness/"):
        GatewayModel("eu.anthropic.claude-sonnet-5-5", base_url="http://g", key=KEY, run_id="r", agent_id="a")


def test_reset_restores_the_call_id_in_the_same_context() -> None:
    def run() -> str | None:
        token = gateway._CALL.set("call-1")
        assert gateway._CALL.get() == "call-1"
        gateway._reset(token)
        return gateway._CALL.get()

    assert contextvars.copy_context().run(run) is None


def test_reset_from_another_context_does_not_raise() -> None:
    def make() -> contextvars.Token[str | None]:
        return gateway._CALL.set("call-1")

    token = contextvars.copy_context().run(make)
    with pytest.raises(ValueError):  # the control: a raw reset from another context raises
        contextvars.copy_context().run(gateway._CALL.reset, token)
    contextvars.copy_context().run(gateway._reset, token)  # the guard: no exception
