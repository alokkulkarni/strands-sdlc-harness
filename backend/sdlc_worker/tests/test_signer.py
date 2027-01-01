"""The SigV4 hop (D-27), offline: what it sends upstream. No AWS call; the upstream connection is a fake. Moved from
spikes/tests with the signer (owner 2027-01-01: `docker/gateway/signer.py`, tests under backend/ so the gate runs them).

Found against the live gateway: a GET sent with an empty body (``b""``, so ``Content-Length: 0``) is refused 400 by
the gateway's front end, while the same GET with no body is served. The hop must send no body when it got none.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from botocore.credentials import Credentials  # type: ignore[import-untyped]  # with litellm; the signer's image has it

SIGNER = Path(__file__).resolve().parents[3] / "docker" / "gateway" / "signer.py"


class _Response:
    status = 200

    def getheader(self, name: str, default: str | None = None) -> str | None:
        return "application/json" if name.lower() == "content-type" else default

    def getheaders(self) -> list[tuple[str, str]]:
        return [("content-type", "application/json")]

    def read(self) -> bytes:
        return b'{"id":"msg_bdrk_1","model":"m"}'


class _Upstream:
    sent: ClassVar[list[tuple[str, str, Any, dict[str, str]]]] = []
    timeouts: ClassVar[list[float]] = []

    def __init__(self, host: str, timeout: float) -> None:
        self.timeouts.append(timeout)

    def request(self, method: str, path: str, body: Any, headers: dict[str, str]) -> None:
        self.sent.append((method, path, body, headers))

    def getresponse(self) -> _Response:
        return _Response()

    def close(self) -> None:
        pass


@pytest.fixture
def hop(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("AGENTCORE_GATEWAY_URL", "https://gw.example.invalid")
    spec = importlib.util.spec_from_file_location("agentcore_signer_under_test", SIGNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setitem(__import__("sys").modules, "agentcore_signer_under_test", module)  # the cases below read it
    # Only the hop's own view of http.client: the test client (urllib) keeps the real one.
    monkeypatch.setattr(module, "http", SimpleNamespace(client=SimpleNamespace(HTTPSConnection=_Upstream)))
    monkeypatch.setattr(module.SESSION, "get_credentials", lambda: Credentials("AKIDEXAMPLE", "not-a-secret"))
    _Upstream.sent, _Upstream.timeouts = [], []
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_a_get_is_forwarded_with_no_body(hop: str) -> None:
    urllib.request.urlopen(f"{hop}/inference/v1/models", timeout=10).read()  # noqa: S310 - the hop under test, on this machine
    method, path, body, headers = _Upstream.sent[-1]
    assert (method, path) == ("GET", "/inference/v1/models")
    assert body is None, f"a GET must carry no body upstream, got {body!r}"
    assert "content-length" not in {k.lower() for k in headers}


def test_a_post_is_forwarded_with_its_body(hop: str) -> None:
    payload = b'{"model":"harness-fast","messages":[]}'
    request = urllib.request.Request(  # noqa: S310 - the hop under test, on this machine
        f"{hop}/inference/v1/messages", data=payload, method="POST", headers={"content-type": "application/json"}
    )
    urllib.request.urlopen(request, timeout=10).read()  # noqa: S310 - the hop under test, on this machine
    method, _, body, _ = _Upstream.sent[-1]
    assert (method, body) == ("POST", payload)


def _raw(hop: str, method: str, path: str, headers: dict[str, str] | None = None) -> int:
    """Send ``path`` exactly as given (urllib could normalise it) and return the status."""
    import http.client
    from urllib.parse import urlsplit

    conn = http.client.HTTPConnection(urlsplit(hop).netloc, timeout=10)
    conn.request(method, path, headers=headers or {})
    status = conn.getresponse().status
    conn.close()
    return status


@pytest.mark.parametrize("path", ["/", "/v1/messages", "/inference", "/inferencex/v1/models", "/admin/inference/"])
def test_only_inference_paths_are_forwarded(hop: str, path: str) -> None:
    assert _raw(hop, "GET", path) == 404
    assert _Upstream.sent == []


@pytest.mark.parametrize(
    "path",
    [
        "/inference/../admin",
        "/inference/v1/../../admin",
        "/inference/%2e%2e/admin",
        "/inference/%2E%2E/admin",
        "/inference/.%2e/admin",
        "/inference//admin",
        "/inference/./v1/models",
    ],
)
def test_a_path_that_leaves_or_disguises_inference_is_refused(hop: str, path: str) -> None:
    assert _raw(hop, "GET", path) == 404, path
    assert _Upstream.sent == [], _Upstream.sent


def test_the_callers_credentials_never_go_upstream(hop: str) -> None:
    caller = {
        "authorization": "Bearer caller-key",
        "x-api-key": "caller-key",
        "cookie": "s=caller-key",
        "x-amz-security-token": "caller-token",
        "x-amz-date": "20000101T000000Z",
        "traceparent": "00-" + "1" * 32 + "-" + "2" * 16 + "-01",
    }
    assert _raw(hop, "GET", "/inference/v1/models", caller) == 200
    _, _, _, headers = _Upstream.sent[-1]
    sent = {k.lower(): v for k, v in headers.items()}
    assert "caller-key" not in repr(sent) and "caller-token" not in repr(sent), sent
    assert sent["authorization"].startswith("AWS4-HMAC-SHA256 "), sent["authorization"]
    assert "cookie" not in sent and "x-api-key" not in sent
    assert sent["traceparent"] == caller["traceparent"]  # what the hop does forward still goes


@pytest.mark.parametrize("model", ["m\r\nx-injected: 1", "m x", "m;y", "m" * 201, ""])
def test_a_served_model_that_is_not_a_plain_id_is_not_echoed(hop: str, model: str) -> None:  # hop: env set
    import json as _json

    spec = importlib.util.spec_from_file_location("agentcore_signer_guard", SIGNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.served_model(_json.dumps({"model": model}).encode()) is None
    assert module.served_model(b'event: message_start\ndata: {"model":"' + model.encode() + b'"}') is None


# --- OpenAI Chat Completions answers (harness/bounded, owner 2026-12-29) ----------------------------------------------


class _Stream:
    """A streamed OpenAI answer whose second chunk comes only after the client has the headers."""

    status = 200
    first = (
        b'data: {"id":"chatcmpl-1","object":"chat.completion.chunk","model":"qwen.qwen3-coder-next",'
        b'"choices":[{"index":0,"delta":{"role":"assistant","content":"Hi"}}]}\n\n'
    )
    release = threading.Event()

    def __init__(self) -> None:
        self.chunks = [self.first, b"data: [DONE]\n\n"]

    def getheader(self, name: str, default: str | None = None) -> str | None:
        return "text/event-stream" if name.lower() == "content-type" else default

    def getheaders(self) -> list[tuple[str, str]]:
        return [("content-type", "text/event-stream")]

    def read1(self, n: int) -> bytes:
        if not self.chunks:
            return b""
        if len(self.chunks) == 1:
            _Stream.release.wait(10)
        return self.chunks.pop(0)


class _StreamingUpstream(_Upstream):
    def getresponse(self) -> _Stream:  # type: ignore[override]
        return _Stream()


def test_a_streamed_chat_completions_answer_names_its_model_before_the_stream_ends(
    hop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hop reads ahead only until the answer names its model: an OpenAI stream has no `message_start`, and waiting
    for one would hold the whole answer before the client got a byte."""
    import sys

    module = sys.modules.get("agentcore_signer_under_test")
    assert module is not None
    monkeypatch.setattr(module, "http", SimpleNamespace(client=SimpleNamespace(HTTPSConnection=_StreamingUpstream)))
    _Stream.release.clear()
    request = urllib.request.Request(  # noqa: S310 - the hop under test, on this machine
        f"{hop}/inference/v1/chat/completions",
        data=b'{"model":"harness-bounded"}',
        method="POST",
        headers={"content-type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=5)  # returns once the headers are in  # noqa: S310 - the hop under test, on this machine
        assert response.headers["x-harness-served-model"] == "qwen.qwen3-coder-next"
        assert response.headers["x-harness-served-provider"] == "bedrock"
    finally:
        _Stream.release.set()
    assert response.read().endswith(b"data: [DONE]\n\n")


def test_a_chat_completions_answer_is_served_by_bedrock_and_a_messages_answer_by_its_id(hop: str) -> None:
    """Only the Bedrock target serves Chat Completions (D-29: the Anthropic target is reached by Messages pins only),
    so an answer on that path is Bedrock's whatever its id; on the Messages path the id still tells them apart."""
    import sys

    module = sys.modules["agentcore_signer_under_test"]
    answer = b'{"id":"chatcmpl-1","model":"qwen.qwen3-coder-480b-a35b-v1:0"}'
    assert module.served_provider(answer, "/inference/v1/chat/completions") == "bedrock"
    assert module.served_provider(b'{"id":"msg_bdrk_1"}', "/inference/v1/messages") == "bedrock"
    assert module.served_provider(b'{"id":"msg_01"}', "/inference/v1/messages") == "anthropic"
    assert module.served_provider(answer, "/inference/v1/messages") is None


# --- /health: a cached signed probe (owner 2027-01-01) ----------------------------------------------------------------


def _health(hop: str) -> tuple[int, dict[str, Any]]:
    import json
    import urllib.error

    try:
        with urllib.request.urlopen(f"{hop}/health", timeout=5) as answer:  # noqa: S310 - the hop under test
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as refused:
        return refused.code, json.loads(refused.read())


def test_health_is_unhealthy_until_probed_then_reads_the_cached_signed_probe_without_calling_upstream(
    hop: str,
) -> None:
    """Healthy only if AWS credentials load and a signed GET of AgentCore's model list answered 200. The probe runs at
    start and every 5 minutes; /health reads its cached result, so Docker's healthcheck never calls AgentCore."""
    module = sys.modules["agentcore_signer_under_test"]
    assert _health(hop) == (503, {"healthy": False, "reason": "not probed yet"})
    module.HEALTH.check()
    method, path, body, headers = _Upstream.sent[-1]
    assert (method, path, body) == ("GET", "/inference/v1/models", None)
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 ")
    sent = len(_Upstream.sent)
    assert _health(hop) == (200, {"healthy": True, "reason": "AgentCore answered 200"})
    assert len(_Upstream.sent) == sent


def test_health_is_unhealthy_when_agentcore_refuses_or_no_credentials_load(
    hop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = sys.modules["agentcore_signer_under_test"]
    monkeypatch.setattr(_Response, "status", 403)
    module.HEALTH.check()
    assert _health(hop) == (503, {"healthy": False, "reason": "AgentCore answered 403"})
    monkeypatch.setattr(module.SESSION, "get_credentials", lambda: None)
    sent = len(_Upstream.sent)
    module.HEALTH.check()
    assert _health(hop) == (503, {"healthy": False, "reason": "no AWS credentials"})
    assert len(_Upstream.sent) == sent  # nothing is sent unsigned


def test_the_probe_waits_10_s_for_agentcore_and_a_model_call_300_s(hop: str) -> None:
    """A probe that hangs must not hold the health thread for a model call's 300 s (advisor, batch 3)."""
    module = sys.modules["agentcore_signer_under_test"]
    module.HEALTH.check()
    assert _Upstream.timeouts[-1] == 10
    urllib.request.urlopen(f"{hop}/inference/v1/models", timeout=10).read()  # noqa: S310 - the hop under test, on this machine
    assert _Upstream.timeouts[-1] == 300


def test_a_probe_older_than_two_periods_or_one_that_raises_is_unhealthy(hop: str) -> None:
    module = sys.modules["agentcore_signer_under_test"]
    now = [1000.0]
    health = module.Health(lambda: (True, "AgentCore answered 200"), every=300, clock=lambda: now[0])
    health.check()
    assert health.state() == (True, "AgentCore answered 200")
    now[0] += 601
    assert health.state() == (False, "the last probe is 601 s old")

    def down() -> tuple[bool, str]:
        raise ConnectionError("refused")

    broken = module.Health(down, every=300, clock=lambda: now[0])
    broken.check()
    assert broken.state() == (False, "the probe raised ConnectionError")


@pytest.mark.parametrize("length", ["-1", "abc", "1e3", "+12", "99999999999", "9999999999"])
def test_a_content_length_that_is_not_digits_is_refused(hop: str, length: str) -> None:
    """As the broker (security review of the broker's body read): a negative length would read to the end."""
    import socket

    host, port = hop.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=5) as conn:
        conn.sendall(f"POST /inference/v1/messages HTTP/1.1\r\nHost: x\r\nContent-Length: {length}\r\n\r\n".encode())
        assert conn.recv(64).split(b" ")[1] in (b"400", b"413")
    assert _Upstream.sent == []


def test_a_call_when_no_credentials_load_is_answered_503_and_nothing_is_sent(
    hop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error

    module = sys.modules["agentcore_signer_under_test"]
    monkeypatch.setattr(module.SESSION, "get_credentials", lambda: None)
    with pytest.raises(urllib.error.HTTPError) as refused:
        urllib.request.urlopen(f"{hop}/inference/v1/models", timeout=5)  # noqa: S310 - the hop under test
    assert refused.value.code == 503 and _Upstream.sent == []
