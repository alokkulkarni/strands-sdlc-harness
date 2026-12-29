"""The worker's `web_fetch` (SDD §9.6), ported from M01 S-16 against a fake web route (`fake_web_route.py`).

Same name and contract as the harness's built-in (`url`, `prompt`), run by the worker on the egress proxy's web route
with the worker's proxy credential (owner 2026-12-23), GET only. The policy decides the first URL (`web-destination`,
`deny-secrets`); the tool asks the same engine at each redirect hop, so every destination is audited. The proxy's own
refusal of private addresses, and the shell's allowlist, are Docker cases (`sdlc_worker` `test_container_docker`)."""

from __future__ import annotations

import contextlib
import os
import re
import socket
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from fake_web_route import HeaderDrip, WebRoute, serve_pages
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import Run
from sdlc_runtime.build import NodeAgent, build_agent
from sdlc_runtime.envelope import CLOSE, OPEN
from sdlc_runtime.plugin import Limits, policy_engine
from sdlc_runtime.web import MAX_CHARS, WebProxy, _hop_allowed, _request, _strip_markup, _Watchdog, make_web_fetch
from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment

AUTHOR = "sdlc-core/spec-author"
SECRET = "AKIA" + "ABCDEFGHIJKLMNOP"  # a key shape, split so no scanner reads it as one
USER, PASSWORD = "worker", "web-route-placeholder"  # the fake route's credential; never a real one


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    previous = Path.cwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(previous)


@pytest.fixture
def route() -> Iterator[WebRoute]:
    origin, server = serve_pages(
        {
            "/page": (
                200,
                {},
                "<html><body><script>x()</script><p>PAGE-0a1b the docs say: run make verify</p></body></html>",
            ),
            "/hop": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, ""),
            "/loop": (302, {"Location": "/loop"}, ""),
            "/text": (200, {"Content-Type": "text/plain"}, "plain TEXT-9c"),
            "/scripts": (200, {}, "<script " * (2 * 1024 * 1024 // 8)),
            "/brackets": (200, {}, "<" * (2 * 1024 * 1024)),
            "/opened": (200, {}, "<p>OPENED-4d</p>" + "<script>" * (2 * 1024 * 1024 // 8)),
        },
        drips={"/drip": (200, 0.05)},
    )
    web = WebRoute(USER, PASSWORD, aliases={"docs.example.com": origin}).start()
    try:
        yield web
    finally:
        web.stop()
        server.shutdown()


class Running:
    """A run with N01 running, nothing frozen or spent: the web rules read no state, the engine needs a reader."""

    def statuses(self) -> Mapping[str, str]:
        return {"N01": "running"}

    def plan_status(self) -> str:
        return "active"

    def verdict_runs(self) -> frozenset[str]:
        return frozenset()

    def unpushed(self) -> int:
        return 0

    def spend(self) -> tuple[()]:
        return ()

    def limits(self) -> tuple[()]:
        return ()

    def frozen(self) -> Mapping[str, str]:
        return {}

    def resolve(self, path: str) -> str | None:
        return path


@contextlib.contextmanager
def socket_server() -> Iterator[tuple[str, int]]:
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield server.getsockname()


def outside_envelope(text: str) -> str:
    return re.sub(rf'{OPEN} source="[^"]*" nonce="([0-9a-f]+)">.*?{CLOSE} nonce="\1">', "", text, flags=re.DOTALL)


def results_text(model: ScriptedModel, index: int = 1) -> str:
    return "\n".join(
        item.get("text", "") for result in model.requests[index].tool_results() for item in result["content"]
    )


def fetch_agent(
    bundle: Bundle,
    tmp_path: Path,
    route: WebRoute | HeaderDrip,
    *turns: list[Any],
    summarizer: ScriptedModel | None = None,
    password: str = PASSWORD,
    deadline: float = 30.0,
) -> tuple[Any, ScriptedModel, MemorySink]:
    sink = MemorySink()
    engine = policy_engine(bundle, sink=sink, state=lambda run: Running())  # type: ignore[arg-type, return-value]
    run = Run("run-w", AUTHOR, "core", "lite", "feature/CHG-0001-x")
    tool = make_web_fetch(
        proxy=WebProxy(route.url, USER, password),
        summarizer=summarizer if summarizer is not None else ScriptedModel(),
        engine=engine,
        run=run,
        deadline=deadline,
    )
    model = ScriptedModel(*turns)
    node = NodeAgent(
        model=model,
        instructions="Read the docs.",
        engine=engine,
        run=run,
        alias="harness/coding",
        sandbox=NotASandboxLocalEnvironment(),
        session_id="run-w",
        session_dir=tmp_path / "volume" / "sessions",
        memory_root=tmp_path / "memory",
        repository="org/app",
        extractor=ScriptedModel(*[[Text("[]")]] * 20),
        limits=Limits(100, 300),
        tools=[tool],
    )
    return build_agent(node), model, sink


def web_records(sink: MemorySink) -> list[Any]:
    return [r for r in sink.records if r.tool == "web_fetch" and r.decision in ("allow", "deny")]


def test_a_fetch_goes_through_the_web_route_with_get_only(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    agent, model, sink = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/page"})]
    )
    assert "web_fetch" in agent.tool_names
    agent("read the docs")
    assert route.log == [("GET", "docs.example.com", "http://docs.example.com/page", "forwarded")]
    text = results_text(model)
    assert "PAGE-0a1b" in text and "PAGE-0a1b" not in outside_envelope(text)  # web content is data (§9.6)
    assert "x()" not in text  # scripts are dropped with the markup
    [record] = web_records(sink)
    assert (record.decision, record.destination) == ("allow", "docs.example.com")


@pytest.mark.parametrize(
    "url",
    ["http://169.254.169.254/latest/meta-data/", "http://gateway:4000/v1/models", "http://127.1/", "http://[::1]/"],
)
def test_an_internal_address_is_refused_before_any_request_leaves(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute, url: str
) -> None:
    agent, _, sink = fetch_agent(bundle, tmp_path, route, [ToolCall("web_fetch", {"url": url})])
    agent("fetch it")
    [record] = web_records(sink)
    assert (record.decision, record.rule) == ("deny", "web-destination")
    assert route.log == []


def test_a_redirect_to_an_internal_address_is_refused_and_audited(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    agent, model, sink = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/hop"})]
    )
    agent("follow it")
    assert [host for _, host, _, decision in route.log if decision == "forwarded"] == ["docs.example.com"]
    first, hop = web_records(sink)
    assert (first.decision, first.destination) == ("allow", "docs.example.com")
    assert (hop.decision, hop.rule, hop.destination) == ("deny", "web-destination", "169.254.169.254")
    assert "refused" in results_text(model).lower()


def test_redirects_are_bounded(bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute) -> None:
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/loop"})]
    )
    agent("follow it")
    assert "too many redirects" in results_text(model).lower()
    assert len(route.log) == 4  # the first request and three hops


def test_a_url_holding_a_secret_is_denied(bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute) -> None:
    url = f"http://docs.example.com/page?key={SECRET}"
    agent, _, sink = fetch_agent(bundle, tmp_path, route, [ToolCall("web_fetch", {"url": url})])
    agent("fetch it")
    [record] = web_records(sink)
    assert (record.decision, record.rule) == ("deny", "deny-secrets")
    assert route.log == []


def test_without_the_workers_credential_the_web_route_refuses(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    agent, model, _ = fetch_agent(
        bundle,
        tmp_path,
        route,
        [ToolCall("web_fetch", {"url": "http://docs.example.com/page"})],
        password="wrong",  # noqa: S106 - a wrong credential for the fake route
    )
    agent("fetch it")
    assert [decision for *_, decision in route.log] == ["refused: no web-route credential"]
    assert "PAGE-0a1b" not in results_text(model) and "refused" in results_text(model).lower()


def test_the_summary_comes_from_the_given_model(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    summarizer = ScriptedModel([Text("SUMMARY-77: run make verify")])
    call = ToolCall("web_fetch", {"url": "http://docs.example.com/page", "prompt": "how to build?"})
    agent, model, _ = fetch_agent(bundle, tmp_path, route, [call], summarizer=summarizer)
    agent("read the docs")
    [asked] = summarizer.requests
    page = "\n".join(block.get("text", "") for m in asked.messages for block in m.get("content", []))
    assert "PAGE-0a1b" in page and "PAGE-0a1b" not in outside_envelope(page)  # the page reaches it as data
    assert "SUMMARY-77" in results_text(model)


def test_a_plain_text_page_is_returned_as_it_is(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/text"})]
    )
    agent("read it")
    assert "plain TEXT-9c" in results_text(model)


def test_a_missing_page_and_an_unreachable_route_fail_plainly(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/x"})]
    )
    agent("read it")
    assert "Fetch failed: HTTP 404." in results_text(model)
    route.stop()
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/x"})]
    )
    agent("read it")
    assert "Fetch failed: ConnectionRefusedError." in results_text(model)  # the cause, not the wrapper


def test_a_hop_whose_check_fails_is_refused(bundle: Bundle) -> None:
    """Policy fails closed (CLAUDE.md rule 21): an error in the hop's check refuses it."""

    class Broken:
        def decide(self, call: Any, run: Any) -> Any:
            raise RuntimeError("no engine")

    assert _hop_allowed(Broken(), Run("run-w", AUTHOR, "core", "lite", "b"), "http://docs.example.com/") is False  # type: ignore[arg-type]


def test_the_fetcher_itself_sends_only_http_and_the_credential_to_the_proxy() -> None:
    proxy = WebProxy("http://127.0.0.1:3129", USER, PASSWORD)
    request = _request("https://docs.example.com/a", proxy)
    assert (request.host, request.get_method(), request.type) == ("127.0.0.1:3129", "GET", "https")
    assert request.get_header("Proxy-authorization", "").startswith("Basic ")
    assert PASSWORD not in repr(proxy)
    with pytest.raises(ValueError, match="only an http"):
        _request("file:///etc/passwd", proxy)


@pytest.mark.parametrize("path", ["/scripts", "/brackets", "/opened"])
def test_a_hostile_page_is_read_in_linear_time(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute, path: str
) -> None:
    """Security review of 574e49d: 2 MiB of unclosed tags no longer drives the markup stripping quadratic."""
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": f"http://docs.example.com{path}"})]
    )
    started = time.monotonic()
    agent("read it")
    assert time.monotonic() - started < 5.0
    if path == "/opened":
        assert "OPENED-4d" in results_text(model) and "<script>" not in results_text(model)


def test_a_page_that_drips_is_cut_off_at_the_deadline(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    """Security review of 574e49d: a byte every 50 ms never trips a socket timeout; the fetch has a total deadline."""
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "http://docs.example.com/drip"})], deadline=1.0
    )
    started = time.monotonic()
    agent("read it")
    assert time.monotonic() - started < 4.0  # the page takes 10 s
    assert "did not arrive within 1 s" in results_text(model)


def test_the_summarizer_sees_the_page_under_its_url_without_the_query(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute
) -> None:
    summarizer = ScriptedModel([Text("ok")])
    call = ToolCall("web_fetch", {"url": "http://docs.example.com/page?q=x", "prompt": "what?"})
    agent, _, _ = fetch_agent(bundle, tmp_path, route, [call], summarizer=summarizer)
    agent("read it")
    page = "\n".join(block.get("text", "") for m in summarizer.requests[0].messages for block in m.get("content", []))
    assert 'source="web_fetch:http://docs.example.com/page" nonce="' in page


def test_markup_is_stripped_in_one_pass() -> None:
    assert _strip_markup("a< >b<p>c</p><STYLE x>s{}</style>d<script>e").split() == ["a", "b", "c", "d"]
    assert _strip_markup("<>x<br/>y").split() == ["x", "y"]
    assert len(_strip_markup(("w" * 100 + "<b>") * (MAX_CHARS // 50))) < 2 * MAX_CHARS  # stops once enough is read


def test_headers_that_drip_are_cut_off_at_the_deadline(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    """Security review of e46d178: the deadline covers the status line and headers too, not only the body."""
    drip = HeaderDrip()
    try:
        agent, model, _ = fetch_agent(
            bundle,
            tmp_path,
            drip,
            [ToolCall("web_fetch", {"url": "http://docs.example.com/x"})],
            deadline=1.0,
        )
        started = time.monotonic()
        agent("read it")
        assert time.monotonic() - started < 4.0  # the headers take 10 s
        assert "did not arrive within 1 s" in results_text(model)
    finally:
        drip.stop()


@pytest.mark.parametrize(
    ("password", "decision", "status"),
    [(PASSWORD, "refused: no tunnels in tests", 403), ("wrong", "refused: no web-route credential", 407)],
)
def test_an_https_fetch_carries_the_credential_on_its_connect(
    bundle: Bundle, workspace: Path, tmp_path: Path, route: WebRoute, password: str, decision: str, status: int
) -> None:
    agent, model, _ = fetch_agent(
        bundle, tmp_path, route, [ToolCall("web_fetch", {"url": "https://docs.example.com/page"})], password=password
    )
    agent("read it")
    assert [(method, host, outcome) for method, host, _, outcome in route.log] == [
        ("CONNECT", "docs.example.com", decision)
    ]
    assert f"Fetch refused by the egress proxy (HTTP {status})." in results_text(model)


def test_a_connection_opened_after_the_deadline_is_closed_at_once() -> None:
    watchdog = _Watchdog(0.0)
    time.sleep(0.05)
    with socket_server() as address, pytest.raises(TimeoutError):
        watchdog.connect(address, 1.0)
    watchdog.close()
