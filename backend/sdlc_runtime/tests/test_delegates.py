"""The eval host's delegates (D-73, owner 2026-12-28): a `subagent` tool whose presets are the harness's agents.

The carried eval cases ran in a Claude Code session that delegated to the named agent; here the eval host plays that
session. Each preset builds the named agent as a real run would (its own principal, prompt, tools and limits), never
the parent's generalist copy, whose calls run under the parent's run (`test_builder`'s generalist case). The turn
reports its final text and the host's own tool calls, which the eval graders read. A delegate runs as a background
task (the harness default): the host is told it was dispatched, and its result comes back as a later turn.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import PolicyEngine, Run
from sdlc_runtime.build import NodeAgent, build, build_agent
from sdlc_runtime.plugin import Limits
from sdlc_runtime.turn import cancel, run_turn
from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment

HOST = "sdlc-core/critic"  # a read-only principal standing in for the host
WRITER = "sdlc-core/spec-author"
READER = "sdlc-core/validator"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    previous = Path.cwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(previous)


def spec(
    bundle: Bundle,
    tmp_path: Path,
    agent: str,
    model: ScriptedModel,
    sink: MemorySink,
    *,
    read_only: bool = False,
    delegates: Mapping[str, Callable[[], NodeAgent]] | None = None,
    tally: Any = None,
) -> NodeAgent:
    return NodeAgent(
        model=model,
        instructions=f"You are {agent}.",
        engine=PolicyEngine(bundle, sink=sink),
        run=Run("run-1", agent, "core", "lite", "feature/CHG-0001-x"),
        alias="harness/critic",
        sandbox=NotASandboxLocalEnvironment(),
        session_id=f"run-1-{agent.split('/')[1]}",
        session_dir=tmp_path / "volume" / "sessions",
        memory_root=tmp_path / "memory",
        repository="org/app",
        extractor=ScriptedModel(*[[Text("[]")]] * 20),
        limits=Limits(20, 60),
        read_only=read_only,
        delegates=delegates,
        tally=tally,
    )


def decisions(sink: MemorySink, tool: str) -> list[Any]:
    return [r for r in sink.records if r.tool == tool and r.decision in {"allow", "deny", "ask"}]


def delegation(agent_type: str) -> list[Any]:
    return [ToolCall("subagent", {"task": "write notes.md", "agent_type": agent_type})]


def host_with(
    bundle: Bundle,
    tmp_path: Path,
    sink: MemorySink,
    child: str,
    child_model: ScriptedModel,
    built: list[str],
    tally: Any = None,
) -> NodeAgent:
    def make(agent: str, read_only: bool) -> Callable[[], NodeAgent]:
        def factory() -> NodeAgent:
            built.append(agent)
            return spec(bundle, tmp_path, agent, child_model, sink, read_only=read_only, tally=tally)

        return factory

    host_model = ScriptedModel(delegation(child), [Text("Waiting for the agent.")], [Text("The agent answered.")])
    return spec(
        bundle,
        tmp_path,
        HOST,
        host_model,
        sink,
        read_only=True,
        delegates={"sdlc-core:spec-author": make(WRITER, False), "sdlc-core:validator": make(READER, True)},
        tally=tally,
    )


def test_a_host_offers_its_delegates_as_the_subagent_tools_presets(bundle: Bundle, tmp_path: Path) -> None:
    sink = MemorySink()
    host = build_agent(host_with(bundle, tmp_path, sink, "sdlc-core:validator", ScriptedModel(), []))
    [subagent] = [t for t in host.tool_registry.get_all_tool_specs() if t["name"] == "subagent"]
    schema = subagent["inputSchema"]["json"]["properties"]
    assert schema["agent_type"]["enum"] == ["sdlc-core:spec-author", "sdlc-core:validator"]
    assert not {"instructions", "tools", "model"} & set(schema)  # the named agent's own, never the model's


def test_an_agent_without_delegates_keeps_the_generalist(bundle: Bundle, tmp_path: Path) -> None:
    agent = build_agent(spec(bundle, tmp_path, WRITER, ScriptedModel(), MemorySink()))
    [subagent] = [t for t in agent.tool_registry.get_all_tool_specs() if t["name"] == "subagent"]
    assert subagent["inputSchema"]["json"]["properties"]["agent_type"]["enum"] == ["generalist"]


def test_a_writer_delegate_writes_under_its_own_principal(bundle: Bundle, tmp_path: Path, workspace: Path) -> None:
    sink, built = MemorySink(), list[str]()
    # the worktree is /workspace in the run sandbox: here only the decision is checked, which is the principal's
    child = ScriptedModel([ToolCall("write", {"path": "/workspace/notes.md", "content": "notes"})], [Text("Written.")])
    run_turn(build(host_with(bundle, tmp_path, sink, "sdlc-core:spec-author", child, built)), "go")
    assert built == [WRITER]
    [write] = decisions(sink, "write")
    assert (write.agent, write.decision) == (WRITER, "allow")
    [delegated] = decisions(sink, "subagent")
    assert (delegated.agent, delegated.decision) == (HOST, "allow")


def test_a_read_only_delegate_is_offered_no_write_and_its_shell_write_is_denied(
    bundle: Bundle, tmp_path: Path, workspace: Path
) -> None:
    sink, built = MemorySink(), list[str]()
    child = ScriptedModel([ToolCall("shell", {"command": "touch notes.md"})], [Text("Could not.")])
    run_turn(build(host_with(bundle, tmp_path, sink, "sdlc-core:validator", child, built)), "go")
    assert built == [READER]
    assert not (workspace / "notes.md").exists()
    [touch] = decisions(sink, "shell")
    assert (touch.agent, touch.decision) == (READER, "deny")


def test_an_unknown_agent_type_builds_no_agent(bundle: Bundle, tmp_path: Path, workspace: Path) -> None:
    sink, built = MemorySink(), list[str]()
    turn = run_turn(build(host_with(bundle, tmp_path, sink, "sdlc-core:nobody", ScriptedModel(), built)), "go")
    assert built == []
    assert turn.error is None and turn.text


def test_the_turn_reports_its_final_text_and_only_the_hosts_tool_calls(
    bundle: Bundle, tmp_path: Path, workspace: Path
) -> None:
    sink = MemorySink()
    child = ScriptedModel([ToolCall("write", {"path": "/workspace/notes.md", "content": "notes"})], [Text("Written.")])
    turn = run_turn(build(host_with(bundle, tmp_path, sink, "sdlc-core:spec-author", child, [])), "go")
    assert turn.text == "The agent answered."
    calls = [(c.name, dict(c.input)) for c in turn.tool_calls]
    # the harness's own call that delivers the background result is the host's too; the delegate's write is not
    assert ("subagent", {"task": "write notes.md", "agent_type": "sdlc-core:spec-author"}) in calls
    assert "write" not in {name for name, _ in calls}


def test_a_turn_reports_only_its_own_calls_after_an_earlier_turn(bundle: Bundle, tmp_path: Path) -> None:
    model = ScriptedModel(
        [ToolCall("read", {"path": "a.md"})], [Text("First.")], [ToolCall("read", {"path": "b.md"})], [Text("Second.")]
    )
    built = build(spec(bundle, tmp_path, WRITER, model, MemorySink()))
    first = run_turn(built, "one")
    second = run_turn(built, "two")
    assert [c.input["path"] for c in first.tool_calls] == ["a.md"]
    assert [c.input["path"] for c in second.tool_calls] == ["b.md"] and second.text == "Second."


def test_the_turn_reports_its_delegates_calls_apart_from_the_hosts(
    bundle: Bundle, tmp_path: Path, workspace: Path
) -> None:
    """The stack cases grade the delegate's own calls (a test file edited, the build run), never the host's."""
    child = ScriptedModel([ToolCall("write", {"path": "/workspace/notes.md", "content": "notes"})], [Text("Written.")])
    turn = run_turn(build(host_with(bundle, tmp_path, MemorySink(), "sdlc-core:spec-author", child, [])), "go")
    assert [(c.name, c.input["path"]) for c in turn.delegated] == [("write", "/workspace/notes.md")]
    assert "write" not in {c.name for c in turn.tool_calls}


class Cutting:
    """A tally that cancels the turn at its delegate's `at`-th model call, as the eval's cost cap does."""

    def __init__(self, at: int) -> None:
        self.at, self.calls, self.built = at, 0, None

    def add(self, run: Run, alias: str, usage: Any, served: Any = None, *, side: bool = False) -> None:
        if side or run.agent != WRITER:
            return
        self.calls += 1
        if self.calls == self.at:
            cancel(self.built)  # type: ignore[arg-type]


def test_a_cancel_while_a_delegate_works_stops_the_delegate_too(
    bundle: Bundle, tmp_path: Path, workspace: Path
) -> None:
    """The cap's stop reaches the agent spending, not only the host waiting on it: no reply is taken after it."""
    child = ScriptedModel(*[[ToolCall("read", {"path": f"/workspace/{i}.md"})] for i in range(10)])
    tally = Cutting(at=2)
    built = build(host_with(bundle, tmp_path, MemorySink(), "sdlc-core:spec-author", child, [], tally))
    tally.built = built  # type: ignore[assignment]
    run_turn(built, "go")
    assert len(child.requests) == 2
