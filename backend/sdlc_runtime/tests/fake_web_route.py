"""A stand-in for the egress proxy's web route, ported from M01's `spikes/tests/fixtures/proxy.py` (S-16).

A plain-HTTP forward proxy that needs the worker's proxy credential (owner 2026-12-23: the web route is a second
port of the egress proxy with proxy auth), resolves each destination itself and refuses private, loopback,
link-local and named internal ones. `aliases` lets a test name a "public" host that the proxy forwards to a local
server, since a hermetic test has no internet. Every request is logged: (method, host, path, decision).
"""

from __future__ import annotations

import base64
import ipaddress
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

INTERNAL_NAMES = {"localhost", "worker", "gateway", "key-broker", "metadata.google.internal"}


def is_private_destination(host: str) -> bool:
    if host.lower() in INTERNAL_NAMES:
        return True
    try:
        addresses = {str(info[4][0]) for info in socket.getaddrinfo(host, None)}
    except OSError:
        return True  # unresolvable: refuse
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return True
    return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


@dataclass
class WebRoute:
    user: str
    password: str
    aliases: dict[str, str] = field(default_factory=dict)  # public test name -> http://127.0.0.1:port
    log: list[tuple[str, str, str, str]] = field(default_factory=list)
    _server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        assert self._server is not None
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self) -> WebRoute:
        route = self
        expected = "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _refuse(self, status: int, host: str, why: str) -> None:
                route.log.append((self.command, host, self.path, f"refused: {why}"))
                self.send_response(status)
                if status == 407:
                    self.send_header("Proxy-Authenticate", 'Basic realm="web"')
                self.end_headers()
                self.wfile.write(f"egress refused: {why}".encode())

            def do_GET(self) -> None:
                parts = urlsplit(self.path)
                host = parts.hostname or ""
                if self.headers.get("Proxy-Authorization") != expected:
                    return self._refuse(407, host, "no web-route credential")
                if host in route.aliases:
                    upstream = route.aliases[host] + (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                elif is_private_destination(host):
                    return self._refuse(403, host, "private or internal destination")
                else:
                    return self._refuse(403, host, "no internet in tests")
                route.log.append(("GET", host, self.path, "forwarded"))
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
                try:
                    response = opener.open(upstream, timeout=30)
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    self.send_response(response.status)
                    for key in ("Content-Type", "Location"):
                        if response.headers.get(key):
                            self.send_header(key, response.headers[key])
                    self.end_headers()
                    while chunk := response.read1(65536):  # streamed, as a proxy does, so a slow page stays slow
                        try:
                            self.wfile.write(chunk)
                            self.wfile.flush()
                        except OSError:  # the client gave up
                            return

            def _not_allowed(self) -> None:
                route.log.append((self.command, urlsplit(self.path).hostname or "", self.path, "refused: method"))
                self.send_response(405)
                self.end_headers()

            def do_CONNECT(self) -> None:
                host = self.path.rsplit(":", 1)[0]
                if self.headers.get("Proxy-Authorization") != expected:
                    return self._refuse(407, host, "no web-route credential")
                self._refuse(403, host, "no tunnels in tests")  # the credential came on the CONNECT

            do_POST = do_PUT = do_DELETE = do_PATCH = _not_allowed  # noqa: N815 - http.server's names

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()


def serve_pages(
    pages: dict[str, tuple[int, dict[str, str], str]], drips: dict[str, tuple[int, float]] | None = None
) -> tuple[str, ThreadingHTTPServer]:
    """A local origin: path -> (status, headers, body); a path in `drips` sends `count` bytes, one per `interval`."""
    slow = drips or {}

    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            if self.path in slow:
                count, interval = slow[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                for _ in range(count):
                    try:
                        self.wfile.write(b"d")
                        self.wfile.flush()
                    except OSError:
                        return
                    time.sleep(interval)
                return
            status, headers, body = pages.get(self.path.split("?")[0], (404, {}, "not found"))
            self.send_response(status)
            for key, value in {"Content-Type": "text/html", **headers}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", server


class HeaderDrip:
    """A "proxy" that answers every request with a status line, then one header byte per `interval`, never ending the
    headers: a per-read socket timeout never fires on it (security review of e46d178)."""

    def __init__(self, interval: float = 0.05, seconds: float = 10.0) -> None:
        self.interval, self.seconds = interval, seconds
        self._listener = socket.create_server(("127.0.0.1", 0))
        self._stopped = threading.Event()
        threading.Thread(target=self._serve, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._listener.getsockname()[1]}"

    def _serve(self) -> None:
        while not self._stopped.is_set():
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            threading.Thread(target=self._drip, args=(client,), daemon=True).start()

    def _drip(self, client: socket.socket) -> None:
        with client:
            try:
                client.recv(65536)
                client.sendall(b"HTTP/1.0 200 OK\r\nX-Slow: ")
                ends = time.monotonic() + self.seconds
                while time.monotonic() < ends and not self._stopped.is_set():
                    client.sendall(b"a")
                    time.sleep(self.interval)
            except OSError:
                return

    def stop(self) -> None:
        self._stopped.set()
        self._listener.close()
