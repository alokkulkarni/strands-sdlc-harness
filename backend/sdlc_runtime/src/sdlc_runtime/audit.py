"""The run's decisions on its audit chain (SDD §9.5, REQ-POL-007, REQ-GOV-004).

The policy engine writes each DecisionRecord to a sink; this one appends it to the run's hash-chained segment
(`sdlc_state.audit.RunChain`) in the carried record shape (SH-10 §3, D-46's trace fields): hashes and pointers, never
content. A write that fails raises, so the engine denies the call (fail closed).
"""

from dataclasses import dataclass
from typing import Any

from sdlc_policy.audit import DecisionRecord
from sdlc_state.audit import RunChain

_OPTIONAL = (("model", "model"), ("reason", "reason"), ("result_sha256", "resultHash"), ("destination", "destination"))


@dataclass(frozen=True)
class ChainSink:
    chain: RunChain
    squad_session_id: str
    change_id: str

    def write(self, record: DecisionRecord) -> None:
        if record.run_id != self.chain.agent_run_id:  # one chain per agent run (SH-10 §3)
            raise ValueError(f"a record of run {record.run_id} is not this run's chain's")
        fields: dict[str, Any] = {
            "event": "decision",
            "platform": "strands",
            "agent": record.agent,
            "agentRunId": record.run_id,
            "squadSessionId": self.squad_session_id,
            "changeId": self.change_id,
            "tool": record.tool,
            "decision": record.decision,
            "step": record.step,
            "rule": record.rule,
            "inputHash": record.arguments_sha256,
            "bundleHash": record.bundle_hash,
            "traceId": record.trace_id,
            "spanId": record.span_id,
        }
        fields.update({key: getattr(record, name) for name, key in _OPTIONAL if getattr(record, name)})
        self.chain.append(fields)
