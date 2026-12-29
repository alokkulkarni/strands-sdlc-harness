"""Sessions (SDD §6.1, §9.4): a node's agent, built by `build_agent`, keeps its session on the run volume, so a call
paused for a person resumes in a new worker process. Ported from M01 S-03 (kill and resume). M01 S-04 (stop rules
re-prompt, bounded) was ported with the policy plugin in M05 (`test_plugin.py`)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def worker(root: Path, *args: str) -> Any:
    done = subprocess.run(
        [sys.executable, str(FIXTURES / "resume_worker.py"), *args[:1], str(root), *args[1:]],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_paused_call_resumes_in_a_new_worker_process(tmp_path: Path) -> None:
    (tmp_path / "workspace").mkdir()
    first = worker(tmp_path, "start")
    assert first["stop"] == "interrupt" and not (tmp_path / "made").exists()
    [interrupt] = first["interrupts"]
    answer = {"decision": "approve", "digest": interrupt["reason"]["digest"], "approver": "@approver", "reason": "ok"}
    second = worker(tmp_path, "resume", json.dumps({"interruptId": interrupt["id"], "response": answer}))
    assert (tmp_path / "made").read_text() == "t"
    assert second["classifier_calls"] == 0  # the verdict came back with the session
    assert second["records"] == [
        ["mcp:github:create_issue", "allow", "person"],
        ["mcp:github:create_issue", "result", "result"],
    ]
    assert list((tmp_path / "workspace").iterdir()) == []  # the session is on the run volume, not in the worktree
    assert any((tmp_path / "volume" / "sessions").rglob("*"))
