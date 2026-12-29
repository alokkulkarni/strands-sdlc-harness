"""The gateway model (SDD §12, D-33), ported from M01's ``spikes/m01/gateway.py`` (S-05, S-19).

``GatewayModel`` is Strands' ``LiteLLMModel`` in proxy mode, so agents name only ``harness/<alias>``. Its request
headers are built at each call, not at construction: ``traceparent`` comes from the span current at that moment
(Strands makes the model-invoke span current), and the run's ids (run, agent, and in a change its change, node and
squad: REQ-MDL-003) become spend tags through the gateway's ``extra_spend_tag_headers``, which lists ``TAG_HEADERS``.

Each call's response headers reach the model through LiteLLM's success logging, so ``served`` says which model served
it (S-19: the signer's ``x-harness-served-model``; else LiteLLM's deployment), which the spend tally prices (D-33).
LiteLLM's per-call ``callbacks`` argument is not per call (it joins a process-wide list, capped at 30, never removed),
so one logger is registered once and routes each event by the call's ``x-harness-call-id`` header. That id is minted
once per model request (``stream``, ``structured_output``) and carried in a context variable, because Strands reads
``client_args`` several times per request and one model can serve concurrent calls. Logging runs after Strands'
``AfterModelCallEvent``: callers wait for it (``wait_served``) and never assume it has arrived; a failed call records
nothing, so it never reads back an earlier call's model.

The spike's key broker (per-run keys with models, MCP tools and a budget) is M07's (owner 2026-12-23).
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
import uuid
import weakref
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

import litellm
from litellm.integrations.custom_logger import CustomLogger
from opentelemetry import propagate
from strands.models.litellm import LiteLLMModel
from strands.types.exceptions import ModelThrottledException

_HEADER = "llm_provider-"  # LiteLLM's prefix for the gateway's response headers
_CALL: contextvars.ContextVar[str | None] = contextvars.ContextVar("harness_call_id", default=None)


def _reset(token: contextvars.Token[str | None]) -> None:
    """Restore the call id; a stream finalised from another context (loop shutdown) cannot, and must not raise."""
    try:
        _CALL.reset(token)
    except ValueError:
        pass


class BudgetRefused(ModelThrottledException):
    """The gateway refused a call as over the run key's budget (LiteLLM's `budget_exceeded`, S-14). It can be only other
    calls' reservations, so Strands' retry strategy retries it (SDD §6.7, D-33); when retries run out the worker ends
    the run `paused-budget` only if the run's own tally is at its budget."""


def _refusal(error: BaseException) -> BudgetRefused | None:
    """LiteLLM keeps the proxy's error object as the exception's `body`: its `type` names a budget refusal."""
    body = getattr(error, "body", None)
    if (
        isinstance(error, ModelThrottledException)
        or not isinstance(body, dict)
        or body.get("type") != "budget_exceeded"
    ):
        return None
    return BudgetRefused("the gateway refused the call: budget_exceeded")


SERVED_WAIT = 2.0  # seconds a call's end waits for LiteLLM's logging to say what served it


def _with_served(event: dict[str, Any], served: Served | None) -> dict[str, Any]:
    """The metadata event with `servedModel` and `servedProvider` in its usage, when the gateway reported them."""
    if served is None or served.model is None:
        return event
    usage = {**event["metadata"].get("usage", {}), "servedModel": served.model}
    if served.provider is not None:
        usage["servedProvider"] = served.provider
    return {**event, "metadata": {**event["metadata"], "usage": usage}}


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
        """The call's id from the request it sent: a stream's event carries the headers, a non-streaming call's only
        the request body's ``extra_headers``."""
        args = kwargs.get("additional_args") or {}
        for headers in (args.get("headers"), (args.get("complete_input_dict") or {}).get("extra_headers")):
            if isinstance(headers, dict) and headers.get("x-harness-call-id"):
                return str(headers["x-harness-call-id"])
        return ""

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


TAG_HEADERS = (
    "x-harness-run-id",
    "x-harness-agent-id",
    "x-harness-change-id",
    "x-harness-node-id",
    "x-harness-squad",
)


class GatewayModel(LiteLLMModel):
    def __init__(
        self,
        alias: str,
        *,
        base_url: str,
        key: str,
        run_id: str,
        agent_id: str,
        max_tokens: int | None = None,
        change_id: str = "",
        node_id: str = "",
        squad: str = "",
    ) -> None:
        if not alias.startswith("harness/"):
            raise ValueError(f"a gateway model names an alias, harness/<alias>, not {alias!r}")
        values = (run_id, agent_id, change_id, node_id, squad)
        self.tags = {name: value for name, value in zip(TAG_HEADERS, values, strict=True) if value}
        self.served_calls: dict[str, Served] = {}  # call id -> what served it
        self._last_call: str | None = None
        self._served_cond = threading.Condition()
        self._router = _router()
        super().__init__(
            client_args={"api_base": base_url, "api_key": key, "use_litellm_proxy": True},
            model_id=alias,
            params={} if max_tokens is None else {"max_tokens": max_tokens},
        )

    @property
    def client_args(self) -> dict[str, Any]:
        """Read by every ``litellm.acompletion`` call, so the headers belong to that call's context."""
        headers = dict(self.tags)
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

    async def stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        """The call's events; its usage, held to the end, names the model that served this call (D-33), as delegates
        share a model and the tally must price each call at its own."""
        call_id, token = self._begin()
        try:
            held: Any = None  # the metadata event
            async for event in super().stream(*args, **kwargs):
                if "metadata" in event and held is None:
                    held = event
                    continue
                yield event
            if held is not None:
                served = await asyncio.to_thread(self._served_for, call_id, SERVED_WAIT)
                yield _with_served(held, served)
        except BaseException as error:
            self._router.forget(call_id)
            refused = _refusal(error)
            if refused is not None:
                raise refused from error
            raise
        finally:
            _reset(token)

    async def structured_output(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        call_id, token = self._begin()
        try:
            async for event in super().structured_output(*args, **kwargs):
                yield event
        except BaseException as error:
            self._router.forget(call_id)
            refused = _refusal(error)
            if refused is not None:
                raise refused from error
            raise
        finally:
            _reset(token)

    def _served_for(self, call_id: str, timeout: float) -> Served | None:
        with self._served_cond:
            self._served_cond.wait_for(lambda: call_id in self.served_calls, timeout)
            return self.served_calls.get(call_id)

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
