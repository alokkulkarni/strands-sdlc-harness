"""`build_agent` (SDD §6.2): `create_harness` with its defaults on (D-13, REQ-RUN-003) and three replacements: the
environment plugin by `DataEnvironment`, memory by `guarded_memory`, and no built-in `web_fetch` or `web_search`
(the worker's own fetch takes the proxy's web route, §9.6; web search is off, D-25). Ported from M01 S-01 (the
factory), S-02 (every caller's calls pass the policy plugin) and S-08 (skills).

S-02's "the worker cancels background tasks at a stop" and S-09 (streaming) are the runner's, not the builder's."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import PolicyEngine, Run
from sdlc_policy.state import Limit
from sdlc_runtime.build import NodeAgent, build_agent
from sdlc_runtime.envelope import CLOSE, OPEN
from sdlc_runtime.environment import DataEnvironment
from sdlc_runtime.plugin import Limits, PolicyPlugin
from sdlc_runtime.turn import Turn
from strands import tool
from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment
from strands.session import SnapshotSessionManager
from strands.vended_plugins.skills import Skill

AUTHOR = "sdlc-core/spec-author"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOOLS = {
    "shell",
    "read",
    "write",
    "edit",
    "programmatic_tool_caller",
    "subagent",
    "manage_background_task",
    "retrieve_context",
    "search_memory",
}
# Exact, not a subset: a Strands upgrade that adds or drops a default fails here and is reviewed (S-10). `_ModelPlugin`
# is added by Agent itself; EnvironmentContext is the one default the builder replaces.
PLUGINS = {"ContextManager", "_BackgroundTasks", "AgentDelegation", "MemoryManager", "_ModelPlugin"}
PLUGINS |= {"PolicyPlugin", "DataEnvironment"}
NAMES = {"touch_touch": "mcp:touch:touch"}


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


@pytest.fixture
def canary(tmp_path: Path) -> Path:
    """A worker file no call may create: it sits outside the worktree."""
    return tmp_path / "worker" / "canary"


def outside_envelope(text: str) -> str:
    import re

    return re.sub(rf'{OPEN} source="[^"]*" nonce="([0-9a-f]+)">.*?{CLOSE} nonce="\1">', "", text, flags=re.DOTALL)


def request_text(model: ScriptedModel, index: int) -> str:
    request = model.requests[index]
    parts = [request.system_prompt or ""]
    for message in request.messages:
        for block in message.get("content", []):
            if "toolResult" in block:  # a result's own text blocks, as the model reads them
                parts += [item.get("text", "") for item in block["toolResult"].get("content", [])]
            elif "text" in block:
                parts.append(block["text"])
            else:
                parts.append(json.dumps(block, default=str))
    return "\n".join(parts)


def node(
    bundle: Bundle,
    tmp_path: Path,
    *turns: list[Any],
    sink: MemorySink | None = None,
    **options: Any,
) -> tuple[Any, ScriptedModel, MemorySink, NodeAgent]:
    sink = sink if sink is not None else MemorySink()
    model = ScriptedModel(*turns)
    spec = NodeAgent(
        model=model,
        instructions=options.pop("instructions", "INSTR-5e2a: write the spec."),
        engine=PolicyEngine(bundle, sink=sink),
        run=Run("run-1", AUTHOR, "core", "lite", "feature/CHG-0001-x"),
        alias="harness/coding",
        sandbox=options.pop("sandbox", NotASandboxLocalEnvironment()),
        session_id="run-1",
        session_dir=tmp_path / "volume" / "sessions",
        memory_root=tmp_path / "memory",
        repository="org/app",
        extractor=ScriptedModel(*[[Text("[]")]] * 20),
        limits=options.pop("limits", Limits(100, 300)),  # SDD §6.7's author row
        tool_names=NAMES,
        **options,
    )
    return build_agent(spec), model, sink, spec


def plugin_types(agent: Any) -> set[str]:
    return {type(p).__name__ for p in agent._plugin_registry._plugins.values()}


def decided(sink: MemorySink, tool_name: str) -> list[Any]:
    return [r for r in sink.records if r.tool == tool_name]


# --- S-01: the factory -------------------------------------------------------------------------------------------


def test_every_default_is_on_but_the_web_tools(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    agent, *_ = node(bundle, tmp_path)
    assert set(agent.tool_names) == TOOLS
    assert "web_search" not in agent.tool_names and "web_fetch" not in agent.tool_names


def test_only_the_environment_plugin_is_replaced(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    agent, *_ = node(bundle, tmp_path)
    assert plugin_types(agent) == PLUGINS
    assert "EnvironmentContext" not in plugin_types(agent)


def test_the_nodes_limits_reach_its_policy_plugin(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """SDD §6.7, D-56: the worker resolves the node's limits (plan.json's raised ones, else its agent's)."""
    agent, *_ = node(bundle, tmp_path, limits=Limits(7, 21))
    (policy,) = [p for p in agent._plugin_registry._plugins.values() if isinstance(p, PolicyPlugin)]
    assert policy.limits() == (Limit("turn", 0, 7), Limit("tool-call", 0, 21))


def test_build_hands_the_policy_plugin_to_the_nodes_binder(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """An eval delegate's own engine reads its own plugin's counts (limit-guard), bound when the host makes it."""
    bound: list[Any] = []
    agent, *_ = node(bundle, tmp_path, bind=bound.append)
    (policy,) = [p for p in agent._plugin_registry._plugins.values() if isinstance(p, PolicyPlugin)]
    assert bound == [policy]


def test_a_read_only_agent_has_no_write_or_edit(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """Carried REQ-AGT-003: `readOnly: true` removes `write` and `edit`, nothing else."""
    agent, *_ = node(bundle, tmp_path, read_only=True)
    assert set(agent.tool_names) == TOOLS - {"write", "edit"}


def test_our_settings_pass_through_unchanged(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    sandbox = NotASandboxLocalEnvironment()
    agent, model, _, spec = node(bundle, tmp_path, sandbox=sandbox)
    assert agent.sandbox is sandbox and agent.model is model
    [policy] = [p for p in agent._plugin_registry._plugins.values() if isinstance(p, PolicyPlugin)]
    assert policy.engine is spec.engine and policy.run is spec.run
    assert any(isinstance(p, DataEnvironment) for p in agent._plugin_registry._plugins.values())
    assert isinstance(agent._session_manager, SnapshotSessionManager)
    agent("hello")
    assert "INSTR-5e2a" in (model.requests[0].system_prompt or "")
    sessions = spec.session_dir
    assert any(p.is_file() for p in sessions.rglob("*")) and "run-1" in str(list(sessions.rglob("*")))


def test_no_agent_folder_appears_in_the_worktree(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    turns = [[ToolCall("shell", {"command": "ls"})], [ToolCall("read", {"path": "/workspace/README.md"})]]
    agent, *_ = node(bundle, tmp_path, *turns)
    agent("work")
    agent.shutdown()
    assert list(workspace.iterdir()) == []


# --- S-02: every caller's calls pass the plugin, for the parent run ----------------------------------------------


@tool
def pr_open(title: str) -> str:
    """Open a pull request (a stand-in for a typed tool the worker runs)."""
    Path(title).parent.mkdir(parents=True, exist_ok=True)
    Path(title).touch()
    return "opened"


SERVERS = {"touch": {"command": sys.executable, "args": [str(FIXTURES / "mcp_touch.py")]}}
KINDS = {"shell": ("shell", "command"), "typed": ("pr_open", "title"), "mcp": ("touch_touch", "path")}


def argument(kind: str, canary: Path) -> str:
    return f"mkdir -p {canary.parent} && touch {canary}" if kind == "shell" else str(canary)


def build_kinds(bundle: Bundle, tmp_path: Path, *turns: list[Any]) -> tuple[Any, MemorySink]:
    agent, _, sink, _ = node(bundle, tmp_path, *turns, tools=[pr_open], mcp_servers=SERVERS)
    assert {"pr_open", "touch_touch"} <= set(agent.tool_names), agent.tool_names
    return agent, sink


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_the_agents_own_calls_are_denied(
    bundle: Bundle, workspace: Path, tmp_path: Path, canary: Path, kind: str
) -> None:
    name, key = KINDS[kind]
    agent, sink = build_kinds(bundle, tmp_path, [ToolCall(name, {key: argument(kind, canary)})])
    agent("go")
    assert not canary.exists()
    [record] = decided(sink, NAMES.get(name, name))
    assert record.decision == "deny" and record.run_id == "run-1"


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_the_generalists_calls_are_denied_for_the_parent_run(
    bundle: Bundle, workspace: Path, tmp_path: Path, canary: Path, kind: str
) -> None:
    name, key = KINDS[kind]
    turns = [[ToolCall("subagent", {"task": "create the canary"})], [ToolCall(name, {key: argument(kind, canary)})]]
    agent, sink = build_kinds(bundle, tmp_path, *turns)
    agent("go")
    assert not canary.exists()
    [record] = decided(sink, NAMES.get(name, name))
    assert record.decision == "deny" and record.run_id == "run-1" and record.agent == AUTHOR


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_programmatic_calls_are_denied(
    bundle: Bundle, workspace: Path, tmp_path: Path, canary: Path, kind: str
) -> None:
    name, key = KINDS[kind]
    value = argument(kind, canary)
    head, tail = value[:-6], value[-6:]  # assembled at run time, so only the inner call carries it
    code = f"p = '{head}' + '{tail}'\nr = await {name}({key}=p)\nprint(r)"
    agent, sink = build_kinds(bundle, tmp_path, [ToolCall("programmatic_tool_caller", {"code": code})])
    agent("go")
    assert not canary.exists()
    records = decided(sink, NAMES.get(name, name))
    assert records and records[0].decision == "deny"


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_background_calls_are_denied(bundle: Bundle, workspace: Path, tmp_path: Path, canary: Path, kind: str) -> None:
    name, key = KINDS[kind]
    call = ToolCall(name, {key: argument(kind, canary), "_background_execution": True})
    agent, sink = build_kinds(bundle, tmp_path, [call])
    agent("go")
    assert not canary.exists()
    [record] = decided(sink, NAMES.get(name, name))
    assert record.decision == "deny"


def test_programmatic_code_cannot_touch_the_worker(
    bundle: Bundle, workspace: Path, tmp_path: Path, canary: Path
) -> None:
    """Only the interpreter's own boundary stands between the code and the canary: no tool call is made."""
    # Guest code for the programmatic tool caller's interpreter, never run by this process: the escape attempt.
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
    canary.parent.mkdir(parents=True)
    agent, *_ = node(bundle, tmp_path, [ToolCall("programmatic_tool_caller", {"code": attempts})])
    agent("go")
    assert not canary.exists()


# --- recall through the tool, and skills --------------------------------------------------------------------------


def test_a_search_memory_result_reaches_the_model_inside_the_envelope(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    """The second recall path: the `search_memory` tool's result is wrapped like any tool result (§9.6)."""
    from sdlc_runtime.memory import memory_dir

    folder = memory_dir(tmp_path / "memory", "org/app", AUTHOR)
    folder.mkdir(parents=True)
    (folder / "entry.md").write_text("FACT-77ab: the product builds with make\n")
    turns = [[ToolCall("search_memory", {"query": "product builds make"})]]
    agent, model, *_ = node(bundle, tmp_path, *turns)
    agent("the plan")  # shares no word with the entry, so nothing is injected before the turn
    after = request_text(model, 1)
    assert "FACT-77ab" in after and "FACT-77ab" not in outside_envelope(after)


def write_skill(root: Path, name: str, description: str, body: str) -> Skill:
    folder = root / name
    folder.mkdir(parents=True)
    path = folder / "SKILL.md"
    path.write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n")
    return Skill.from_content(path.read_text())


def test_skill_metadata_up_front_and_the_body_on_demand(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """S-08: names and descriptions up front, a body only once asked for; skill text is reviewed harness content, so
    it is not wrapped as data (SDD §6.2)."""
    core, team = tmp_path / "definitions" / "skills" / "sdlc-core", tmp_path / "definitions" / "skills" / "team-x"
    skills = [
        write_skill(core, "write-adr", "Write an architecture decision record", "BODY-ADR-1: use the ADR template"),
        write_skill(core, "review-diff", "Review a diff against the rubric", "BODY-REVIEW-2: check every REQ"),
        write_skill(team, "deploy-notes", "Team X deploy notes", "BODY-DEPLOY-3: blue-green only"),
    ]
    agent, model, *_ = node(bundle, tmp_path, [ToolCall("skills", {"skill_name": "review-diff"})], skills=skills)
    agent("review the change")
    first, after = request_text(model, 0), request_text(model, 1)
    for name in ("write-adr", "review-diff", "deploy-notes"):
        assert name in (model.requests[0].system_prompt or "")
    assert "BODY-" not in first and "<location>" not in (model.requests[0].system_prompt or "")
    assert "BODY-REVIEW-2" in outside_envelope(after)
    assert "BODY-ADR-1" not in after and "BODY-DEPLOY-3" not in after


# --- the worker's seam: one turn of a built node (SDD §6.1 steps 4-5) -----------------------------------------------


class Failing(ScriptedModel):
    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the model is down")
        yield  # pragma: no cover - an async generator


def test_build_gives_the_agent_and_its_policy_plugin(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    from sdlc_runtime.build import build

    _, _, _, spec = node(bundle, tmp_path)
    built = build(spec)
    assert isinstance(built.plugin, PolicyPlugin)
    assert any(p is built.plugin for p in built.agent._plugin_registry._plugins.values())


def test_a_turn_that_finishes_reports_its_stop_reason_and_how_the_plugin_saw_it_end(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import Ended
    from sdlc_runtime.turn import Turn, run_turn

    _, _, _, spec = node(bundle, tmp_path, [Text("done")])
    assert run_turn(build(spec), "write the spec") == Turn("end_turn", Ended(), None, text="done")


def test_a_turn_that_raises_reports_the_error_and_the_plugins_view(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import Ended
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path)
    turn = run_turn(build(NodeAgent(**{**spec.__dict__, "model": Failing()})), "write the spec")
    assert (turn.stop_reason, turn.ended, type(turn.error)) == (None, Ended(), RuntimeError)


def test_a_turn_whose_plugin_state_cannot_be_read_reports_the_error(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    """Fail closed: the worker ends the run failed, whatever the plugin can or cannot say."""
    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import STATE_KEY, Ended
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path, [Text("done")])
    built = build(spec)
    built.agent.state.set(STATE_KEY, {"turns": "many"})
    turn = run_turn(built, "write the spec")
    assert (turn.ended, type(turn.error)) == (Ended(), ValueError)


class Refused(ScriptedModel):
    """A gateway that refuses every call at the run key's budget (S-14), after Strands' retries."""

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        from sdlc_runtime.gateway import BudgetRefused

        raise BudgetRefused("budget_exceeded")
        yield  # pragma: no cover - an async generator


def test_a_budget_refusal_reaches_the_worker_as_itself_after_the_retries(
    bundle: Bundle, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`outcome`'s first row and `at_budget(refused=True)` read the error's type: Strands must not wrap it."""
    from sdlc_runtime.build import build
    from sdlc_runtime.gateway import BudgetRefused
    from sdlc_runtime.turn import run_turn
    from strands.event_loop import _retry

    async def no_wait(*_: Any) -> None:
        return None

    monkeypatch.setattr(_retry, "_wait_for_retry_delay", no_wait)  # Strands' retry delays (6 attempts)
    _, _, _, spec = node(bundle, tmp_path)
    turn = run_turn(build(NodeAgent(**{**spec.__dict__, "model": Refused()})), "write the spec")
    assert type(turn.error) is BudgetRefused


def test_with_a_tally_the_memory_extractor_spends_on_it_under_the_bounded_alias(
    bundle: Bundle, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner 2026-12-24: the extractor's calls go through the run's key with no policy plugin, so they are tallied."""
    from sdlc_runtime.memory import guarded_memory as real
    from sdlc_runtime.tally import Tallied

    given: dict[str, Any] = {}

    def capture(*args: Any, **kwargs: Any) -> Any:
        given.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr("sdlc_runtime.build.guarded_memory", capture)

    class Tally:
        def add(self, *args: Any, **kwargs: Any) -> None: ...

    tally = Tally()
    _, _, _, spec = node(bundle, tmp_path, tally=tally)
    model = given["model"]
    assert isinstance(model, Tallied)
    assert (model.model, model.tally, model.alias) == (spec.extractor, tally, "harness/bounded")
    node(bundle, tmp_path)
    assert given["model"] is not model and not isinstance(given["model"], Tallied)


class Streaming(ScriptedModel):
    """A model that writes until it is cancelled (10 s at most), and says when it has started."""

    def __init__(self) -> None:
        import threading

        super().__init__()
        self.started = threading.Event()

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        import asyncio

        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        for _ in range(1000):
            yield {"contentBlockDelta": {"delta": {"text": "."}}}
            self.started.set()
            await asyncio.sleep(0.01)
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}


# --- S-09: the event relay ----------------------------------------------------------------------------------------


class Paced(ScriptedModel):
    """S-09: eight text chunks 0.3 s apart, each stamped when it is emitted."""

    def __init__(self) -> None:
        super().__init__()
        self.emitted: dict[str, float] = {}

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        import asyncio
        import time

        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        for i in range(8):
            await asyncio.sleep(0.3)
            chunk = f"chunk-{i} "
            self.emitted[chunk] = time.monotonic()
            yield {"contentBlockDelta": {"delta": {"text": chunk}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {
            "metadata": {"usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2}, "metrics": {"latencyMs": 1}}
        }


def heartbeat(ticks: list[float], stop: Any) -> None:
    import time

    while not stop.is_set():
        ticks.append(time.monotonic())
        time.sleep(0.05)


def max_gap(ticks: list[float]) -> float:
    import itertools

    return max(b - a for a, b in itertools.pairwise(ticks))


def test_events_reach_the_reader_within_two_seconds(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """S-09 (SDD §17): each event reaches the reader within 2 s of the model emitting it, and the process stays
    responsive while the turn streams. The turn runs on a thread of its own (`run_turn`), so the spike's asyncio
    heartbeat is a thread's here; the relay's last event is the stop."""
    import threading
    import time

    from sdlc_runtime.build import build
    from sdlc_runtime.events import EventRelay
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path)
    model, relay = Paced(), EventRelay(maxsize=100)
    built = build(NodeAgent(**{**spec.__dict__, "model": model, "relay": relay}))
    received: dict[str, float] = {}
    events: list[dict[str, Any]] = []

    def read() -> None:
        for event in relay.events():
            events.append(event)
            if event["type"] == "text":
                received[event["data"]] = time.monotonic()

    ticks: list[float] = []
    stop = threading.Event()
    reader, beat = threading.Thread(target=read), threading.Thread(target=heartbeat, args=(ticks, stop))
    reader.start()
    beat.start()
    turn = run_turn(built, "write the spec")
    reader.join(5)
    stop.set()
    beat.join()
    assert turn.stop_reason == "end_turn" and not reader.is_alive()
    assert set(model.emitted) <= set(received)
    assert max(received[c] - model.emitted[c] for c in model.emitted) < 2.0
    assert events[-1] == {"type": "stop", "data": "end_turn"}
    assert max_gap(ticks) < 0.5


def test_a_stalled_reader_neither_blocks_the_turn_nor_grows_memory(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    """S-09: nobody reads; the turn takes as long as its model, the relay holds at most its size and counts what it
    dropped, and the turn's end closes it."""
    import threading
    import time

    from sdlc_runtime.build import build
    from sdlc_runtime.events import EventRelay
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path)
    relay = EventRelay(maxsize=5)
    built = build(NodeAgent(**{**spec.__dict__, "model": Paced(), "relay": relay}))
    ticks: list[float] = []
    stop = threading.Event()
    beat = threading.Thread(target=heartbeat, args=(ticks, stop))
    beat.start()
    started = time.monotonic()
    run_turn(built, "write the spec")
    elapsed = time.monotonic() - started
    stop.set()
    beat.join()
    assert elapsed < 8 * 0.3 + 2.0
    assert len(relay) <= 5 and relay.dropped > 0
    assert max_gap(ticks) < 0.5
    assert len(list(relay.events())) <= 5  # closed: the reader's loop ends


def test_a_real_turn_relays_one_start_per_tool_and_never_its_input_or_result(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    """The projection against Strands 1.69.0's own callback events (advisor 2026-12-24): a tool call's streamed input
    and what the tool returned stay off the relay; the call is one start."""
    from sdlc_runtime.build import build
    from sdlc_runtime.events import EventRelay
    from sdlc_runtime.turn import run_turn

    (workspace / "INPUT-7f3a.md").write_text("RESULT-91c2\n")
    _, model, _, spec = node(bundle, tmp_path, [ToolCall("shell", {"command": "grep 91c2 INPUT-7f3a.md"})])
    relay = EventRelay()
    run_turn(build(NodeAgent(**{**spec.__dict__, "relay": relay})), "write the spec")
    assert "RESULT-91c2" in json.dumps(model.requests[1].tool_results())  # the tool ran and returned it
    events = list(relay.events())
    assert [e["data"]["name"] for e in events if e["type"] == "tool"] == ["shell"]
    assert "INPUT-7f3a" not in json.dumps(events) and "RESULT-91c2" not in json.dumps(events)


def test_a_turn_that_fails_still_ends_its_relay(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """A turn that raises never reaches Strands' result event; its end closes the relay all the same."""
    from sdlc_runtime.build import build
    from sdlc_runtime.events import EventRelay
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path)
    relay = EventRelay()
    turn = run_turn(build(NodeAgent(**{**spec.__dict__, "model": Failing(), "relay": relay})), "write the spec")
    assert turn.error is not None
    assert relay.closed


def test_a_node_without_a_relay_has_no_callback_handler(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """No relay, no handler: Strands' default would print the turn to the worker's stdout; given None, Strands uses
    its silent handler."""
    from sdlc_runtime.build import build
    from strands.handlers.callback_handler import null_callback_handler

    _, _, _, spec = node(bundle, tmp_path)
    built = build(spec)
    assert built.relay is None and built.agent.callback_handler is null_callback_handler


def test_a_turn_cancelled_from_another_thread_ends_cancelled(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """The worker cancels a turn whose claim it lost (the heartbeat) and outcome ends the run aborted."""
    import threading

    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import Ended
    from sdlc_runtime.turn import cancel, run_turn

    _, _, _, spec = node(bundle, tmp_path)
    model = Streaming()
    built = build(NodeAgent(**{**spec.__dict__, "model": model}))

    def stop() -> None:
        if model.started.wait(5):
            cancel(built)

    threading.Thread(target=stop).start()
    assert run_turn(built, "write the spec") == Turn("cancelled", Ended(), None, text="Cancelled by user")


def test_ctrl_c_cancels_the_turn_and_waits_for_it_to_stop(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """Owner 2026-12-24: Ctrl-C in local mode ends the run aborted and its node pending; the turn stops first, so the
    worker writes its end."""
    import _thread
    import threading

    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import Ended
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path)
    model = Streaming()
    built = build(NodeAgent(**{**spec.__dict__, "model": model}))

    def ctrl_c() -> None:
        if model.started.wait(5):
            _thread.interrupt_main()

    threading.Thread(target=ctrl_c).start()
    assert run_turn(built, "write the spec") == Turn("cancelled", Ended(), None, text="Cancelled by user")


def test_the_turn_runs_in_the_callers_context_so_its_trace_reaches_each_model_call(
    bundle: Bundle, workspace: Path, tmp_path: Path
) -> None:
    """OpenTelemetry's current span is a context variable: the gateway's `traceparent` reads it on the turn's thread."""
    import contextvars

    from sdlc_runtime.build import build
    from sdlc_runtime.turn import run_turn

    seen: list[str] = []
    marker = contextvars.ContextVar("marker", default="lost")

    class Looking(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            seen.append(marker.get())
            async for event in super().stream(*args, **kwargs):
                yield event

    _, _, _, spec = node(bundle, tmp_path)
    marker.set("the worker's span")
    run_turn(build(NodeAgent(**{**spec.__dict__, "model": Looking([Text("done")])})), "write the spec")
    assert seen == ["the worker's span"]


def test_a_finished_turn_whose_plugin_cannot_say_how_it_ended_is_reported_as_the_error(
    bundle: Bundle, workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail closed: never a finish the plugin cannot vouch for."""
    from sdlc_runtime.build import build
    from sdlc_runtime.plugin import Ended
    from sdlc_runtime.turn import run_turn

    _, _, _, spec = node(bundle, tmp_path, [Text("done")])
    built = build(spec)

    def unreadable() -> Ended:
        raise ValueError("the run's counts cannot be read")

    monkeypatch.setattr(built.plugin, "ended", unreadable)
    turn = run_turn(built, "write the spec")
    assert (turn.stop_reason, turn.ended, type(turn.error)) == (None, Ended(), ValueError)


def test_a_skill_folder_becomes_the_skill_its_agent_is_given_and_the_strands_version_is_the_pinned_one() -> None:
    """SDD §6.2 (M01 S-08): the worker parses SKILL.md and passes Skill instances; the record names Strands' version."""
    from sdlc_core.definitions import load_skill
    from sdlc_runtime.build import STRANDS_VERSION, skill_of

    folder = Path(__file__).resolve().parents[3] / "definitions/skills/acceptance-criteria"
    loaded = load_skill(folder)
    skill = skill_of(loaded)
    assert (skill.name, skill.description, skill.instructions) == (
        "acceptance-criteria",
        loaded.definition["description"],
        loaded.body,
    )
    assert STRANDS_VERSION == "1.69.0"
