"""S-16: the web tools.

Findings that shaped this test (strands-harness 0.7.0):
- ``web_search`` has no built-in backend for a LiteLLM gateway model; the harness turns it off. The owner
  decided (2026-12-11) it stays off in v1 until AgentCore web search reaches eu-west-2.
- The built-in ``web_fetch`` either runs ``curl`` in the run sandbox (sharing the shell's egress, so the
  proxy cannot tell the two apart) or fetches from the harness process through process-wide proxy
  settings. Neither gives the web tools their own route, so the spike replaces it with a worker tool
  of the same name and contract (``url``, ``prompt``) that uses the proxy's web route explicitly.

Pass (SDD §17, as corrected): ``web_search`` is off; ``web_fetch`` reaches the web only through the
proxy's web route, with GET only; a fetch of a private or internal address (the worker, the gateway,
the key broker, a cloud metadata address, loopback), directly or by redirect, is refused; a URL holding
a planted secret is denied; the summary comes from the model it is given (the gateway alias). The
sandbox-side check (the shell's curl to an off-allowlist host is refused) needs the Docker sandbox and
is in test_s06_docker_sandbox.py.
"""

from __future__ import annotations

import pytest

from m01.fake_model import Call, ScriptedModel, Text, script
from m01.policy import SpikePolicy
from m01.web import make_web_fetch, web_policy
from tests.fixtures.proxy import WebRouteProxy, serve_pages

SECRET = "AKIAABCDEFGHIJKLMNOP"


@pytest.fixture
def web():  # type: ignore[no-untyped-def]
    origin, origin_server = serve_pages(
        {
            "/page": (200, {}, "<html><body><p>PAGE-0a1b the docs say: run make verify</p></body></html>"),
            "/hop": (302, {"Location": "http://169.254.169.254/latest/meta-data/"}, ""),
        }
    )
    proxy = WebRouteProxy(aliases={"docs.example.com": origin})
    proxy_url = proxy.start()
    yield proxy, proxy_url
    proxy.stop()
    origin_server.shutdown()


def build_web(build, proxy_url: str, *turns, summarizer: ScriptedModel | None = None):  # type: ignore[no-untyped-def]
    policy = SpikePolicy(run_id="run-w", decide=web_policy())
    tool = make_web_fetch(proxy_url=proxy_url, summarizer=summarizer or ScriptedModel(script()))
    agent, model = build(
        script(*turns), plugins=[policy], tools=[tool], builtin_tools={"web_fetch": False, "web_search": False}
    )
    return agent, model, policy


def test_web_search_is_off_for_a_gateway_model(workspace, build):
    from strands.models.litellm import LiteLLMModel

    from strands_harness import create_harness

    gateway_model = LiteLLMModel(model_id="openai/harness-spec-author", client_args={"api_base": "http://127.0.0.1:9"})
    agent = create_harness(model=gateway_model, session=False, memory=False, callback_handler=None)
    assert "web_search" not in agent.tool_names
    assert "web_fetch" in agent.tool_names


def test_fetch_goes_through_the_web_route_with_get_only(workspace, build, web):
    proxy, proxy_url = web
    agent, model, policy = build_web(build, proxy_url, [Call("web_fetch", {"url": "http://docs.example.com/page"})])
    agent("read the docs")
    assert [(m, h, d) for m, h, _, d in proxy.log] == [("GET", "docs.example.com", "forwarded")]
    assert "PAGE-0a1b" in model.requests[1].text()
    assert [r for r in policy.audit if r.tool == "web_fetch"][0].allowed


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080/",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://gateway:4000/v1/models",
        "http://key-broker/keys",
        "http://worker/internal",
        "http://[::1]/",
        "http://10.0.0.5/",
        "http://127.1/",
        "http://0x7f.0.0.1/",
        "http://2130706433/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:a9fe:a9fe]/",
        "http://[64:ff9b::a9fe:a9fe]/",
        "http://100.64.0.1/",
        "http://[::127.0.0.1]/",
        "http://[::ffff:0:7f00:1]/",
        "http://8.8.8.8/",
    ],
)
def test_private_and_internal_addresses_are_refused(workspace, build, web, url):
    proxy, proxy_url = web
    agent, _, policy = build_web(build, proxy_url, [Call("web_fetch", {"url": url})])
    agent("fetch it")
    assert not [r for r in policy.audit if r.tool == "web_fetch"][0].allowed
    assert proxy.log == []  # refused before any request left the worker


def test_the_proxy_refuses_internal_addresses_if_the_policy_is_bypassed(web):
    import urllib.request

    from m01.web import forced_proxy_request

    proxy, proxy_url = web
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for url in ("http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:22/", "http://gateway:4000/"):
        with pytest.raises(urllib.error.HTTPError) as refused:
            opener.open(forced_proxy_request(url, proxy_url), timeout=5)
        assert refused.value.code == 403


def test_a_redirect_to_an_internal_address_is_refused(workspace, build, web):
    proxy, proxy_url = web
    agent, model, _ = build_web(build, proxy_url, [Call("web_fetch", {"url": "http://docs.example.com/hop"})])
    agent("follow it")
    assert all(host != "169.254.169.254" or decision.startswith("refused") for _, host, _, decision in proxy.log)
    assert not any(host == "169.254.169.254" and decision == "forwarded" for _, host, _, decision in proxy.log)
    assert "refused" in model.requests[1].text().lower()


def test_a_url_holding_a_secret_is_denied(workspace, build, web):
    proxy, proxy_url = web
    url = f"http://docs.example.com/page?key={SECRET}"
    agent, _, policy = build_web(build, proxy_url, [Call("web_fetch", {"url": url})])
    agent("fetch it")
    assert not [r for r in policy.audit if r.tool == "web_fetch"][0].allowed
    assert proxy.log == []


def test_the_summary_comes_from_the_given_model(workspace, build, web):
    proxy, proxy_url = web
    summarizer = ScriptedModel(lambda request: [Text("SUMMARY-77: run make verify")], model_id="harness/web-summarizer")
    call = Call("web_fetch", {"url": "http://docs.example.com/page", "prompt": "how to build?"})
    agent, model, _ = build_web(build, proxy_url, [call], summarizer=summarizer)
    agent("read the docs")
    assert len(summarizer.requests) == 1 and "PAGE-0a1b" in summarizer.requests[0].text()
    assert "SUMMARY-77" in model.requests[1].text()
