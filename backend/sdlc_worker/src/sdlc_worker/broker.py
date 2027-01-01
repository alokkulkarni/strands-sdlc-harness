"""The key broker: each run's gateway key (ADR-0015 decision 7, D-98, REQ-SEC-008, REQ-RUN-013).

A small HTTP service beside the gateway, on a network only the worker and the gateway join. It holds a scoped admin key
(a `proxy_admin` virtual key whose `allowed_routes` are exactly the three key routes it calls, 30 days, minted by
`docker/up.sh`) and the sha256 of the worker's credential. The route list stops mistakes, not an attacker: the key is as
strong as the master key, so the controls are this minting code, the container and its network, and the key's expiry.

- `POST /v1/keys` mints one run's key. The broker sets the team (the squad's rendered team), `allowed_routes`
  (`llm_api_routes` only), the key's alias and its marker; the caller cannot choose them, and a field it does not take
  is refused, not dropped. Each limit the worker asks for is checked against the rendered gateway config (`teams.json`):
  every model is one of the squad team's, every MCP grant one the team holds (which the render keeps to the registry's
  served, allowed tools), the budget at most the broker's own ceiling (a run with no budget gets the ceiling, a reading)
  less the run's spend so far (`spentUsd`), the expiry the run's wall time plus 15 minutes. An MCP grant is always
  explicit: a server with its tools, or LiteLLM's sentinel for none (probed on v1.104.3: no `object_permission`, or an
  empty tool list, inherits the team's grants). The key the gateway answers is read back and deleted if it is not as
  asked.
- `POST /v1/keys/revoke` takes the key's sha256 (the gateway's token), so the key never travels back; it deletes only
  a key carrying the broker's marker.
- `GET /health` says whether the scoped key may serve (200) or why not (503), with no credential and never the key.

Only the standard library: it runs as a mounted script in the pinned LiteLLM image (`python3 broker.py`). Ports
sdlc-harness exchange `admin-key.ts` (the scoped key's health) and its secret-file reading.
"""

from __future__ import annotations

import datetime
import hashlib
import hmac
import http.client
import http.server
import json
import math
import os
import re
import secrets
import stat
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ADMIN_ROUTES = ("/key/generate", "/key/delete", "/key/info")
NO_MCP = "no-mcp-servers"
MARKER = "sdlc_broker"
MARKER_VALUE = "v1"
DAY = 86_400.0
WARN = 7 * DAY
MAX_LIFE = 31 * DAY  # 30 days, and a day's slack for the clock and the time between mint and start
SLACK_MINUTES = 15
MAX_MINUTES = 24 * 60
MAX_BODY = 64 * 1024
MAX_ANSWER = 1024 * 1024
TIMEOUT = 15.0
RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
TOKEN = re.compile(r"^[0-9a-f]{64}$")
ASK_FIELDS = frozenset({"runId", "squad", "models", "mcp", "budgetUsd", "spentUsd", "minutes", "metadata"})
METADATA_FIELDS = frozenset({"change", "node", "agent", "squadSession"})

Send = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]


class SecretError(ValueError):
    """A secret file that may not be read: it never names the file's content."""


class AdminKeyError(RuntimeError):
    """The gateway's answer about the scoped key, or the lack of one; never holds the key."""


class RefusedError(ValueError):
    """A request the broker will not serve; `status` is its HTTP status."""

    def __init__(self, message: str, status: int = 403) -> None:
        super().__init__(message)
        self.status = status


def read_secret(path: Path | str) -> str:
    """A secret from a regular file only its owner may read (0600 or 0400), not a link, trimmed and not empty."""
    where = Path(path)
    try:
        info = os.lstat(where)
    except OSError:
        raise SecretError(f"{where}: cannot be read") from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SecretError(f"{where}: not a regular file")
    if info.st_mode & 0o077:
        raise SecretError(f"{where}: readable by others (mode {stat.S_IMODE(info.st_mode):o}): make it 0600")
    text = where.read_text(encoding="utf-8").strip()
    if not text:
        raise SecretError(f"{where}: empty")
    return text


def send(method: str, url: str, headers: dict[str, str], body: bytes | None) -> tuple[int, bytes]:
    """One call to the gateway: no redirect followed (a 30x is the answer, so the key never leaves for another host), no
    proxy from the environment, at most 1 MiB read, within the timeout. Raises ConnectionError when no answer came."""
    parts = urllib.parse.urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = kind(parts.hostname or "", parts.port, timeout=TIMEOUT)
    try:
        connection.request(method, target, body=body, headers={**headers, "accept-encoding": "identity"})
        answer = connection.getresponse()
        status, data = answer.status, answer.read(MAX_ANSWER + 1)
    except (OSError, http.client.HTTPException) as error:
        raise ConnectionError(f"{method} {parts.path}: {type(error).__name__}") from None
    finally:
        connection.close()
    if len(data) > MAX_ANSWER:
        raise ConnectionError(f"{method} {parts.path}: answered more than {MAX_ANSWER} bytes")
    return status, data


@dataclass(frozen=True)
class State:
    serve: bool
    healthy: bool
    reason: str = ""


class AdminKey:
    """The scoped admin key and what the gateway last said of it (ported from sdlc-harness exchange `AdminKey`). Its
    expiry is the gateway's own record: `GET /key/info` with no `key` parameter answers for the caller, so the key goes
    only in the Authorization header. Unhealthy with less than 7 days left; every request refused once it has expired,
    and until the gateway has confirmed it."""

    def __init__(self, key: str, gateway_url: str, *, send: Send = send) -> None:
        self._key, self.gateway_url, self._send = key, gateway_url.rstrip("/"), send
        self.expires_at: float | None = None
        self._refused: str | None = None

    def __repr__(self) -> str:
        return "AdminKey(...)"

    __str__ = __repr__

    def describe(self) -> dict[str, Any]:
        return {"expiresAt": self.expires_at, "refused": self._refused}

    def call(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        """A gateway call with the scoped key: the status and the parsed JSON (None when it is not JSON)."""
        data = None if body is None else json.dumps(body).encode()
        headers = {"authorization": f"Bearer {self._key}", "content-type": "application/json"}
        status, raw = self._send(method, f"{self.gateway_url}{path}", headers, data)
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None

    def _refuse(self, why: str) -> AdminKeyError:
        self._refused = why
        return AdminKeyError(why)

    def refresh(self, now: float) -> None:
        """Asks the gateway for the key's record. A definite answer about the key (401 or 403, not active, no expiry,
        too long a life, other routes) refuses until a later answer accepts it; no answer, or another error, leaves the
        state as it was (an expiry already known still applies, by the clock)."""
        try:
            status, body = self.call("GET", "/key/info")
        except ConnectionError:
            raise AdminKeyError("cannot reach the gateway's /key/info") from None
        if status in (401, 403):
            raise self._refuse(f"the gateway rejected the admin key (/key/info answered HTTP {status})")
        if status != 200:
            raise AdminKeyError(f"the gateway's /key/info answered HTTP {status}")
        info = body.get("info") if isinstance(body, dict) else None
        if not isinstance(info, dict):
            raise self._refuse("the gateway's /key/info has no info for the key")
        if info.get("expires") is None:
            raise self._refuse("the admin key has no expiry (it must be minted for 30 days)")
        try:
            expires = datetime.datetime.fromisoformat(str(info["expires"])).timestamp()
        except ValueError:
            raise self._refuse("the admin key's expires is not a date") from None
        if expires - now > MAX_LIFE:
            raise self._refuse("the admin key lives more than 30 days (it must be minted for 30 days)")
        if info.get("status") != "active":
            raise self._refuse(f"the admin key is not active ({info.get('status')})")
        routes = info.get("allowed_routes")
        if not isinstance(routes, list) or sorted(map(str, routes)) != sorted(ADMIN_ROUTES):
            raise self._refuse(f"the admin key's allowed_routes must be exactly {', '.join(ADMIN_ROUTES)}")
        self.expires_at, self._refused = expires, None

    def state(self, now: float) -> State:
        if self._refused:
            return State(False, False, self._refused)
        if self.expires_at is None:
            return State(False, False, "the admin key's expiry is not known yet (the gateway's /key/info)")
        left = self.expires_at - now
        if left <= 0:
            return State(False, False, "the admin key has expired: docker/up.sh mints a new one")
        if left < WARN:
            return State(True, False, f"the admin key has less than 7 days left ({left / DAY:.1f}): run docker/up.sh")
        return State(True, True)


def _strings(value: Any, what: str, limit: int) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > limit:
        raise RefusedError(f"{what} must be a list of 1 to {limit} names")
    if not all(isinstance(v, str) and 0 < len(v) <= 200 for v in value) or len(set(value)) != len(value):
        raise RefusedError(f"{what} must be distinct names")
    return sorted(value)


def _held_as_asked(asked: Mapping[str, Any], held: Any) -> bool:
    """A key's object_permission as `/key/info` answers it: every field asked for as sent, every other one empty."""
    if not isinstance(held, dict) or any(name not in held for name in asked):
        return False
    return all(
        value == asked[name] if name in asked else value in (None, [], {})
        for name, value in held.items()
        if name != "object_permission_id"
    )


@dataclass
class Broker:
    admin: AdminKey
    teams: Mapping[str, Any]
    ceiling_usd: float
    credential_hash: str
    clock: Callable[[], float] = field(default=time.time)

    def authorised(self, header: str | None) -> bool:
        presented = header.removeprefix("Bearer ") if header and header.startswith("Bearer ") else ""
        digest = hashlib.sha256(presented.encode()).hexdigest()
        return bool(presented) and hmac.compare_digest(digest, self.credential_hash)

    def _serving(self) -> None:
        state = self.admin.state(self.clock())
        if not state.serve:
            raise RefusedError(state.reason, 503)

    def _team(self, squad: Any) -> Mapping[str, Any]:
        for team in self.teams.get("teams", []):
            if isinstance(team, dict) and team.get("team_alias") == squad and isinstance(squad, str):
                return team
        raise RefusedError(f"squad {squad} has no team at the gateway (rendered from the platform's squads)")

    def _grants(self, asked: Any, team: Mapping[str, Any], squad: str) -> dict[str, Any]:
        if not isinstance(asked, dict):
            raise RefusedError("mcp must map servers to their tools")
        if not asked:
            return {"mcp_servers": [NO_MCP]}
        held = team.get("object_permission") or {}
        servers = set(held.get("mcp_servers") or ()) - {NO_MCP}
        tools = held.get("mcp_tool_permissions") or {}
        granted: dict[str, list[str]] = {}
        for server, wanted in asked.items():
            if server not in servers:
                raise RefusedError(f"{server} is not an MCP server squad {squad} is granted")
            if not isinstance(wanted, list) or not wanted:
                raise RefusedError(f"{server}: no tool asked for (an empty list is every tool the team holds)")
            for tool in _strings(wanted, f"mcp.{server}", 200):
                if tool not in (tools.get(server) or ()):
                    raise RefusedError(f"{server}/{tool} is not an MCP tool squad {squad} is granted")
            granted[server] = sorted(wanted)
        return {"mcp_servers": sorted(granted), "mcp_tool_permissions": granted}

    def _budget(self, asked: Any, spent: Any) -> float:
        """The key's max_budget: the run budget asked for (the ceiling when none) less the run's spend so far, so a
        key minted at a resume does not reset the limit."""
        if isinstance(spent, bool) or not isinstance(spent, int | float) or not math.isfinite(spent) or spent < 0:
            raise RefusedError("spentUsd must be a number of dollars, 0 or more")
        if asked is None:
            budget = self.ceiling_usd
        elif isinstance(asked, bool) or not isinstance(asked, int | float) or not math.isfinite(asked) or asked <= 0:
            raise RefusedError("budgetUsd must be a positive number of dollars")
        elif asked > self.ceiling_usd:
            raise RefusedError(f"budgetUsd {asked} is above the broker's ceiling of {self.ceiling_usd}")
        else:
            budget = float(asked)
        left = round(budget - spent, 6)
        if left <= 0:
            raise RefusedError(f"the run has nothing left of its {budget} USD budget: it spent {spent}")
        return left

    def mint(self, ask: Any) -> dict[str, Any]:
        self._serving()
        if not isinstance(ask, dict):
            raise RefusedError("the request must be a JSON object", 400)
        unknown = set(ask) - ASK_FIELDS
        if unknown:
            raise RefusedError(
                f"unknown field(s): {', '.join(sorted(map(str, unknown)))}: the broker sets those itself"
            )
        run_id = ask.get("runId")
        if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
            raise RefusedError("runId must be a run ID (letters, digits, dot, dash, underscore)")
        squad = str(ask.get("squad"))
        team = self._team(ask.get("squad"))
        models = _strings(ask.get("models"), "models", 50)
        for model in models:
            if model not in (team.get("models") or ()):
                raise RefusedError(f"{model} is not a model of squad {squad}")
        permission = self._grants(ask.get("mcp", {}), team, squad)
        budget = self._budget(ask.get("budgetUsd"), ask.get("spentUsd", 0.0))
        minutes = ask.get("minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 < minutes <= MAX_MINUTES:
            raise RefusedError(f"minutes must be a whole number from 1 to {MAX_MINUTES}")
        metadata = ask.get("metadata", {})
        if not isinstance(metadata, dict) or set(metadata) - METADATA_FIELDS:
            raise RefusedError(f"metadata takes only {', '.join(sorted(METADATA_FIELDS))}")
        if not all(isinstance(v, str) and len(v) <= 200 for v in metadata.values()):
            raise RefusedError("metadata values must be short strings")
        body: dict[str, Any] = {
            "team_id": team["team_id"],
            "key_alias": f"run/{run_id}/{secrets.token_hex(4)}",
            "models": models,
            "allowed_routes": ["llm_api_routes"],
            "max_budget": budget,
            "duration": f"{minutes + SLACK_MINUTES}m",
            "metadata": {MARKER: MARKER_VALUE, "runId": run_id, **metadata},
            "object_permission": permission,
        }
        limits = (self.teams.get("keyClasses") or {}).get("squadNode") or {}
        body.update({k: v for k, v in limits.items() if k in ("rpm_limit", "tpm_limit")})
        try:
            status, minted = self.admin.call("POST", "/key/generate", body)
        except ConnectionError as error:
            raise RefusedError(f"the gateway did not answer the mint ({error})", 502) from None
        if status != 200 or not isinstance(minted, dict) or not isinstance(minted.get("key"), str):
            raise RefusedError(f"the gateway answered {status} to the mint", 502)
        key = minted["key"]
        token = hashlib.sha256(key.encode()).hexdigest()
        if any(minted.get(k) != body[k] for k in ("team_id", "allowed_routes", "models", "max_budget")) or not (
            self._granted_as_asked(token, permission)
        ):
            self._delete(token)
            raise RefusedError("the gateway minted a key not as asked: it was deleted", 502)
        return {
            "key": key,
            "token": token,
            "alias": body["key_alias"],
            "expires": minted.get("expires"),
            "budgetUsd": budget,
        }

    def _granted_as_asked(self, token: str, asked: Mapping[str, Any]) -> bool:
        """The minted key's grants read back from its info: the mint answers them as null on v1.104.3 (probed
        2027-01-01). No answer, or any other, is not as asked."""
        try:
            status, info = self.admin.call("GET", f"/key/info?key={token}")
        except ConnectionError:
            return False
        record = info.get("info") if status == 200 and isinstance(info, dict) else None
        return isinstance(record, dict) and _held_as_asked(asked, record.get("object_permission"))

    def _delete(self, token: str) -> bool:
        try:
            status, answer = self.admin.call("POST", "/key/delete", {"keys": [token]})
        except ConnectionError as error:
            raise RefusedError(f"the gateway did not answer the delete ({error})", 502) from None
        if status != 200:
            raise RefusedError(f"the gateway answered {status} to the delete", 502)
        return isinstance(answer, dict) and token in (answer.get("deleted_keys") or ())

    def revoke(self, token: Any) -> dict[str, bool]:
        self._serving()
        if not isinstance(token, str) or not TOKEN.fullmatch(token):
            raise RefusedError("token must be the key's sha256, 64 hex digits", 400)
        try:
            status, info = self.admin.call("GET", f"/key/info?key={token}")
        except ConnectionError as error:
            raise RefusedError(f"the gateway did not answer ({error})", 502) from None
        if status == 404:
            return {"revoked": False}
        record = info.get("info") if status == 200 and isinstance(info, dict) else None
        if not isinstance(record, dict):
            raise RefusedError(f"the gateway answered {status} to /key/info", 502)
        if (record.get("metadata") or {}).get(MARKER) != MARKER_VALUE:
            raise RefusedError("that key was not minted by the broker: it is not deleted")
        return {"revoked": self._delete(token)}

    def health(self) -> tuple[int, dict[str, Any]]:
        state = self.admin.state(self.clock())
        body: dict[str, Any] = {"healthy": state.healthy, "serve": state.serve}
        if state.reason:
            body["reason"] = state.reason
        return (200 if state.healthy else 503), body


def make_server(broker: Broker, host: str, port: int, *, timeout: float = TIMEOUT) -> http.server.ThreadingHTTPServer:
    read_timeout = timeout

    class Handler(http.server.BaseHTTPRequestHandler):
        # each read from a client within the timeout: one that stops sending is dropped
        timeout = read_timeout
        server_version = "sdlc-broker"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            sys.stderr.write(f"broker: {self.command} {self.path.split('?')[0]} {args[1] if len(args) > 1 else ''}\n")

        def _answer(self, status: int, body: Any) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._answer(*broker.health())
            elif self.path in ("/v1/keys", "/v1/keys/revoke"):
                self._answer(405, {"error": "method not allowed"})
            else:
                self._answer(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path not in ("/v1/keys", "/v1/keys/revoke"):
                self._answer(404 if self.path != "/health" else 405, {"error": "not found"})
                return
            if not broker.authorised(self.headers.get("authorization")):
                self._answer(401, {"error": "the worker's broker credential is required"})
                return
            raw = self.headers.get("content-length") or "0"
            if not re.fullmatch(r"[0-9]{1,10}", raw):  # digits only: a negative length would read to the end
                self._answer(400, {"error": "Content-Length must be a number of bytes"})
                return
            length = int(raw)
            if length > MAX_BODY:
                self._answer(413, {"error": f"the body is over {MAX_BODY} bytes"})
                return
            try:
                ask = json.loads(self.rfile.read(length))
            except ValueError:
                self._answer(400, {"error": "the body is not JSON"})
                return
            if not isinstance(ask, dict):
                self._answer(400, {"error": "the body must be a JSON object"})
                return
            try:
                if self.path == "/v1/keys":
                    self._answer(201, broker.mint(ask))
                else:
                    self._answer(200, broker.revoke(ask.get("token")))
            except RefusedError as error:
                self._answer(error.status, {"error": str(error)})

    return http.server.ThreadingHTTPServer((host, port), Handler)


def _ceiling(value: str | None) -> float:
    try:
        ceiling = float(value or "")
    except ValueError:
        ceiling = math.nan
    if not math.isfinite(ceiling) or ceiling <= 0:
        raise ValueError("SDLC_BROKER_RUN_CEILING_USD must be a positive number of dollars: the most one run may spend")
    return ceiling


def configure(env: Mapping[str, str]) -> Broker:
    """The broker from its environment: its scoped key and the worker credential's hash from 0600 files, the rendered
    teams, the per-run ceiling a platform admin sets, the gateway's URL. Refuses to start on any of them missing."""
    url = env.get("SDLC_BROKER_GATEWAY_URL", "")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.path:
        raise ValueError("SDLC_BROKER_GATEWAY_URL must be the gateway's http(s) origin, with no path or credentials")
    key = read_secret(env.get("SDLC_BROKER_KEY_FILE", ""))
    credential_hash = read_secret(env.get("SDLC_BROKER_CREDENTIAL_HASH_FILE", ""))
    if not TOKEN.fullmatch(credential_hash):
        raise ValueError("SDLC_BROKER_CREDENTIAL_HASH_FILE must hold the sha256 of the worker's credential")
    ceiling = _ceiling(env.get("SDLC_BROKER_RUN_CEILING_USD"))
    try:
        teams = json.loads(Path(env.get("SDLC_BROKER_TEAMS", "")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("SDLC_BROKER_TEAMS must name the rendered teams.json") from None
    if not isinstance(teams, dict) or not isinstance(teams.get("teams"), list):
        raise ValueError("SDLC_BROKER_TEAMS must name the rendered teams.json")
    return Broker(AdminKey(key, url), teams, ceiling, credential_hash)


def main() -> int:  # pragma: no cover - the container's entry point; its parts are tested above
    try:
        broker = configure(os.environ)
    except ValueError as error:
        sys.stderr.write(f"broker: {error}\n")
        return 2

    def refresh() -> None:
        while True:
            try:
                broker.admin.refresh(time.time())
            except AdminKeyError as error:
                sys.stderr.write(f"broker: {error}\n")
            time.sleep(300)

    threading.Thread(target=refresh, daemon=True).start()
    server = make_server(broker, "0.0.0.0", int(os.environ.get("SDLC_BROKER_PORT", "8090")))  # noqa: S104 - its own network
    server.serve_forever()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
