"""The key broker (ADR-0015 decision 7, D-98, REQ-SEC-008, REQ-RUN-013): each run's gateway key, minted with the
broker's scoped admin key within the limits the worker asks for, each checked against the rendered gateway config and
the broker's own ceiling. The broker imports only the standard library: it runs as a mounted script in the pinned
LiteLLM image (like the signing hop).

Ports sdlc-harness exchange admin-key.test.ts (all 9 cases: the scoped key's routes are ours, the three the broker
calls), keys.test.ts :13 and :19 (secret files), http.test.ts :92, :109 and :142, and main.test.ts :75 and :101. The
rest of the exchange (JWT, JWKS, bundles, the cloud-token listener, rate limits on a public listener) has no
counterpart: there are no person keys (ADR-0015), and the broker listens only on the worker's network."""

from __future__ import annotations

import hashlib
import http.server
import json
import math
import os
import secrets
import socket
import threading
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sdlc_worker import broker
from sdlc_worker.broker import (
    ADMIN_ROUTES,
    DAY,
    NO_MCP,
    AdminKey,
    Broker,
    RefusedError,
    SecretError,
    make_server,
    read_secret,
)

NOW = 1_800_000_000.0
KEY = f"sk-{secrets.token_hex(12)}"  # the scoped admin key, made per run (rule 18)
CREDENTIAL = secrets.token_urlsafe(24)  # the worker's broker credential, made per run
TEAMS: dict[str, Any] = {
    "teams": [
        {
            "team_id": "payments/accounts",
            "team_alias": "payments/accounts",
            "models": ["harness/bounded", "harness/fast", "harness/reasoning"],
            "object_permission": {
                "mcp_servers": ["atlassian", "github"],
                "mcp_tool_permissions": {"atlassian": ["getJiraIssue"], "github": ["get_issue", "create_issue"]},
            },
        },
        {
            "team_id": "payments/cards",
            "team_alias": "payments/cards",
            "models": ["harness/fast"],
            "object_permission": {"mcp_servers": [NO_MCP]},
        },
    ],
    "keyClasses": {"person": {"rpm_limit": 10}, "squadNode": {"rpm_limit": 30, "tpm_limit": 200000}},
}


def iso(t: float) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(t, tz=datetime.UTC).isoformat()


HELD_EMPTY: dict[str, Any] = {  # a key's object_permission fields as /key/info answers the ones not sent (probed)
    "mcp_servers": [],
    "mcp_access_groups": [],
    "mcp_tool_permissions": None,
    "vector_stores": [],
    "agents": [],
    "agent_access_groups": [],
    "models": [],
    "blocked_tools": [],
    "mcp_toolsets": [],
    "search_tools": [],
    "mcp_tool_search_enabled": None,
    "skills": [],
    "teams": None,
    "projects": None,
}


class Gateway:
    """A stand-in for LiteLLM v1.104.3's key routes as the scoped key sees them (probed 2027-01-01): the mint answers
    the key's object_permission as null; only /key/info answers it whole, every field the mint did not send empty."""

    def __init__(self, *, expires: float | None = NOW + 30 * DAY, routes: list[str] | None = None) -> None:
        self.self_info: dict[str, Any] = {
            "status": "active",
            "expires": None if expires is None else iso(expires),
            "allowed_routes": list(ADMIN_ROUTES) if routes is None else routes,
        }
        self.status = 200
        self.keys: dict[str, dict[str, Any]] = {}
        self.seen: list[tuple[str, str, dict[str, str], Any]] = []
        self.down = False
        self.widen: dict[str, Any] = {}

    def send(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
        parsed = urllib.parse.urlparse(url)
        data: Any = json.loads(body) if body else None
        self.seen.append((method, url, headers, data))
        if self.down:
            raise ConnectionError("refused")
        assert headers["authorization"] == f"Bearer {KEY}"
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.path == "/key/info" and "key" not in query:
            if self.status != 200:
                return self.status, b'{"error": "x"}'
            return 200, json.dumps({"key": "hashed", "info": self.self_info}).encode()
        if parsed.path == "/key/info":
            found = self.keys.get(query["key"])
            return (200, json.dumps({"info": found}).encode()) if found else (404, b'{"error": "not found"}')
        if parsed.path == "/key/generate":
            key = f"sk-{secrets.token_hex(8)}"
            token = hashlib.sha256(key.encode()).hexdigest()
            minted = {**data, **self.widen, "token": token, "expires": iso(NOW + 3600)}
            held = {"object_permission_id": "op-1", **HELD_EMPTY, **(minted.get("object_permission") or {})}
            self.keys[token] = {**minted, "object_permission": held}
            return 200, json.dumps({**minted, "object_permission": None, "key": key}).encode()
        if parsed.path == "/key/delete":
            gone = [k for k in data["keys"] if self.keys.pop(k, None) is not None]
            return 200, json.dumps({"deleted_keys": gone}).encode()
        return 404, b"{}"


def broker_for(gw: Gateway, *, ceiling: float = 10.0, teams: dict[str, Any] | None = None) -> Broker:
    admin = AdminKey(KEY, "http://gateway:4000", send=gw.send)
    admin.refresh(NOW)
    return Broker(
        admin=admin,
        teams=TEAMS if teams is None else teams,
        ceiling_usd=ceiling,
        credential_hash=hashlib.sha256(CREDENTIAL.encode()).hexdigest(),
        clock=lambda: NOW,
    )


def ask(**more: Any) -> dict[str, Any]:
    return {
        "runId": "run-20270101-abc",
        "squad": "payments/accounts",
        "models": ["harness/fast", "harness/bounded"],
        "mcp": {"github": ["get_issue"]},
        "budgetUsd": 2.5,
        "minutes": 120,
        "metadata": {"change": "CHG-0001", "node": "N01-clarify"},
        **more,
    }


# --- the scoped admin key (admin-key.test.ts) ---


def test_the_scoped_key_names_exactly_the_three_key_routes_the_broker_calls() -> None:
    """admin-key.test.ts:25, with ADR-0015's routes."""
    assert sorted(ADMIN_ROUTES) == ["/key/delete", "/key/generate", "/key/info"]


def test_refuses_everything_until_the_gateway_has_told_it_the_keys_expiry() -> None:
    """admin-key.test.ts:45."""
    admin = AdminKey(KEY, "http://gateway:4000", send=Gateway().send)
    state = admin.state(NOW)
    assert not state.serve and not state.healthy and "not known yet" in state.reason


def test_asks_key_info_with_no_key_in_the_url() -> None:
    """admin-key.test.ts:54: the key travels only in the Authorization header."""
    gw = Gateway()
    AdminKey(KEY, "http://gateway:4000", send=gw.send).refresh(NOW)
    method, url, headers, _ = gw.seen[0]
    assert (method, url) == ("GET", "http://gateway:4000/key/info") and KEY not in url
    assert headers["authorization"] == f"Bearer {KEY}"


def test_unhealthy_but_serving_with_less_than_seven_days_left_and_refusing_once_expired() -> None:
    """admin-key.test.ts:67."""
    admin = AdminKey(KEY, "http://gateway:4000", send=Gateway(expires=NOW + 6 * DAY).send)
    admin.refresh(NOW)
    soon = admin.state(NOW)
    assert soon.serve and not soon.healthy and "less than 7 days" in soon.reason
    assert admin.state(NOW + 5 * DAY).serve
    gone = admin.state(NOW + 6 * DAY + 1)
    assert not gone.serve and not gone.healthy and "has expired" in gone.reason
    fine = AdminKey(KEY, "http://gateway:4000", send=Gateway().send)
    fine.refresh(NOW)
    assert fine.state(NOW).serve and fine.state(NOW).healthy


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"status": "blocked"}, "not active"),
        ({"expires": None}, "no expiry"),
        ({"expires": "soon"}, "not a date"),
        ({"expires": iso(NOW + 32 * DAY)}, "more than 30 days"),
        ({"allowed_routes": ["/key/generate", "/key/info"]}, "exactly"),
        ({"allowed_routes": [*ADMIN_ROUTES, "/team/new"]}, "exactly"),
        ({"allowed_routes": []}, "exactly"),
    ],
)
def test_refuses_a_key_not_active_without_expiry_too_long_lived_or_not_scoped_to_exactly_the_routes(
    change: dict[str, Any], why: str
) -> None:
    """admin-key.test.ts:88: an empty route list is every route on v1.104.3, so it is refused too."""
    gw = Gateway()
    gw.self_info.update(change)
    admin = AdminKey(KEY, "http://gateway:4000", send=gw.send)
    with pytest.raises(broker.AdminKeyError, match=why):
        admin.refresh(NOW)
    assert not admin.state(NOW).serve


def test_a_gateway_rejecting_the_key_is_definite_and_a_later_acceptance_recovers() -> None:
    """admin-key.test.ts:105 and main.test.ts:75."""
    gw = Gateway()
    admin = AdminKey(KEY, "http://gateway:4000", send=gw.send)
    admin.refresh(NOW)
    for status in (401, 403):
        gw.status = status
        with pytest.raises(broker.AdminKeyError, match=f"rejected the admin key .*{status}"):
            admin.refresh(NOW)
        assert not admin.state(NOW).serve
    gw.status = 200
    admin.refresh(NOW)
    assert admin.state(NOW).serve


def test_an_unreachable_or_failing_gateway_leaves_the_state_and_never_echoes_the_key() -> None:
    """admin-key.test.ts:120."""
    gw = Gateway()
    admin = AdminKey(KEY, "http://gateway:4000", send=gw.send)
    admin.refresh(NOW)
    gw.down = True
    with pytest.raises(broker.AdminKeyError) as down:
        admin.refresh(NOW)
    gw.down, gw.status = False, 502
    with pytest.raises(broker.AdminKeyError) as failing:
        admin.refresh(NOW)
    assert admin.state(NOW).serve
    assert KEY not in str(down.value) + str(failing.value)


def test_the_key_is_not_shown_when_inspected_or_serialised() -> None:
    """admin-key.test.ts:141."""
    admin = AdminKey(KEY, "http://gateway:4000", send=Gateway().send)
    admin.refresh(NOW)
    assert KEY not in repr(admin) + str(admin) + json.dumps(admin.describe())


# --- secret files (keys.test.ts :13, :19; admin-key.test.ts:34) ---


def test_reads_a_0600_or_0400_file_trimmed(tmp_path: Path) -> None:
    for mode in (0o600, 0o400):
        path = tmp_path / f"k{mode:o}"
        path.write_text(f"  {KEY}\n")
        path.chmod(mode)
        assert read_secret(path) == KEY


def test_refuses_a_loose_file_a_link_a_folder_an_empty_or_missing_one_without_its_content(tmp_path: Path) -> None:
    loose = tmp_path / "loose"
    loose.write_text(KEY)
    loose.chmod(0o644)
    real = tmp_path / "real"
    real.write_text(KEY)
    real.chmod(0o600)
    link = tmp_path / "link"
    link.symlink_to(real)
    empty = tmp_path / "empty"
    empty.write_text("\n")
    empty.chmod(0o600)
    folder = tmp_path / "folder"
    folder.mkdir(mode=0o700)
    for path in (loose, link, empty, folder, tmp_path / "missing"):
        with pytest.raises(SecretError) as error:
            read_secret(path)
        assert KEY not in str(error.value)


# --- minting ---


def test_mints_within_the_asked_limits_with_the_role_routes_and_team_set_by_the_broker() -> None:
    """ADR-0015 decision 7: the squad's team, llm_api_routes only, explicit models and MCP grants, the budget as
    max_budget, the wall time plus 15 minutes, the squadNode class, and metadata with the broker's marker."""
    gw = Gateway()
    minted = broker_for(gw).mint(ask())
    body = next(d for m, u, _, d in gw.seen if u.endswith("/key/generate"))
    assert body["team_id"] == "payments/accounts"
    assert body["allowed_routes"] == ["llm_api_routes"]
    assert body["models"] == ["harness/bounded", "harness/fast"]
    assert body["object_permission"] == {"mcp_servers": ["github"], "mcp_tool_permissions": {"github": ["get_issue"]}}
    assert body["max_budget"] == 2.5 and body["duration"] == "135m"
    assert body["rpm_limit"] == 30 and body["tpm_limit"] == 200000
    assert body["metadata"] == {
        "sdlc_broker": "v1",
        "runId": "run-20270101-abc",
        "change": "CHG-0001",
        "node": "N01-clarify",
    }
    assert body["key_alias"].startswith("run/run-20270101-abc/")
    assert not {"user_id", "user_role", "team_alias", "organization_id"} & set(body)
    assert minted["key"].startswith("sk-") and minted["budgetUsd"] == 2.5
    assert minted["token"] == hashlib.sha256(minted["key"].encode()).hexdigest()


def test_a_run_without_mcp_grants_gets_the_sentinel_never_an_empty_list() -> None:
    """Probed: a key with no object_permission, or an empty tool list, inherits its team's grants."""
    gw = Gateway()
    broker_for(gw).mint(ask(mcp={}))
    body = next(d for m, u, _, d in gw.seen if u.endswith("/key/generate"))
    assert body["object_permission"] == {"mcp_servers": [NO_MCP]}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"squad": "payments/other"}, "no team at the gateway"),
        ({"models": []}, "models"),
        ({"models": ["harness/coding"]}, "harness/coding is not a model of squad payments/accounts"),
        ({"models": ["harness/fast", "harness/fast"]}, "models"),
        ({"mcp": {"figma": ["x"]}}, "figma is not an MCP server squad payments/accounts is granted"),
        ({"mcp": {"github": ["merge_pull_request"]}}, "github/merge_pull_request is not"),
        ({"mcp": {"github": []}}, "no tool"),
        ({"budgetUsd": 10.01}, "above the broker's ceiling"),
        ({"budgetUsd": 0}, "budgetUsd"),
        ({"budgetUsd": -1}, "budgetUsd"),
        ({"budgetUsd": math.inf}, "budgetUsd"),
        ({"budgetUsd": True}, "budgetUsd"),
        ({"minutes": 0}, "minutes"),
        ({"minutes": 1441}, "minutes"),
        ({"minutes": 1.5}, "minutes"),
        ({"runId": "../x"}, "runId"),
        ({"metadata": {"change": {"nested": 1}}}, "metadata"),
        ({"metadata": {"user_role": "proxy_admin"}}, "metadata"),
        ({"team_id": "payments/cards"}, "unknown field"),
        ({"user_role": "proxy_admin"}, "unknown field"),
        ({"allowed_routes": ["/key/generate"]}, "unknown field"),
    ],
)
def test_refuses_what_the_config_or_the_ceiling_does_not_allow_and_any_field_it_does_not_take(
    change: dict[str, Any], why: str
) -> None:
    """The caller never chooses the team, role or routes: a field the broker does not take is refused, not dropped."""
    gw = Gateway()
    with pytest.raises(RefusedError, match=why):
        broker_for(gw).mint(ask(**change))
    assert not any(u.endswith("/key/generate") for _, u, _, _ in gw.seen)


def test_a_run_without_a_budget_gets_the_ceiling() -> None:
    """Reading (listed for the owner): no node budget and no perRunUsd gives the broker's ceiling, never no limit."""
    gw = Gateway()
    minted = broker_for(gw, ceiling=4.0).mint(ask(budgetUsd=None))
    body = next(d for m, u, _, d in gw.seen if u.endswith("/key/generate"))
    assert body["max_budget"] == 4.0 and minted["budgetUsd"] == 4.0


def test_a_key_the_gateway_answers_wider_than_asked_is_deleted_and_refused() -> None:
    """Fail closed: the minted key's team, routes, models and budget are read back from the answer, and its grants
    from the key's info, since the mint answers them as null (probed 2027-01-01)."""
    widened: list[dict[str, Any]] = [
        {"allowed_routes": []},
        {"object_permission": {"mcp_servers": ["github"]}},
        {"object_permission": {"mcp_servers": ["no-mcp-servers"], "vector_stores": ["vs1"]}},
    ]
    for widen in widened:
        gw = Gateway()
        gw.widen = widen
        with pytest.raises(RefusedError, match="not as asked"):
            broker_for(gw).mint(ask())
        assert gw.keys == {}, widen


def test_a_minted_key_whose_grants_cannot_be_read_back_is_deleted_and_refused() -> None:
    """A 500, an info with its grants null, or no answer at all to the read back: the key is not as asked."""
    answers: list[tuple[int, bytes] | None] = [
        (500, b"{}"),
        (200, json.dumps({"info": {"object_permission": None}}).encode()),
        None,
    ]
    for answer in answers:
        gw = Gateway()
        real: Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]] = gw.send

        def no_info(
            method: str,
            url: str,
            headers: dict[str, str],
            body: bytes | None,
            answer: tuple[int, bytes] | None = answer,
            real: Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]] = real,
        ) -> tuple[int, bytes]:
            if "/key/info?key=" in url:
                if answer is None:
                    raise ConnectionError("refused")
                return answer
            return real(method, url, headers, body)

        b = broker_for(gw)
        b.admin._send = no_info
        with pytest.raises(RefusedError, match="not as asked"):
            b.mint(ask())
        assert gw.keys == {}, answer


def test_a_key_minted_as_asked_passes_its_read_back_for_the_sentinel_and_a_tool_grant() -> None:
    gw = Gateway()
    assert broker_for(gw).mint(ask(mcp={}))["key"].startswith("sk-")
    held = next(iter(gw.keys.values()))["object_permission"]
    assert held["mcp_servers"] == ["no-mcp-servers"] and held["mcp_tool_permissions"] is None
    gw = Gateway()
    assert broker_for(gw).mint(ask())["key"].startswith("sk-")
    held = next(iter(gw.keys.values()))["object_permission"]
    assert held["mcp_servers"] == ["github"] and held["mcp_tool_permissions"] == {"github": ["get_issue"]}


def test_refuses_to_mint_while_the_admin_key_may_not_serve() -> None:
    """http.test.ts:142."""
    gw = Gateway(expires=NOW + DAY)
    b = broker_for(gw)
    b.clock = lambda: NOW + 2 * DAY
    with pytest.raises(RefusedError, match="has expired"):
        b.mint(ask())


# --- revoking ---


def test_revokes_by_the_keys_hash_only_a_key_carrying_its_marker() -> None:
    gw = Gateway()
    b = broker_for(gw)
    minted = b.mint(ask())
    assert b.revoke(minted["token"]) == {"revoked": True}
    assert gw.keys == {}
    info = [u for m, u, _, _ in gw.seen if "/key/info?" in u]
    assert info and all(minted["key"] not in u for u in info)
    assert b.revoke(minted["token"]) == {"revoked": False}  # gone already: nothing to do
    foreign = hashlib.sha256(b"sk-someone-elses").hexdigest()
    gw.keys[foreign] = {"metadata": {"owner": "person"}}
    with pytest.raises(RefusedError, match="not minted by the broker"):
        b.revoke(foreign)
    assert foreign in gw.keys
    with pytest.raises(RefusedError, match="token"):
        b.revoke("sk-not-a-hash")


# --- the HTTP service (http.test.ts :92, :109, :142; main.test.ts :101) ---


@pytest.fixture
def served() -> Iterator[tuple[str, Gateway, Broker]]:
    gw = Gateway()
    b = broker_for(gw)
    server = make_server(b, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", gw, b
    finally:
        server.shutdown()
        server.server_close()


def call(base: str, method: str, path: str, body: Any = None, credential: str | None = CREDENTIAL) -> tuple[int, Any]:
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    request = urllib.request.Request(f"{base}{path}", data=data, method=method)  # noqa: S310 - the test's loopback server
    request.add_header("content-type", "application/json")
    if credential is not None:
        request.add_header("authorization", f"Bearer {credential}")
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:  # noqa: S310 - the test's loopback server
            return answer.status, json.loads(answer.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"null")


def test_mints_and_revokes_over_http_with_the_workers_credential(served: tuple[str, Gateway, Broker]) -> None:
    base, _, _ = served
    status, minted = call(base, "POST", "/v1/keys", ask())
    assert status == 201 and minted["key"].startswith("sk-")
    assert call(base, "POST", "/v1/keys/revoke", {"token": minted["token"]}) == (200, {"revoked": True})
    status, refused = call(base, "POST", "/v1/keys", ask(squad="payments/other"))
    assert status == 403 and "no team at the gateway" in refused["error"]


def test_refuses_a_call_without_the_credential_or_with_another(served: tuple[str, Gateway, Broker]) -> None:
    base, gw, _ = served
    assert call(base, "POST", "/v1/keys", ask(), credential=None)[0] == 401
    assert call(base, "POST", "/v1/keys", ask(), credential=CREDENTIAL + "x")[0] == 401
    assert not any(u.endswith("/key/generate") for _, u, _, _ in gw.seen)


def test_answers_404_for_another_path_405_for_another_method_and_400_for_a_body_that_is_not_json(
    served: tuple[str, Gateway, Broker],
) -> None:
    """http.test.ts:92; a body over 64 KiB is refused unread (413)."""
    base, _, _ = served
    assert call(base, "GET", "/v1/other")[0] == 404
    assert call(base, "GET", "/v1/keys")[0] == 405
    assert call(base, "POST", "/v1/keys", b"{nope")[0] == 400
    assert call(base, "POST", "/v1/keys", b"[]")[0] == 400
    assert call(base, "POST", "/v1/keys", b" " * (65 * 1024))[0] == 413


def test_health_is_200_when_the_key_is_fine_and_503_with_the_reason_otherwise(
    served: tuple[str, Gateway, Broker],
) -> None:
    """http.test.ts:109 and :142: no credential needed; the reason, never the key."""
    base, _, b = served
    assert call(base, "GET", "/health", credential=None) == (200, {"healthy": True, "serve": True})
    b.clock = lambda: NOW + 24 * DAY
    status, body = call(base, "GET", "/health", credential=None)
    assert status == 503 and body["serve"] is True and "less than 7 days" in body["reason"]
    b.clock = lambda: NOW + 31 * DAY
    assert call(base, "POST", "/v1/keys", ask())[0] == 503
    assert KEY not in json.dumps(call(base, "GET", "/health", credential=None)[1])


def test_the_gateway_client_follows_no_redirect_and_uses_no_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scoped key never leaves on a 30x (urllib's default opener follows redirects and re-sends headers), and never
    goes through a proxy from the environment; an answer over 1 MiB is cut off."""
    caught: list[str] = []

    class Catch(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            caught.append(self.headers.get("authorization", ""))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_: Any) -> None:
            return

    thief = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Catch)

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/big"):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b" " * (2 * 1024 * 1024))
                return
            self.send_response(302)
            self.send_header("location", f"http://127.0.0.1:{thief.server_address[1]}/key/info")
            self.end_headers()

        def log_message(self, *_: Any) -> None:
            return

    gateway = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for server in (thief, gateway):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        dead = f"http://127.0.0.1:{probe.getsockname()[1]}"
    for var in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(var, dead)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    try:
        url = f"http://127.0.0.1:{gateway.server_address[1]}"
        status, _ = broker.send("GET", f"{url}/key/info", {"authorization": f"Bearer {KEY}"}, None)
        assert status == 302 and caught == []
        with pytest.raises(ConnectionError, match="more than"):
            broker.send("GET", f"{url}/big", {"authorization": f"Bearer {KEY}"}, None)
    finally:
        for server in (thief, gateway):
            server.shutdown()
            server.server_close()


def test_refuses_to_start_on_a_loose_key_file_no_ceiling_or_teams_it_cannot_read(tmp_path: Path) -> None:
    """main.test.ts:101: the broker starts only with its secrets 0600, a ceiling and the rendered teams."""
    key = tmp_path / "broker-key"
    key.write_text(KEY)
    key.chmod(0o600)
    credential = tmp_path / "credential-hash"
    credential.write_text(hashlib.sha256(CREDENTIAL.encode()).hexdigest())
    credential.chmod(0o600)
    teams = tmp_path / "teams.json"
    teams.write_text(json.dumps(TEAMS))
    env = {
        "SDLC_BROKER_KEY_FILE": str(key),
        "SDLC_BROKER_CREDENTIAL_HASH_FILE": str(credential),
        "SDLC_BROKER_TEAMS": str(teams),
        "SDLC_BROKER_RUN_CEILING_USD": "10",
        "SDLC_BROKER_GATEWAY_URL": "http://gateway:4000",
    }
    assert broker.configure(env).ceiling_usd == 10.0
    key.chmod(0o644)
    with pytest.raises(SecretError):
        broker.configure(env)
    key.chmod(0o600)
    for name, value in (("SDLC_BROKER_RUN_CEILING_USD", "0"), ("SDLC_BROKER_RUN_CEILING_USD", "lots")):
        with pytest.raises(ValueError, match="SDLC_BROKER_RUN_CEILING_USD"):
            broker.configure({**env, name: value})
    with pytest.raises(ValueError, match="SDLC_BROKER_RUN_CEILING_USD"):
        broker.configure({k: v for k, v in env.items() if k != "SDLC_BROKER_RUN_CEILING_USD"})
    teams.write_text("{nope")
    with pytest.raises(ValueError, match="teams"):
        broker.configure(env)
    with pytest.raises(ValueError, match="SDLC_BROKER_GATEWAY_URL"):
        teams.write_text(json.dumps(TEAMS))
        broker.configure({**env, "SDLC_BROKER_GATEWAY_URL": "http://user:pw@gateway:4000"})
    assert KEY not in os.environ.get("PYTEST_CURRENT_TEST", "")


def test_imports_only_the_standard_library() -> None:
    """It runs as a mounted script in the pinned LiteLLM image, which has none of this workspace's packages."""
    import ast

    tree = ast.parse(Path(broker.__file__).read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    import sys

    assert names - {"__future__"} <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


def test_the_gateways_failures_and_odd_answers_are_refusals_that_name_them(tmp_path: Path) -> None:
    """No answer, another status or an answer that is not the expected JSON: each a refusal (502), nothing assumed."""
    gw = Gateway()
    b = broker_for(gw)
    real = gw.send

    def failing(path: str, status: int | None) -> Any:
        def fake(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
            if path in url:
                if status is None:
                    raise ConnectionError("refused")
                return status, b"not json"
            return real(method, url, headers, body)

        return fake

    minted = b.mint(ask())
    cases: list[tuple[str, int | None, Callable[[], object], str]] = [
        ("/key/generate", None, lambda: b.mint(ask()), "did not answer the mint"),
        ("/key/generate", 500, lambda: b.mint(ask()), "answered 500 to the mint"),
        ("/key/delete", None, lambda: b.revoke(minted["token"]), "did not answer the delete"),
        ("/key/delete", 500, lambda: b.revoke(minted["token"]), "answered 500 to the delete"),
        ("/key/info?", None, lambda: b.revoke(minted["token"]), "did not answer"),
        ("/key/info?", 500, lambda: b.revoke(minted["token"]), "answered 500 to /key/info"),
    ]
    for path, status, call_it, why in cases:
        b.admin._send = failing(path, status)
        with pytest.raises(RefusedError, match=why) as refused:
            call_it()
        assert refused.value.status == 502
    b.admin._send = real
    with pytest.raises(RefusedError, match="JSON object"):
        b.mint(["not", "an", "object"])
    with pytest.raises(RefusedError, match="mcp must map"):
        b.mint(ask(mcp=["github"]))
    empty = Gateway()
    empty.self_info = None  # type: ignore[assignment]
    with pytest.raises(broker.AdminKeyError, match="no info"):
        AdminKey(KEY, "http://gateway:4000", send=empty.send).refresh(NOW)
    with pytest.raises(ConnectionError):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        broker.send("GET", f"https://127.0.0.1:{port}/key/info", {}, None)


def test_post_to_health_is_405_and_a_bad_hash_file_or_teams_shape_will_not_start(
    served: tuple[str, Gateway, Broker], tmp_path: Path
) -> None:
    base, _, _ = served
    assert call(base, "POST", "/health", {})[0] == 405
    key = tmp_path / "k"
    key.write_text(KEY)
    key.chmod(0o600)
    credential = tmp_path / "c"
    credential.write_text("not-a-hash")
    credential.chmod(0o600)
    teams = tmp_path / "t.json"
    teams.write_text(json.dumps(TEAMS))
    env = {
        "SDLC_BROKER_KEY_FILE": str(key),
        "SDLC_BROKER_CREDENTIAL_HASH_FILE": str(credential),
        "SDLC_BROKER_TEAMS": str(teams),
        "SDLC_BROKER_RUN_CEILING_USD": "10",
        "SDLC_BROKER_GATEWAY_URL": "http://gateway:4000",
    }
    with pytest.raises(ValueError, match="sha256"):
        broker.configure(env)
    credential.write_text(hashlib.sha256(b"x").hexdigest())
    teams.write_text("[]")
    with pytest.raises(ValueError, match=r"teams\.json"):
        broker.configure(env)


def test_a_content_length_that_is_not_digits_is_400_and_a_stalled_body_is_dropped() -> None:
    """Security review (2027-01-01): a negative length would read to the end of the stream, past the cap; a client that
    stops sending is dropped after the read timeout."""
    import time

    b = broker_for(Gateway())
    server = make_server(b, "127.0.0.1", 0, timeout=0.5)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        for length in ("-1", "abc", "1e3", "+12", "99999999999"):
            with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
                raw.sendall(
                    f"POST /v1/keys HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {CREDENTIAL}\r\n"
                    f"Content-Length: {length}\r\n\r\n{{}}".encode()
                )
                answer = raw.recv(200).decode()
            assert answer.startswith(("HTTP/1.0 400", "HTTP/1.0 413")), (length, answer)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            raw.sendall(
                f"POST /v1/keys HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {CREDENTIAL}\r\n"
                f"Content-Length: 100\r\n\r\n{{".encode()
            )
            began = time.monotonic()
            raw.recv(200)
            assert time.monotonic() - began < 3
    finally:
        server.shutdown()
        server.server_close()


def test_the_runs_spend_so_far_comes_off_its_budget_or_the_ceiling_and_nothing_left_is_refused() -> None:
    """ADR-0015 decision 7: a key minted at a resume does not reset the limit, with or without a run budget (security
    review of 9982374: a run with no budget got the full ceiling at every resume)."""
    gw = Gateway()
    assert broker_for(gw, ceiling=10.0).mint(ask(budgetUsd=None, spentUsd=3.0))["budgetUsd"] == 7.0
    assert broker_for(gw, ceiling=10.0).mint(ask(budgetUsd=5.0, spentUsd=2.0))["budgetUsd"] == 3.0
    assert broker_for(gw, ceiling=10.0).mint(ask(budgetUsd=5.0))["budgetUsd"] == 5.0  # no spend said: none
    for spent in (5.0, 6.0):
        with pytest.raises(RefusedError, match="nothing left"):
            broker_for(gw, ceiling=10.0).mint(ask(budgetUsd=5.0, spentUsd=spent))
    with pytest.raises(RefusedError, match="nothing left"):
        broker_for(gw, ceiling=4.0).mint(ask(budgetUsd=None, spentUsd=4.0))
    for bad in (-1, math.inf, True, "1"):
        with pytest.raises(RefusedError, match="spentUsd"):
            broker_for(gw).mint(ask(spentUsd=bad))
