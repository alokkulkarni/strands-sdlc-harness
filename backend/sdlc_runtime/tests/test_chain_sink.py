"""The run's decisions on its audit chain (SDD §9.5, REQ-POL-007, REQ-GOV-004): the policy engine's sink writes each
DecisionRecord onto the run's chain in the carried record shape (SH-10 §3: `event`, `platform`, `agentRunId`,
`squadSessionId`, `changeId`, `inputHash`, plus D-46's trace fields), hashes and pointers, never content."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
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
        "span_id": "d" * 16,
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
        "decision": "allow",
        "step": "cedar",
        "rule": "grant-read",
        "inputHash": "a" * 64,
        "bundleHash": "b" * 64,
        "traceId": "c" * 32,
        "spanId": "d" * 16,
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


def test_a_record_of_another_run_is_refused(tmp_path: Path) -> None:
    """One chain per agent run (SH-10 §3): a record of another run never lands on this one."""
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="CHG-0001")
    with pytest.raises(ValueError, match="run-8"):
        sink.write(record(run_id="run-8"))


def test_the_engines_decisions_reach_the_chain_and_a_failed_write_denies(tmp_path: Path) -> None:
    sink = ChainSink(RunChain(tmp_path, SQS, "run-7"), squad_session_id=SQS, change_id="")
    run = Run("run-7", "sdlc-core/spec-author", "sdlc-core", "full", "feature/x")
    engine = PolicyEngine(None, sink=sink)
    assert isinstance(engine.decide(Call("read", {"path": "a.md"}), run), Deny)  # no bundle: default deny, recorded
    assert [r["decision"] for r in lines(tmp_path)] == ["deny"]
    (tmp_path / ".harness/audit" / SQS / "run-7.jsonl").chmod(0o400)
    try:
        assert not isinstance(engine.decide(Call("read", {"path": "a.md"}), run), Allow)
    finally:
        (tmp_path / ".harness/audit" / SQS / "run-7.jsonl").chmod(0o600)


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
