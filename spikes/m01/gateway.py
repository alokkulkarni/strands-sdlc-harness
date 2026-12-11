"""The gateway seam (S-05, S-14): a Strands model bound to one run's gateway key, and a spike key broker.

``GatewayModel`` is Strands' ``LiteLLMModel`` in proxy mode (``litellm_proxy/<alias>``), so agents name only
``harness/<alias>``. Its request headers are built at each call, not at construction: ``traceparent`` comes
from the span current at that moment (Strands makes the model-invoke span current), and the run and agent ids
become spend tags through the gateway's ``extra_spend_tag_headers``.

Each call's response headers reach the model through LiteLLM's success logging, so ``served`` says which model
served it (S-19: the signer's ``x-harness-served-model``; else LiteLLM's deployment). LiteLLM's per-call
``callbacks`` argument is not per call (it joins a process-wide list, capped at 30, never removed), so one logger is
registered once and routes each event by the call's ``x-harness-call-id`` header. That id is minted once per model
request (``stream``, ``structured_output``) and carried in a context variable, because Strands reads ``client_args``
several times per request and one model can serve concurrent calls. Logging runs after Strands'
``AfterModelCallEvent``: callers wait for it (``wait_served``) and never assume it has arrived; a failed call
records nothing, so it never reads back an earlier call's model.

``KeyBroker`` is the M01 stand-in for SDD §12's key broker: it holds the gateway's admin key and mints and
revokes per-run keys with models, MCP tools and a budget (LiteLLM's ``/key/*`` and ``/v1/mcp/server`` APIs).
"""

from __future__ import annotations

import contextvars
import json
import threading
import urllib.error
import urllib.request
import uuid
import weakref
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

import litellm
from litellm.integrations.custom_logger import CustomLogger
from opentelemetry import propagate
from strands.models.litellm import LiteLLMModel

_HEADER = "llm_provider-"  # LiteLLM's prefix for the gateway's response headers
_CALL: contextvars.ContextVar[str | None] = contextvars.ContextVar("harness_call_id", default=None)


def _reset(token: contextvars.Token[str | None]) -> None:
    """Restore the call id; a stream finalised from another context (loop shutdown) cannot, and must not raise."""
    try:
        _CALL.reset(token)
    except ValueError:
        pass


@dataclass(frozen=True)
class Served:
    alias: str | None  # the model group the agent named
    model: str | None  # the model that answered
    provider: str | None  # bedrock | anthropic on the router path; None elsewhere


class _ServedRouter(CustomLogger):
    """The one process-wide logger: hands each call's served model to the GatewayModel that made the call."""

    def __init__(self) -> None:
        super().__init__()
        self._waiting: weakref.WeakValueDictionary[str, GatewayModel] = weakref.WeakValueDictionary()
        self._lock = threading.Lock()

    def expect(self, call_id: str, model: GatewayModel) -> None:
        with self._lock:
            self._waiting[call_id] = model

    def forget(self, call_id: str) -> None:
        with self._lock:
            self._waiting.pop(call_id, None)

    @staticmethod
    def _call_id(kwargs: Any) -> str:
        return str(((kwargs.get("additional_args") or {}).get("headers") or {}).get("x-harness-call-id", ""))

    async def async_log_failure_event(self, kwargs: Any, response_obj: Any, start_time: Any, end_time: Any) -> None:
        self.forget(self._call_id(kwargs))

    async def async_log_success_event(self, kwargs: Any, response_obj: Any, start_time: Any, end_time: Any) -> None:
        call_id = self._call_id(kwargs)
        with self._lock:
            model = self._waiting.pop(call_id, None)
        if model is None:
            return
        headers = (getattr(response_obj, "_hidden_params", None) or {}).get("additional_headers") or {}
        model._record_served(call_id, Served(
            alias=headers.get(f"{_HEADER}x-litellm-model-group"),
            model=headers.get(f"{_HEADER}x-harness-served-model") or headers.get(f"{_HEADER}x-litellm-model-name"),
            provider=headers.get(f"{_HEADER}x-harness-served-provider"),
        ))  # fmt: skip


_ROUTER: _ServedRouter | None = None


def _router() -> _ServedRouter:
    global _ROUTER
    if _ROUTER is None:
        _ROUTER = _ServedRouter()
        litellm.logging_callback_manager.add_litellm_async_success_callback(_ROUTER)
        litellm.logging_callback_manager.add_litellm_async_failure_callback(_ROUTER)
    return _ROUTER


class GatewayModel(LiteLLMModel):
    def __init__(
        self, alias: str, *, base_url: str, key: str, run_id: str, agent_id: str, max_tokens: int = 400
    ) -> None:
        self._tags = {"x-harness-run-id": run_id, "x-harness-agent-id": agent_id}
        self.served_calls: dict[str, Served] = {}  # call id -> what served it
        self._last_call: str | None = None
        self._served_cond = threading.Condition()
        self._router = _router()
        super().__init__(
            client_args={"api_base": base_url, "api_key": key, "use_litellm_proxy": True},
            model_id=alias,
            params={"max_tokens": max_tokens},
        )

    @property  # type: ignore[override]
    def client_args(self) -> dict[str, Any]:
        """Read by every ``litellm.acompletion`` call, so the headers belong to that call's context."""
        headers = dict(self._tags)
        if (call_id := _CALL.get()) is not None:
            headers["x-harness-call-id"] = call_id
        propagate.inject(headers)
        return {**self._client_args, "extra_headers": headers}

    @client_args.setter
    def client_args(self, value: dict[str, Any]) -> None:
        self._client_args = dict(value)


    def _begin(self) -> tuple[str, contextvars.Token[str | None]]:
        call_id = uuid.uuid4().hex
        with self._served_cond:
            self._last_call = call_id
        self._router.expect(call_id, self)
        return call_id, _CALL.set(call_id)

    async def stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:  # type: ignore[override]
        call_id, token = self._begin()
        try:
            async for event in super().stream(*args, **kwargs):
                yield event
        except BaseException:
            self._router.forget(call_id)
            raise
        finally:
            _reset(token)

    async def structured_output(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:  # type: ignore[override]
        call_id, token = self._begin()
        try:
            async for event in super().structured_output(*args, **kwargs):
                yield event
        except BaseException:
            self._router.forget(call_id)
            raise
        finally:
            _reset(token)

    def _record_served(self, call_id: str, served: Served) -> None:
        with self._served_cond:
            self.served_calls[call_id] = served
            self._served_cond.notify_all()

    @property
    def served(self) -> Served | None:
        """What served the last call this model started, if its logging has run."""
        with self._served_cond:
            return self.served_calls.get(self._last_call or "")

    def wait_served(self, timeout: float) -> Served | None:
        """The last call's ``Served``, waiting up to ``timeout`` seconds for its logging; ``None`` if it never came."""
        with self._served_cond:
            call = self._last_call
            self._served_cond.wait_for(lambda: call in self.served_calls, timeout)
            return self.served_calls.get(call or "")


class KeyBroker:
    def __init__(self, base_url: str, admin_key: str) -> None:
        self._base = base_url.rstrip("/")
        self._admin = admin_key

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"{self._base}{path}", data=data, method=method, headers={
            "Authorization": f"Bearer {self._admin}", "content-type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        return json.loads(raw) if raw else None

    def mint(
        self, run_id: str, *, models: list[str], max_budget: float,
        mcp_tools: dict[str, list[str]] | None = None, duration: str = "1h",
    ) -> str:
        servers = sorted(mcp_tools) if mcp_tools else []
        body = {
            "key_alias": f"run/{run_id}/{uuid.uuid4().hex[:8]}",
            "models": models,
            "max_budget": max_budget,
            "duration": duration,
            "metadata": {"run_id": run_id},
            "object_permission": {"mcp_servers": servers, "mcp_tool_permissions": mcp_tools or {}},
        }
        return str(self._call("POST", "/key/generate", body)["key"])

    def revoke(self, key: str) -> None:
        try:
            self._call("POST", "/key/delete", {"keys": [key]})
        except urllib.error.HTTPError as error:
            if error.code not in (400, 404):  # already gone
                raise

    def key_spend(self, key: str) -> float:
        try:
            info = self._call("GET", f"/key/info?key={key}")
        except urllib.error.HTTPError:
            return float("nan")
        return float((info.get("info") or {}).get("spend") or 0.0)

    def spend_logs(self, key: str) -> list[dict[str, Any]]:
        logs = self._call("GET", f"/spend/logs?api_key={key}")
        return list(logs if isinstance(logs, list) else logs.get("data", []))

    def _server_id(self, name: str) -> str | None:
        servers = self._call("GET", "/v1/mcp/server")
        for server in servers if isinstance(servers, list) else servers.get("data", []):
            if name in (server.get("server_name"), server.get("alias")):
                return str(server["server_id"])
        return None

    def register_mcp_server(self, name: str, url: str, allowed_tools: list[str]) -> None:
        self.remove_mcp_server(name)
        self._call("POST", "/v1/mcp/server", {"server_name": name, "alias": name, "transport": "http",
                                               "url": url, "allowed_tools": allowed_tools})

    def remove_mcp_server(self, name: str) -> None:
        if server_id := self._server_id(name):
            self._call("DELETE", f"/v1/mcp/server/{server_id}")
