"""A recording pass-through in front of the gateway: what each call carried when it reached the gateway (S-05,
S-17, S-18 say "at the gateway"; LiteLLM's spend logs keep tags but not headers like ``traceparent`` or bodies)."""

from __future__ import annotations

import http.client
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

HOP = {"connection", "keep-alive", "transfer-encoding", "content-length", "host", "proxy-connection"}


@dataclass(frozen=True)
class Recorded:
    path: str
    headers: dict[str, str]
    body: Any

    def text(self) -> str:
        return json.dumps(self.body)


class Recorder:
    def __init__(self, upstream: str) -> None:
        self.upstream = urlsplit(upstream)
        self.requests: list[Recorded] = []
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # close-delimited responses: streams pass through unchanged

            def log_message(self, *args: Any) -> None:
                pass

            def _forward(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body: Any = json.loads(raw) if raw else None
                except ValueError:
                    body = raw.decode(errors="replace")
                headers = {k.lower(): v for k, v in self.headers.items()}
                recorder.requests.append(Recorded(self.path, headers, body))
                conn = http.client.HTTPConnection(recorder.upstream.hostname, recorder.upstream.port, timeout=120)
                conn.request(self.command, self.path, raw, {k: v for k, v in headers.items() if k not in HOP})
                resp = conn.getresponse()
                self.send_response(resp.status)
                for k, v in resp.getheaders():
                    if k.lower() not in HOP:
                        self.send_header(k, v)
                self.end_headers()
                while chunk := resp.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
                conn.close()

            do_GET = do_POST = do_DELETE = do_PUT = _forward

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def chats(self) -> list[Recorded]:
        return [r for r in self.requests if r.path.rstrip("/").endswith("chat/completions")]

    def __enter__(self) -> Recorder:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
