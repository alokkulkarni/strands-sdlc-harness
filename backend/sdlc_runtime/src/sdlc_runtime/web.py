"""The worker's `web_fetch` (SDD §9.6), ported from M01 S-16 (`spikes/m01/web.py`).

Same name and contract as the harness's built-in (`url`, `prompt`), but run by the worker and sent through the
egress proxy's web route: a second port of the same proxy that takes only the worker's proxy credential (owner
2026-12-23). The credential lives in the worker process and goes only in the `Proxy-Authorization` header, which
urllib sends on the proxy hop (on the CONNECT tunnel for https), never to the origin; it never enters a run's
sandbox (CLAUDE.md rule 20).

The policy decides the first URL before the call (`web-destination`, `deny-secrets`). The tool asks the same engine
at each redirect hop, because the policy sees only the first URL, so each hop is audited with its destination; only
an `Allow` lets a hop through, and an error in the check refuses it (rule 21). The proxy resolves each name itself
and refuses private destinations, which covers DNS answers the worker never sees. GET only: the tool has no method.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import html
import http.client
import re
import socket
import ssl
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

from sdlc_policy.engine import Allow, Call, PolicyEngine, Run
from strands import Agent, tool
from strands.models import Model

from sdlc_runtime.envelope import NOTICE, source_of, wrap_text

MAX_BYTES = 2 * 1024 * 1024
MAX_CHARS = 50_000
MAX_REDIRECTS = 3
DEADLINE = 30.0
REDIRECTS = frozenset({301, 302, 303, 307, 308})


@dataclass(frozen=True)
class WebProxy:
    """The egress proxy's web route and the worker's credential for it. `repr` leaves the password out."""

    url: str
    user: str
    password: str

    def __repr__(self) -> str:
        return f"WebProxy(url={self.url!r}, user={self.user!r}, password=...)"

    @property
    def authorization(self) -> str:
        return "Basic " + base64.b64encode(f"{self.user}:{self.password}".encode()).decode()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _text_of(body: bytes, content_type: str) -> str:
    text = body.decode("utf-8", errors="replace")
    if "html" in content_type:
        text = re.sub(r"\s+", " ", html.unescape(_strip_markup(text))).strip()
    return text[:MAX_CHARS]


def _strip_markup(page: str) -> str:
    """The page's text without its tags, scripts and styles, in one forward pass of `str.find` (linear: a regex here
    went quadratic on 2 MiB of unclosed tags, security review of 574e49d). An unclosed tag ends the text."""
    lower, parts, at, size = page.lower(), [], 0, 0
    while size < MAX_CHARS:
        start = page.find("<", at)
        if start < 0:
            parts.append(page[at:])
            break
        parts.append(page[at:start])
        size += start - at
        end = page.find(">", start)
        if end < 0:
            break
        name = (lower[start + 1 : end].split(None, 1) or [""])[0]
        at = end + 1
        if name in ("script", "style"):
            close = lower.find(f"</{name}", at)
            at = len(page) if close < 0 else (lower.find(">", close) + 1 or len(page))
        parts.append(" ")
    return "".join(parts)


def _request(url: str, proxy: WebProxy) -> urllib.request.Request:
    """A GET that always goes to the proxy. urllib's ProxyHandler honours the platform's bypass list (macOS skips the
    proxy for loopback and link-local addresses, an M01 finding), so the proxy is set on the request itself."""
    if urlsplit(url).scheme not in ("http", "https"):  # the policy checked it; this keeps file: and the like out
        raise ValueError("only an http(s) URL")
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "sdlc-harness-web-fetch"})  # noqa: S310
    request.set_proxy(urlsplit(proxy.url).netloc, urlsplit(url).scheme)
    request.add_header("Proxy-Authorization", proxy.authorization)
    return request


def _hop_allowed(engine: PolicyEngine, run: Run, url: str) -> bool:
    try:
        return isinstance(engine.decide(Call("web_fetch", {"url": url}), run), Allow)
    except Exception:  # policy fails closed (CLAUDE.md rule 21)
        return False


class _Watchdog:
    """Ends one fetch at its deadline, whatever phase it is in: connect, tunnel, TLS, headers, chunks or body. A socket
    timeout bounds one read, not a server that drips (security reviews of 574e49d, e46d178), so at the deadline the
    watchdog shuts every connection the fetch opened. It keeps a dup of each socket: TLS detaches the original, and a
    dup shares the connection, so its shutdown unblocks whoever reads it."""

    def __init__(self, seconds: float) -> None:
        self.fired = False
        self._lock = threading.Lock()
        self._dups: list[socket.socket] = []
        self._timer = threading.Timer(seconds, self._fire)
        self._timer.daemon = True
        self._timer.start()

    def connect(self, *args: Any, **kwargs: Any) -> socket.socket:
        sock = socket.create_connection(*args, **kwargs)
        with self._lock:
            if not self.fired:
                self._dups.append(sock.dup())
                return sock
        sock.close()
        raise TimeoutError

    def _fire(self) -> None:
        with self._lock:
            self.fired = True
            dups = list(self._dups)
        for dup in dups:
            with contextlib.suppress(OSError):
                dup.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self._timer.cancel()
        with self._lock:
            dups, self._dups = self._dups, []
        for dup in dups:
            dup.close()


def _opener(watchdog: _Watchdog) -> urllib.request.OpenerDirector:
    """urllib with each connection opened through the watchdog, and no redirect followed on its own."""

    class Plain(http.client.HTTPConnection):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._create_connection = watchdog.connect

    class Tls(http.client.HTTPSConnection):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._create_connection = watchdog.connect

    context = ssl.create_default_context()

    class PlainHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(Plain, req)

    class TlsHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
            return self.do_open(Tls, req, context=context)

    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(), PlainHandler(), TlsHandler())


def make_web_fetch(
    *, proxy: WebProxy, summarizer: Model, engine: PolicyEngine, run: Run, deadline: float = DEADLINE
) -> Any:
    """The `web_fetch` tool for one run. `summarizer` answers `prompt`: a gateway alias on the run's key. A fetch, all
    its hops included, ends by `deadline` seconds."""

    def follow(url: str, opener: urllib.request.OpenerDirector) -> str:
        for hop in range(MAX_REDIRECTS + 1):
            if hop and not _hop_allowed(engine, run, url):
                return f"Fetch refused: the redirect to {url} is refused by policy."
            try:
                with opener.open(_request(url, proxy), timeout=deadline) as response:
                    return _text_of(response.read(MAX_BYTES), response.headers.get("Content-Type", ""))
            except urllib.error.HTTPError as error:
                location = error.headers.get("Location")
                if error.code in REDIRECTS and location:
                    url = urljoin(url, location)
                    continue
                if error.code in (403, 407):
                    return f"Fetch refused by the egress proxy (HTTP {error.code})."
                return f"Fetch failed: HTTP {error.code}."
        return "Fetch refused: too many redirects."

    def fetch(url: str) -> str:
        watchdog = _Watchdog(deadline)
        try:
            text = follow(url, _opener(watchdog))
        except urllib.error.URLError as error:  # https: the proxy refusing the CONNECT arrives as the reason
            refused = re.match(r"Tunnel connection failed: (403|407)", str(error.reason))
            cause = type(error.reason).__name__ if isinstance(error.reason, BaseException) else "URLError"
            text = f"Fetch refused by the egress proxy (HTTP {refused[1]})." if refused else f"Fetch failed: {cause}."
        except (OSError, ValueError, http.client.HTTPException) as error:  # TimeoutError is an OSError
            text = f"Fetch failed: {type(error).__name__}."
        finally:
            watchdog.close()
        # a connection cut at the deadline can end in any error, or in what reads as a whole short page
        return f"Fetch failed: the page did not arrive within {deadline:g} s." if watchdog.fired else text

    @tool
    async def web_fetch(url: str, prompt: str = "") -> str:
        """Fetch a public http(s) URL and answer `prompt` about it; with no prompt, return the page text.

        Args:
            url: The http(s) URL to fetch.
            prompt: What to extract from or answer about the page. Empty returns the page text.
        """
        text = await asyncio.to_thread(fetch, url)
        if not prompt or text.startswith("Fetch "):
            return text
        reader = Agent(
            model=summarizer,
            system_prompt=f"Answer the question using only the page inside the envelope. {NOTICE}",
            callback_handler=None,
        )
        page = wrap_text(text, source_of("web_fetch", {"url": url}))  # the URL without its query
        answer = await reader.invoke_async(f"Question: {prompt}\n\n{page}")
        return str(answer)

    return web_fetch
