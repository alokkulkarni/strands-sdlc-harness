"""The gateway, its provisioning and the key broker against the pinned LiteLLM image (ADR-0015 decision 7, D-94,
D-98). The gateway serves the render unmodified; a stub answers on the signer's alias, so a model call that the key
may make is a real 200 through a rendered alias. Keys are asserted by what they can do, not by what /key/info says.
Marked `docker`: run with `uv run pytest -m docker`."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from ruamel.yaml import YAML
from sdlc_runtime.build import EXTRACTOR
from sdlc_worker.broker import Broker, configure, make_server
from sdlc_worker.broker_keys import BrokerError, BrokerKeys
from sdlc_worker.compose import SUMMARIZER
from sdlc_worker.gateway_admin import admin_api, provision_teams, reconcile_mcp_servers
from sdlc_worker.gateway_config import main as gateway_config
from sdlc_worker.run import KeyAsk
from test_gateway_cli import platform

pytestmark = pytest.mark.docker

ROOT = Path(__file__).resolve().parents[3]
SERVICES = YAML(typ="safe").load((ROOT / "docker/compose.yaml").read_text())["services"]
GATEWAY_IMAGE = SERVICES["gateway"]["image"]
DB_IMAGE = SERVICES["gateway-db"]["image"]
CEILING = 5.0
# compose's grant for a node routed to harness/coding (compose.py: the route, the extractor and the summarizer)
GRANT = tuple(sorted({"harness/coding", EXTRACTOR, SUMMARIZER}))
OTHER = "harness/reasoning"  # a model of the squad's team the key does not hold

STUB = """
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        model = body.get("model", "m")
        if self.path.endswith("/messages"):
            out = {"id": "msg_1", "type": "message", "role": "assistant", "model": model,
                   "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
                   "usage": {"input_tokens": 1, "output_tokens": 1}}
        elif self.path.endswith("/chat/completions"):
            answer = {"role": "assistant", "content": "ok"}
            out = {"id": "c1", "object": "chat.completion", "created": 0, "model": model,
                   "choices": [{"index": 0, "message": answer, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
        else:
            self.send_response(404)
            self.end_headers()
            return
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
"""

MCP_SERVER = """
from mcp.server.mcpserver import MCPServer

server = MCPServer("probe")

@server.tool()
def read_a() -> str:
    return "a"

@server.tool()
def write_b() -> str:
    return "b"

@server.tool()
def drop_c() -> str:
    return "c"

server.run(transport="streamable-http", host="0.0.0.0", port=7430)
"""


def docker(*args: str, env: Mapping[str, str] | None = None, check: bool = True) -> str:
    done = subprocess.run(  # docker, with arguments this module builds
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        timeout=300,
        env={**os.environ, **(env or {})},
    )
    if check and done.returncode:
        raise AssertionError(f"docker {args[0]} failed: {done.stderr[-800:]}")
    return done.stdout.strip()


def listens(container: str, port: int) -> bool:
    """Whether something in `container` accepts connections on `port`."""
    probe = f"import socket; socket.create_connection(('127.0.0.1', {port}), timeout=2)"
    done = subprocess.run(  # docker, with arguments this module builds
        ["docker", "exec", container, "python3", "-c", probe],  # noqa: S607
        capture_output=True,
        timeout=30,
    )
    return done.returncode == 0


def secret_file(path: Path, text: str) -> Path:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as f:
        f.write(text + "\n")
    return path


def wait(what: str, ready: Any, seconds: float, logs: str = "") -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if ready():
                return
        except (httpx.HTTPError, OSError):
            pass
        time.sleep(1)
    tail = docker("logs", "--tail", "40", logs, check=False) if logs else ""
    raise AssertionError(f"{what} not ready in {seconds:.0f} s\n{tail}")


def serve(broker: Broker) -> tuple[str, Any]:
    server = make_server(broker, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", server


@dataclass
class Stack:
    gateway: str
    master: str
    credential: str
    secrets: Path
    rendered: Path
    network: str
    tag: str
    provisioned: tuple[int, list[str]]
    broker: str = ""
    servers: list[Any] = field(default_factory=list)

    def keys(self, url: str | None = None) -> BrokerKeys:
        return BrokerKeys(url or self.broker, self.credential)

    def env(self) -> dict[str, str]:
        return {
            "SDLC_BROKER_GATEWAY_URL": self.gateway,
            "SDLC_BROKER_KEY_FILE": str(self.secrets / "broker-key"),
            "SDLC_BROKER_CREDENTIAL_HASH_FILE": str(self.secrets / "broker-credential.hash"),
            "SDLC_BROKER_TEAMS": str(self.rendered / "teams.json"),
            "SDLC_BROKER_RUN_CEILING_USD": str(CEILING),
        }

    def admin(self, method: str, path: str, body: Any = None) -> httpx.Response:
        return httpx.request(
            method, f"{self.gateway}{path}", headers={"Authorization": f"Bearer {self.master}"}, json=body, timeout=60
        )


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    base = tmp_path_factory.mktemp("gateway")
    tag = secrets.token_hex(4)
    network, db, signer, mcp, gateway = (f"sdlc-gw-{x}-{tag}" for x in ("net", "db", "signer", "mcp", "gateway"))
    held = base / "secrets"
    held.mkdir(mode=0o700)
    rendered = base / "rendered"
    (base / "stub.py").write_text(STUB)
    (base / "mcp_probe.py").write_text(MCP_SERVER)
    master, password, credential = secrets.token_hex(24), secrets.token_hex(16), secrets.token_urlsafe(36)
    secret_file(held / "broker-credential.hash", hashlib.sha256(credential.encode()).hexdigest())
    made = [db, signer, mcp, gateway]
    stack: Stack | None = None
    try:
        docker("network", "create", network)
        docker(
            "run", "-d", "--name", db, "--network", network, "--network-alias", "gateway-db",
            "-e", "POSTGRES_USER=litellm", "-e", "POSTGRES_DB=litellm", "-e", "POSTGRES_PASSWORD", DB_IMAGE,
            env={"POSTGRES_PASSWORD": password},
        )  # fmt: skip
        for name, alias, script in ((signer, "agentcore-signer", "stub.py"), (mcp, "mcp-probe", "mcp_probe.py")):
            docker(
                "run", "-d", "--name", name, "--network", network, "--network-alias", alias,
                "-v", f"{base / script}:/app/{script}:ro",
                "--entrypoint", "python3", GATEWAY_IMAGE, "-u", f"/app/{script}",
            )  # fmt: skip
        render = ["--root", str(ROOT), "--out", str(rendered), "--mcp", "--platform", str(platform(base))]
        assert gateway_config(render, out=lambda _: None) == 0
        wait("the database", lambda: docker("exec", db, "pg_isready", "-U", "litellm", check=False).endswith(
            "accepting connections"), 60)  # fmt: skip
        for name, port in ((signer, 8080), (mcp, 7430)):
            wait(name, lambda n=name, p=port: listens(n, p), 60, name)
        docker(
            "run", "-d", "--name", gateway, "--network", network, "--network-alias", "gateway",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "-p", "127.0.0.1::4000",
            "-v", f"{rendered}:/app/config:ro", "-e", "LITELLM_MASTER_KEY", "-e", "DATABASE_URL",
            "--entrypoint", "litellm", GATEWAY_IMAGE, "--config", "/app/config/litellm.yaml", "--port", "4000",
            env={"LITELLM_MASTER_KEY": master, "DATABASE_URL": f"postgresql://litellm:{password}@gateway-db:5432/litellm"},
        )  # fmt: skip
        url = "http://" + docker("port", gateway, "4000").splitlines()[0]
        wait("the gateway", lambda: httpx.get(f"{url}/health/liveliness", timeout=5).status_code == 200, 240, gateway)
        admin = {"SDLC_GATEWAY_ADMIN_KEY": master}
        args = [*render, "--admin-url", url, "--broker-key", str(held / "broker-key")]
        first: list[str] = []
        code = gateway_config(args, out=first.append, env=admin)  # no call in an assert: its arguments hold the key
        assert code == 0, "\n".join(first)
        second: list[str] = []
        code = gateway_config(args, out=second.append, env=admin)
        stack = Stack(url, master, credential, held, rendered, network, tag, (code, second))
        broker = configure(stack.env())
        broker.admin.refresh(time.time())
        stack.broker, server = serve(broker)
        stack.servers.append(server)
        yield stack
    finally:
        for server in stack.servers if stack else ():
            server.shutdown()
            server.server_close()
        docker("rm", "-f", *made, f"sdlc-gw-broker-{tag}", check=False)
        docker("network", "rm", network, check=False)


def ask(squad: str = "payments/accounts", models: tuple[str, ...] = GRANT, **over: Any) -> KeyAsk:
    fields: dict[str, Any] = {
        "run_id": f"run-{secrets.token_hex(3)}",
        "squad": squad,
        "models": models,
        "mcp": {},
        "budget_usd": 1.0,
        "spent_usd": 0.0,
        "minutes": 30,
        "metadata": {"change": "CHG-0001", "node": "N-01", "agent": "orchestrator", "squadSession": "S-1"},
    }
    return KeyAsk(**{**fields, **over})


def chat(stack: Stack, key: str, model: str) -> int:
    body = {"model": model, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 5}
    headers = {"Authorization": f"Bearer {key}"}
    return httpx.post(f"{stack.gateway}/v1/chat/completions", headers=headers, json=body, timeout=60).status_code


def test_provisioning_a_second_time_changes_nothing_and_keeps_the_brokers_key(stack: Stack) -> None:
    """The reconcile converges: run again over its own result it writes nothing and keeps the key (no loop)."""
    code, lines = stack.provisioned
    said = "\n".join(line for line in lines if not line.startswith(("wrote ", "warning: ")))
    assert code == 0, said
    assert "the gateway's MCP servers: nothing to do" in said and "the broker's key: kept" in said, said
    assert not any(word in said for word in ("created", "deleted", "minted", "error")), said


def test_a_worker_composed_key_answers_on_its_models_and_is_refused_on_others_and_every_admin_route(
    stack: Stack,
) -> None:
    key = stack.keys().mint(ask())
    for model in GRANT:
        assert chat(stack, key, model) == 200, model
    assert chat(stack, key, OTHER) in (401, 403)
    headers = {"Authorization": f"Bearer {key}"}
    for method, path, body in (
        ("POST", "/key/generate", {"models": [OTHER]}),
        ("POST", "/user/new", {"user_role": "proxy_admin"}),
        ("POST", "/team/new", {"team_alias": "x"}),
        ("GET", "/key/list", None),
        ("POST", "/key/delete", {"keys": ["0" * 64]}),
    ):
        answer = httpx.request(method, f"{stack.gateway}{path}", headers=headers, json=body, timeout=30)
        assert answer.status_code in (401, 403), (path, answer.status_code)


def test_a_revoked_key_is_refused_at_once(stack: Stack) -> None:
    keys = stack.keys()
    key = keys.mint(ask())
    assert chat(stack, key, "harness/coding") == 200
    keys.revoke(key)
    assert chat(stack, key, "harness/coding") in (401, 403)


def test_the_broker_mints_only_in_the_squads_team_never_admin_nor_open_routes_nor_past_its_ceiling(
    stack: Stack,
) -> None:
    keys = stack.keys()
    for refused in (
        ask(squad="payments/nobody"),
        ask(models=("harness/not-a-model",)),
        ask(budget_usd=CEILING + 1),
        ask(mcp={"github": ("get_file",)}),
    ):
        with pytest.raises(BrokerError):
            keys.mint(refused)
    key = keys.mint(ask())
    info = stack.admin("GET", f"/key/info?key={hashlib.sha256(key.encode()).hexdigest()}").json()["info"]
    assert info["team_id"] == "payments/accounts" and info["allowed_routes"] == ["llm_api_routes"]
    assert sorted(info["models"]) == list(GRANT) and info["max_budget"] == 1.0
    assert info.get("user_id") is None  # not a user's key: no role to inherit


def test_a_model_the_provisioning_takes_from_a_team_is_refused_at_once_to_a_live_key(stack: Stack) -> None:
    """controls.docker.test.ts:135, the team half: the team as provisioned (its monthly budget), then a provisioning
    that takes a model from it refuses that model to a run key that holds it, within 5 s; put back, it answers."""
    teams = json.loads((stack.rendered / "teams.json").read_text())["teams"]
    accounts = next(t for t in teams if t["team_id"] == "payments/accounts")
    info = stack.admin("GET", "/team/info?team_id=payments%2Faccounts").json()["team_info"]
    assert (info["max_budget"], info["budget_duration"]) == (accounts["max_budget"], "1mo")
    admin = admin_api(stack.gateway, stack.master)
    key = stack.keys().mint(ask())
    narrowed = {**accounts, "models": [m for m in accounts["models"] if m != "harness/coding"]}
    try:
        assert provision_teams([narrowed], admin).problems == []
        code = 0
        for _ in range(10):
            code = chat(stack, key, "harness/coding")
            if code in (401, 403):
                break
            time.sleep(0.5)
        assert code in (401, 403)
        assert chat(stack, key, SUMMARIZER) == 200
    finally:
        assert provision_teams([accounts], admin).problems == []
    code = 0
    for _ in range(10):
        code = chat(stack, key, "harness/coding")
        if code == 200:
            break
        time.sleep(0.5)
    assert code == 200


ENTRY: dict[str, Any] = {  # a rendered MCP server entry's fields (the golden render), reaching the test's server
    "url": "http://mcp-probe:7430/mcp",
    "transport": "http",
    "description": "the test's MCP server",
    "allowed_tools": ["read_a", "write_b"],
    "extra_headers": ["x-harness-change-id"],
    "max_concurrent_requests": 5,
}
TEAM_GRANT = {"mcp_servers": ["probe"], "mcp_tool_permissions": {"probe": ["read_a", "write_b"]}}


class McpSession:
    """One MCP session over the gateway with `key`, initialised at once; a call is True only when it answers content."""

    def __init__(self, gateway: str, key: str) -> None:
        self._client = httpx.Client(base_url=gateway, timeout=60)
        self._headers = {"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}
        self._id = 0
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        opened = self._rpc("initialize", hello)
        self.status = opened.status_code
        self._headers |= {"mcp-session-id": opened.headers["mcp-session-id"]} if self.status == 200 else {}
        if self.status == 200:
            ready = {"jsonrpc": "2.0", "method": "notifications/initialized"}
            self._client.post("/mcp/", headers=self._headers, json=ready)

    def _rpc(self, method: str, params: dict[str, Any]) -> httpx.Response:
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}
        return self._client.post("/mcp/", headers=self._headers, json=body)

    @staticmethod
    def _body(answer: httpx.Response) -> Any:
        data = [line[5:].strip() for line in answer.text.splitlines() if line.startswith("data:")]
        return json.loads(data[-1]) if data else None

    def tools(self) -> list[str]:
        result = (self._body(self._rpc("tools/list", {})) or {}).get("result") or {}
        return sorted(t["name"] for t in result.get("tools", []))

    def call(self, tool: str) -> bool:
        answer = self._rpc("tools/call", {"name": tool, "arguments": {}})
        body = self._body(answer) if answer.status_code == 200 else None
        done = body.get("result") if isinstance(body, dict) else None
        return bool(done and not done.get("isError") and done.get("content"))

    def close(self) -> None:
        self._client.close()


def calls(stack: Stack, key: str, *tools: str) -> dict[str, bool]:
    session = McpSession(stack.gateway, key)
    try:
        return {tool: session.call(tool) for tool in tools}
    finally:
        session.close()


@pytest.fixture(scope="module")
def probe(stack: Stack) -> BrokerKeys:
    """mcp.docker.test.ts:296: the server registered by the reconcile through the admin API (never the config file),
    granted to a squad team of the test's, and a broker that knows that team."""
    done = reconcile_mcp_servers({"probe": ENTRY}, admin_api(stack.gateway, stack.master))
    assert (done.created, done.problems) == (["probe"], []), done
    team = {"team_id": "test/mcp", "team_alias": "test/mcp", "models": list(GRANT), "object_permission": TEAM_GRANT}
    assert stack.admin("POST", "/team/new", team).status_code == 200
    teams = json.loads((stack.rendered / "teams.json").read_text())
    teams["teams"].append(team)
    given = configure(stack.env())
    broker = Broker(given.admin, teams, given.ceiling_usd, given.credential_hash)
    broker.admin.refresh(time.time())
    url, server = serve(broker)
    stack.servers.append(server)
    return stack.keys(url)


def mcp_key(keys: BrokerKeys, *tools: str) -> str:
    return keys.mint(ask(squad="test/mcp", mcp={"probe": tools}))


def test_a_key_sees_its_granted_tools_by_the_servers_prefix_and_a_call_outside_its_grant_is_refused(
    stack: Stack, probe: BrokerKeys
) -> None:
    """:306, :342, :364: the key lists only its tool, named `<server>-<tool>`; the team's other tool and a tool the
    server does not allow are refused."""
    key = mcp_key(probe, "read_a")
    session = McpSession(stack.gateway, key)
    try:
        assert session.tools() == ["probe-read_a"]
    finally:
        session.close()
    assert calls(stack, key, "probe-read_a", "probe-write_b", "probe-drop_c") == {
        "probe-read_a": True,
        "probe-write_b": False,
        "probe-drop_c": False,
    }


def test_a_narrower_entry_is_applied_at_once_by_put_then_put_back(stack: Stack, probe: BrokerKeys) -> None:
    """:414: a tool that leaves the rendered entry leaves the gateway at the next reconcile, for a key granted it."""
    admin = admin_api(stack.gateway, stack.master)
    key = mcp_key(probe, "read_a", "write_b")
    assert calls(stack, key, "probe-write_b") == {"probe-write_b": True}
    narrowed = reconcile_mcp_servers({"probe": {**ENTRY, "allowed_tools": ["read_a"]}}, admin)
    assert (narrowed.updated, narrowed.problems) == (["probe"], []), narrowed
    assert calls(stack, key, "probe-read_a", "probe-write_b") == {"probe-read_a": True, "probe-write_b": False}
    back = reconcile_mcp_servers({"probe": ENTRY}, admin)
    assert (back.updated, back.problems) == (["probe"], []), back
    assert calls(stack, key, "probe-write_b") == {"probe-write_b": True}


def test_the_kill_switch_removes_a_server_at_once_and_a_key_from_before_it_returns_keeps_its_own_grant(
    stack: Stack, probe: BrokerKeys
) -> None:
    """:478: a server the registry no longer serves leaves at once; an open session's next call and a new session are
    refused. Registered again, a key minted before keeps its own narrow grant, by the server's name: pinned, since
    upstream's :395 saw a key minted before its server first existed lose its grant to its team's wider one (see the
    ledger)."""
    admin = admin_api(stack.gateway, stack.master)
    key = mcp_key(probe, "read_a")
    open_session = McpSession(stack.gateway, key)
    try:
        assert open_session.status == 200
        killed = reconcile_mcp_servers({}, admin)
        assert (killed.deleted, killed.problems) == (["probe"], []), killed
        assert not open_session.call("probe-read_a")
    finally:
        open_session.close()
    fresh = McpSession(stack.gateway, key)
    try:
        assert fresh.status != 200 or not fresh.call("probe-read_a")
    finally:
        fresh.close()
    again = reconcile_mcp_servers({"probe": ENTRY}, admin)
    assert (again.created, again.problems) == (["probe"], []), again
    token = hashlib.sha256(key.encode()).hexdigest()
    held = stack.admin("GET", f"/key/info?key={token}").json()["info"]["object_permission"]
    assert (held["mcp_servers"], held["mcp_tool_permissions"]) == (["probe"], {"probe": ["read_a"]})
    assert calls(stack, key, "probe-read_a", "probe-write_b") == {"probe-read_a": True, "probe-write_b": False}


def test_the_broker_runs_as_compose_starts_it_and_mints_a_working_key(stack: Stack) -> None:
    """The pinned image's python3 runs broker.py, with every capability dropped, and reads its two secrets as compose
    mounts them (file secrets are read-only bind mounts at /run/secrets/<name>)."""
    name = f"sdlc-gw-broker-{stack.tag}"
    spec = SERVICES["key-broker"]
    env = {k: v for k, v in spec["environment"].items() if k != "SDLC_BROKER_RUN_CEILING_USD"}
    docker(
        "run", "-d", "--name", name, "--network", stack.network, "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges:true", "-p", "127.0.0.1::8090",
        "-v", f"{ROOT / 'backend/sdlc_worker/src/sdlc_worker/broker.py'}:/app/broker.py:ro",
        "-v", f"{stack.rendered}:/app/config:ro",
        "-v", f"{stack.secrets / 'broker-key'}:/run/secrets/broker_key:ro",
        "-v", f"{stack.secrets / 'broker-credential.hash'}:/run/secrets/broker_credential_hash:ro",
        *(a for k, v in env.items() for a in ("-e", f"{k}={v}")), "-e", f"SDLC_BROKER_RUN_CEILING_USD={CEILING}",
        "--entrypoint", spec["entrypoint"][0], GATEWAY_IMAGE, *spec["entrypoint"][1:],
    )  # fmt: skip
    url = "http://" + docker("port", name, "8090").splitlines()[0]
    wait("the broker", lambda: httpx.get(f"{url}/health", timeout=5).status_code == 200, 60, name)
    key = stack.keys(url).mint(ask())
    assert chat(stack, key, "harness/coding") == 200
