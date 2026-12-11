"""S-05 and S-14 against the M01 gateway (spikes/gateway, LiteLLM v1.104.3).

S-05: which Strands provider works through the gateway with spend tags and ``traceparent`` on every call:
the main loop, the memory extractor and a helper agent (the ``web_fetch`` summarizer's shape) each reach the
gateway with the run's tags and their own agent id, and the gateway joins the caller's trace.
S-14: per-run keys: minted with models, MCP tools and a budget; an out-of-grant model and an out-of-grant MCP
tool are refused (nothing reaches the MCP server); the budget stops the key; a revoked key is dead.

The offline tests use the gateway's ``harness/mock`` routes (LiteLLM answers itself, no provider call).
Run with spikes/gateway/up.sh, then M01_GATEWAY_URL and M01_GATEWAY_ADMIN_KEY set.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from m01.gateway import GatewayModel, KeyBroker
from m01.memory import guarded_memory
from m01.policy import Decision, SpikePolicy
from tests.fixtures.otel import SPANS
from tests.fixtures.recorder import Recorder

pytestmark = pytest.mark.gateway

GATEWAY = os.environ.get("M01_GATEWAY_URL", "")
ADMIN = os.environ.get("M01_GATEWAY_ADMIN_KEY", "")
if not (GATEWAY and ADMIN):
    pytest.skip("M01_GATEWAY_URL and M01_GATEWAY_ADMIN_KEY not set", allow_module_level=True)

FIXTURES = Path(__file__).parent / "fixtures"


def trace_id(traceparent: str) -> str:
    return traceparent.split("-")[1]


def wait_for(probe, timeout: float = 40.0, every: float = 2.0):  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value or time.monotonic() > deadline:
            return value
        time.sleep(every)


@pytest.fixture(scope="module")
def broker() -> KeyBroker:
    return KeyBroker(GATEWAY, ADMIN)


@pytest.fixture
def recorder() -> Iterator[Recorder]:
    with Recorder(GATEWAY) as rec:
        yield rec


@pytest.fixture
def run_key(broker: KeyBroker) -> Iterator[str]:
    key = broker.mint("run-s05", models=["harness/mock"], max_budget=1.0)
    yield key
    broker.revoke(key)


# S-05


def test_every_model_call_carries_the_run_tags_and_its_trace(recorder, run_key, broker, workspace, worker_dir):
    from strands_harness import create_harness

    def model(agent_id: str) -> GatewayModel:
        return GatewayModel("harness/mock", base_url=recorder.url, key=run_key, run_id="run-s05", agent_id=agent_id)

    policy = SpikePolicy("run-s05", lambda e: Decision(True, "allowed"))
    memory = guarded_memory(worker_dir / "memory", "org/app", "critic", policy, model=model("memory-extractor"))
    agent = create_harness(model=model("sdlc-core/critic"), plugins=[policy], memory=memory,
                           session={"dir": str(worker_dir / "sessions")}, callback_handler=None)
    SPANS.clear()
    agent("Remember that the product builds with make.")
    agent("And tests run with make test.")

    from strands import Agent
    Agent(model=model("web-fetch-summarizer"), callback_handler=None)("Summarise: a page.")

    chats = wait_for(lambda: [c for c in recorder.chats() if c.headers.get("x-harness-agent-id") == "memory-extractor"]
                     and recorder.chats(), timeout=20)
    agents = {c.headers.get("x-harness-agent-id") for c in chats}
    assert {"sdlc-core/critic", "memory-extractor", "web-fetch-summarizer"} <= agents
    for call in chats:
        assert call.headers.get("x-harness-run-id") == "run-s05"
        assert call.headers.get("traceparent", "").startswith("00-")
    local_traces = {format(s.context.trace_id, "032x") for s in SPANS.get_finished_spans()}
    loop_traces = {trace_id(c.headers["traceparent"]) for c in chats if c.headers["x-harness-agent-id"] == "sdlc-core/critic"}
    assert loop_traces <= local_traces, "the main loop's traceparent names a Strands span"
    assert len({c.headers["traceparent"] for c in chats}) == len(chats), "each call has its own parent span"

    # At the gateway: the spend log carries the tags; the gateway's own spans join the caller's trace.
    logs = wait_for(lambda: [e for e in broker.spend_logs(run_key) if e.get("request_tags")], timeout=60)
    assert logs and all(any("x-harness-run-id: run-s05" == t for t in e["request_tags"]) for e in logs)
    logs_out = subprocess.run(["docker", "logs", "m01-gateway-gateway-1", "--since", "5m"],
                              capture_output=True, text=True)
    gateway_spans = logs_out.stdout + logs_out.stderr  # LiteLLM's console span exporter (OTEL_EXPORTER=console)
    assert all(f"0x{t}" in gateway_spans for t in loop_traces)


# S-14


def test_a_model_outside_the_keys_grant_is_refused(recorder, run_key):
    from strands import Agent

    other = GatewayModel("harness/mock-other", base_url=recorder.url, key=run_key, run_id="run-s05", agent_id="a")
    with pytest.raises(Exception) as refused:
        Agent(model=other, callback_handler=None)("hi")
    assert "is not available for this api key" in str(refused.value).lower()


def test_the_budget_stops_the_key(broker):
    from strands import Agent

    key = broker.mint("run-budget", models=["harness/mock"], max_budget=0.005)  # one call costs 0.003
    outcomes: list[str] = []
    try:
        for _ in range(8):
            try:
                Agent(model=GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="run-budget",
                                         agent_id="a"), callback_handler=None)("hi")
                outcomes.append("ok")
            except Exception as error:  # noqa: BLE001
                outcomes.append("budget" if "budget" in str(error).lower() else f"error:{error}")
                break
            time.sleep(3)
    finally:
        broker.revoke(key)
    print("S-14 budget outcomes:", outcomes, "spend:", broker.key_spend(key))
    assert outcomes[-1] == "budget", outcomes


def test_the_model_reports_what_served_each_call_after_the_call(broker):
    """S-19: LiteLLM passes the gateway's response headers to a per-call logging callback, which runs after
    Strands' AfterModelCallEvent (no inline hook carries them), so the runtime waits for it, never assumes it."""
    from strands import Agent

    key = broker.mint("run-served", models=["harness/mock"], max_budget=1.0)
    model = GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="run-served", agent_id="a")
    try:
        Agent(model=model, callback_handler=None)("hi")
        served = model.wait_served(timeout=5)
    finally:
        broker.revoke(key)
    assert served is not None
    assert (served.alias, served.model, served.provider) == ("harness/mock", "openai/m01-mock", None)


def test_each_model_hears_only_its_own_calls_past_litellms_callback_cap(broker):
    """LiteLLM's per-call callbacks join one process-wide list capped at 30; the model must still learn its own
    served model when 40 models exist and two of them call different routes."""
    from strands import Agent

    key = broker.mint("run-served-many", models=["harness/mock", "harness/mock-other"], max_budget=1.0)
    try:
        models = [GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="r", agent_id=f"a{i}") for i in range(40)]
        other = GatewayModel("harness/mock-other", base_url=GATEWAY, key=key, run_id="r", agent_id="other")
        for model in models[:35]:
            Agent(model=model, callback_handler=None)("hi")
        Agent(model=other, callback_handler=None)("hi")
        Agent(model=models[-1], callback_handler=None)("hi")
        last, mine = models[-1].wait_served(timeout=5), other.wait_served(timeout=5)
        unused = models[36].wait_served(timeout=0.5)
    finally:
        broker.revoke(key)
    assert last is not None and last.alias == "harness/mock"
    assert mine is not None and mine.alias == "harness/mock-other"
    assert unused is None, "a model that made no call heard another model's call"


def test_a_failed_call_reports_nothing_rather_than_the_previous_calls_model(broker):
    """After a served call, a call that fails must not read back the earlier call's model (it would misprice)."""
    from strands import Agent

    key = broker.mint("run-served-fail", models=["harness/mock"], max_budget=1.0)
    model = GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="r", agent_id="a")
    try:
        Agent(model=model, callback_handler=None)("hi")
        first = model.wait_served(timeout=5)
    finally:
        broker.revoke(key)
    with pytest.raises(Exception):
        Agent(model=model, callback_handler=None)("hi")  # the key is revoked
    assert first is not None
    assert model.wait_served(timeout=1) is None


def test_concurrent_calls_on_one_model_each_get_their_own_record_and_leave_nothing_waiting(broker):
    """Strands reads client_args several times per request; only real calls may be expected, each recorded once."""
    from concurrent.futures import ThreadPoolExecutor

    from strands import Agent

    from m01 import gateway

    key = broker.mint("run-served-many-calls", models=["harness/mock"], max_budget=1.0)
    model = GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="r", agent_id="a")
    try:
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(lambda _: Agent(model=model, callback_handler=None)("hi"), range(4)))
        deadline = time.monotonic() + 5
        while len(model.served_calls) < 4 and time.monotonic() < deadline:
            time.sleep(0.1)
    finally:
        broker.revoke(key)
    assert len(model.served_calls) == 4, model.served_calls
    assert all(s.alias == "harness/mock" for s in model.served_calls.values())
    assert not [cid for cid, m in gateway._router()._waiting.items() if m is model], "phantom or unrecorded calls"


BURST = 8


def _burst(key: str, max_tokens: int | None) -> list[tuple[int, str]]:
    """Send BURST calls at once with the run's key (a squad's agents share it), straight to the gateway."""
    import urllib.error
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor

    body = {"model": "harness/mock", "messages": [{"role": "user", "content": "hi"}]}
    if max_tokens is not None:
        body["max_tokens"] = max_tokens

    def call(_: int) -> tuple[int, str]:
        request = urllib.request.Request(
            f"{GATEWAY}/v1/chat/completions", data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )  # fmt: skip
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, ""
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    with ThreadPoolExecutor(BURST) as pool:
        return list(pool.map(call, range(BURST)))


def test_a_burst_is_held_by_reservations_and_some_refusals_are_spurious(broker):
    """LiteLLM reserves each in-flight call's worst-case cost (from max_tokens) against the key's budget. A burst
    therefore overshoots by at most one call, like spaced calls; but a call is refused while recorded spend is still
    under budget (a 422 budget_exceeded that is only the other calls' reservations)."""
    key = broker.mint("run-burst", models=["harness/mock"], max_budget=0.005)  # one call costs about 0.003
    try:
        burst = _burst(key, max_tokens=None)  # no max_tokens: the route's default, a large reservation
        admitted = [code for code, _ in burst if code == 200]
        spend = wait_for(lambda: (s := broker.key_spend(key)) >= 0.0027 * len(admitted) and s, timeout=60)
    finally:
        broker.revoke(key)
    refused = [text for code, text in burst if code != 200]
    print("S-14 burst: admitted", len(admitted), "of", BURST, "spend", spend)
    assert all("budget_exceeded" in text for text in refused), refused
    assert refused, "expected the reservations to refuse part of the burst"
    assert admitted and spend > 0, (admitted, spend)  # spend arrived: a timeout (False) or nan fails here
    assert spend <= 0.005 + 0.003 + 1e-9, spend  # at most one call over, not the calls in flight
    assert spend < 0.005 * len(burst), spend


class OvershootFinding(AssertionError):
    """Raised only by the recorded finding's own bound, so a failed precondition is a failure, never the finding."""


@pytest.mark.xfail(strict=True, raises=OvershootFinding,
                   reason="finding: a reservation below the call's real cost (the mock answers past "
                   "max_tokens) admits about budget/reservation calls of a burst: 3 of 8, spend 0.0084 of 0.005")
def test_a_burst_with_a_small_max_tokens_on_a_tight_budget_still_overshoots_by_at_most_one_call(broker):
    """The recommended setting (a realistic max_tokens) on the same tight budget: small reservations admit more of
    the burst, so this is the case where "at most one call over" could fail."""
    key = broker.mint("run-burst-tight", models=["harness/mock"], max_budget=0.005)  # one call costs about 0.003
    try:
        burst = _burst(key, max_tokens=10)
        admitted = [code for code, _ in burst if code == 200]
        spend = wait_for(lambda: (s := broker.key_spend(key)) >= 0.0027 * len(admitted) and s, timeout=60)
    finally:
        broker.revoke(key)
    print("S-14 burst, max_tokens=10, budget 0.005: admitted", len(admitted), "of", BURST, "spend", spend)
    assert all("budget_exceeded" in text for code, text in burst if code != 200), burst
    assert admitted and spend > 0, (admitted, spend)
    if spend > 0.005 + 0.003 + 1e-9:
        raise OvershootFinding((len(admitted), spend))


def test_a_burst_with_a_small_max_tokens_is_admitted(broker):
    """The control: the same burst with max_tokens=10 reserves little, so every call is admitted."""
    key = broker.mint("run-burst-small", models=["harness/mock"], max_budget=0.05)
    try:
        burst = _burst(key, max_tokens=10)
    finally:
        broker.revoke(key)
    assert [code for code, _ in burst] == [200] * BURST, burst


def test_a_revoked_key_is_dead(broker):
    from strands import Agent

    key = broker.mint("run-revoke", models=["harness/mock"], max_budget=1.0)
    Agent(model=GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="r", agent_id="a"),
          callback_handler=None)("hi")
    broker.revoke(key)
    with pytest.raises(Exception) as refused:
        Agent(model=GatewayModel("harness/mock", base_url=GATEWAY, key=key, run_id="r", agent_id="a"),
              callback_handler=None)("hi")
    assert "401" in str(refused.value) or "invalid" in str(refused.value).lower() or "auth" in str(refused.value).lower()


@pytest.fixture
def mcp_server(tmp_path: Path, broker: KeyBroker) -> Iterator[Path]:
    log = tmp_path / "mcp.log"
    log.touch()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(FIXTURES / "mcp_http.py"), str(log), str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_for(lambda: socket.socket().connect_ex(("127.0.0.1", port)) == 0, timeout=15, every=0.3)
        broker.register_mcp_server("m01files", f"http://host.docker.internal:{port}/mcp", ["note", "wipe"])
        yield log
    finally:
        broker.remove_mcp_server("m01files")
        proc.terminate()


def test_an_mcp_tool_outside_the_keys_grant_is_refused_and_never_arrives(broker, mcp_server):
    from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
    from strands.tools.mcp import MCPClient

    # Minted after the server is registered: v1.104.3 drops grants naming unregistered servers (carried M15).
    key = broker.mint("run-mcp", models=["harness/mock"], max_budget=1.0, mcp_tools={"m01files": ["note"]})
    try:
        def transport():  # type: ignore[no-untyped-def]
            client = create_mcp_http_client(headers={"Authorization": f"Bearer {key}"})
            return streamable_http_client(f"{GATEWAY}/mcp/m01files", http_client=client)

        with MCPClient(transport) as client:
            names = wait_for(lambda: [t.tool_name for t in client.list_tools_sync()], timeout=20)
            print("S-14 tools listed for the key:", names)
            note = next(n for n in names if n.endswith("note"))
            ok = client.call_tool_sync("t1", note, {"text": "hello"})
            assert ok["status"] == "success", ok
            wipe = note.removesuffix("note") + "wipe"
            refused = client.call_tool_sync("t2", wipe, {})
            assert refused["status"] == "error", refused
            print("S-14 refusal shape:", json.dumps(refused)[:300])
        assert mcp_server.read_text().splitlines() == ["note:hello"]

        broker.revoke(key)
        with pytest.raises(Exception), MCPClient(transport) as dead:  # noqa: B017
            dead.list_tools_sync()
    finally:
        broker.revoke(key)


def test_a_key_without_mcp_grants_reaches_no_server(broker, mcp_server):
    from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
    from strands.tools.mcp import MCPClient

    key = broker.mint("run-no-mcp", models=["harness/mock"], max_budget=1.0)  # no object_permission servers
    try:
        def transport():  # type: ignore[no-untyped-def]
            client = create_mcp_http_client(headers={"Authorization": f"Bearer {key}"})
            return streamable_http_client(f"{GATEWAY}/mcp/m01files", http_client=client)

        with pytest.raises(Exception), MCPClient(transport) as client:  # noqa: B017
            client.list_tools_sync()
        assert mcp_server.read_text() == ""
    finally:
        broker.revoke(key)


# S-17 at the gateway: the body that reached the gateway holds a tool result only inside the envelope.


class _ScriptedThroughGateway(GatewayModel):
    """Sends each real request to the gateway (so the recorder holds its body), then answers from a script: the
    gateway's mock model cannot ask for a tool."""

    def __init__(self, responder, alias: str, **kwargs):  # type: ignore[no-untyped-def]
        super().__init__(alias, **kwargs)
        from m01.fake_model import ScriptedModel

        self._script = ScriptedModel(responder)

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):  # type: ignore[no-untyped-def,override]
        async for _ in super().stream(messages, tool_specs, system_prompt, **kwargs):
            pass
        async for event in self._script.stream(messages, tool_specs, system_prompt, **kwargs):
            yield event


def _tool_texts(body) -> list[str]:  # type: ignore[no-untyped-def]
    texts = []
    for message in body.get("messages", []):
        if message.get("role") != "tool":
            continue
        content = message.get("content")
        texts += [content] if isinstance(content, str) else [c.get("text", "") for c in content or []]
    return texts


@pytest.mark.parametrize("wrap", [True, False], ids=["wrapped", "control-unwrapped"])
def test_a_tool_result_reaches_the_gateway_only_inside_the_envelope(recorder, run_key, workspace, worker_dir, wrap):
    from strands_harness import create_harness

    from m01.fake_model import Call, script
    from tests.test_s17_result_envelope import MARK, PLANTED, outside_envelope

    (workspace / "data.txt").write_text(f"{MARK}\n{PLANTED}\n")
    agent_id = "s17-" + ("wrapped" if wrap else "control")
    model = _ScriptedThroughGateway(script([Call("read", {"path": str(workspace / "data.txt")})]), "harness/mock",
                                    base_url=recorder.url, key=run_key, run_id="run-s17", agent_id=agent_id)
    policy = SpikePolicy("run-s17", lambda name, args: Decision(True, "allowed"), wrap_results=wrap)
    agent = create_harness(model=model, plugins=[policy], session={"dir": str(worker_dir / "sessions")},
                           memory={"dir": str(worker_dir / "memory")}, callback_handler=None)
    agent("go")
    texts = [t for c in recorder.chats() if c.headers.get("x-harness-agent-id") == agent_id
             for t in _tool_texts(c.body) if MARK in t]
    assert texts, "no request carried the tool result to the gateway"
    leaked = [t for t in texts if MARK in outside_envelope(t)]
    assert not leaked if wrap else leaked, texts
