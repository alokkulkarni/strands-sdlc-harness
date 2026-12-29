"""The run's decisions on its audit chain (SDD §9.5, REQ-POL-007, REQ-GOV-004): the policy engine's sink writes each
DecisionRecord onto the run's chain in the carried record shape (SH-10 §3: `event`, `platform`, `agentRunId`,
`squadSessionId`, `changeId`, `inputHash`; §9.2's `traceId`, `toolUseId`, `spanId` and a `decision` object, here the
policy's step and rule where a hook's ID was), hashes and pointers, never content; a classifier's or a person's reason
is kept (REQ-POL-005, -010)."""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

import pytest
from policy_bundles import approved_bundle
from sdlc_policy.audit import DecisionRecord
from sdlc_policy.engine import Allow, Call, Deny, PolicyEngine, Run
from sdlc_runtime.audit import ChainSink
from sdlc_state.audit import RunChain, audit_verify

SQS = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"


def record(**over: str) -> DecisionRecord:
    fields = {
        "run_id": "run-7",
        "agent": "sdlc-core/spec-author",
        "tool": "read",
        "decision": "allow",
        "step": "cedar",
        "rule": "grant-read",
        "arguments_sha256": "a" * 64,
        "bundle_hash": "b" * 64,
        "trace_id": "c" * 32,
        "span_id": "tooluse_1",  # the plugin passes Strands' toolUseId
    }
    return DecisionRecord(**{**fields, **over})  # type: ignore[arg-type]


def lines(root: Path) -> list[dict[str, object]]:
    path = root / ".harness/audit" / SQS / "run-7.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_decision_is_one_chained_record_in_the_carried_shape(tmp_path: Path) -> None:
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="CHG-0001")
    sink.write(record())
    (got,) = lines(tmp_path)
    assert {k: got[k] for k in got if k not in ("at", "hash")} == {
        "seq": 1,
        "event": "decision",
        "platform": "strands",
        "agent": "sdlc-core/spec-author",
        "agentRunId": "run-7",
        "squadSessionId": SQS,
        "changeId": "CHG-0001",
        "tool": "read",
        "decision": {"verdict": "allow", "step": "cedar", "rule": "grant-read"},
        "inputHash": "a" * 64,
        "bundleHash": "b" * 64,
        "traceId": "c" * 32,
        "toolUseId": "tooluse_1",
        "spanId": hashlib.sha256(("c" * 32 + "|tool|tooluse_1").encode()).hexdigest()[:16],
        "prevHash": "",
    }
    assert audit_verify(tmp_path).failures == []


def test_the_optional_fields_are_written_only_when_set(tmp_path: Path) -> None:
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="CHG-0001")
    sink.write(record(tool="web_fetch", destination="example.com"))
    sink.write(record(decision="result", step="result", result_sha256="e" * 64))
    sink.write(record(decision="deny", step="classifier", model="harness/bounded", reason="out of scope"))
    first, second, third = lines(tmp_path)
    assert first["destination"] == "example.com" and "resultHash" not in first and "model" not in first
    assert second["resultHash"] == "e" * 64 and "destination" not in second
    assert (third["model"], third["reason"]) == ("harness/bounded", "out of scope")


def test_a_record_without_a_trace_or_a_tool_use_has_no_span(tmp_path: Path) -> None:
    """A turn's end has no tool use; a run outside a change has no trace (SH-10 §9.2: spans join on the trace)."""
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="")
    sink.write(record(tool="after_turn", decision="finish", step="stop-rules", span_id=""))
    sink.write(record(trace_id=""))
    first, second = lines(tmp_path)
    assert "toolUseId" not in first and "spanId" not in first
    assert second["toolUseId"] == "tooluse_1" and "spanId" not in second and "traceId" not in second


def test_a_record_of_another_run_is_refused(tmp_path: Path) -> None:
    """One chain per agent run (SH-10 §3): a record of another run never lands on this one."""
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="CHG-0001")
    with pytest.raises(ValueError, match="run-8"):
        sink.write(record(run_id="run-8"))


def test_the_engines_decisions_reach_the_chain_and_a_failed_write_denies(tmp_path: Path) -> None:
    """An allowed call is recorded; when its record cannot be written the same call denies (fail closed)."""
    bundle = approved_bundle(tmp_path / "bundle")
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="")
    run = Run("run-7", "sdlc-core/orchestrator", "core", "lite", "feature/CHG-0001-x")
    engine = PolicyEngine(bundle, sink=sink)
    call = Call("mcp:github:get_issue", {"issue_number": 3})
    assert isinstance(engine.decide(call, run), Allow)
    assert [r["decision"]["verdict"] for r in lines(tmp_path)] == ["allow"]  # type: ignore[index]
    chain = tmp_path / ".harness/audit" / SQS / "run-7.jsonl"
    chain.chmod(0o400)
    try:
        denied = engine.decide(call, run)
    finally:
        chain.chmod(0o600)
    assert isinstance(denied, Deny) and denied.rule == "fail-closed"
    assert len(lines(tmp_path)) == 1


def test_writes_from_threads_keep_the_chain_whole(tmp_path: Path) -> None:
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="CHG-0001")

    def writes() -> None:
        for _ in range(25):
            sink.write(record())

    threads = [threading.Thread(target=writes) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert [r["seq"] for r in lines(tmp_path)] == list(range(1, 151))
    assert audit_verify(tmp_path).failures == []
