"""Decision records (SDD §9.5, REQ-POL-007; owner 2026-12-22: a sink here, the run's hash-chained writer in M06).

One record per tool call, with the step and rule that decided it, the trace and span IDs, and a hash of the
arguments: hashes and pointers, never content.
"""

from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class DecisionRecord:
    run_id: str
    agent: str
    tool: str
    decision: Literal["allow", "deny"]
    step: Literal["fail-closed", "cedar", "rules"]
    rule: str  # the grants behind an allow; for a deny the forbids, the rule's name, "default-deny" or "fail-closed"
    arguments_sha256: str
    bundle_hash: str  # empty when there is no bundle
    trace_id: str
    span_id: str


class Sink(Protocol):
    """Where decision records go; a sink that raises makes the call deny (fail closed)."""

    def write(self, record: DecisionRecord) -> None: ...


@dataclass
class MemorySink:
    """Keeps the records in memory (tests, and until M06 writes the run's chain)."""

    records: list[DecisionRecord] = field(default_factory=list)

    def write(self, record: DecisionRecord) -> None:
        self.records.append(record)
