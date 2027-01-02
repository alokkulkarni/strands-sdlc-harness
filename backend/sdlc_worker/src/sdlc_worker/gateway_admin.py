"""The gateway's admin API, as `docker/up.sh` provisions the stack with it (D-94, REQ-MCP-003, REQ-MCP-007).

- `admin_api`: the API at a URL with a key (the master key, held only by the gateway and `up.sh`, ADR-0015). The key is
  sent only in the `Authorization` header and never in what a call reports; https, or plain http on this machine; no
  redirects and no proxy from the environment; each call within its timeout, the answer read whole within it (checked
  after every read; one stalled read is bounded by the timeout itself); an
  answer over 4 MiB is cut off as it arrives, and an encoded one (which could expand past that unseen) refused.
- `reconcile_mcp_servers`: brings the gateway's MCP servers to the rendered set (ported from sdlc-harness
  gateway-config `reconcileMcpServers`). First every API-managed server the registry does not serve is deleted (the
  kill switch, at once), then a server that differs gets one PUT of its whole entry (PUT keeps an omitted field on
  v1.104.3), then a missing one is POSTed; the list is read again and judged whole: every rendered server once and as
  rendered, nothing else API-managed. A server carrying a value in a field the render never sets (anything but its
  own fields, the gateway's bookkeeping and the values a clean row holds: an access group, static headers,
  credentials, an auth type, a command, env, or a field of a later version) is deleted and POSTed again, as PUT cannot
  clear those on v1.104.3 (probed: an access group and env stay, a null is a 500). Teams and keys
  grant servers by name, which LiteLLM resolves at each request, so a grant holds across a delete and a new POST. A
  server defined in the gateway's config file (`is_config`) cannot be changed through the admin API: it is a problem,
  never touched. Nothing is sent with an empty `allowed_tools` (every tool on v1.104.3). Names compare ignoring case,
  as the gateway's do. The caller fails on any problem.
- `provision_teams`: each squad's rendered team, created once by alias, then brought up to date.
- `ensure_broker_key`: the key broker's scoped admin key, minted and renewed.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import secrets
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from sdlc_worker.broker import ADMIN_ROUTES, SecretError, read_secret

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
NO_MCP = "no-mcp-servers"  # LiteLLM's sentinel: a grant of no MCP server (an empty list inherits the team's)
MAX_ANSWER = 4 * 1024 * 1024
MAX_LISTED = 1000
FIELDS = ("url", "transport", "description", "allowed_tools", "extra_headers", "max_concurrent_requests")
OWN = frozenset({*FIELDS, "server_id", "server_name", "alias", "allow_all_keys", "is_config"})
META = frozenset(
    {"created_at", "updated_at", "created_by", "updated_by", "status", "last_health_check", "health_check_error"}
)
# Every other field a clean row carries on v1.104.3, with its value there (probed 2027-01-01: the row listed after one
# POST of a rendered entry, backend/sdlc_worker/tests/golden/litellm-mcp-server-row.json). A row is foreign when one
# of these holds anything else, or when it has a field this list lacks holding a value (fail closed on a later
# version's field); an empty value counts as unset.
CLEAN: dict[str, Any] = {
    "approval_status": "active",
    "available_on_public_internet": True,
    "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
    "token_exchange_profile": "rfc8693",
}
EMPTY: tuple[Any, ...] = (None, "", "none", False, [], {})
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
        self._base, self._timeout = base, timeout
        self._http = httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            transport=transport,
            headers={"authorization": f"Bearer {key}", "accept-encoding": "identity"},
        )

    def __repr__(self) -> str:
        return f"Admin({self._base})"

    def call(self, method: str, path: str, body: Any = None, params: Mapping[str, str] | None = None) -> Answer:
        deadline = time.monotonic() + self._timeout
        chunks: list[bytes] = []
        try:
            with self._http.stream(method, f"{self._base}{path}", json=body, params=params) as response:
                encoding = response.headers.get("content-encoding", "").strip().lower()
                if encoding not in ("", "identity"):
                    raise ConnectionError(f"{method} {path}: answered with content-encoding {encoding}")
                size = 0
                for chunk in response.iter_bytes():  # each read as it arrives; no encoding (refused above)
                    size += len(chunk)
                    if size > MAX_ANSWER:
                        raise ConnectionError(f"{method} {path}: answered more than {MAX_ANSWER} bytes")
                    if time.monotonic() > deadline:
                        raise ConnectionError(f"{method} {path}: not answered within {self._timeout} s")
                    chunks.append(chunk)
                status = response.status_code
        except httpx.HTTPError as error:
            raise ConnectionError(f"{method} {path}: {type(error).__name__}") from None
        return Answer(status, b"".join(chunks).decode("utf-8", errors="replace"))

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


def _foreign(row: Mapping[str, Any]) -> bool:
    """A field the render never sets holds a value: set by hand, or by a gateway version this module does not know."""
    for name, value in row.items():
        if name in OWN or name in META or value in EMPTY or (name in CLEAN and value == CLEAN[name]):
            continue
        if name == "mcp_info" and isinstance(value, dict) and set(value) <= {"server_name", "description"}:
            continue
        return True
    return False


def _same(name: str, entry: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    if row.get("server_name") != name or row.get("alias") != name or row.get("allow_all_keys") is not False:
        return False
    return not _foreign(row) and all(_norm(row.get(f)) == _norm(entry.get(f)) for f in FIELDS)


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
        what = "POST" if match is None else "DELETE and POST" if _foreign(match.row) else "PUT"
        tried[key] = what
        if what == "PUT" and match is not None:
            problem = _write("PUT", name, partial(admin.put_server, {"server_id": match.id, **_body(name, entry)}))
        else:
            problem = _write("DELETE", name, partial(admin.delete_server, match.id)) if match is not None else None
            problem = problem or _write("POST", name, partial(admin.post_server, _body(name, entry)))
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
    listed, problems = after  # judged whole, written or not
    out.problems += problems
    out.problems += [f"{s.name}: {RESTART}" for s in listed if s.config]
    now_listed = [s for s in listed if not s.config]
    for s in now_listed:
        if s.name.lower() not in want:
            gone = tried.get(s.name.lower()) == "DELETE"
            out.problems.append(
                f"{s.name}: still on the gateway after DELETE: delete it by hand"
                if gone
                else f"{s.name}: on the gateway, but not rendered: the writes are not confirmed"
            )
    for key, entry in want.items():
        if key in config_names:
            continue
        done = tried.get(key)
        name, after_what = name_of[key], f" after {done}" if done else ""
        now = [s for s in now_listed if s.name.lower() == key]
        if not now:
            out.problems.append(f"{name}: not on the gateway{after_what}")
        elif len(now) > 1:
            out.problems.append(f"{name}: listed {len(now)} times: delete the extra ones by hand")
        elif not _same(name, entry, now[0].row):
            out.problems.append(f"{name}: on the gateway, but not as rendered{after_what}")
    out.problems = list(dict.fromkeys(out.problems))
    failed = {p.split(":", 1)[0] for p in out.problems}
    out.created = [n for n in out.created if n not in failed]
    out.updated = [n for n in out.updated if n not in failed]
    out.deleted = [n for n in out.deleted if n not in failed]
    out.unchanged = [n for n in out.unchanged if n not in failed]
    return out


@dataclass
class Provisioned:
    """Teams created or brought up to date, by alias, and what could not be done (any problem fails the caller)."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


# Every object_permission field a team holds on v1.104.3 (probed 2027-01-01), empty: each takes an empty value on
# /team/update, which merges field by field, so naming them all clears a stale grant.
GRANTS: dict[str, Any] = {
    "mcp_servers": [NO_MCP],
    "mcp_tool_permissions": {},
    "mcp_access_groups": [],
    "mcp_toolsets": [],
    "vector_stores": [],
    "agents": [],
    "agent_access_groups": [],
    "models": [],
    "blocked_tools": [],
    "search_tools": [],
    "skills": [],
    "mcp_tool_search_enabled": None,
}


def _grants(team: Mapping[str, Any]) -> dict[str, Any]:
    """Every grant field, named: an update merges `object_permission` field by field on v1.104.3 (probed), so a field
    left out would keep a stale grant."""
    return {**GRANTS, **(team.get("object_permission") or {})}


def _listed_teams(admin: Admin) -> list[Mapping[str, Any]] | str:
    try:
        answer = admin.call("GET", "/team/list")
    except ConnectionError as error:
        return f"the gateway's admin API is unreachable ({error})"
    try:
        listed = json.loads(answer.text) if answer.status == 200 else None
    except ValueError:
        listed = None
    listed = listed.get("teams") if isinstance(listed, dict) else listed
    if not isinstance(listed, list):
        return f"the gateway answered {answer.status} to GET /team/list, not a list of teams"
    return [t for t in listed if isinstance(t, dict)]


def _team_info(admin: Admin, tid: str) -> Mapping[str, Any] | str:
    """A team as the gateway holds it, grants included: the list answers `object_permission` as null beside its ID on
    v1.104.3, only the team's info answers it whole (probed 2027-01-01)."""
    try:
        answer = admin.call("GET", "/team/info", params={"team_id": tid})
    except ConnectionError as error:
        return f"the gateway's admin API is unreachable ({error})"
    try:
        body = json.loads(answer.text) if answer.status == 200 else None
    except ValueError:
        body = None
    info = body.get("team_info") if isinstance(body, dict) else None
    return info if isinstance(info, dict) else f"the gateway answered {answer.status} to GET /team/info"


def _team_as_rendered(team: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Judged by what the team may hold: every named grant as sent, and any other field empty (a later version's)."""
    held, wanted = row.get("object_permission") or {}, _grants(team)
    if any(_norm(held.get(k)) != _norm(v) and held.get(k) != v for k, v in wanted.items()):
        return False
    if any(k not in wanted and k != "object_permission_id" and v not in EMPTY for k, v in held.items()):
        return False
    return _norm(row.get("models")) == _norm(team.get("models")) and row.get("max_budget") == team.get("max_budget")


def provision_teams(teams: Sequence[Mapping[str, Any]], admin: Admin) -> Provisioned:
    """Each rendered team created once, then brought up to date (models, budget, every grant field): ported from
    sdlc-harness cli `provision`'s team half, matched by the rendered `team_id` (the squad's alias; a team holding the
    alias under another id, or the id under another alias, is a problem, never written). The list is read again and
    each team written is read back by its info and must be as rendered. A team the platform no longer lists is left;
    the broker mints only for rendered teams."""
    out = Provisioned()
    listed = _listed_teams(admin)
    if isinstance(listed, str):
        out.problems.append(listed)
        return out
    tried: dict[str, str] = {}
    for team in teams:
        tid, alias = str(team["team_id"]), str(team["team_alias"])
        mine = [t for t in listed if t.get("team_id") == tid]
        squatter = next((t for t in listed if t.get("team_alias") == alias and t.get("team_id") != tid), None)
        if squatter is not None:
            holder = squatter.get("team_id")
            out.problems.append(
                f"{alias}: the alias is held by team {holder} on the gateway: rename or delete it by hand"
            )
            continue
        if mine and mine[0].get("team_alias") != alias:
            out.problems.append(
                f"{alias}: listed with the alias {mine[0].get('team_alias')} on the gateway: rename it back by hand"
            )
            continue
        body = {k: v for k, v in team.items() if k not in ("team_alias", "metadata", "object_permission")}
        body["object_permission"] = _grants(team)
        what = "POST /team/update" if mine else "POST /team/new"
        sent = body if mine else {**body, "team_alias": alias, "metadata": team.get("metadata", {})}
        problem = _write(what, alias, partial(admin.call, "POST", what.removeprefix("POST "), sent))
        if problem:
            out.problems.append(problem)
            continue
        tried[tid] = what
        (out.updated if mine else out.created).append(alias)
    for team in teams:
        tid, alias = str(team["team_id"]), str(team["team_alias"])
        if tid not in tried:
            continue
        row = _team_info(admin, tid)
        if isinstance(row, str):
            out.problems.append(f"{alias}: the write is not confirmed: {row}")
        elif row.get("team_id") != tid or row.get("team_alias") != alias or not _team_as_rendered(team, row):
            out.problems.append(f"{alias}: on the gateway, but not as rendered after {tried[tid]}")
    failed = {p.split(":", 1)[0] for p in out.problems}
    out.created = [n for n in out.created if n not in failed]
    out.updated = [n for n in out.updated if n not in failed]
    return out


@dataclass
class BrokerKey:
    """What `ensure_broker_key` did: `kept`, `minted` or `` (nothing, with problems); the message never holds a key."""

    action: str = ""
    message: str = ""
    problems: list[str] = field(default_factory=list)


def _scoped(info: Any, now: float) -> float | None:
    """The key's expiry when it is a live key scoped to exactly the broker's routes, else None."""
    if not isinstance(info, dict) or info.get("status") != "active":
        return None
    if sorted(map(str, info.get("allowed_routes") or ())) != sorted(ADMIN_ROUTES) or not info.get("expires"):
        return None
    try:
        expires = datetime.datetime.fromisoformat(str(info["expires"])).timestamp()
    except ValueError:
        return None
    return expires if expires > now else None


def _info(url: str, key: str, transport: httpx.BaseTransport | None) -> dict[str, Any] | None:
    try:
        answer = admin_api(url, key, transport=transport).call("GET", "/key/info")
        body = json.loads(answer.text) if answer.status == 200 else None
    except (ConnectionError, ValueError):
        return None
    info = body.get("info") if isinstance(body, dict) else None
    return info if isinstance(info, dict) else None


def _dropped(admin: Admin, token: str, why: str) -> str:
    """Deletes a key nobody will hold and says so; a delete the gateway refuses is named, never reported done."""
    answer = admin.call("POST", "/key/delete", {"keys": [token]})
    if answer.status == 200:
        return f"{why}: it was deleted"
    return f"{why} and refused to delete it ({answer.status}): delete it by hand"


def _write_key(path: Path, key: str) -> None:
    """The key in place at `path`, 0600, through a temporary file beside it."""
    temporary = path.with_name(f".{path.name}.new")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as f:
        f.write(key + "\n")
    temporary.replace(path)


def ensure_broker_key(
    url: str, master: str, path: Path, *, now: float, transport: httpx.BaseTransport | None = None
) -> BrokerKey:
    """The key broker's scoped admin key in `path` (0600), as `docker/up.sh` provisions it (ADR-0015 decision 7): kept
    while it has more than 7 days left; otherwise a new 30-day key for the same `proxy_admin` user (made once, with no
    key of its own), scoped to exactly the broker's three routes, written in place, and the old key deleted. A key the
    gateway answers with other routes is deleted and nothing is written."""
    out = BrokerKey()
    old: str | None = None
    if path.exists() or path.is_symlink():
        try:
            old = read_secret(path)
        except SecretError as error:
            out.problems.append(f"the broker's key file: {error}")
            return out
    info = _info(url, old, transport) if old else None
    expires = _scoped(info, now)
    if expires is not None and expires - now > 7 * 86400:
        out.action, out.message = "kept", f"the broker's key: kept (expires in {(expires - now) / 86400:.0f} days)"
        return out
    admin = admin_api(url, master, transport=transport)
    try:
        user = info.get("user_id") if info else None
        if not isinstance(user, str) or not user:
            answer = admin.call(
                "POST", "/user/new", {"user_role": "proxy_admin", "user_alias": "sdlc-broker", "auto_create_key": False}
            )
            made = json.loads(answer.text) if answer.status == 200 else {}
            user = made.get("user_id")
            if made.get("key"):  # a key of the user's own has no route limit: never kept, never written
                own = hashlib.sha256(str(made["key"]).encode()).hexdigest()
                out.problems.append(_dropped(admin, own, "the gateway made the broker's user with a key of its own"))
                return out
            if not isinstance(user, str) or not user:
                out.problems.append(f"the gateway answered {answer.status} to POST /user/new")
                return out
        alias = f"sdlc-broker/{secrets.token_hex(4)}"  # the gateway refuses a second key under a held alias
        body = {"user_id": user, "allowed_routes": list(ADMIN_ROUTES), "duration": "30d", "key_alias": alias}
        answer = admin.call("POST", "/key/generate", body)
        minted = json.loads(answer.text) if answer.status == 200 else {}
        key = minted.get("key")
        if not isinstance(key, str) or not key:
            out.problems.append(f"the gateway answered {answer.status} to minting the broker's key")
            return out
        token = hashlib.sha256(key.encode()).hexdigest()
        if sorted(map(str, minted.get("allowed_routes") or ())) != sorted(ADMIN_ROUTES):
            out.problems.append(_dropped(admin, token, "the gateway minted the broker's key with other routes"))
            return out
        try:
            _write_key(path, key)
        except OSError as error:
            out.problems.append(_dropped(admin, token, f"the broker's key could not be written ({error.strerror})"))
            return out
        if old:
            answer = admin.call("POST", "/key/delete", {"keys": [hashlib.sha256(old.encode()).hexdigest()]})
            if answer.status not in (200, 404):  # 404: the gateway does not hold it (a new database): already gone
                out.problems.append(f"the broker's old key was not deleted ({answer.status}): delete it by hand")
    except (ConnectionError, ValueError) as error:
        out.problems.append(f"the broker's key: the gateway's admin API failed ({error})")
        return out
    out.action, out.message = "minted", "the broker's key: minted for 30 days"
    return out
