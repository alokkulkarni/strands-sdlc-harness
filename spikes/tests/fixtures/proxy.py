"""A test stand-in for the egress proxy's web route: a plain-HTTP forward proxy that resolves each
destination itself and refuses private, loopback, link-local and named internal destinations.

``aliases`` lets a test name a "public" host that the proxy forwards to a local test server, because
a hermetic test has no internet; the destination check runs on the alias, as the real proxy's check
runs on the public name it resolves. Every request is logged (method, host, path, decision).
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

INTERNAL_NAMES = {"localhost", "worker", "gateway", "key-broker", "metadata.google.internal"}


def is_private_destination(host: str) -> bool:
    if host.lower() in INTERNAL_NAMES:
        return True
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return True  # unresolvable: refuse
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return True
    return False


@dataclass
class WebRouteProxy:
    aliases: dict[str, str] = field(default_factory=dict)  # public test name -> http://127.0.0.1:port
    log: list[tuple[str, str, str, str]] = field(default_factory=list)

    def start(self) -> str:
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def _refuse(self, host: str, why: str) -> None:
                proxy.log.append((self.command, host, self.path, f"refused: {why}"))
                self.send_response(403)
                self.end_headers()
                self.wfile.write(f"egress refused: {why}".encode())

            def do_GET(self) -> None:  # noqa: N802
                parts = urlsplit(self.path)
                host = parts.hostname or ""
                if host in proxy.aliases:
                    upstream = proxy.aliases[host] + (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                elif is_private_destination(host):
                    return self._refuse(host, "private or internal destination")
                else:
                    return self._refuse(host, "no internet in tests")
                proxy.log.append(("GET", host, self.path, "forwarded"))
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
                try:
                    with opener.open(upstream, timeout=5) as response:
                        status, headers, body = response.status, response.headers, response.read()
                except urllib.error.HTTPError as error:
                    status, headers, body = error.code, error.headers, error.read()
                self.send_response(status)
                for key in ("Content-Type", "Location"):
                    if headers.get(key):
                        self.send_header(key, headers[key])
                self.end_headers()
                self.wfile.write(body)

            def _not_allowed(self) -> None:
                proxy.log.append((self.command, urlsplit(self.path).hostname or "", self.path, "refused: method"))
                self.send_response(405)
                self.end_headers()

            do_POST = do_PUT = do_DELETE = do_PATCH = do_CONNECT = _not_allowed  # noqa: N815

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        self.server.shutdown()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return None


def serve_pages(pages: dict[str, tuple[int, dict[str, str], str]]) -> tuple[str, ThreadingHTTPServer]:
    """A local 'origin' server: path -> (status, headers, body)."""

    class Origin(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            status, headers, body = pages.get(self.path.split("?")[0], (404, {}, "not found"))
            self.send_response(status)
            for key, value in {"Content-Type": "text/html", **headers}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}", server
