"""The gateway seam (S-05, S-14): a Strands model bound to one run's gateway key, and a spike key broker.

``GatewayModel`` is Strands' ``LiteLLMModel`` in proxy mode (``litellm_proxy/<alias>``), so agents name only
``harness/<alias>``. Its request headers are built at each call, not at construction: ``traceparent`` comes
from the span current at that moment (Strands makes the model-invoke span current), and the run and agent ids
become spend tags through the gateway's ``extra_spend_tag_headers``.

``KeyBroker`` is the M01 stand-in for SDD §12's key broker: it holds the gateway's admin key and mints and
revokes per-run keys with models, MCP tools and a budget (LiteLLM's ``/key/*`` and ``/v1/mcp/server`` APIs).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import uuid
from typing import Any

from opentelemetry import propagate
from strands.models.litellm import LiteLLMModel


class GatewayModel(LiteLLMModel):
    def __init__(
        self, alias: str, *, base_url: str, key: str, run_id: str, agent_id: str, max_tokens: int = 400
    ) -> None:
        self._tags = {"x-harness-run-id": run_id, "x-harness-agent-id": agent_id}
        super().__init__(
            client_args={"api_base": base_url, "api_key": key, "use_litellm_proxy": True},
            model_id=alias,
            params={"max_tokens": max_tokens},
        )

    @property  # type: ignore[override]
    def client_args(self) -> dict[str, Any]:
        """Read by every ``litellm.acompletion`` call, so the headers belong to that call's context."""
        headers = dict(self._tags)
        propagate.inject(headers)
        return {**self._client_args, "extra_headers": headers}

    @client_args.setter
    def client_args(self, value: dict[str, Any]) -> None:
        self._client_args = dict(value)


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
