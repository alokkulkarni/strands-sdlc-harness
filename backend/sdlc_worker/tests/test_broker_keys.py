"""The worker's key broker client (`sdlc_worker.broker_keys`, ADR-0015 decision 7, SDD §12): the run's `Keys`. It asks
the broker for each run's key with the worker's credential, and revokes by the key's sha256, so the key never travels
back. A revoke is tried again a bounded number of times (security review of 9982374); a mint is never retried, since
a mint that timed out may have made a key. No error it raises holds a key or the credential."""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sdlc_worker.broker import make_server
from sdlc_worker.broker_keys import BrokerError, BrokerKeys
from sdlc_worker.run import KeyAsk
from test_broker import CREDENTIAL, Gateway, broker_for

ASK = KeyAsk(
    run_id="run-20270101-abc",
    squad="payments/accounts",
    models=("harness/bounded", "harness/fast"),
    mcp={"github": ("get_issue",)},
    budget_usd=2.5,
    spent_usd=0.5,
    minutes=120,
    metadata={"change": "CHG-0001", "node": "N01-clarify"},
)


class Broker:
    """A stand-in for the broker's two routes."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.seen: list[tuple[str, dict[str, Any], str]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append((request.url.path, json.loads(request.content), request.headers["authorization"]))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def keys(broker: Broker, url: str = "http://key-broker:8090", **more: Any) -> BrokerKeys:
    return BrokerKeys(url, CREDENTIAL, transport=httpx.MockTransport(broker.handle), sleep=lambda _: None, **more)


def test_mint_sends_the_ask_with_the_credential_and_returns_the_key() -> None:
    key = f"sk-{secrets.token_hex(8)}"
    b = Broker(httpx.Response(201, json={"key": key, "token": "t", "alias": "a", "budgetUsd": 2.0}))
    assert keys(b).mint(ASK) == key
    ((path, body, auth),) = b.seen
    assert path == "/v1/keys" and auth == f"Bearer {CREDENTIAL}"
    assert body == {
        "runId": "run-20270101-abc",
        "squad": "payments/accounts",
        "models": ["harness/bounded", "harness/fast"],
        "mcp": {"github": ["get_issue"]},
        "budgetUsd": 2.5,
        "spentUsd": 0.5,
        "minutes": 120,
        "metadata": {"change": "CHG-0001", "node": "N01-clarify"},
    }


def test_a_refused_or_odd_mint_raises_naming_the_broker_never_a_key_and_is_not_retried() -> None:
    key = f"sk-{secrets.token_hex(8)}"
    cases: list[tuple[httpx.Response | Exception, str]] = [
        (
            httpx.Response(403, json={"error": "harness/x is not a model of squad payments/accounts"}),
            "403 to /v1/keys: harness/x",
        ),
        (httpx.Response(200, json={"key": key}), "answered 200"),  # only 201 is a mint
        (httpx.Response(201, json={"token": "t"}), "no key"),
        (httpx.Response(201, content=b"not json"), "no key"),
        (httpx.ConnectError("refused"), "did not answer"),
        (httpx.Response(500, content=b"<html>"), "answered 500 to /v1/keys$"),  # no reason it did not give
    ]
    for answer, said in cases:
        b = Broker(answer)
        with pytest.raises(BrokerError, match=said) as raised:
            keys(b).mint(ASK)
        assert len(b.seen) == 1 and key not in str(raised.value) and CREDENTIAL not in str(raised.value)


def test_revoke_sends_the_keys_sha256_and_tries_again_a_bounded_number_of_times() -> None:
    key = f"sk-{secrets.token_hex(8)}"
    token = hashlib.sha256(key.encode()).hexdigest()
    ok = Broker(
        httpx.ConnectError("refused"), httpx.Response(502, json={}), httpx.Response(200, json={"revoked": True})
    )
    keys(ok).revoke(key)
    assert [body for _, body, _ in ok.seen] == [{"token": token}] * 3
    gone = Broker(httpx.Response(200, json={"revoked": False}))  # already gone: expired or deleted
    keys(gone).revoke(key)
    down = Broker(*[httpx.ConnectError("refused")] * 3)
    with pytest.raises(BrokerError, match="3 tries") as raised:
        keys(down, tries=3).revoke(key)
    assert key not in str(raised.value) and token not in str(raised.value)
    refused = Broker(httpx.Response(403, json={"error": "not a key of this broker"}))
    with pytest.raises(BrokerError, match="403"):
        keys(refused).revoke(key)
    assert len(refused.seen) == 1  # a refusal is an answer: not tried again


def test_the_url_is_https_or_http_to_this_machine_or_a_compose_service_and_the_credential_is_never_shown() -> None:
    for url in ("https://broker.example", "http://127.0.0.1:8090", "http://localhost:8090", "http://key-broker:8090"):
        assert CREDENTIAL not in repr(BrokerKeys(url, CREDENTIAL))
    wrong = (
        "http://broker.example:8090",
        "ftp://key-broker",
        "http://user:pw@key-broker:8090",
        "key-broker",
        "http://[2001:db8::1]:8090",  # an address spelled with no dot is still not this machine (security review)
        "http://3405803777:8090",
        "http://0xcb007101:8090",
        "http://0177.0.0.1:8090",
        "http://-broker:8090",
    )
    for url in wrong:
        with pytest.raises(ValueError, match="https"):
            BrokerKeys(url, CREDENTIAL)
    with pytest.raises(ValueError, match="credential"):
        BrokerKeys("http://key-broker:8090", "")


@pytest.fixture
def served() -> Iterator[tuple[str, Gateway]]:
    gw = Gateway()
    server = make_server(broker_for(gw), "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", gw
    finally:
        server.shutdown()
        server.server_close()


def test_against_the_real_broker_a_minted_key_is_revoked_by_its_hash(served: tuple[str, Gateway]) -> None:
    """The client and `broker.make_server` end to end, over a gateway stand-in."""
    url, gw = served
    client = BrokerKeys(url, CREDENTIAL)
    key = client.mint(ASK)
    token = hashlib.sha256(key.encode()).hexdigest()
    assert token in gw.keys and gw.keys[token]["max_budget"] == 2.0  # 2.5 less the 0.5 it spent
    client.revoke(key)
    assert token not in gw.keys
    with pytest.raises(BrokerError, match="401"):
        BrokerKeys(url, "not-the-credential").mint(ASK)
