"""SigV4 signing hop between LiteLLM and the Bedrock AgentCore Gateway (M01, D-27).

LiteLLM can sign Bedrock calls but not calls to an AgentCore Gateway's ``/inference`` endpoint, and the gateway
is set to ``AWS_IAM`` inbound auth (never ``NONE``). This hop listens only on the compose network, drops the
caller's credentials headers, signs each request for ``bedrock-agentcore`` with the gateway stack's AWS identity,
and streams the answer back unchanged. Only ``/inference/`` paths are forwarded.

Environment: AGENTCORE_GATEWAY_URL (https://<id>.gateway.bedrock-agentcore.<region>.amazonaws.com), AWS_REGION.
"""

from __future__ import annotations

import http.client
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

UPSTREAM = urlsplit(os.environ["AGENTCORE_GATEWAY_URL"])
REGION = os.environ.get("AWS_REGION", "eu-west-2")
FORWARD = ("content-type", "accept", "anthropic-version", "anthropic-beta", "traceparent", "tracestate")
SESSION = boto3.Session()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # close-delimited: streamed answers pass through unchanged

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"signer {self.command} {self.path} " + (fmt % args), flush=True)

    def do_POST(self) -> None:  # noqa: N802
        self._forward()

    def do_GET(self) -> None:  # noqa: N802
        self._forward()

    def _forward(self) -> None:
        if not self.path.startswith("/inference/"):
            self.send_error(404, "only /inference/ is forwarded")
            return
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        headers = {k: v for k, v in self.headers.items() if k.lower() in FORWARD}
        headers["host"] = UPSTREAM.netloc
        request = AWSRequest(method=self.command, url=f"https://{UPSTREAM.netloc}{self.path}", data=body, headers=headers)
        SigV4Auth(SESSION.get_credentials().get_frozen_credentials(), "bedrock-agentcore", REGION).add_auth(request)
        conn = http.client.HTTPSConnection(UPSTREAM.netloc, timeout=300)
        conn.request(self.command, self.path, body, dict(request.headers.items()))
        response = conn.getresponse()
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() not in ("connection", "transfer-encoding", "content-length", "keep-alive"):
                self.send_header(key, value)
        self.end_headers()
        while chunk := response.read1(65536):
            self.wfile.write(chunk)
            self.wfile.flush()
        conn.close()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
