"""The change's trace (SDD §14): the runtime's tracer provider, the allowlist every exported span goes through (D-72),
and the run's spans under the plan's trace ID (D-70), the record's agent-run span their parent (carried SH-10 §9.2)."""

from __future__ import annotations

from typing import Any

import pytest
from opentelemetry import propagate, trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, Status, StatusCode
from sdlc_policy.engine import Run
from sdlc_runtime import telemetry
from sdlc_runtime.telemetry import KEPT, ContentFree, RunTraceIds, install, traced
from sdlc_state.change_trace import span_id

TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"
RUN = Run("RUN-1", "sdlc-core/spec-author", "core", "lite", "feature/CHG-0001-x", trace_id=TRACE)


def spans_of(provider: TracerProvider) -> tuple[InMemorySpanExporter, InMemorySpanExporter]:
    """What the allowlist exports, and what the same spans hold before it (the control: the content was there)."""
    kept, raw = InMemorySpanExporter(), InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(ContentFree(kept)))
    provider.add_span_processor(SimpleSpanProcessor(raw))
    return kept, raw


def test_an_exported_span_keeps_only_the_allowlist_and_no_event() -> None:
    provider = TracerProvider()
    kept, raw = spans_of(provider)
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("chat", kind=SpanKind.CLIENT) as parent:
        with tracer.start_as_current_span("execute_tool read_file") as span:
            span.set_attributes(
                {
                    "gen_ai.input.messages": "INPUT-7f3a",
                    "gen_ai.tool.call.arguments": '{"path": "INPUT-7f3a"}',
                    "gen_ai.tool.call.result": "RESULT-91c2",
                    "gen_ai.system_instructions": "INPUT-7f3a",
                    "gen_ai.usage.input_tokens": 12,
                    "gen_ai.usage.output_tokens": 3,
                    "gen_ai.request.model": "harness/coding",
                    "gen_ai.tool.name": "read_file",
                    "gen_ai.tool.call.id": "tooluse_1",
                }
            )
            span.add_event("gen_ai.tool.message", {"content": "RESULT-91c2"})
            span.set_status(Status(StatusCode.ERROR, "RESULT-91c2 not found"))
    exported = {s.name: s for s in kept.get_finished_spans()}
    tool, before = exported["execute_tool read_file"], raw.get_finished_spans()[0]
    assert dict(tool.attributes or {}) == {
        "gen_ai.usage.input_tokens": 12,
        "gen_ai.usage.output_tokens": 3,
        "gen_ai.request.model": "harness/coding",
        "gen_ai.tool.name": "read_file",
        "gen_ai.tool.call.id": "tooluse_1",
    }
    assert tool.events == () and tool.links == ()  # no link of its own
    assert (tool.status.status_code, tool.status.description) == (StatusCode.ERROR, None)  # the code, no text
    assert (tool.context, tool.parent, tool.start_time, tool.end_time) == (
        before.context,
        before.parent,
        before.start_time,
        before.end_time,
    )
    assert tool.parent is not None and tool.parent.span_id == parent.get_span_context().span_id
    assert exported["chat"].kind == SpanKind.CLIENT
    every = "".join(s.to_json() for s in kept.get_finished_spans())
    assert "INPUT-7f3a" not in every and "RESULT-91c2" not in every
    assert "INPUT-7f3a" in "".join(s.to_json() for s in raw.get_finished_spans())  # the control


def test_a_link_keeps_its_span_context_and_drops_its_attributes() -> None:
    """A link is a span context, IDs only: its attributes, like any other, are dropped."""
    provider = TracerProvider()
    kept, _ = spans_of(provider)
    tracer = provider.get_tracer("t")
    with tracer.start_as_current_span("invoke_agent") as run:
        pass
    link = trace.Link(run.get_span_context(), {"gen_ai.input.messages": "INPUT-7f3a"})
    with tracer.start_as_current_span(
        "memory.extract", links=[link], context=trace.set_span_in_context(trace.INVALID_SPAN)
    ):
        pass
    extract = next(s for s in kept.get_finished_spans() if s.name == "memory.extract")
    assert [(lk.context, dict(lk.attributes or {})) for lk in extract.links] == [(run.get_span_context(), {})]


def test_the_allowlist_is_counts_model_and_tool_names_and_tool_use_ids() -> None:
    """D-72's fields; the policy span's names and IDs (the 5b ledger's content-free decision span) are kept too."""
    assert {k for k in KEPT if not k.startswith(("gen_ai.usage.", "harness."))} == {
        "gen_ai.request.model",
        "gen_ai.tool.name",
        "gen_ai.tool.call.id",
    }
    assert {k for k in KEPT if k.startswith("harness.")} == {
        "harness.run",
        "harness.agent",
        "harness.event",
        "harness.tool",
        "harness.decision",
    }


def test_the_runs_spans_are_under_the_changes_trace_their_parent_the_records_agent_run_span() -> None:
    provider = TracerProvider()
    kept, _ = spans_of(provider)
    tracer = provider.get_tracer("t")
    with traced(RUN, tracer), tracer.start_as_current_span("invoke_agent"):
        headers: dict[str, str] = {}
        propagate.inject(headers)  # what GatewayModel sends with each call
    spans = {s.name: s for s in kept.get_finished_spans()}
    run, agent = spans["sdlc.turn"], spans["invoke_agent"]
    assert {format(s.context.trace_id, "032x") for s in spans.values()} == {TRACE}
    assert run.parent is not None and format(run.parent.span_id, "016x") == span_id(TRACE, "agent-run", "RUN-1")
    assert agent.parent is not None and agent.parent.span_id == run.context.span_id
    assert dict(run.attributes or {}) == {"harness.run": "RUN-1", "harness.agent": "sdlc-core/spec-author"}
    assert headers["traceparent"].split("-")[1] == TRACE


def test_a_run_outside_a_change_keeps_its_own_trace() -> None:
    provider = TracerProvider()
    kept, _ = spans_of(provider)
    tracer = provider.get_tracer("t")
    with traced(Run("RUN-1", "a", "s", "lite", "b"), tracer), tracer.start_as_current_span("x"):
        pass
    run = next(s for s in kept.get_finished_spans() if s.name == "sdlc.turn")
    assert run.parent is None and format(run.context.trace_id, "032x") != TRACE


def test_a_root_started_during_a_run_is_in_the_changes_trace() -> None:
    """Strands' memory extraction starts from an empty context (a forced root) after the agent's span has ended: the
    runtime's ID generator keeps it, its model call and that call's traceparent in the change's trace."""
    from opentelemetry import context as otel_context

    provider = TracerProvider(id_generator=RunTraceIds())
    kept, _ = spans_of(provider)
    tracer = provider.get_tracer("t")
    headers: dict[str, str] = {}
    with traced(RUN, tracer):
        with tracer.start_as_current_span("memory.extract", context=otel_context.Context()):
            with tracer.start_as_current_span("chat"):
                propagate.inject(headers)
    with tracer.start_as_current_span("after", context=otel_context.Context()):
        pass
    spans = {s.name: s for s in kept.get_finished_spans()}
    assert spans["memory.extract"].parent is None  # still a root, in the run's trace
    assert {format(spans[n].context.trace_id, "032x") for n in ("memory.extract", "chat")} == {TRACE}
    assert headers["traceparent"].split("-")[1] == TRACE
    assert format(spans["after"].context.trace_id, "032x") != TRACE  # after the run, roots are random again


def test_install_sets_an_sdk_provider_once_and_exports_only_where_an_endpoint_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without an SDK provider `propagate.inject` writes no traceparent (M01 S-05), so one is always installed; the
    OTLP exporter, behind the allowlist, only with OTLP's own endpoint variables."""
    installed: list[Any] = []
    monkeypatch.setattr("opentelemetry.trace.set_tracer_provider", installed.append)
    monkeypatch.setattr("opentelemetry.trace.get_tracer_provider", lambda: trace.NoOpTracerProvider())
    quiet = install({})
    assert installed == [quiet] and isinstance(quiet, TracerProvider)
    assert isinstance(quiet.id_generator, RunTraceIds)
    monkeypatch.setattr("opentelemetry.trace.get_tracer_provider", lambda: quiet)
    assert install({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.test:4318"}) is quiet  # a process keeps its own
    assert installed == [quiet]


def test_the_exporter_is_otlps_behind_the_allowlist_only_where_an_endpoint_is_named() -> None:
    assert telemetry.exporter_for({}) is None
    for name in ("OTEL_EXPORTER_OTLP_ENDPOINT", "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        sent = telemetry.exporter_for({name: "http://collector.test:4318"})
        assert isinstance(sent, ContentFree) and type(sent.inner).__name__ == "OTLPSpanExporter"
