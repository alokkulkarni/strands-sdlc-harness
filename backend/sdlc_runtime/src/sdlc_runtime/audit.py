"""The run's decisions on its audit chain (SDD §9.5, REQ-POL-007, REQ-GOV-004).

The policy engine writes each DecisionRecord to a sink; this one appends it to the run's hash-chained segment
(`sdlc_state.audit.RunChain`) in the carried record shape (SH-10 §3, and §9.2's trace fields: `traceId`, `toolUseId`,
a derived `spanId`, and a `decision` object, here naming the policy's step and rule where a hook's ID was): hashes and
pointers, never content; a classifier's or a person's reason is kept (REQ-POL-005, -010). A write that fails raises,
so the engine denies the call (fail closed).
"""

import hashlib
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
            "decision": {"verdict": record.decision, "step": record.step, "rule": record.rule},
            "inputHash": record.arguments_sha256,
            "bundleHash": record.bundle_hash,
        }
        if record.trace_id:
            fields["traceId"] = record.trace_id
        if record.span_id:  # the plugin passes Strands' toolUseId
            fields["toolUseId"] = record.span_id
        if record.trace_id and record.span_id:
            fields["spanId"] = span_id(record.trace_id, "tool", record.span_id)
        fields.update({key: getattr(record, name) for name, key in _OPTIONAL if getattr(record, name)})
        self.chain.append(fields)


def span_id(trace_id: str, kind: str, of: str) -> str:
    """SH-10 §9.2: the first 16 hex of SHA-256 over `<traceId>|<kind>|<id>`, so every process computes the same."""
    return hashlib.sha256(f"{trace_id}|{kind}|{of}".encode()).hexdigest()[:16]
