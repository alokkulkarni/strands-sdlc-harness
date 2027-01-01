"""The gateway's admin API, as `docker/up.sh` provisions the stack with it (D-94, REQ-MCP-003, REQ-MCP-007).

- `admin_api`: the API at a URL with a key (the master key, held only by the gateway and `up.sh`, ADR-0015). The key is
  sent only in the `Authorization` header and never in what a call reports; https, or plain http on this machine; no
  redirects; each call within its timeout; an answer over 4 MiB is refused.
- `reconcile_mcp_servers`: brings the gateway's MCP servers to the rendered set (ported from sdlc-harness
  gateway-config `reconcileMcpServers`). First every API-managed server the registry does not serve is deleted (the
  kill switch, at once), then a server that differs gets one PUT of its whole entry (PUT keeps an omitted field on
  v1.104.3), then a missing one is POSTed; the list is read again and must equal the rendered set. Teams and keys
  grant servers by name, which LiteLLM resolves at each request, so a grant holds across a delete and a new POST. A
  server defined in the gateway's config file (`is_config`) cannot be changed through the admin API: it is a problem,
  never touched. Nothing is sent with an empty `allowed_tools` (every tool on v1.104.3). Names compare ignoring case,
  as the gateway's do. The caller fails on any problem.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
MAX_ANSWER = 4 * 1024 * 1024
MAX_LISTED = 1000
FIELDS = ("url", "transport", "description", "allowed_tools", "extra_headers", "max_concurrent_requests")
RESTART = (
    "defined in the gateway's config file (mcp_servers), which its admin API cannot change: remove it there and "
    "restart the gateway (docker/up.sh down, then docker/up.sh)"
)


@dataclass(frozen=True)
class Answer:
    status: int
    text: str


class Admin:
    """One gateway's admin API. `call` answers the status and text; it raises only when no answer came."""

    def __init__(self, base: str, key: str, *, timeout: float, transport: httpx.BaseTransport | None) -> None:
        self._base = base
        self._http = httpx.Client(
            timeout=timeout, follow_redirects=False, transport=transport, headers={"authorization": f"Bearer {key}"}
        )

    def __repr__(self) -> str:
        return f"Admin({self._base})"

    def call(self, method: str, path: str, body: Any = None, params: Mapping[str, str] | None = None) -> Answer:
        try:
            response = self._http.request(method, f"{self._base}{path}", json=body, params=params)
        except httpx.HTTPError as error:
            raise ConnectionError(f"{method} {path}: {type(error).__name__}") from None
        text = response.text
        if len(text) > MAX_ANSWER:
            raise ConnectionError(f"{method} {path}: answered more than {MAX_ANSWER} bytes")
        return Answer(response.status_code, text)

    def list_servers(self) -> Answer:
        return self.call("GET", "/v1/mcp/server")

    def post_server(self, body: Mapping[str, Any]) -> Answer:
        return self.call("POST", "/v1/mcp/server", dict(body))

    def put_server(self, body: Mapping[str, Any]) -> Answer:
        return self.call("PUT", "/v1/mcp/server", dict(body))

    def delete_server(self, server_id: str) -> Answer:
        return self.call("DELETE", f"/v1/mcp/server/{quote(server_id, safe='')}")


def admin_api(url: str, key: str, *, timeout: float = 15.0, transport: httpx.BaseTransport | None = None) -> Admin:
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
        parts = None
    if parts is None or not parts.scheme or not host:
        raise ValueError(f"the gateway's admin URL {json.dumps(url)} is not a URL")
    if parts.scheme != "https" and not (parts.scheme == "http" and host in LOOPBACK):
        raise ValueError("the gateway's admin URL must use https (plain http only on this machine)")
    if parts.username or parts.password or parts.query or parts.fragment or url.rstrip().endswith(("?", "#")):
        raise ValueError("the gateway's admin URL takes no credentials, query or fragment")
    base = f"{parts.scheme}://{parts.netloc}{parts.path}".rstrip("/")
    return Admin(base, key, timeout=timeout, transport=transport)


@dataclass
class Reconciled:
    """What a reconcile did, by gateway server name, and what it could not do (any problem fails the caller)."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Listed:
    id: str
    name: str
    config: bool
    row: Mapping[str, Any]


def _body(name: str, entry: Mapping[str, Any]) -> dict[str, Any]:
    return {"server_name": name, "alias": name, **entry, "allow_all_keys": False}


def _norm(value: Any) -> Any:
    return sorted(str(v) for v in value) if isinstance(value, list) else value


def _same(name: str, entry: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    if row.get("server_name") != name or row.get("alias") != name or row.get("allow_all_keys") is not False:
        return False
    return all(_norm(row.get(f)) == _norm(entry.get(f)) for f in FIELDS)


def _read(admin: Admin) -> tuple[list[_Listed], list[str]] | str:
    """The gateway's list, judged: anything that is not a whole list of servers is the problem returned."""
    try:
        answer = admin.list_servers()
    except ConnectionError as error:
        return f"the gateway's admin API is unreachable ({error})"
    if answer.status != 200:
        return f"the gateway answered {answer.status} to GET /v1/mcp/server"
    try:
        listed = json.loads(answer.text)
    except ValueError:
        listed = None
    if not isinstance(listed, list):
        return "the gateway answered something that is not a list of servers"
    if len(listed) > MAX_LISTED:
        return f"the gateway lists {len(listed)} servers, over {MAX_LISTED}"
    out: list[_Listed] = []
    problems: list[str] = []
    for x in listed:
        x = x if isinstance(x, dict) else {}
        sid = x.get("server_id")
        name = next((n for n in (x.get("server_name"), x.get("alias")) if isinstance(n, str) and n), None)
        if not isinstance(sid, str) or not sid:
            problems.append(f"{name or 'a server'}: listed with no server_id: delete it by hand")
        elif name is None:
            problems.append(f"{sid}: listed with no name: delete it by hand")
        else:
            out.append(_Listed(sid, name, x.get("is_config") is True, x))
    return out, problems


def _write(what: str, name: str, op: Callable[[], Answer]) -> str | None:
    try:
        answer = op()
    except ConnectionError as error:
        return f"{name}: the gateway's admin API is unreachable for {what} ({error})"
    return None if 200 <= answer.status < 300 else f"{name}: the gateway answered {answer.status} to {what}"


def reconcile_mcp_servers(desired: Mapping[str, Mapping[str, Any]], admin: Admin) -> Reconciled:
    out = Reconciled()
    want: dict[str, Mapping[str, Any]] = {}
    name_of = {n.lower(): n for n in desired}
    for name, entry in desired.items():
        if not entry.get("allowed_tools"):
            out.problems.append(f"{name}: no allowed tool (an empty list is every tool): not registered")
        else:
            want[name.lower()] = entry
    first = _read(admin)
    if isinstance(first, str):
        out.problems.append(first)
        return out
    listed, problems = first
    out.problems += problems
    out.problems += [f"{s.name}: {RESTART}" for s in listed if s.config]
    managed = [s for s in listed if not s.config]
    config_names = {s.name.lower() for s in listed if s.config}
    tried: dict[str, str] = {}
    for s in managed:  # 1. the kill switch first: what the registry does not serve leaves now
        if s.name.lower() not in want:
            problem = _write("DELETE", s.name, partial(admin.delete_server, s.id))
            tried[s.name.lower()] = "DELETE"
            (out.problems.append(problem) if problem else out.deleted.append(s.name))
    for key, entry in want.items():  # 2. and 3. what differs, then what is missing
        name = name_of[key]
        if key in config_names:
            continue
        found = [s for s in managed if s.name.lower() == key]
        if len(found) > 1:
            out.problems.append(f"{name}: listed {len(found)} times: delete the extra ones by hand")
            continue
        match = found[0] if found else None
        if match is not None and _same(name, entry, match.row):
            out.unchanged.append(name)
            continue
        what = "PUT" if match is not None else "POST"
        tried[key] = what
        if match is not None:
            problem = _write("PUT", name, partial(admin.put_server, {"server_id": match.id, **_body(name, entry)}))
        else:
            problem = _write("POST", name, partial(admin.post_server, _body(name, entry)))
        if problem:
            out.problems.append(problem)
        else:
            (out.updated if match is not None else out.created).append(name)
    if not tried:
        return out
    after = _read(admin)  # fail closed: done only when the gateway lists what was rendered
    if isinstance(after, str):
        out.problems.append(f"the writes are not confirmed: {after}")
        out.created, out.updated, out.deleted = [], [], []
        return out
    now_listed = [s for s in after[0] if not s.config]
    for key, what in tried.items():
        name = name_of.get(key, key)
        now = [s for s in now_listed if s.name.lower() == key]
        if what == "DELETE":
            if now:
                out.problems.append(f"{now[0].name}: still on the gateway after DELETE: delete it by hand")
        elif not now:
            out.problems.append(f"{name}: not on the gateway after {what}")
        elif not _same(name, want[key], now[0].row):
            out.problems.append(f"{name}: on the gateway, but not as rendered after {what}")
    out.problems = list(dict.fromkeys(out.problems))
    failed = {p.split(":", 1)[0] for p in out.problems}
    out.created = [n for n in out.created if n not in failed]
    out.updated = [n for n in out.updated if n not in failed]
    out.deleted = [n for n in out.deleted if n not in failed]
    return out
