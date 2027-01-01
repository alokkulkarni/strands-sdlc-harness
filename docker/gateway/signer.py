"""SigV4 signing hop between LiteLLM and the Bedrock AgentCore Gateway (M01, D-27).

LiteLLM can sign Bedrock calls but not calls to an AgentCore Gateway's ``/inference`` endpoint, and the gateway
is set to ``AWS_IAM`` inbound auth (never ``NONE``). This hop listens only on the compose network, drops the
caller's credentials headers, signs each request for ``bedrock-agentcore`` with the gateway stack's AWS identity,
and streams the answer back unchanged. Only plain ``/inference/…`` paths are forwarded: every segment a plain
name, so no ``.`` or ``..`` segment, percent escape or empty segment can reach another path upstream. Queries and
ids with ``:`` are refused too (LiteLLM's chat calls use neither; model-list paging would need them).

The router may serve a different model than the alias names (a rule, or a fallback). LiteLLM overwrites the
answer's ``model`` with the alias, so the hop copies the served model into ``x-harness-served-model``
(LiteLLM passes provider headers on as ``llm_provider-…``): from the JSON body, or from a stream's first event that
names it (Anthropic's ``message_start``, an OpenAI chunk), read before the headers are sent. It also reports the
provider that served the call in ``x-harness-served-provider``: on the Messages path from the message id (Bedrock's
ids start ``msg_bdrk_``, the Anthropic API's ``msg_``; the model name cannot tell them apart, and the id prefix is a
provider convention, not a contract: recorded as such); on the Chat Completions path always Bedrock, the only target
that serves it (D-29: the Anthropic target is reached by Messages pins only; D-75: harness/bounded).

Environment: AGENTCORE_GATEWAY_URL (https://<id>.gateway.bedrock-agentcore.<region>.amazonaws.com), AWS_REGION.
"""

from __future__ import annotations

import http.client
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

UPSTREAM = urlsplit(os.environ["AGENTCORE_GATEWAY_URL"])
REGION = os.environ.get("AWS_REGION", "eu-west-2")
INFERENCE_PATH = re.compile(r"/inference(?:/[A-Za-z0-9_-][A-Za-z0-9._-]{0,63}){1,8}")
FORWARD = ("content-type", "accept", "anthropic-version", "anthropic-beta", "traceparent", "tracestate")
SESSION = boto3.Session()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # close-delimited: streamed answers pass through unchanged

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"signer {self.command} {self.path} " + (fmt % args), flush=True)

    def do_POST(self) -> None:
        self._forward()

    def do_GET(self) -> None:
        self._forward()

    def _forward(self) -> None:
        if not INFERENCE_PATH.fullmatch(self.path):
            self.send_error(404, "only /inference/ is forwarded")
            return
        length = int(self.headers.get("content-length") or 0)
        # No body when none came: the gateway's front end refuses a GET with Content-Length: 0 (400).
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() in FORWARD}
        headers["host"] = UPSTREAM.netloc
        request = AWSRequest(
            method=self.command, url=f"https://{UPSTREAM.netloc}{self.path}", data=body, headers=headers
        )
        SigV4Auth(SESSION.get_credentials().get_frozen_credentials(), "bedrock-agentcore", REGION).add_auth(request)
        conn = http.client.HTTPSConnection(UPSTREAM.netloc, timeout=300)
        conn.request(self.command, self.path, body, dict(request.headers.items()))
        response = conn.getresponse()
        streaming = "event-stream" in (response.getheader("content-type") or "")
        head = response.read1(65536) if streaming else response.read()
        while streaming and head and not MODEL.search(head) and len(head) < 262144:
            more = response.read1(65536)
            if not more:
                break
            head += more
        served = served_model(head)
        provider = served_provider(head, self.path)
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() not in ("connection", "transfer-encoding", "content-length", "keep-alive"):
                self.send_header(key, value)
        if served:
            self.send_header("x-harness-served-model", served)
        if provider:
            self.send_header("x-harness-served-provider", provider)
        self.end_headers()
        self.wfile.write(head)
        self.wfile.flush()
        while streaming and (chunk := response.read1(65536)):
            self.wfile.write(chunk)
            self.wfile.flush()
        conn.close()


MODEL = re.compile(rb'"model"\s*:\s*"([^"]{1,200})"')
MESSAGE_ID = re.compile(rb'"id"\s*:\s*"(msg_[A-Za-z0-9_]{1,200})"')
SAFE = re.compile(r"[A-Za-z0-9._:/@-]{1,200}")


def served_model(head: bytes) -> str | None:
    """The served model from a JSON answer or the first stream event; None when absent or not a plain model id."""
    value: object = None
    try:
        body = json.loads(head)
        value = body.get("model") if isinstance(body, dict) else None
    except ValueError:
        found = MODEL.search(head)
        value = found.group(1).decode(errors="replace") if found else None
    # Never echo provider text into a header unless it is a plain model id (no CR/LF, no header injection).
    return value if isinstance(value, str) and SAFE.fullmatch(value) else None


def served_provider(head: bytes, path: str) -> str | None:
    """bedrock or anthropic: bedrock on the Chat Completions path; else from the first message id, None if none."""
    if path == "/inference/v1/chat/completions":
        return "bedrock"
    found = MESSAGE_ID.search(head)
    if not found:
        return None
    return "bedrock" if found.group(1).startswith(b"msg_bdrk_") else "anthropic"


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()  # noqa: S104 - reached only on `router`
