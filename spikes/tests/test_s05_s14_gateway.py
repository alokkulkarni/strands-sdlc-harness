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
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from m01.gateway import GatewayModel, KeyBroker
from m01.memory import guarded_memory
from m01.policy import Decision, SpikePolicy
from tests.fixtures.recorder import Recorder

pytestmark = pytest.mark.gateway

GATEWAY = os.environ.get("M01_GATEWAY_URL", "")
ADMIN = os.environ.get("M01_GATEWAY_ADMIN_KEY", "")
if not (GATEWAY and ADMIN):
    pytest.skip("M01_GATEWAY_URL and M01_GATEWAY_ADMIN_KEY not set", allow_module_level=True)

FIXTURES = Path(__file__).parent / "fixtures"
SPANS = InMemorySpanExporter()
if not isinstance(trace.get_tracer_provider(), TracerProvider):
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(SPANS))
    trace.set_tracer_provider(provider)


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
