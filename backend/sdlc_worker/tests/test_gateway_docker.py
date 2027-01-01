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


def test_an_mcp_call_outside_the_keys_grant_is_refused(stack: Stack) -> None:
    """A squad's team holds a served MCP server and two of its tools; the broker narrows a run's key to the one it
    asks for. That tool answers; the team's other tool and the server's unlisted tool are refused."""
    served = stack.admin(
        "POST",
        "/v1/mcp/server",
        {
            "server_name": "probe",
            "alias": "probe",
            "url": "http://mcp-probe:7430/mcp",
            "transport": "http",
            "allowed_tools": ["read_a", "write_b"],
            "allow_all_keys": False,
        },
    )
    assert served.status_code in (200, 201), served.text[:300]
    grant = {"mcp_servers": ["probe"], "mcp_tool_permissions": {"probe": ["read_a", "write_b"]}}
    team = {"team_id": "test/mcp", "team_alias": "test/mcp", "models": list(GRANT), "object_permission": grant}
    assert stack.admin("POST", "/team/new", team).status_code == 200
    teams = json.loads((stack.rendered / "teams.json").read_text())
    teams["teams"].append(team)
    broker = configure(stack.env())
    broker = Broker(broker.admin, teams, broker.ceiling_usd, broker.credential_hash)
    broker.admin.refresh(time.time())
    url, server = serve(broker)
    stack.servers.append(server)
    key = stack.keys(url).mint(ask(squad="test/mcp", mcp={"probe": ("read_a",)}))
    calls = mcp_calls(stack.gateway, key, ("probe-read_a", "probe-write_b", "probe-drop_c"))
    assert calls == {"probe-read_a": True, "probe-write_b": False, "probe-drop_c": False}


def mcp_calls(gateway: str, key: str, tools: tuple[str, ...]) -> dict[str, bool]:
    """Each tool called over the gateway's MCP endpoint with `key`: True when it answered with content."""
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"}

    def rpc(client: httpx.Client, payload: dict[str, Any], session: str | None) -> httpx.Response:
        held = {"mcp-session-id": session} if session else {}
        return client.post("/mcp/", headers={**headers, **held}, json=payload)

    def body(answer: httpx.Response) -> Any:
        data = [line[5:].strip() for line in answer.text.splitlines() if line.startswith("data:")]
        return json.loads(data[-1]) if data else (answer.json() if answer.text.strip().startswith("{") else None)

    out: dict[str, bool] = {}
    with httpx.Client(base_url=gateway, timeout=60) as client:
        hello = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}
        opened = rpc(client, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": hello}, None)
        session = opened.headers.get("mcp-session-id")
        rpc(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
        for i, tool in enumerate(tools, start=2):
            call = {"name": tool, "arguments": {}}
            answer = rpc(client, {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": call}, session)
            result = body(answer) if answer.status_code == 200 else None
            done = result.get("result") if isinstance(result, dict) else None
            out[tool] = bool(done and not done.get("isError") and done.get("content"))
    return out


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
