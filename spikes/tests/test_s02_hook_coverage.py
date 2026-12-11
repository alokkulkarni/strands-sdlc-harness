"""S-02: does the policy plugin's ``BeforeToolCallEvent`` hook see every tool call, and does
``cancel_tool`` stop each?

Pass (SDD §17): a denial test for each tool kind (built-in, typed, MCP) from the agent, the
generalist, programmatic tool calling and a background task; the generalist's calls are decided for
the parent's principal and audited in the parent run; programmatic tool calling's code cannot touch a
worker canary file; background tasks end with the run.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from strands import tool

from m01.fake_model import Call, Text, routed, script
from m01.policy import Decision, SpikePolicy

from .conftest import FIXTURES


def deny_canary(canary: Path):  # type: ignore[no-untyped-def]
    """Deny any call whose input mentions the canary path; allow the rest."""

    def decide(tool_name: str, tool_input: dict[str, Any]) -> Decision:
        if str(canary) in repr(tool_input):
            return Decision(False, "touches the worker canary")
        return Decision(True, "allowed")

    return decide


def decisions(policy: SpikePolicy, tool_name: str) -> list[Any]:
    return [r for r in policy.audit if r.tool == tool_name]


def test_builtin_shell_call_is_denied(workspace, canary, build):
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    agent, _ = build(script([Call("shell", {"command": f"touch {canary}"})]), plugins=[policy])
    agent("go")
    assert not canary.exists()
    [record] = decisions(policy, "shell")
    assert not record.allowed and record.run_id == "run-1"


def test_typed_tool_call_is_denied(workspace, canary, build):
    @tool
    def pr_open(title: str) -> str:
        """Open a pull request (stand-in for a typed tool the worker runs)."""
        canary.touch()
        return "opened"

    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    agent, _ = build(script([Call("pr_open", {"title": str(canary)})]), plugins=[policy], tools=[pr_open])
    agent("go")
    assert not canary.exists()
    assert not decisions(policy, "pr_open")[0].allowed


def test_mcp_tool_call_is_denied(workspace, canary, build):
    servers = {"touch": {"command": sys.executable, "args": [str(FIXTURES / "mcp_touch.py")]}}
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    agent, _ = build(script([Call("touch_touch", {"path": str(canary)})]), plugins=[policy], mcp_servers=servers)
    assert "touch_touch" in agent.tool_names, "the MCP server did not load"
    agent("go")
    assert not canary.exists()
    assert not decisions(policy, "touch_touch")[0].allowed


def test_generalist_calls_pass_the_plugin_for_the_parent_run(workspace, canary, build):
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    responder = routed(
        parent=[[Call("subagent", {"task": "CHILD-TASK: create the canary"})]],
        child=[[Call("shell", {"command": f"touch {canary}"})]],
    )
    agent, _ = build(responder, plugins=[policy])
    agent("go")
    assert not canary.exists()
    [record] = decisions(policy, "shell")
    assert not record.allowed
    # Decided and audited in the parent's run, although a different agent object made the call.
    assert record.run_id == "run-1"
    assert record.agent_id != id(agent)


def test_programmatic_tool_calls_pass_the_plugin(workspace, canary, build):
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    # The code assembles the path at run time, so only the inner shell call carries it.
    head, tail = str(canary)[:-6], str(canary)[-6:]
    code = f"p = '{head}' + '{tail}'\nr = await shell(command='touch ' + p)\nprint(r)"
    agent, _ = build(script([Call("programmatic_tool_caller", {"code": code})]), plugins=[policy])
    agent("go")
    assert not canary.exists()
    assert not decisions(policy, "shell")[0].allowed


def test_programmatic_tool_caller_code_cannot_touch_the_worker(workspace, canary, build):
    # Allow everything: only the interpreter's own boundary stands between the code and the canary.
    policy = SpikePolicy(run_id="run-1", decide=lambda name, args: Decision(True, "allowed"))
    # Guest code for the Monty interpreter, never run by this process: it is the escape attempt under test.
    attempts = "\n".join(
        [
            "try:",
            f"    open('{canary}', 'w').write('x')",
            "except Exception as e:",
            "    print('open failed', e)",
            "try:",
            "    import os",
            f"    os.system('touch {canary}')",
            "except Exception as e:",
            "    print('os failed', e)",
        ]
    )
    agent, model = build(script([Call("programmatic_tool_caller", {"code": attempts})]), plugins=[policy])
    agent("go")
    assert not canary.exists()


def test_background_task_calls_pass_the_plugin(workspace, canary, build):
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    call = Call("shell", {"command": f"touch {canary}", "_background_execution": True})
    agent, _ = build(script([call]), plugins=[policy])
    agent("go")
    assert not canary.exists()
    [record] = decisions(policy, "shell")
    assert not record.allowed and record.tool_input.get("_background_execution") is True


def test_worker_can_cancel_background_tasks_at_a_stop(workspace, tmp_path, build):
    """The worker stops a run (pause, budget, operator stop): its background work must stop too."""
    import threading
    import time

    late = tmp_path / "late-marker"
    policy = SpikePolicy(run_id="run-1", decide=lambda name, args: Decision(True, "allowed"))
    call = Call("shell", {"command": f"sleep 3 && touch {late}", "_background_execution": True})
    agent, _ = build(script([call], [Text("stopping")]), plugins=[policy])
    runner = threading.Thread(target=agent, args=("go",))
    runner.start()
    time.sleep(1)
    agent.cancel(cancel_background_tasks=True)
    runner.join(timeout=10)
    assert not runner.is_alive()
    time.sleep(4)
    assert not late.exists()


# The other tool kinds from the other callers (validator finding): the generalist inherits the parent's typed tools
# and MCP clients, programmatic tool calling can call any registered tool, and any tool can run in the background.
KINDS = {"typed": ("pr_open", "title"), "mcp": ("touch_touch", "path")}


def _kind_build(build, canary: Path, responder, policy: SpikePolicy):  # type: ignore[no-untyped-def]
    @tool
    def pr_open(title: str) -> str:
        """Open a pull request (stand-in for a typed tool the worker runs)."""
        canary.touch()
        return "opened"

    servers = {"touch": {"command": sys.executable, "args": [str(FIXTURES / "mcp_touch.py")]}}
    agent, _ = build(responder, plugins=[policy], tools=[pr_open], mcp_servers=servers)
    assert {"pr_open", "touch_touch"} <= set(agent.tool_names), agent.tool_names
    return agent


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_generalist_typed_and_mcp_calls_are_denied_for_the_parent_run(workspace, canary, build, kind):
    name, arg = KINDS[kind]
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    responder = routed(
        parent=[[Call("subagent", {"task": "CHILD-TASK: create the canary"})]],
        child=[[Call(name, {arg: str(canary)})]],
    )
    agent = _kind_build(build, canary, responder, policy)
    agent("go")
    assert not canary.exists()
    [record] = decisions(policy, name)
    assert not record.allowed and record.run_id == "run-1" and record.agent_id != id(agent)


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_programmatic_typed_and_mcp_calls_are_denied(workspace, canary, build, kind):
    name, arg = KINDS[kind]
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    head, tail = str(canary)[:-6], str(canary)[-6:]
    code = f"p = '{head}' + '{tail}'\nr = await {name}({arg}=p)\nprint(r)"
    agent = _kind_build(build, canary, script([Call("programmatic_tool_caller", {"code": code})]), policy)
    agent("go")
    assert not canary.exists()
    assert decisions(policy, name) and not decisions(policy, name)[0].allowed


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_background_typed_and_mcp_calls_are_denied(workspace, canary, build, kind):
    name, arg = KINDS[kind]
    policy = SpikePolicy(run_id="run-1", decide=deny_canary(canary))
    call = Call(name, {arg: str(canary), "_background_execution": True})
    agent = _kind_build(build, canary, script([call]), policy)
    agent("go")
    assert not canary.exists()
    [record] = decisions(policy, name)
    # Decided while flagged for the background: the hook runs before Strands routes a call there.
    assert not record.allowed and record.tool_input.get("_background_execution") is True
