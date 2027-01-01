"""The gateway's MCP servers reconciled through its admin API (REQ-MCP-003, REQ-MCP-007, D-94): DELETE what the
registry does not serve (the kill switch, first), PUT what differs (the whole entry), POST what is missing, then list
again to confirm. Ports sdlc-harness gateway-config reconcile.test.ts, all 15 cases (:110 to :312), against a stand-in
that behaves as LiteLLM v1.104.3's `/v1/mcp/server` did upstream: generated IDs, names unique ignoring case, PUT a
partial update, config-defined servers (`is_config`) 404 to PUT and DELETE."""

from __future__ import annotations

import json
import secrets
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from sdlc_worker.gateway_admin import GRANTS, RESTART, admin_api, reconcile_mcp_servers

KEY = f"sk-{secrets.token_hex(12)}"  # made per run (rule 18)
URL = "http://127.0.0.1:4000"


def entry(**more: Any) -> dict[str, Any]:
    return {
        "url": "http://mock-jira-mcp:7430/mcp",
        "transport": "http",
        "description": "Jira",
        "allowed_tools": ["getJiraIssue", "addCommentToJiraIssue"],
        "extra_headers": ["x-harness-change-id"],
        "max_concurrent_requests": 20,
        **more,
    }


def row(server_id: Any, name: Any, **more: Any) -> dict[str, Any]:
    return {
        "server_id": server_id,
        "server_name": name,
        "alias": name,
        "is_config": False,
        "allow_all_keys": False,
        **entry(),
        **more,
    }


class Gateway:
    """A stand-in for LiteLLM v1.104.3's MCP admin API, stateful."""

    def __init__(
        self,
        rows: list[dict[str, Any]],
        *,
        fail: dict[str, int] | None = None,
        sticky: bool = False,
        listed: Any = None,
        gets_then_fail: int | None = None,
    ) -> None:
        self.rows, self.fail, self.sticky, self.listed = rows, fail or {}, sticky, listed
        self.gets_then_fail, self.gets, self.n = gets_then_fail, 0, 0
        self.seen: list[tuple[str, str, str, Any]] = []

    def _named(self, name: Any) -> dict[str, Any] | None:
        for r in self.rows:
            for x in (r.get("server_name"), r.get("alias")):
                if isinstance(x, str) and isinstance(name, str) and x.lower() == name.lower():
                    return r
        return None

    def handle(self, request: httpx.Request) -> httpx.Response:
        body: Any = json.loads(request.content) if request.content else None
        method, path = request.method, request.url.path
        self.seen.append((method, path, request.headers.get("authorization", ""), body))
        if method in self.fail:
            return httpx.Response(self.fail[method], json={"detail": {"error": "refused"}})
        if method == "GET" and path == "/v1/mcp/server":
            self.gets += 1
            if self.gets_then_fail is not None and self.gets > self.gets_then_fail:
                return httpx.Response(500)
            return httpx.Response(200, json=self.rows if self.listed is None else self.listed)
        if method == "POST" and path == "/v1/mcp/server":
            if self._named(body["server_name"]) or self._named(body["alias"]):
                return httpx.Response(400, json={"detail": {"error": "already exists"}})
            self.n += 1
            made = {"server_id": f"gen-{self.n}", "is_config": False, **body}
            if not self.sticky:
                self.rows.append(made)
            return httpx.Response(201, json=made)
        if method == "PUT" and path == "/v1/mcp/server":
            found = [r for r in self.rows if r.get("server_id") == body["server_id"] and r.get("is_config") is not True]
            if not found:
                return httpx.Response(404, json={"detail": {"error": "MCP Server not found"}})
            if not self.sticky:
                found[0].update(body)
            return httpx.Response(202, json=found[0])
        if method == "DELETE" and path.startswith("/v1/mcp/server/"):
            sid = path.removeprefix("/v1/mcp/server/")
            at = [i for i, r in enumerate(self.rows) if r.get("server_id") == sid and r.get("is_config") is not True]
            if not at:
                return httpx.Response(404, json={"detail": {"error": "MCP Server not found"}})
            if not self.sticky:
                del self.rows[at[0]]
            return httpx.Response(202, json={})
        return httpx.Response(404)

    def api(self) -> Any:
        return admin_api(URL, KEY, transport=httpx.MockTransport(self.handle))

    def writes(self) -> list[tuple[str, str, Any]]:
        return [(m, p, b) for m, p, _, b in self.seen if m != "GET"]


def problems(result: Any) -> str:
    return "\n".join(result.problems)


def test_registers_each_rendered_server_with_one_post_of_the_whole_entry_never_open_to_all_keys() -> None:
    """reconcile.test.ts:110."""
    gw = Gateway([])
    r = reconcile_mcp_servers(
        {"atlassian": entry(), "github": entry(url="https://api.githubcopilot.com/mcp/")}, gw.api()
    )
    assert r.problems == []
    assert sorted(r.created) == ["atlassian", "github"]
    posts = gw.writes()
    assert [m for m, _, _ in posts] == ["POST", "POST"]
    assert next(b for _, _, b in posts if b["server_name"] == "atlassian") == {
        "server_name": "atlassian",
        "alias": "atlassian",
        **entry(),
        "allow_all_keys": False,
    }
    assert all(auth == f"Bearer {KEY}" for _, _, auth, _ in gw.seen)  # the key only in the header, every call
    assert gw.seen[-1][:2] == ("GET", "/v1/mcp/server")  # confirmed by listing again


def test_a_changed_server_gets_one_put_of_the_whole_entry() -> None:
    """reconcile.test.ts:132: v1.104.3 keeps a field the PUT leaves out."""
    gw = Gateway([row("gen-a", "atlassian", url="http://old:7430/mcp", allowed_tools=["getJiraIssue", "deleteIt"])])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert r.problems == []
    assert r.updated == ["atlassian"]
    assert gw.writes() == [
        (
            "PUT",
            "/v1/mcp/server",
            {
                "server_id": "gen-a",
                "server_name": "atlassian",
                "alias": "atlassian",
                **entry(),
                "allow_all_keys": False,
            },
        )
    ]
    assert gw.rows[0]["url"] == entry()["url"]


def test_a_server_equal_to_the_rendered_one_is_left_alone_whatever_the_order_of_its_lists() -> None:
    """reconcile.test.ts:157."""
    gw = Gateway([row("gen-a", "atlassian", allowed_tools=["addCommentToJiraIssue", "getJiraIssue"])])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert (r.unchanged, r.created, r.updated, r.deleted, r.problems) == (["atlassian"], [], [], [], [])
    assert gw.writes() == []


def test_a_server_open_to_all_keys_is_put_back() -> None:
    """reconcile.test.ts:172."""
    gw = Gateway([row("gen-a", "atlassian", allow_all_keys=True)])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert r.updated == ["atlassian"]
    assert gw.rows[0]["allow_all_keys"] is False


def test_the_kill_switch_deletes_every_api_managed_server_not_served_before_any_other_write() -> None:
    """reconcile.test.ts:179."""
    gw = Gateway([row("gen-f", "figma"), row("gen-p", "probe_jira")])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert r.problems == []
    assert sorted(r.deleted) == ["figma", "probe_jira"]
    assert r.created == ["atlassian"]
    assert [f"{m} {p}" for m, p, _ in gw.writes()] == [
        "DELETE /v1/mcp/server/gen-f",
        "DELETE /v1/mcp/server/gen-p",
        "POST /v1/mcp/server",
    ]
    assert [x["server_name"] for x in gw.rows] == ["atlassian"]


def test_nothing_rendered_leaves_the_gateway_serving_no_mcp_server() -> None:
    """reconcile.test.ts:193: this repository's registry today (every entry proposed)."""
    gw = Gateway([row("gen-a", "atlassian")])
    r = reconcile_mcp_servers({}, gw.api())
    assert (r.deleted, r.problems) == (["atlassian"], [])
    assert gw.rows == []


def test_a_config_defined_server_is_a_problem_and_never_touched() -> None:
    """reconcile.test.ts:200: the admin API cannot change it (v1.104.3)."""
    gw = Gateway([row("gen-a", "atlassian", is_config=True), row("gen-o", "old_server", is_config=True)])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert "atlassian: defined in the gateway's config file" in problems(r)
    assert "restart the gateway" in problems(r)
    assert "old_server: defined in the gateway's config file" in problems(r)
    assert gw.writes() == []


def test_a_name_differing_only_in_case_is_the_same_server_put_back_to_the_rendered_name() -> None:
    """reconcile.test.ts:213."""
    gw = Gateway([row("gen-a", "Atlassian")])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert r.problems == []
    assert r.updated == ["atlassian"]
    assert (gw.rows[0]["server_name"], gw.rows[0]["alias"]) == ("atlassian", "atlassian")


@pytest.mark.parametrize(
    ("gw", "why"),
    [
        (lambda: Gateway([], fail={"GET": 500}), "answered 500 to GET /v1/mcp/server"),
        (lambda: Gateway([], listed={"servers": []}), "not a list of servers"),
        (lambda: Gateway([], listed=[row(f"g{i}", f"s{i}") for i in range(1001)]), "lists 1001 servers, over 1000"),
    ],
)
def test_a_list_that_cannot_be_read_or_trusted_fails_closed_and_nothing_is_written(gw: Any, why: str) -> None:
    """reconcile.test.ts:221."""
    made = gw()
    r = reconcile_mcp_servers({"atlassian": entry()}, made.api())
    assert why in problems(r)
    assert made.writes() == []


def test_a_listed_server_without_an_id_or_a_name_is_named_and_the_rest_goes_on() -> None:
    """reconcile.test.ts:236."""
    gw = Gateway([{"server_name": "nameless_id"}, row("gen-x", 7)])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert "nameless_id: listed with no server_id" in problems(r)
    assert "gen-x: listed with no name" in problems(r)
    assert r.created == ["atlassian"]


def test_a_refused_or_unapplied_write_is_a_problem_named_by_the_list_read_after_it() -> None:
    """reconcile.test.ts:247."""
    refused = Gateway([row("gen-f", "figma")], fail={"POST": 500, "DELETE": 403})
    a = reconcile_mcp_servers({"atlassian": entry()}, refused.api())
    assert "figma: the gateway answered 403 to DELETE" in problems(a)
    assert "atlassian: the gateway answered 500 to POST" in problems(a)
    assert (a.created, a.deleted) == ([], [])
    sticky = Gateway([row("gen-f", "figma"), row("gen-a", "atlassian", url="http://old/mcp")], sticky=True)
    b = reconcile_mcp_servers({"atlassian": entry(), "github": entry()}, sticky.api())
    assert "figma: still on the gateway after DELETE" in problems(b)
    assert "atlassian: on the gateway, but not as rendered after PUT" in problems(b)
    assert "github: not on the gateway after POST" in problems(b)
    assert (b.created, b.updated, b.deleted) == ([], [], [])


def test_never_sends_an_empty_allowed_tools_a_served_one_leaves_the_gateway_instead() -> None:
    """reconcile.test.ts:271: LiteLLM v1.104.3 reads an empty allowed_tools as every tool (fail closed)."""
    gw = Gateway([row("gen-a", "atlassian")])
    r = reconcile_mcp_servers({"atlassian": entry(allowed_tools=[]), "github": entry(allowed_tools=[])}, gw.api())
    assert "atlassian: no allowed tool" in problems(r)
    assert "github: no allowed tool" in problems(r)
    assert [m for m, _, _ in gw.writes()] == ["DELETE"]


def test_a_name_listed_twice_is_not_guessed_at_and_neither_copy_is_written() -> None:
    """reconcile.test.ts:283."""
    gw = Gateway([row("gen-1", "atlassian"), row("gen-2", "ATLASSIAN", url="http://x/mcp")])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert "atlassian: listed 2 times" in problems(r)
    assert gw.writes() == []


def test_when_the_list_cannot_be_read_again_after_the_writes_nothing_is_reported_done() -> None:
    """reconcile.test.ts:293."""
    gw = Gateway([], gets_then_fail=1)
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert "the writes are not confirmed" in problems(r)
    assert "answered 500 to GET" in problems(r)
    assert r.created == []


def test_talks_only_https_or_plain_http_on_this_machine_and_an_unreachable_gateway_never_shows_the_key() -> None:
    """reconcile.test.ts:312."""
    with pytest.raises(ValueError, match=r"https \(plain http only on this machine\)"):
        admin_api("http://gateway.example.test", KEY)
    with pytest.raises(ValueError, match="not a URL"):
        admin_api("not a url", KEY)
    for url in (
        "https://user:secret@gateway.example.test",
        "https://gateway.example.test/?x=1",
        "https://gateway.example.test/#f",
    ):
        with pytest.raises(ValueError, match="no credentials, query or fragment"):
            admin_api(url, KEY)
    admin_api("https://gateway.example.test/", KEY)
    with socket.socket() as s:  # a port nothing listens on
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    r = reconcile_mcp_servers({"atlassian": entry()}, admin_api(f"http://127.0.0.1:{port}", KEY, timeout=2.0))
    assert "unreachable" in problems(r)
    assert KEY not in repr(r)


def test_an_oversized_or_unparsable_list_and_a_write_with_no_answer_are_problems() -> None:
    """An answer over 4 MiB is refused unread; a list that is not JSON is not a list; a write that gets no answer
    is named as unreachable. The client's repr shows its URL, never its key."""
    big = admin_api(URL, KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, text="[" + " " * 4194304)))
    assert "answered more than 4194304 bytes" in problems(reconcile_mcp_servers({}, big))
    garbled = admin_api(URL, KEY, transport=httpx.MockTransport(lambda _: httpx.Response(200, text="{not json")))
    assert "not a list of servers" in problems(reconcile_mcp_servers({}, garbled))

    def post_fails(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json=[])

    dropped = admin_api(URL, KEY, transport=httpx.MockTransport(post_fails))
    r = reconcile_mcp_servers({"atlassian": entry()}, dropped)
    assert "atlassian: the gateway's admin API is unreachable for POST (POST /v1/mcp/server: ConnectError)" in problems(
        r
    )
    assert KEY not in repr(dropped) and URL in repr(dropped)
    with pytest.raises(ValueError, match="not a URL"):
        admin_api("http://[::1", KEY)


def test_a_server_carrying_fields_the_render_never_sets_is_deleted_and_posted_again() -> None:
    """Security review (2027-01-01): a server the render would leave as it is but with an access group, static headers,
    credentials, an auth type, env or a command set by hand differs; PUT cannot clear those on v1.104.3 (probed: an
    access group and env stay, a null is a 500), so the server is deleted and POSTed again, under the same name that
    teams and keys grant."""
    gw = Gateway([row("gen-a", "atlassian", mcp_access_groups=["g1"], static_headers={"x-a": "1"}, env={"A": "1"})])
    r = reconcile_mcp_servers({"atlassian": entry()}, gw.api())
    assert r.problems == []
    assert r.updated == ["atlassian"]
    assert [(m, p) for m, p, _ in gw.writes()] == [("DELETE", "/v1/mcp/server/gen-a"), ("POST", "/v1/mcp/server")]
    empties: list[dict[str, Any]] = [{"auth_type": "none"}, {"auth_type": None, "credentials": {}, "args": []}]
    for empty in empties:
        same = Gateway([row("gen-a", "atlassian", **empty)])
        assert reconcile_mcp_servers({"atlassian": entry()}, same.api()).unchanged == ["atlassian"]
        assert same.writes() == []


def test_the_confirming_list_is_judged_whole() -> None:
    """Security review: after the writes every wanted server must be listed once and as rendered, whether or not it
    was written; a server nobody wrote that is not rendered, or a row the list cannot name, is a problem."""
    gw = Gateway([row("gen-a", "atlassian")])
    real = gw.handle

    def drifts(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        if request.method == "POST":  # meanwhile someone widens atlassian and adds a server by hand
            gw.rows[0]["allowed_tools"] = ["getJiraIssue", "deleteIt"]
            gw.rows.append(row("gen-x", "sneaky"))
            gw.rows.append({"server_name": "nameless"})
        return answer

    api = admin_api(URL, KEY, transport=httpx.MockTransport(drifts))
    r = reconcile_mcp_servers({"atlassian": entry(), "github": entry(url="https://api.githubcopilot.com/mcp/")}, api)
    text = problems(r)
    assert "atlassian: on the gateway, but not as rendered" in text
    assert "sneaky: on the gateway, but not rendered: the writes are not confirmed" in text
    assert "nameless: listed with no server_id" in text
    assert r.created == ["github"] and r.unchanged == []


def test_the_key_never_goes_through_a_proxy_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Security review: the admin client ignores HTTP(S)_PROXY and ALL_PROXY, so the master key reaches only the
    gateway; with a dead proxy in the environment a loopback gateway still answers."""
    import http.server
    import threading

    class Listed(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(b"[]")

        def log_message(self, *_: Any) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Listed)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            dead = f"http://127.0.0.1:{s.getsockname()[1]}"
        for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            monkeypatch.setenv(var, dead)
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        api = admin_api(f"http://127.0.0.1:{server.server_address[1]}", KEY)
        assert reconcile_mcp_servers({}, api).problems == []
    finally:
        server.shutdown()


def test_an_answer_is_cut_off_at_the_cap_while_read_and_an_encoded_one_is_refused() -> None:
    """Security review: the cap holds while the answer arrives (it is not read whole first), and the client asks for
    no encoding, so a compressed answer cannot expand past the cap unseen."""
    sent: list[int] = []

    def endless() -> Any:
        for _ in range(64):
            sent.append(1)
            yield b" " * 1048576

    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("accept-encoding", ""))
        return httpx.Response(200, content=endless())

    r = reconcile_mcp_servers({}, admin_api(URL, KEY, transport=httpx.MockTransport(handle)))
    assert "answered more than 4194304 bytes" in problems(r)
    assert len(sent) <= 6 and seen == ["identity"]
    gz = admin_api(
        URL,
        KEY,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, headers={"content-encoding": "gzip"}, content=b"x")
        ),
    )
    assert "answered with content-encoding gzip" in problems(reconcile_mcp_servers({}, gz))


def test_a_slow_answer_a_config_server_and_a_doubled_row_after_the_writes_are_problems() -> None:
    """The answer is read whole within the timeout; a config-defined server stays a problem after the writes; a server
    the confirming list shows twice is named."""
    import time

    def slow() -> Any:
        yield b"["
        time.sleep(0.2)
        yield b"]"

    late = admin_api(
        URL, KEY, timeout=0.05, transport=httpx.MockTransport(lambda _: httpx.Response(200, content=slow()))
    )
    assert "not answered within 0.05 s" in problems(reconcile_mcp_servers({}, late))
    gw = Gateway([row("cfg", "atlassian", is_config=True), row("gen-b", "github", url="http://old/mcp")])
    real = gw.handle

    def doubles(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        if request.method == "PUT":
            gw.rows.append(row("gen-c", "GitHub", url="https://api.githubcopilot.com/mcp/"))
        return answer

    api = admin_api(URL, KEY, transport=httpx.MockTransport(doubles))
    r = reconcile_mcp_servers({"atlassian": entry(), "github": entry(url="https://api.githubcopilot.com/mcp/")}, api)
    assert f"atlassian: {RESTART}" in r.problems
    assert "github: listed 2 times: delete the extra ones by hand" in r.problems and r.updated == []


CLEAN = json.loads((Path(__file__).parent / "golden" / "litellm-mcp-server-row.json").read_text())["row"]


def test_a_clean_row_as_the_pinned_gateway_lists_it_is_the_rendered_entry_and_any_other_value_is_foreign() -> None:
    """Security review (2027-01-01): a clean row is judged by what it may carry, not by a list of fields to refuse. The
    row the pinned image listed after one POST is unchanged; each of its other fields set to something else, or a
    field it did not have, makes the server foreign: deleted and POSTed again."""
    wanted = {k: CLEAN[k] for k in ("url", "transport", "description", "allowed_tools", "extra_headers")}
    wanted["max_concurrent_requests"] = CLEAN["max_concurrent_requests"]
    assert reconcile_mcp_servers({"clean": wanted}, Gateway([dict(CLEAN)]).api()).unchanged == ["clean"]
    own = {"server_id", "server_name", "alias", "allow_all_keys", "is_config", *wanted}
    meta = {"created_at", "updated_at", "created_by", "updated_by", "status", "last_health_check", "health_check_error"}
    for field_name in [*sorted(set(CLEAN) - own - meta - {"mcp_info"}), "a_field_from_a_later_version"]:
        changed = {**CLEAN, field_name: "set-by-hand"}
        gw = Gateway([changed])
        r = reconcile_mcp_servers({"clean": wanted}, gw.api())
        assert [m for m, _, _ in gw.writes()] == ["DELETE", "POST"], field_name
        assert r.updated == ["clean"] and r.problems == [], field_name


def test_a_trickled_answer_stops_at_the_deadline() -> None:
    """Security review: the deadline is checked after every read from the network, not after a buffer fills."""
    import time

    def trickle() -> Any:
        for _ in range(400):
            time.sleep(0.005)
            yield b" "

    api = admin_api(
        URL, KEY, timeout=0.1, transport=httpx.MockTransport(lambda _: httpx.Response(200, content=trickle()))
    )
    began = time.monotonic()
    assert "not answered within 0.1 s" in problems(reconcile_mcp_servers({}, api))
    assert time.monotonic() - began < 1.0


def test_teams_are_provisioned_only_from_a_list_the_gateway_answered() -> None:
    """The team list read as LiteLLM answers it (a list, or `{"teams": [...]}`); an unreachable gateway, another status
    or an answer that is no list writes nothing."""
    from sdlc_worker.gateway_admin import provision_teams

    team = {"team_id": "p/a", "team_alias": "p/a", "models": ["harness/fast"], "metadata": {"squad": "a"}}
    seen: list[str] = []
    held = {"team_id": "p/a", "team_alias": "p/a"}

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.method} {request.url.path}")
        if request.url.path == "/team/list":
            return httpx.Response(200, json={"teams": [held]})
        if request.url.path == "/team/info":
            return httpx.Response(200, json={"team_id": "p/a", "team_info": held})
        held.update(json.loads(request.content))
        return httpx.Response(200, json={})

    made = provision_teams([team], admin_api(URL, KEY, transport=httpx.MockTransport(wrapped)))
    assert made.updated == ["p/a"] and seen == ["GET /team/list", "POST /team/update", "GET /team/info"]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = f"http://127.0.0.1:{s.getsockname()[1]}"
    assert "unreachable" in provision_teams([team], admin_api(closed, KEY)).problems[0]
    for answer in (httpx.Response(403, json=[]), httpx.Response(200, text="{nope")):
        api = admin_api(URL, KEY, transport=httpx.MockTransport(lambda _, a=answer: a))
        made = provision_teams([team], api)
        assert made.problems[0].endswith("to GET /team/list, not a list of teams") and not made.created


class TeamStandIn:
    """LiteLLM v1.104.3's team routes as probed (2027-01-01): `/team/update` merges `object_permission` field by field,
    so a field the update leaves out keeps its old value; `/team/list` answers each team's `object_permission` as null
    beside its ID, and only `/team/info?team_id=` answers it whole."""

    def __init__(self, teams: list[dict[str, Any]], *, sticky: bool = False) -> None:
        self.teams, self.sticky = teams, sticky
        self.seen: list[tuple[str, str, Any]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body: Any = json.loads(request.content) if request.content else None
        self.seen.append((request.method, request.url.path, body))
        if request.url.path == "/team/list":
            return httpx.Response(200, json=[{**t, "object_permission": None} for t in self.teams])
        if request.url.path == "/team/info":
            team = next((t for t in self.teams if t["team_id"] == request.url.params.get("team_id")), None)
            if team is None:
                return httpx.Response(404, json={})
            return httpx.Response(200, json={"team_id": team["team_id"], "team_info": team})
        if request.url.path == "/team/new":
            if not self.sticky:
                self.teams.append(json.loads(json.dumps(body)))
            return httpx.Response(200, json=body)
        found = next(t for t in self.teams if t["team_id"] == body["team_id"])
        if not self.sticky:
            merged = {**found.get("object_permission", {}), **body.get("object_permission", {})}
            found.update({k: v for k, v in body.items() if k != "object_permission"}, object_permission=merged)
        return httpx.Response(200, json=found)


def rendered_team(**more: Any) -> dict[str, Any]:
    return {
        "team_id": "p/a",
        "team_alias": "p/a",
        "models": ["harness/fast"],
        "max_budget": 100.0,
        "budget_duration": "1mo",
        "metadata": {"platform": "p", "squad": "a"},
        "object_permission": {"mcp_servers": ["no-mcp-servers"]},
        **more,
    }


def test_a_team_update_names_every_grant_field_so_a_stale_grant_is_cleared_and_the_teams_are_read_back() -> None:
    """Security review (2027-01-01): an update that sends only the sentinel leaves the old tool grants and access
    groups on v1.104.3 (probed); every grant field is sent, and the list read after must show the render."""
    from sdlc_worker.gateway_admin import provision_teams

    stale = {"mcp_servers": ["github"], "mcp_tool_permissions": {"github": ["x"]}, "mcp_access_groups": ["g1"]}
    gw = TeamStandIn([{"team_id": "p/a", "team_alias": "p/a", "object_permission": stale}])
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(gw.handle)))
    assert made.problems == [] and made.updated == ["p/a"]
    assert gw.teams[0]["object_permission"] == GRANTS  # every field named, the sentinel the only grant
    assert GRANTS["mcp_servers"] == ["no-mcp-servers"] and GRANTS["mcp_tool_permissions"] == {}
    assert all(v in ([], None) for k, v in GRANTS.items() if k not in ("mcp_servers", "mcp_tool_permissions"))
    assert [(m, p) for m, p, _ in gw.seen] == [("GET", "/team/list"), ("POST", "/team/update"), ("GET", "/team/info")]
    sticky = TeamStandIn([{"team_id": "p/a", "team_alias": "p/a", "object_permission": stale}], sticky=True)
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(sticky.handle)))
    assert made.problems == ["p/a: on the gateway, but not as rendered after POST /team/update"]
    assert made.updated == []


def test_teams_are_matched_by_their_id_and_an_alias_held_by_another_team_is_a_problem() -> None:
    """Security review: the squad's team is the one with the rendered `team_id`; another team carrying its alias, or
    the team under another alias, is named and never written."""
    from sdlc_worker.gateway_admin import provision_teams

    squatted = TeamStandIn([{"team_id": "hand-made", "team_alias": "p/a"}])
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(squatted.handle)))
    assert made.problems == ["p/a: the alias is held by team hand-made on the gateway: rename or delete it by hand"]
    assert [m for m, _, _ in squatted.seen] == ["GET"]
    renamed = TeamStandIn([{"team_id": "p/a", "team_alias": "renamed"}])
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(renamed.handle)))
    assert made.problems == ["p/a: listed with the alias renamed on the gateway: rename it back by hand"]
    assert [m for m, _, _ in renamed.seen] == ["GET"]


def test_team_writes_are_not_reported_done_when_a_team_cannot_be_read_again() -> None:
    """A team not written (its alias held elsewhere) is not read back; the rest are, each by its own info (the list
    answers no grants); a team whose info cannot be read is not confirmed."""
    from sdlc_worker.gateway_admin import provision_teams

    gw = TeamStandIn([{"team_id": "hand-made", "team_alias": "p/b"}])
    real = gw.handle

    def info_fails(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if request.url.path == "/team/info" else real(request)

    teams = [rendered_team(), rendered_team(team_id="p/b", team_alias="p/b")]
    made = provision_teams(teams, admin_api(URL, KEY, transport=httpx.MockTransport(info_fails)))
    assert "p/a: the write is not confirmed: the gateway answered 500 to GET /team/info" in made.problems
    assert made.created == [] and made.updated == []

    def info_garbled(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="{nope") if request.url.path == "/team/info" else real(request)

    def info_down(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/team/info":
            raise httpx.ConnectError("refused")
        return real(request)

    for handler, said in ((info_garbled, "answered 200 to GET /team/info"), (info_down, "admin API is unreachable")):
        gw.teams[:] = [{"team_id": "hand-made", "team_alias": "p/b"}]
        made = provision_teams(teams, admin_api(URL, KEY, transport=httpx.MockTransport(handler)))
        assert any(p.startswith("p/a: the write is not confirmed:") and said in p for p in made.problems), made.problems
        assert made.created == []
    fresh = TeamStandIn([{"team_id": "hand-made", "team_alias": "p/b"}])
    made = provision_teams(teams, admin_api(URL, KEY, transport=httpx.MockTransport(fresh.handle)))
    assert made.created == ["p/a"] and len(made.problems) == 1


def test_every_object_permission_field_is_cleared_and_a_team_is_judged_by_what_it_may_hold() -> None:
    """Security review (2027-01-01): a stale vector store, agent, skill or tool set on a team is cleared by the update
    (probed on v1.104.3: every field takes an empty value), and a field the provisioning does not name, holding a value
    after the update, means the team is not as rendered."""
    from sdlc_worker.gateway_admin import provision_teams

    stale = {
        "vector_stores": ["vs1"],
        "agents": ["a1"],
        "skills": ["s1"],
        "mcp_toolsets": ["ts"],
        "blocked_tools": ["b"],
    }
    gw = TeamStandIn([{"team_id": "p/a", "team_alias": "p/a", "object_permission": dict(stale)}])
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(gw.handle)))
    assert made.problems == []
    held = gw.teams[0]["object_permission"]
    assert all(held[k] == [] for k in stale) and held["mcp_tool_permissions"] == {}
    later = TeamStandIn([{"team_id": "p/a", "team_alias": "p/a", "object_permission": {"a_later_grant": ["x"]}}])
    made = provision_teams([rendered_team()], admin_api(URL, KEY, transport=httpx.MockTransport(later.handle)))
    assert made.problems == ["p/a: on the gateway, but not as rendered after POST /team/update"]


class KeyStandIn:
    """LiteLLM v1.104.3's user and key routes as the master key and the scoped key see them (probed 2027-01-01)."""

    def __init__(self, now: float, master: str = KEY) -> None:
        import hashlib

        self.now, self.hash, self.master = now, hashlib.sha256, master
        self.users: list[dict[str, Any]] = []
        self.keys: dict[str, dict[str, Any]] = {}
        self.seen: list[tuple[str, str, Any]] = []
        self.auto_key = False
        self.refuse_delete = False
        self.narrow: list[str] | None = None

    def token(self, key: str) -> str:
        return self.hash(key.encode()).hexdigest()

    def put(self, key: str, **info: Any) -> None:
        self.keys[self.token(key)] = {"status": "active", **info}

    def handle(self, request: httpx.Request) -> httpx.Response:
        import datetime

        body: Any = json.loads(request.content) if request.content else None
        caller = request.headers["authorization"].removeprefix("Bearer ")
        self.seen.append((request.method, request.url.path, body))
        if request.url.path == "/key/info":
            found = self.keys.get(self.token(caller))
            return httpx.Response(200, json={"info": found}) if found else httpx.Response(401, json={})
        assert caller == self.master, "only the master key provisions"
        if request.url.path == "/user/new":
            user = {"user_id": f"u-{len(self.users)}", "user_role": body["user_role"], "key": ""}
            self.users.append(body)
            if self.auto_key:
                made = f"sk-{secrets.token_hex(8)}"
                self.put(made, allowed_routes=[], user_id=user["user_id"])
                user["key"] = made
            return httpx.Response(200, json=user)
        if request.url.path == "/key/generate":
            if any(k.get("key_alias") == body.get("key_alias") for k in self.keys.values()):
                return httpx.Response(400, json={"error": {"message": "Key with alias already exists"}})
            made = f"sk-{secrets.token_hex(8)}"
            days = int(body["duration"].removesuffix("d"))
            expires = datetime.datetime.fromtimestamp(self.now + days * 86400, tz=datetime.UTC).isoformat()
            routes = self.narrow if self.narrow is not None else body["allowed_routes"]
            self.put(made, allowed_routes=routes, expires=expires, user_id=body["user_id"], key_alias=body["key_alias"])
            return httpx.Response(200, json={"key": made, "allowed_routes": routes, "expires": expires})
        if request.url.path == "/key/delete":
            if self.refuse_delete:
                return httpx.Response(500, json={})
            if any(k not in self.keys for k in body["keys"]):  # probed 2027-01-01: an unknown hash gets 404
                return httpx.Response(404, json={})
            for k in body["keys"]:
                self.keys.pop(k, None)
            return httpx.Response(200, json={"deleted_keys": body["keys"]})
        return httpx.Response(404)


def test_the_brokers_scoped_key_is_minted_once_kept_while_it_has_a_week_and_replaced_after(tmp_path: Path) -> None:
    """ADR-0015 decision 7: a proxy_admin user made with no key of its own (probed: /user/new makes an unrestricted key
    unless told not to), then a 30-day key scoped to exactly the three key routes, written 0600. Kept while more than
    7 days are left; after that a new one is minted for the same user, written in place, and the old one deleted."""
    import datetime

    from sdlc_worker.broker import ADMIN_ROUTES
    from sdlc_worker.gateway_admin import ensure_broker_key

    now = 1_800_000_000.0
    gw = KeyStandIn(now)
    path = tmp_path / "broker-key"
    first = ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(gw.handle))
    assert first.problems == [] and first.action == "minted"
    assert gw.users == [{"user_role": "proxy_admin", "user_alias": "sdlc-broker", "auto_create_key": False}]
    made = next(b for m, p, b in gw.seen if p == "/key/generate")
    assert sorted(made["allowed_routes"]) == sorted(ADMIN_ROUTES) and made["duration"] == "30d"
    assert "user_role" not in made and made["user_id"] == "u-0"
    key = path.read_text().strip()
    assert path.stat().st_mode & 0o777 == 0o600 and key.startswith("sk-") and key not in first.message
    again = ensure_broker_key(URL, KEY, path, now=now + 20 * 86400, transport=httpx.MockTransport(gw.handle))
    assert again.action == "kept" and path.read_text().strip() == key
    gw.now = now + 24 * 86400  # the gateway's clock moves with the caller's
    late = ensure_broker_key(URL, KEY, path, now=now + 24 * 86400, transport=httpx.MockTransport(gw.handle))
    assert late.action == "minted" and late.problems == []
    assert path.read_text().strip() != key and gw.token(key) not in gw.keys  # the old one deleted
    assert len(gw.users) == 1  # the same user: its id read from the old key
    left = datetime.datetime.fromisoformat(gw.keys[gw.token(path.read_text().strip())]["expires"]).timestamp()
    assert round((left - now) / 86400) == 54


def test_a_scoped_key_minted_wider_or_a_user_made_with_a_key_is_deleted_and_nothing_is_written(tmp_path: Path) -> None:
    """Fail closed: a user the gateway made with a key of its own has that key deleted; a key whose routes are not
    exactly the three is deleted, the file left as it was, and the caller fails."""
    from sdlc_worker.gateway_admin import ensure_broker_key

    now = 1_800_000_000.0
    gw = KeyStandIn(now)
    gw.auto_key = True
    path = tmp_path / "broker-key"
    made = ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(gw.handle))
    assert made.problems == ["the gateway made the broker's user with a key of its own: it was deleted"]
    assert gw.keys == {} and not path.exists()  # a gateway that ignores auto_create_key is not trusted further
    wide = KeyStandIn(now)
    wide.narrow = []
    path2 = tmp_path / "broker-key-2"
    refused = ensure_broker_key(URL, KEY, path2, now=now, transport=httpx.MockTransport(wide.handle))
    assert refused.problems == ["the gateway minted the broker's key with other routes: it was deleted"]
    assert not path2.exists() and wide.keys == {}
    loose = tmp_path / "loose"
    loose.write_text("sk-whatever\n")
    loose.chmod(0o644)
    bad = ensure_broker_key(URL, KEY, loose, now=now, transport=httpx.MockTransport(KeyStandIn(now).handle))
    assert bad.problems and "readable by others" in bad.problems[0] and "sk-whatever" not in bad.problems[0]


def test_the_brokers_key_fails_closed_when_the_gateway_refuses_or_is_down_and_never_keeps_a_doubtful_key(
    tmp_path: Path,
) -> None:
    """up.test.ts:836: a key the gateway does not show as live, scoped and dated is replaced; a refused user or mint
    writes nothing, and no problem holds the key."""
    from sdlc_worker.broker import ADMIN_ROUTES
    from sdlc_worker.gateway_admin import ensure_broker_key

    now = 1_800_000_000.0
    wide = {"status": "active", "allowed_routes": ["/key/generate"], "expires": "2099-01-01T00:00:00+00:00"}
    undated = {"status": "active", "allowed_routes": list(ADMIN_ROUTES), "expires": "soon"}
    for info in ({"status": "blocked"}, wide, undated):
        gw = KeyStandIn(now)
        path = tmp_path / f"k{len(gw.keys)}{len(str(info))}"
        path.write_text("sk-old\n")
        path.chmod(0o600)
        gw.put("sk-old", **info)
        made = ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(gw.handle))
        assert made.action == "minted" and path.read_text().strip() != "sk-old" and len(gw.users) == 1

    def refuse(what: str) -> Callable[[httpx.Request], httpx.Response]:
        def handle(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500) if request.url.path == what else KeyStandIn(now).handle(request)

        return handle

    for what, said in (("/user/new", "500 to POST /user/new"), ("/key/generate", "500 to minting the broker's key")):
        path = tmp_path / what.replace("/", "-")
        out = ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(refuse(what)))
        assert out.problems == [f"the gateway answered {said}"] and not path.exists()

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    held = tmp_path / "down"
    held.write_text("sk-held\n")
    held.chmod(0o600)
    out = ensure_broker_key(URL, KEY, held, now=now, transport=httpx.MockTransport(down))
    assert out.problems and out.problems[0].startswith("the broker's key: the gateway's admin API failed")
    assert held.read_text() == "sk-held\n"  # a gateway that cannot be asked leaves the key as it was


def test_a_key_the_gateway_no_longer_knows_is_replaced_with_no_problem(tmp_path: Path) -> None:
    """up.test.ts:812: after `docker compose down -v` the gateway's database is new: the saved key is unknown there (its
    info refused, its delete answered 404, probed 2027-01-01). A new key is minted and the old one is already gone, so
    up.sh goes on to start the broker."""
    from sdlc_worker.gateway_admin import ensure_broker_key

    now = 1_800_000_000.0
    gw = KeyStandIn(now)
    path = tmp_path / "broker-key"
    path.write_text("sk-from-the-old-database\n")
    path.chmod(0o600)
    out = ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(gw.handle))
    assert (out.action, out.problems) == ("minted", [])
    assert len(gw.keys) == 1 and path.read_text().strip() != "sk-from-the-old-database"


def test_a_renewed_key_takes_a_new_alias_and_a_delete_or_write_that_fails_is_named(tmp_path: Path) -> None:
    """LiteLLM refuses a second key under a held alias (probed 2027-01-01: 400), so each mint takes a fresh one. A
    delete the gateway refuses is named, never reported done; a key that cannot be written is deleted, not left live
    with nobody holding it."""
    from sdlc_worker.gateway_admin import ensure_broker_key

    now = 1_800_000_000.0
    gw = KeyStandIn(now)
    path = tmp_path / "broker-key"
    assert ensure_broker_key(URL, KEY, path, now=now, transport=httpx.MockTransport(gw.handle)).problems == []
    gw.now = now + 24 * 86400
    late = ensure_broker_key(URL, KEY, path, now=gw.now, transport=httpx.MockTransport(gw.handle))
    assert late.problems == [] and late.action == "minted" and len(gw.keys) == 1
    wide = KeyStandIn(now)
    wide.narrow, wide.refuse_delete = [], True
    left = ensure_broker_key(URL, KEY, tmp_path / "w", now=now, transport=httpx.MockTransport(wide.handle))
    assert left.problems == [
        "the gateway minted the broker's key with other routes and refused to delete it (500): delete it by hand"
    ]
    stale = KeyStandIn(now)
    kept = tmp_path / "kept"
    ensure_broker_key(URL, KEY, kept, now=now, transport=httpx.MockTransport(stale.handle))
    stale.now, stale.refuse_delete = now + 24 * 86400, True
    renewed = ensure_broker_key(URL, KEY, kept, now=stale.now, transport=httpx.MockTransport(stale.handle))
    assert renewed.problems == ["the broker's old key was not deleted (500): delete it by hand"]
    assert len(stale.keys) == 2  # the new one written and held; the old one named for deleting by hand
    blocked = tmp_path / "no-folder" / "broker-key"
    stuck = KeyStandIn(now)
    out = ensure_broker_key(URL, KEY, blocked, now=now, transport=httpx.MockTransport(stuck.handle))
    assert out.problems and out.problems[0].startswith("the broker's key could not be written") and stuck.keys == {}
