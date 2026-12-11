"""One OpenTelemetry SDK tracer provider for the whole test session.

Without an SDK provider the global one is a no-op: spans do not record, and ``propagate.inject`` writes no
``traceparent``, so a model call leaves the process untraced. The harness runtime must install a provider the same
way at start-up. Every test that checks ``traceparent`` imports ``SPANS`` from here, so the in-memory exporter is
attached whichever test file is collected first.
"""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

SPANS = InMemorySpanExporter()
_PROVIDER = TracerProvider()
_PROVIDER.add_span_processor(SimpleSpanProcessor(SPANS))
trace.set_tracer_provider(_PROVIDER)
