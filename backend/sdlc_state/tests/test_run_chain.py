"""The run's audit chain (SDD §9.5, REQ-GOV-004, REQ-POL-007; D-52: the per-run writer is M06's): one chain per agent
run at `.harness/audit/<squadSessionId>/<agentRunId>.jsonl` in the main checkout (carried SH-10 §3), each decision a
record chained by seq and prevHash, so `audit verify` checks it."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from sdlc_state.audit import RunChain, audit_verify
from sdlc_state.errors import RefusedError

SQS = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"


def lines(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_each_record_is_chained_and_audit_verify_checks_it(tmp_path: Path) -> None:
    chain = RunChain(tmp_path, SQS, "run-7")
    assert chain.append({"event": "decision", "tool": "read", "decision": "allow"}) == 1
    assert chain.append({"event": "decision", "tool": "shell", "decision": "deny"}) == 2
    path = tmp_path / ".harness/audit" / SQS / "run-7.jsonl"
    first, second = lines(path)
    assert (first["seq"], first["prevHash"], second["seq"], second["prevHash"]) == (1, "", 2, first["hash"])
    assert first["tool"] == "read" and isinstance(first["at"], str)
    assert audit_verify(tmp_path).failures == []


def test_a_resumed_run_continues_its_chain(tmp_path: Path) -> None:
    RunChain(tmp_path, SQS, "run-7").append({"event": "decision"})
    assert RunChain(tmp_path, SQS, "run-7").append({"event": "decision"}) == 2
    assert audit_verify(tmp_path).failures == []


def test_concurrent_appends_keep_one_unbroken_chain(tmp_path: Path) -> None:
    """A web_fetch hop is decided from a worker thread while the loop decides other calls (advisor, 2026-12-23)."""
    chain = RunChain(tmp_path, SQS, "run-7")
    threads = [
        threading.Thread(target=lambda: [chain.append({"event": "decision"}) for _ in range(50)]) for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    records = lines(tmp_path / ".harness/audit" / SQS / "run-7.jsonl")
    assert [r["seq"] for r in records] == list(range(1, 401))
    assert audit_verify(tmp_path).failures == []


def test_a_broken_chain_is_refused_never_forked(tmp_path: Path) -> None:
    RunChain(tmp_path, SQS, "run-7").append({"event": "decision"})
    path = tmp_path / ".harness/audit" / SQS / "run-7.jsonl"
    path.write_text(path.read_text().replace('"decision"', '"changed"'))
    with pytest.raises(RefusedError, match="the record was changed"):
        RunChain(tmp_path, SQS, "run-7")


def test_a_link_on_the_way_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".harness").mkdir()
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / ".harness/audit").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(RefusedError, match="symbolic link"):
        RunChain(tmp_path, SQS, "run-7")


@pytest.mark.parametrize(("sqs", "run"), [("../x", "run-7"), (SQS, "../../x"), (SQS, ""), ("", "run-7"), (SQS, "a/b")])
def test_a_name_that_is_not_one_safe_segment_is_refused(tmp_path: Path, sqs: str, run: str) -> None:
    with pytest.raises(ValueError, match="is not"):
        RunChain(tmp_path, sqs, run)


def test_fields_never_set_the_chains_own_keys(tmp_path: Path) -> None:
    chain = RunChain(tmp_path, SQS, "run-7")
    for key in ("seq", "prevHash", "hash"):
        with pytest.raises(ValueError, match="the chain sets them"):
            chain.append({key: 1})


# --- a worker run's chain, on the run volume (owner 2026-12-23) ------------------------------------------------------


def test_a_worker_runs_chain_is_on_the_run_volume_beside_its_sessions_and_verify_reads_it_there(
    tmp_path: Path,
) -> None:
    """A run's git directory is its own (§6.1), so its chain is at `<run volume>/audit/<squadSessionId>/<agentRunId>
    .jsonl`, never mounted into a container; `audit verify` given the folder checks only what is there."""
    volume = tmp_path / "volume"
    chain = RunChain.on_volume(volume, SQS, "run-7")
    chain.append({"event": "decision", "tool": "read", "decision": "allow"})
    chain.append({"event": "decision", "tool": "shell", "decision": "deny"})
    path = volume / "audit" / SQS / "run-7.jsonl"
    assert [r["seq"] for r in lines(path)] == [1, 2]
    assert RunChain.on_volume(volume, SQS, "run-7").append({"event": "decision"}) == 3
    report = audit_verify(tmp_path, folder=volume / "audit")
    assert (report.failures, report.files, report.records) == ([], 1, 3)
    first, *rest = path.read_text().splitlines()
    path.write_text("\n".join([*rest, first]) + "\n")
    assert audit_verify(tmp_path, folder=volume / "audit").failures


def test_a_linked_audit_folder_on_the_run_volume_is_refused(tmp_path: Path) -> None:
    volume, elsewhere = tmp_path / "volume", tmp_path / "elsewhere"
    volume.mkdir()
    elsewhere.mkdir()
    (volume / "audit").symlink_to(elsewhere)
    with pytest.raises(RefusedError, match="audit is a symbolic link"):
        RunChain.on_volume(volume, SQS, "run-7")


@pytest.mark.parametrize("kind", ["missing", "linked", "a file", "empty"])
def test_a_named_folder_that_is_missing_linked_not_a_folder_or_empty_fails_verify(tmp_path: Path, kind: str) -> None:
    """Security review 2026-12-24: a folder a person names is checked, so one with nothing to check fails closed."""
    folder = tmp_path / "audit"
    if kind == "linked":
        (tmp_path / "elsewhere").mkdir()
        folder.symlink_to(tmp_path / "elsewhere")
    elif kind == "a file":
        folder.write_text("")
    elif kind == "empty":
        folder.mkdir()
    failures = audit_verify(tmp_path, folder=folder).failures
    assert failures and "audit" in failures[0]
