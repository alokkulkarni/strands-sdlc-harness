"""S-03: do interrupts survive a worker restart with our session settings, and does resuming return the
response to the hook? S-04: does ``AfterInvocationEvent.resume`` re-prompt with our reason, and can we
bound it?

Pass (SDD §17): kill-and-resume test (a paused call resumes in a new worker process, the hook gets the
person's answer, the classifier is not asked again); stop-rule tests (the model's next request carries the
stop rule's reason; resumes stop at the bound, and the exhaustion is recorded).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from m01.fake_model import Call, Text, _is_auxiliary, script
from m01.stoprules import StopRules

from .conftest import FIXTURES


def worker(*args: str) -> dict:  # type: ignore[type-arg]
    done = subprocess.run(
        [sys.executable, str(FIXTURES / "s03_worker.py"), *args], capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_a_paused_call_resumes_in_a_new_worker_process(tmp_path: Path):
    workspace, sessions, target = tmp_path / "ws", tmp_path / "sessions", tmp_path / "made"
    workspace.mkdir()
    first = worker("start", str(sessions), str(workspace), str(target))
    assert first["stop"] == "interrupt" and not target.exists()
    [interrupt] = first["interrupts"]
    answer = {"interruptId": interrupt["id"], "response": {"decision": "approve", "digest": interrupt["reason"]["digest"]}}
    second = worker("resume", str(sessions), str(workspace), str(target), json.dumps(answer))
    assert target.exists()
    assert second["classifier_calls"] == 0  # the verdict came back with the session
    assert second["audit"] == [["shell", True, "step4", "approve"]]


TESTS_RAN = "make test"


def rule_tests_not_run(agent) -> str | None:  # type: ignore[no-untyped-def]
    ran = any(
        block.get("toolUse", {}).get("input", {}).get("command") == TESTS_RAN
        for message in agent.messages
        for block in message.get("content", [])
    )
    return None if ran else "STOP-RULE: you stopped before running `make test`; run it, then finish."


def test_a_stop_rule_re_prompts_with_its_reason(workspace, build):
    rules = StopRules([rule_tests_not_run], max_resumes=2)
    turns = [[Text("all done")], [Call("shell", {"command": TESTS_RAN})], [Text("tests pass, done")]]
    agent, model = build(script(*turns), plugins=[rules])
    agent("implement it")
    assert any("STOP-RULE" in r.text() for r in model.requests)
    assert agent.state.get(StopRules.STATE_KEY)["resumes"] == 1
    assert agent.state.get(StopRules.STATE_KEY)["exhausted"] is None


def test_stop_rule_resumes_are_bounded(workspace, build):
    rules = StopRules([rule_tests_not_run], max_resumes=2)
    agent, model = build(script(*[[Text("done")]] * 10), plugins=[rules])
    agent("implement it")
    end_turns = [r for r in model.requests if not r.tool_results() and not _is_auxiliary(r)]
    assert len(end_turns) == 3  # the first stop plus two resumes
    state = agent.state.get(StopRules.STATE_KEY)
    assert state["resumes"] == 2 and "make test" in state["exhausted"]
