"""Decision records (SDD §9.5, REQ-POL-007; owner 2026-12-22: a sink here, the run's hash-chained writer in M06).

One record per decision, with the step and rule that decided it, the trace and span IDs, and a hash of the
arguments: hashes and pointers, never content. A call's decision is one record, or two when it waits for a person
(the ask, then the answer); after it runs, its result is one more (its hash). A turn's end is one record.
"""

from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class DecisionRecord:
    run_id: str
    agent: str
    tool: str
    decision: Literal["allow", "deny", "ask", "result", "finish", "resume", "block"]
    step: Literal["fail-closed", "cedar", "rules", "person", "classifier", "result", "stop-rules"]
    rule: str  # the grants behind an allow; for a deny the forbids, the rule's name, "default-deny" or "fail-closed"
    arguments_sha256: str
    bundle_hash: str  # empty when there is no bundle
    trace_id: str
    span_id: str
    model: str = ""  # the classifier's model alias (REQ-POL-010)
    reason: str = ""  # the classifier's or the person's own reason (REQ-POL-005, -010), never the call's content
    result_sha256: str = ""  # a result record's hash of what the tool returned
    destination: str = ""  # a web call's host (SDD §9.6; the full URL's hash is the arguments' hash), else empty


class Sink(Protocol):
    """Where decision records go; a sink that raises makes the call deny (fail closed)."""

    def write(self, record: DecisionRecord) -> None: ...


@dataclass
class MemorySink:
    """Keeps the records in memory (tests, and until M06 writes the run's chain)."""

    records: list[DecisionRecord] = field(default_factory=list)

    def write(self, record: DecisionRecord) -> None:
        self.records.append(record)
