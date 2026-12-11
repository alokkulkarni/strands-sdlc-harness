"""The shell's egress route for the S-06 probe: an allowlist proxy (CONNECT for https, absolute-URI GET
for http). Runs inside a python:3.12-alpine container; the allowlist comes from ALLOW (comma-separated).
A stand-in for the carried egress proxy (carried/SH-08), not a replacement for it."""

import os
import select
import socket
import socketserver
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

ALLOW = {h.strip().lower() for h in os.environ.get("ALLOW", "").split(",") if h.strip()}


def allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == a or host.endswith("." + a) for a in ALLOW)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.command} {self.path} -> {fmt % args}", flush=True)

    def do_CONNECT(self) -> None:  # noqa: N802
        host, _, port = self.path.partition(":")
        if not allowed(host) or port != "443":
            self.send_error(403, "egress refused: not on the allowlist")
            return
        upstream = socket.create_connection((host, 443), timeout=10)
        self.send_response(200, "Connection established")
        self.end_headers()
        sockets = [self.connection, upstream]
        while True:
            ready, _, _ = select.select(sockets, [], [], 30)
            if not ready:
                break
            for s in ready:
                data = s.recv(65536)
                if not data:
                    return
                (upstream if s is self.connection else self.connection).sendall(data)

    def do_GET(self) -> None:  # noqa: N802
        host = urlsplit(self.path).hostname or ""
        if not allowed(host):
            self.send_error(403, "egress refused: not on the allowlist")
            return
        self.send_error(501, "plain http not forwarded in the spike")


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    Server(("0.0.0.0", 3128), Handler).serve_forever()
