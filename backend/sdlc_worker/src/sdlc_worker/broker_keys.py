"""The worker's key broker client: each run's gateway key, asked of the key broker (ADR-0015 decision 7, SDD §12).

`BrokerKeys` is the run's `Keys`. It sends the run's `KeyAsk` with the worker's credential, the only secret the worker
holds for the gateway (REQ-SEC-008: "minted by the worker" reads as asked for by the worker). A revoke sends the key's
sha256, the gateway's token, so the key never travels back; it is tried again a bounded number of times, since a key
left live ends only at its expiry. A mint is never retried: one that timed out may have made a key. No error it raises
holds a key or the credential, and a minted key's answer is never quoted.

The broker is reached over https, or plain http on this machine or to a Compose service (a single-label host), which
only the internal network the worker and the broker share can reach (SDD §13).
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx

from sdlc_worker.run import KeyAsk

LOOPBACK = ("127.0.0.1", "::1", "localhost")
SERVICE = re.compile(r"[a-z]([a-z0-9-]{0,61}[a-z0-9])?")


class BrokerError(Exception):
    """The broker refused, gave an answer that is not a key, or did not answer."""


def _service(host: str) -> bool:
    """A Compose service name: a letter, then letters, digits and dashes; never an address in any spelling."""
    if not SERVICE.fullmatch(host):
        return False
    try:
        socket.inet_aton(host)  # 0x7f000001 and the like
    except OSError:
        return True
    return False


def _reachable(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    plain = parts.scheme == "http" and (host in LOOPBACK or _service(host))
    if parts.username or parts.password or not (parts.scheme == "https" or plain):
        raise ValueError(
            "the key broker's URL must be https, or plain http on this machine or to a Compose service, with no "
            "user in it"
        )


class BrokerKeys:
    """The run's gateway keys, asked of the key broker at `url` with the worker's `credential`."""

    def __init__(
        self,
        url: str,
        credential: str,
        *,
        timeout: float = 15.0,
        tries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        _reachable(url)
        if not credential:
            raise ValueError("the key broker needs the worker's credential")
        self._url, self._tries, self._sleep = url.rstrip("/"), tries, sleep
        self._client = httpx.Client(
            timeout=timeout,
            transport=transport,
            trust_env=False,  # never through a proxy the environment names
            follow_redirects=False,
            headers={"authorization": f"Bearer {credential}"},
        )

    def __repr__(self) -> str:
        return f"BrokerKeys({self._url})"

    def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        try:
            return self._client.post(f"{self._url}{path}", json=body)
        except httpx.HTTPError as error:
            raise BrokerError(f"the key broker did not answer {path} ({type(error).__name__})") from None

    @staticmethod
    def _refusal(path: str, answer: httpx.Response) -> BrokerError:
        """A refusal's own reason, which names a limit, never a key; any other answer by its status only."""
        try:
            said = answer.json().get("error")
        except (ValueError, AttributeError):
            said = None
        reason = f": {said}" if isinstance(said, str) and answer.status_code >= 400 else ""
        return BrokerError(f"the key broker answered {answer.status_code} to {path}{reason}")

    def mint(self, ask: KeyAsk) -> str:
        body = {
            "runId": ask.run_id,
            "squad": ask.squad,
            "models": list(ask.models),
            "mcp": {server: list(tools) for server, tools in ask.mcp.items()},
            "budgetUsd": ask.budget_usd,
            "spentUsd": ask.spent_usd,
            "minutes": ask.minutes,
            "metadata": dict(ask.metadata),
        }
        answer = self._post("/v1/keys", body)
        if answer.status_code != 201:
            raise self._refusal("/v1/keys", answer)
        try:
            key = json.loads(answer.content).get("key")
        except (ValueError, AttributeError):
            key = None
        if not isinstance(key, str) or not key:
            raise BrokerError("the key broker answered /v1/keys with no key")
        return key

    def revoke(self, key: str) -> None:
        token = hashlib.sha256(key.encode()).hexdigest()
        for attempt in range(self._tries):
            if attempt:
                self._sleep(2.0**attempt)
            try:
                answer = self._post("/v1/keys/revoke", {"token": token})
            except BrokerError:
                continue
            if answer.status_code == 200:
                return  # revoked, or already gone (expired or deleted)
            if answer.status_code < 500:
                raise self._refusal("/v1/keys/revoke", answer)
        raise BrokerError(f"the key broker did not revoke the key in {self._tries} tries: it ends at its expiry")
