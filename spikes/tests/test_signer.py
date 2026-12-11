"""The SigV4 hop (D-27), offline: what it sends upstream. No AWS call; the upstream connection is a fake.

Found against the live gateway: a GET sent with an empty body (``b""``, so ``Content-Length: 0``) is refused 400 by
the gateway's front end, while the same GET with no body is served. The hop must send no body when it got none.
"""

from __future__ import annotations

import importlib.util
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.credentials import Credentials

SIGNER = Path(__file__).resolve().parents[1] / "gateway" / "agentcore_signer.py"


class _Response:
    status = 200

    def getheader(self, name: str, default: str | None = None) -> str | None:
        return "application/json" if name.lower() == "content-type" else default

    def getheaders(self) -> list[tuple[str, str]]:
        return [("content-type", "application/json")]

    def read(self) -> bytes:
        return b'{"id":"msg_bdrk_1","model":"m"}'


class _Upstream:
    sent: list[tuple[str, str, Any, dict[str, str]]] = []

    def __init__(self, host: str, timeout: int) -> None:
        pass

    def request(self, method: str, path: str, body: Any, headers: dict[str, str]) -> None:
        self.sent.append((method, path, body, headers))

    def getresponse(self) -> _Response:
        return _Response()

    def close(self) -> None:
        pass


@pytest.fixture
def hop(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AGENTCORE_GATEWAY_URL", "https://gw.example.invalid")
    spec = importlib.util.spec_from_file_location("agentcore_signer_under_test", SIGNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Only the hop's own view of http.client: the test client (urllib) keeps the real one.
    monkeypatch.setattr(module, "http", SimpleNamespace(client=SimpleNamespace(HTTPSConnection=_Upstream)))
    monkeypatch.setattr(module.SESSION, "get_credentials", lambda: Credentials("AKIDEXAMPLE", "not-a-secret"))
    _Upstream.sent = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_a_get_is_forwarded_with_no_body(hop: str) -> None:
    urllib.request.urlopen(f"{hop}/inference/v1/models", timeout=10).read()
    method, path, body, headers = _Upstream.sent[-1]
    assert (method, path) == ("GET", "/inference/v1/models")
    assert body is None, f"a GET must carry no body upstream, got {body!r}"
    assert "content-length" not in {k.lower() for k in headers}


def test_a_post_is_forwarded_with_its_body(hop: str) -> None:
    payload = b'{"model":"harness-fast","messages":[]}'
    request = urllib.request.Request(f"{hop}/inference/v1/messages", data=payload, method="POST",
                                     headers={"content-type": "application/json"})
    urllib.request.urlopen(request, timeout=10).read()
    method, _, body, _ = _Upstream.sent[-1]
    assert (method, body) == ("POST", payload)
