"""The change's trace (SDD §14, carried REQ-OBS-001): the runtime's tracer provider, the allowlist every exported span
goes through (D-72), and a run's spans under the plan's trace ID (D-70).

A run's spans (Strands' own, the policy's decisions, the typed tools') are children of the run record's agent-run
span: the plan's trace ID with the span ID carried SH-10 §9.2 derives from the run ID, which the record names and
`plan complete` exports later. The gateway's spans join through the ``traceparent`` each call sends. Strands' spans
can carry prompts, model output and tool input and results, so an exported span keeps only its name, kind, timings,
status code, its trace, span and parent IDs, its links' span contexts (IDs only) and the counts and IDs among its
attributes; every other attribute, every event and every link's attributes are dropped, and so is the status's
text.

Strands starts its background memory extraction as a root of its own (``force_root``: an empty context, Strands
1.69 ``telemetry/tracer.py``), so its trace ID comes from the provider's ID generator. The runtime's generator
gives a root started during a run the run's trace ID, so that span and its model call, whose ``traceparent``
names it, stay in the change's trace."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from opentelemetry import context, trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from opentelemetry.trace import Link, NonRecordingSpan, SpanContext, Status, TraceFlags
from sdlc_policy.engine import Run
from sdlc_state.change_trace import span_id

KEPT = frozenset(
    {
        # token counts (Strands' names, old and new semantic conventions)
        "gen_ai.usage.input_tokens",
        "gen_ai.usage.output_tokens",
        "gen_ai.usage.total_tokens",
        "gen_ai.usage.prompt_tokens",
        "gen_ai.usage.completion_tokens",
        "gen_ai.usage.cache_read_input_tokens",
        "gen_ai.usage.cache_write_input_tokens",
        "gen_ai.usage.cache_read.input_tokens",
        "gen_ai.usage.cache_creation.input_tokens",
        # model and tool names, tool-use IDs
        "gen_ai.request.model",
        "gen_ai.tool.name",
        "gen_ai.tool.call.id",
        # the policy's decision span: run and agent IDs, the event, the tool's name and the decision (plugin.py)
        "harness.run",
        "harness.agent",
        "harness.event",
        "harness.tool",
        "harness.decision",
    }
)
"""D-72's allowlist of span attributes."""
ENDPOINTS = ("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "OTEL_EXPORTER_OTLP_ENDPOINT")
_RUN_TRACE: ContextVar[int | None] = ContextVar("sdlc_run_trace", default=None)


class RunTraceIds(RandomIdGenerator):
    """A root span started during a run (Strands' forced roots) takes the run's trace ID; any other, a random
    one."""

    def generate_trace_id(self) -> int:
        return _RUN_TRACE.get() or super().generate_trace_id()

    def is_trace_id_random(self) -> bool:
        return False  # a run's roots reuse the plan's ID


def _kept(span: ReadableSpan) -> ReadableSpan:
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes={k: v for k, v in (span.attributes or {}).items() if k in KEPT},
        links=[Link(link.context) for link in span.links],  # the IDs only: a forced root's way to its run
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class ContentFree(SpanExporter):
    """Exports each span through `inner` with the allowlist's fields only (D-72)."""

    def __init__(self, inner: SpanExporter) -> None:
        self.inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.inner.export([_kept(s) for s in spans])

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


def exporter_for(env: Mapping[str, str]) -> ContentFree | None:
    """OTLP over HTTP, behind the allowlist, where OTLP's own endpoint variables name a collector; else none."""
    traces, base = env.get(ENDPOINTS[0]), env.get(ENDPOINTS[1])
    if not traces and not base:
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return ContentFree(OTLPSpanExporter(endpoint=traces or f"{str(base).rstrip('/')}/v1/traces"))


def install(env: Mapping[str, str]) -> TracerProvider:
    """The process's SDK tracer provider, installed once at start-up: without one `propagate.inject` writes no
    ``traceparent`` and the trace is lost silently (M01 S-05). A process that has one keeps it."""
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        return current
    provider = TracerProvider(id_generator=RunTraceIds())
    exporter = exporter_for(env)
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return provider


@contextmanager
def traced(run: Run, tracer: trace.Tracer | None = None) -> Iterator[None]:
    """The run's turn in a span of its own (``sdlc.turn``), under the change's trace with the run record's agent-run
    span its parent, and every root started meanwhile in the change's trace; a run outside a change keeps its own
    trace. (The node-run span, whose ID the records derive, is ``plan complete``'s, M07.)"""
    attributes = {"harness.run": run.run_id, "harness.agent": run.agent}
    tracer = tracer or trace.get_tracer("sdlc.runtime")
    if not run.trace_id:
        with tracer.start_as_current_span("sdlc.turn", attributes=attributes):
            yield
        return
    trace_id = int(run.trace_id, 16)
    parent = SpanContext(
        trace_id,
        int(span_id(run.trace_id, "agent-run", run.run_id), 16),
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    roots = _RUN_TRACE.set(trace_id)
    token = context.attach(trace.set_span_in_context(NonRecordingSpan(parent)))
    try:
        with tracer.start_as_current_span("sdlc.turn", attributes=attributes):
            yield
    finally:
        context.detach(token)
        _RUN_TRACE.reset(roots)
