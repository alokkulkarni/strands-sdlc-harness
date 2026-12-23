"""A fake LiteLLM gateway for the gateway model's tests (owner 2026-12-23: CI uses a fake behind the LiteLLM interface).

It answers OpenAI-style `/chat/completions` on localhost, streaming or not, and records each request's headers and
body. Its response headers are the ones the M01 gateway sends: `x-litellm-model-group` (the alias the call named),
and the signer's `x-harness-served-model` and `x-harness-served-provider` (S-19). A model whose name is in `failing`
gets a 500, and one in `over_budget` LiteLLM's 400 `budget_exceeded`. A request with tools (structured output) is
answered with a call of its first tool.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass(frozen=True)
class Recorded:
    path: str
    headers: dict[str, str]
    body: Any


@dataclass
class FakeGateway:
    served: dict[str, tuple[str, str]] = field(default_factory=dict)  # alias -> (served model, provider)
    failing: set[str] = field(default_factory=set)
    over_budget: set[str] = field(default_factory=set)  # refused as LiteLLM refuses a key over its budget (S-14)
    requests: list[Recorded] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def chats(self) -> list[Recorded]:
        return [r for r in self.requests if r.path.endswith("/chat/completions")]

    def start(self) -> FakeGateway:
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # close-delimited responses

            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("content-length") or 0))
                body = json.loads(raw) if raw else {}
                headers = {k.lower(): v for k, v in self.headers.items()}
                gateway.requests.append(Recorded(self.path, headers, body))
                alias = str(body.get("model", ""))
                if alias in gateway.failing:
                    self.send_response(500)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "upstream failed", "type": "server"}}).encode())
                    return
                if alias in gateway.over_budget:
                    self.send_response(400)
                    self.send_header("content-type", "application/json")
                    self.end_headers()
                    error = {"message": "Budget has been exceeded!", "type": "budget_exceeded", "code": "400"}
                    self.wfile.write(json.dumps({"error": error}).encode())
                    return
                model, provider = gateway.served.get(alias, (f"served/{alias}", "bedrock"))
                self.send_response(200)
                self.send_header("x-litellm-model-group", alias)
                self.send_header("x-harness-served-model", model)
                self.send_header("x-harness-served-provider", provider)
                usage = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
                if body.get("stream"):
                    self.send_header("content-type", "text/event-stream")
                    self.end_headers()
                    for chunk in (
                        {"delta": {"role": "assistant", "content": "done"}, "finish_reason": None},
                        {"delta": {}, "finish_reason": "stop"},
                    ):
                        event = {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": alias}
                        event["choices"] = [{"index": 0, **chunk}]
                        self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                    tail = {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": alias}
                    tail |= {"choices": [], "usage": usage}
                    self.wfile.write(f"data: {json.dumps(tail)}\n\ndata: [DONE]\n\n".encode())
                    return
                self.send_header("content-type", "application/json")
                self.end_headers()
                message: dict[str, Any] = {"role": "assistant", "content": "done"}
                if body.get("tools"):  # structured output through a tool: answer with that tool's call
                    name = body["tools"][0]["function"]["name"]
                    call = {
                        "id": "t1",
                        "type": "function",
                        "function": {"name": name, "arguments": '{"answer": "done"}'},
                    }
                    message = {"role": "assistant", "content": None, "tool_calls": [call]}
                reply = {"id": "c1", "object": "chat.completion", "created": 0, "model": alias, "usage": usage}
                reply["choices"] = [{"index": 0, "message": message, "finish_reason": "stop"}]
                self.wfile.write(json.dumps(reply).encode())

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
