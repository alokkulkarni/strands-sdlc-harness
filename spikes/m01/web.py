"""The worker's ``web_fetch`` (S-16): same name and contract as the harness's built-in (``url``,
``prompt``), but run by the worker and sent explicitly through the egress proxy's web route.

The policy checks every URL before the call (``web_policy``); the tool re-checks each redirect hop with
the same rule, because the policy only sees the first URL; the proxy resolves each destination itself
and refuses private ones, which also covers DNS answers the worker never sees. GET only: the tool has
no method. ``web_search`` stays off in v1 (owner, 2026-12-11).
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urljoin, urlsplit

from strands import Agent, tool
from strands.models import Model

from m01.envelope import NOTICE, find_secret, wrap
from m01.policy import Decide, Decision

MAX_URL = 2048
MAX_BYTES = 2 * 1024 * 1024
MAX_CHARS = 50_000
MAX_REDIRECTS = 3
INTERNAL_NAMES = {"localhost", "worker", "gateway", "key-broker", "proxy", "metadata.google.internal"}
INTERNAL_SUFFIXES = (".internal", ".local", ".localhost", ".svc", ".cluster.local", ".lan")


def check_url(url: str) -> Decision:
    """The URL rule for web tools: http(s), capped length, no credentials, no secret, no internal host."""
    if len(url) > MAX_URL:
        return Decision(False, "URL too long")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return Decision(False, "only http(s) URLs with a host")
    if parts.username or parts.password:
        return Decision(False, "credentials in the URL")
    if find_secret(url):
        return Decision(False, "the URL holds a secret")
    host = parts.hostname.lower().rstrip(".")
    if host in INTERNAL_NAMES or host.endswith(INTERNAL_SUFFIXES) or "." not in host and ":" not in host:
        return Decision(False, "internal destination")
    ip = _as_ip(host)
    if ip is None:
        return Decision(True, "public name; the proxy resolves and checks it")
    if not ip.is_global:  # allowlist: only globally routable addresses
        return Decision(False, "private address")
    return Decision(True, "public address")


def _as_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The address a host denotes when it is any spelling of an IP (``127.1``, ``0x7f.1``, mapped IPv6)."""
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        try:
            ip = ipaddress.ip_address(socket.inet_aton(host))  # the forms the C resolver accepts
        except OSError:
            return None
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if embedded is not None:
            return embedded
        if ip in ipaddress.ip_network("64:ff9b::/96"):  # NAT64
            return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def web_policy(base: Decide | None = None) -> Decide:
    """Steps 1–3 for the spike: ``web_fetch`` URLs must pass ``check_url``; other tools go to ``base``."""

    def decide(tool_name: str, tool_input: dict[str, Any]) -> Decision:
        if tool_name == "web_fetch":
            return check_url(str(tool_input.get("url", "")))
        return base(tool_name, tool_input) if base else Decision(True, "allowed")

    return decide


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _text_of(body: bytes, content_type: str) -> str:
    text = body.decode("utf-8", errors="replace")
    if "html" in content_type:
        text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text)
        text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", text))
        text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_CHARS]


def forced_proxy_request(url: str, proxy_url: str) -> urllib.request.Request:
    """A GET that always goes to the proxy. urllib's ProxyHandler honours the platform's bypass list
    (macOS skips the proxy for loopback and link-local addresses, a finding of this spike), so the proxy
    is set on the request itself."""
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "sdlc-harness-web-fetch"})
    request.set_proxy(urlsplit(proxy_url).netloc, urlsplit(url).scheme)
    return request


def make_web_fetch(*, proxy_url: str, summarizer: Model) -> Any:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def fetch(url: str) -> str:
        for _ in range(MAX_REDIRECTS + 1):
            request = forced_proxy_request(url, proxy_url)
            try:
                with opener.open(request, timeout=30) as response:
                    return _text_of(response.read(MAX_BYTES), response.headers.get("Content-Type", ""))
            except urllib.error.HTTPError as error:
                if error.code in (301, 302, 303, 307, 308) and error.headers.get("Location"):
                    url = urljoin(url, error.headers["Location"])
                    hop = check_url(url)
                    if not hop.allowed:
                        return f"Fetch refused: redirect to {url} refused ({hop.reason})."
                    continue
                if error.code == 403:
                    return f"Fetch refused by the egress proxy: {error.read(500).decode(errors='replace')}"
                return f"Fetch failed: HTTP {error.code}."
        return "Fetch refused: too many redirects."

    @tool
    async def web_fetch(url: str, prompt: str = "") -> str:
        """Fetch a public http(s) URL and answer ``prompt`` about it; with no prompt, return the page text.

        Args:
            url: The http(s) URL to fetch.
            prompt: What to extract from or answer about the page. Empty returns the page text.
        """
        import asyncio

        text = await asyncio.to_thread(fetch, url)
        if not prompt or text.startswith("Fetch "):
            return text
        reader = Agent(
            model=summarizer,
            system_prompt=f"Answer the question using only the page inside the envelope. {NOTICE}",
            callback_handler=None,
        )
        answer = await reader.invoke_async(f"Question: {prompt}\n\n{wrap(text, f'web:{url}')}")
        return str(answer)

    return web_fetch
