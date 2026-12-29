"""The stateful rules (SDD §9.3; ADR-0005), run in this order after Cedar allows a call. Each takes the call, its run
and the engine's `View`, and returns a deny or None; one that raises denies (fail closed).

Cedar judges paths normalised. The rules that follow links take each path as written, joined to the worktree, so the
resolver applies `..` after the links before it."""

import ipaddress
import posixpath
import re
import socket
from collections.abc import Callable, Iterable, Iterator, Mapping
from fnmatch import fnmatchcase
from typing import TypeGuard, cast
from urllib.parse import urlsplit

from sdlc_policy import paths, secret_shapes
from sdlc_policy.engine import Call, Deny, Rule, Run, StopRule, View, decoded_urls, printable_url
from sdlc_policy.state import State

_HARNESS = paths.WORKTREE + "/.harness"
_GLOB = re.compile(r"[*?\[\]\\]")


def _raw(path: str) -> str:
    return path if path.startswith("/") else f"{paths.WORKTREE}/{path}"


def _named(call: Call, view: View) -> list[str]:
    """The paths a call names, as written: a file tool's path, a commit's paths, a shell line's path candidates."""
    if call.tool in ("read", "write", "edit"):
        return [cast(str, call.arguments["path"])]
    if call.tool == "commit":
        return list(cast(list[str], call.arguments["paths"]))
    return [p for segment in view.segments for p in segment.paths]


def _places(state: State, raw: str) -> list[str | None]:
    """Where a path leads, through its links, and where it sits: its directory resolved, then its name (a link is
    judged where it points and where it sits; sdlc-harness spec-integrity)."""
    raw = _raw(raw)
    places = [state.resolve(raw)]
    head, name = posixpath.split(raw.rstrip("/"))
    if head not in ("", "/") and name not in ("", ".", ".."):
        parent = state.resolve(head)
        places.append(None if parent is None else posixpath.join(parent, name))
    return places


def _inside(place: str | None) -> TypeGuard[str]:
    return place is not None and (place == paths.WORKTREE or place.startswith(paths.WORKTREE + "/"))


def checkout_scope(call: Call, run: Run, view: View) -> Deny | None:
    """A path that leads outside the worktree through a link denies (Cedar judges it as written): the file tools',
    a commit's and the shell's (SDD §9.3)."""
    if call.tool not in ("read", "write", "edit", "commit", "shell"):
        return None
    for path in _named(call, view):
        if not all(_inside(place) for place in _places(view.state, path)):
            return Deny(f"{path} leads outside the worktree through a link", "checkout-scope")
    return None


def _judge(relative: str, frozen: Callable[[], Mapping[str, str]]) -> Deny | None:
    if relative == ".harness" or relative.startswith(".harness/"):
        return Deny(f"{relative} is under .harness/, which only the harness writes", "spec-integrity")
    change = frozen().get(relative)
    if change is None:
        return None
    reason = (
        f"{relative} is frozen by {change}'s spec: agents never edit it; write the new version under "
        f"docs/proposals/{change}/supersede-<n>/ for a re-freeze"
    )
    return Deny(reason, "spec-integrity")


def _commit_files(call: Call, view: View) -> list[str] | Deny:
    """A commit's paths relative to the worktree, for `State.committed`, or a deny for a path that is not literal: a
    glob, pathspec magic (`:(glob)`, `:/`) or a `..`, which git and the rules could read differently."""
    named: list[str] = []
    for path in cast(list[str], call.arguments["paths"]):
        if path.startswith(":") or _GLOB.search(path) or ".." in path.split("/"):
            return Deny(
                f"the commit path {path} is not a literal path (a glob, pathspec magic or ..)", "spec-integrity"
            )
        relative = path[len(paths.WORKTREE) :].lstrip("/") if _inside(path) else path
        named.append(posixpath.normpath(relative or "."))
    return named


def spec_integrity(call: Call, run: Run, view: View) -> Deny | None:
    """No agent writes under `.harness/` (sdlc_state's alone, D-39), nor a file frozen by a change whose plan is open,
    on any branch (owner 2026-12-22). A write is a write's or edit's path and a shell line's known targets (redirects,
    output options; a `cp` target is not known), each through its links; a commit is the files it records. Reads are
    not judged; a freeze record that cannot be read stops every write."""
    read: list[Mapping[str, str]] = []

    def frozen() -> Mapping[str, str]:
        if not read:
            read.append(view.state.frozen())
        return read[0]

    if call.tool == "commit":
        named = _commit_files(call, view)
        if isinstance(named, Deny):
            return named
        written = [f"{paths.WORKTREE}/{f}" for f in sorted(view.state.committed(named))]
        places = [posixpath.normpath(w) for w in written]  # git records a link itself, never through it
    elif call.tool in ("write", "edit"):
        places = [p for p in _places(view.state, cast(str, call.arguments["path"])) if _inside(p)]
    elif call.tool == "shell":
        places = [p for s in view.segments for w in s.writes for p in _places(view.state, w) if _inside(p)]
    else:
        return None
    for place in places:
        denial = _judge(place[len(paths.WORKTREE) + 1 :] if place != paths.WORKTREE else "", frozen)
        if denial is not None:
            return denial
    if places:
        frozen()  # an unreadable freeze record stops every write
    return None


def _text(call: Call, name: str) -> str:
    value = call.arguments.get(name)
    if not isinstance(value, str):
        raise ValueError(f"{call.tool} needs a string {name}")  # an adapter that names it otherwise skips no scan
    return value


def _scanned(call: Call, view: View) -> Iterable[tuple[str, str]]:
    """What deny-secrets reads, with where it would go: what a write or edit puts in, a commit's message and the files
    it records, a web call's URL or query (SDD §9.3)."""
    if call.tool in ("write", "edit"):  # Strands' vended tools: write's content, edit's new_str
        yield cast(str, call.arguments["path"]), _text(call, "content" if call.tool == "write" else "new_str")
    elif call.tool == "commit":
        if "message" in call.arguments:
            yield "the commit message", _text(call, "message")
        named = _commit_files(call, view)
        if not isinstance(named, Deny):  # spec-integrity, before it, denied the path
            yield from view.state.committed(named).items()
    elif call.tool == "web_fetch":
        for reading in decoded_urls(_text(call, "url")) or ():  # web-destination, before it, denies one past the bound
            yield "the URL", reading
    elif call.tool == "web_search":
        yield "the query", _text(call, "query")


# web-destination (SDD §9.6, M01 S-16; owner 2026-12-23): a web call names a public host by name. The egress proxy's
# web route refuses private destinations by the address it resolves, which covers DNS answers the worker never sees;
# the worker's web_fetch asks this rule again at each redirect hop.
MAX_URL = 2048
INTERNAL_NAMES = frozenset(
    {"localhost", "worker", "gateway", "key-broker", "egress-proxy", "proxy", "metadata.google.internal"}
)
INTERNAL_SUFFIXES = (".internal", ".local", ".localhost", ".svc", ".cluster.local", ".lan")
# A canonical ASCII DNS name: letter-digit-hyphen labels and a top-level label that starts with a letter, so no
# look-alike dot, escape, space or other character reaches the fetcher, and no IP spelling is a name. An IDN is sent
# in its xn-- form (security review, 2026-12-23).
_DNS_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _ip_spelling(host: str) -> bool:
    """Whether a host is any spelling of an IP address (`127.1`, `0x7f.1`, `2130706433`, any IPv6)."""
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        try:
            socket.inet_aton(host)  # the forms the C resolver accepts
        except OSError:
            return False
    return True


def web_refusal(url: str) -> str | None:
    """Why a web call may not fetch `url`, or None for a public http(s) name."""
    if len(url) > MAX_URL:
        return f"the URL is longer than {MAX_URL} characters"
    if not printable_url(url):
        return "the URL holds a space, a control or a non-ASCII character; percent-encode it"
    if decoded_urls(url) is None:
        return "the URL is percent-encoded more than three times over"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        named = bool(parts.username or parts.password)
    except ValueError:
        return "the URL cannot be read"
    if parts.scheme not in ("http", "https") or not host:
        return "only an http(s) URL with a host"
    if named:
        return "credentials in the URL"
    if host in INTERNAL_NAMES or host.endswith(INTERNAL_SUFFIXES) or "." not in host:
        return f"{host} is an internal destination"
    if _ip_spelling(host):
        return f"{host} is an IP address; public pages are fetched by name"
    if len(host) > 253 or not _DNS_NAME.fullmatch(host):
        return "the host is not a canonical ASCII DNS name"
    return None


def web_destination(call: Call, run: Run, view: View) -> Deny | None:
    if call.tool != "web_fetch":
        return None
    refusal = web_refusal(_text(call, "url"))
    return None if refusal is None else Deny(refusal, "web-destination")


def deny_secrets(call: Call, run: Run, view: View) -> Deny | None:
    """No secret shape (`secret_shapes`) in what a call writes or sends; the reason names the kind, never the match."""
    for where, text in _scanned(call, view):
        kind = secret_shapes.find(text)
        if kind is not None:
            reason = (
                f"{where} would contain what looks like {kind}: keep secrets out of the repo "
                "(use .env.example placeholders and a secret store)"
            )
            return Deny(reason, "deny-secrets")
    return None


def deny_default_branch(call: Call, run: Run, view: View) -> Deny | None:
    """No commit or push on a protected or state branch; only the running node's own agent commits or pushes, and only
    on its node's branch: its node branch, or in a one-branch plan the change branch (SDD §9.3, D-82; owner
    2026-12-22). A push names at most its own branch."""
    if call.tool not in ("commit", "push"):
        return None
    verb, head = call.tool, view.state.branch()
    if head is None:
        return Deny(f"HEAD is detached: no {verb} without the node's branch checked out", "deny-default-branch")
    branches = view.state.branches()
    if head in branches.state or any(fnmatchcase(head, pattern) for pattern in branches.protected):
        return Deny(f"no {verb} on {head}: it is a protected or state branch", "deny-default-branch")
    if call.tool == "push" and "branch" in call.arguments and _text(call, "branch") != head:
        return Deny(f"a push names only its own branch, {head}", "deny-default-branch")
    if not run.node_id:
        return Deny(f"only a node's own agent may {verb}; change state goes through sdlc_state", "deny-default-branch")
    node = view.state.node(run.node_id)
    if node is None:
        return Deny(f"{run.node_id} is not in the plan", "deny-default-branch")
    if node.agent not in (run.agent, run.agent.rsplit("/", 1)[-1]):  # plan.json names the agent bare (sdlc_state)
        return Deny(f"{run.node_id} is {node.agent}'s node, not {run.agent}'s", "deny-default-branch")
    if not node.live or not (node.status == "running" or node.draft):
        return Deny(f"{run.node_id} is not running with a live lease ({node.status})", "deny-default-branch")
    if head != node.branch:
        return Deny(f"a writer may {verb} only on its node branch, {node.branch}, not {head}", "deny-default-branch")
    return None


# GitHub MCP tools matched by name on any server, so a later grant cannot open them (sdlc-harness 21adf8c, re-confirmed
# there in M15). Their shell forms (`gh pr review`, `gh pr merge`, `gh api`) meet forbid/shell/gh first.
_REVIEW_TOOLS = frozenset(
    {
        "pull_request_review_write",
        "create_pending_pull_request_review",
        "submit_pending_pull_request_review",
        "create_and_submit_pull_request_review",
        "delete_pending_pull_request_review",
        "create_pull_request_review",
    }
)
_MERGE_TOOLS = frozenset(
    {
        "merge_pull_request",
        "create_or_update_file",
        "delete_file",
        "push_files",
        "create_branch",
        "create_repository_ruleset",
    }
)


def _mcp_tool(call: Call) -> str | None:
    """An MCP call's tool name, whatever its server: `mcp:<server>:<tool>`."""
    return call.tool.rsplit(":", 1)[-1] if call.tool.startswith("mcp:") else None


def deny_agent_approval(call: Call, run: Run, view: View) -> Deny | None:
    """No agent writes a pull-request review: approvals stay people's own GitHub reviews (SDD §9.3; D-05, ADR-0004)."""
    tool = _mcp_tool(call)
    if tool in _REVIEW_TOOLS:
        return Deny(f"{tool} writes a pull-request review: approvals stay people's own reviews", "deny-agent-approval")
    return None


def deny_direct_merge(call: Call, run: Run, view: View) -> Deny | None:
    """No merge, file or branch write, or ruleset outside merge_request, which verifies the gates (SDD §9.3)."""
    tool = _mcp_tool(call)
    if tool in _MERGE_TOOLS:
        reason = (
            f"{tool} merges, writes to a branch or sets its rules: merge with merge_request, which verifies the gates"
        )
        return Deny(reason, "deny-direct-merge")
    return None


# The tool arguments that name a scope value, per dimension, matched at any depth (sdlc-harness SCOPE_KEYS): an issue
# key gives its project (`ACC-12` → ACC), an ARN anywhere gives its account. A value that cannot be mapped (a numeric
# Jira id) denies where the squad narrows that dimension. Not read (residuals; the identity's own permissions are the
# hard limit): free-text queries (JQL, CQL), ids that need a lookup, and accounts implied by credentials.
_SCOPE_KEYS: Mapping[str, frozenset[str]] = {
    "projects": frozenset({"projectKey", "projectIdOrKey", "projectKeys", "project"}),
    "confluenceSpaces": frozenset({"spaceKey", "spaceKeys", "spaceId"}),
    "repos": frozenset({"repo", "repository", "repositoryName"}),
    "accounts": frozenset({"accountId", "account_id", "AccountId", "awsAccountId", "account"}),
    "subscriptions": frozenset({"subscription", "subscriptionId", "subscription_id"}),
}
_ISSUE_KEYS = frozenset({"issueKey", "issueIdOrKey", "issueKeys"})
_ISSUE = re.compile(r"([A-Za-z][A-Za-z0-9_]*)-[0-9]+")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_ACCOUNT = re.compile(r"[0-9]{12}")
_ARN_ACCOUNT = re.compile(r"arn:aws[a-z-]*:[^:\s]*:[^:\s]*:([0-9]{12}):")
_MAX_DEPTH = 8


def _scope_values(dimension: str, value: object, key: str = "", depth: int = 0) -> Iterator[tuple[str, str | None]]:
    """(key, value) for each scope value the arguments name in `dimension`; the value is None when it cannot be mapped,
    as is everything past the depth bound."""
    scoped = key in _SCOPE_KEYS[dimension] or (dimension == "projects" and key in _ISSUE_KEYS)
    if depth > _MAX_DEPTH or (scoped and isinstance(value, Mapping)):
        yield key, None  # past the bound, or a mapping where a scope value goes (security review)
    elif isinstance(value, Mapping):
        for k, v in value.items():
            if dimension == "repos" and k in _SCOPE_KEYS["repos"]:
                yield str(k), _repository(value.get("owner"), v)  # judged with its owner (security review)
            else:
                yield from _scope_values(dimension, v, str(k), depth + 1)
    elif isinstance(value, list | tuple):
        for v in value:
            yield from _scope_values(dimension, v, key, depth + 1)
    elif isinstance(value, str | int) and not isinstance(value, bool):
        yield from _leaf(dimension, key, str(value))
    elif scoped:
        yield key, None  # a float, a bool or null where a scope value goes (critic F-6)


def _repository(owner: object, repo: object) -> str | None:
    """`owner/repo` as a GitHub call names it, by `owner` and `repo` or by `repo` alone as owner/repo; None when the
    owner is missing, is no string, or disagrees with the one `repo` gives."""
    if not isinstance(repo, str) or repo.count("/") > 1 or not isinstance(owner, str | None):
        return None
    given, _, name = repo.rpartition("/")
    if given and isinstance(owner, str) and owner.upper() != given.upper():
        return None
    owner = given or owner
    return f"{owner}/{name}" if isinstance(owner, str) and owner and name else None


def _leaf(dimension: str, key: str, text: str) -> Iterator[tuple[str, str | None]]:
    if dimension == "accounts":
        yield from (("ARN", m.group(1)) for m in _ARN_ACCOUNT.finditer(text))
    if dimension == "projects" and key in _ISSUE_KEYS:
        issue = _ISSUE.fullmatch(text)
        yield key, issue.group(1) if issue else None
    elif key in _SCOPE_KEYS[dimension]:
        if dimension == "accounts":
            yield key, text if _ACCOUNT.fullmatch(text) else None
        elif dimension in ("projects", "confluenceSpaces"):
            yield key, text if _KEY.fullmatch(text) else None
        else:
            yield key, text or None


def mcp_allowlist(call: Call, run: Run, view: View) -> Deny | None:
    """An MCP call's scope values stay within the run's squad's mcpScope (SDD §9.3, REQ-MCP-002); Cedar grants the
    tools. A server with no scope dimensions is never narrowed, and its calls never read the squad."""
    if not call.tool.startswith("mcp:"):
        return None
    server = call.tool.split(":")[1]
    dimensions = view.scopes.get(server, ())
    if not dimensions:
        return None
    narrowed = view.state.scope().get(server) or {}
    for dimension in dimensions:
        if dimension not in narrowed:
            continue
        fold = dimension != "accounts"
        allowed = {v.upper() if fold else v for v in narrowed[dimension]}
        for key, value in _scope_values(dimension, dict(call.arguments)):
            if value is None or (value.upper() if fold else value) not in allowed:
                named = "a value the policy cannot map" if value is None else f"{key} {value}"
                listed = ", ".join(sorted(allowed)) or "none"
                return Deny(f"{server}: {named} is outside the squad's {dimension} scope ({listed})", "mcp-allowlist")
    return None


# At the budget (owner 2026-12-22): reads, the Strands context tools, and the typed sdlc state tools, so the agent can
# record where it stopped; the shell only for these reads.
_AT_BUDGET = frozenset({"read", "retrieve_context", "search_memory", "evidence_attach"})
_STATE_PREFIXES = ("record_", "plan_")
_SHELL_READS = frozenset({"grep", "find", "ls"})
_GIT_READS = frozenset({"status", "diff", "log", "show"})


def _reads_only(view: View) -> bool:
    return bool(view.segments) and all(
        not segment.writes
        and (
            segment.words[0] in _SHELL_READS
            or (segment.words[0] == "git" and len(segment.words) > 1 and segment.words[1] in _GIT_READS)
        )
        for segment in view.segments
    )


def _read_or_state_tool(call: Call) -> bool:
    return call.tool in _AT_BUDGET or call.tool.startswith(_STATE_PREFIXES)


def cost_guard(call: Call, run: Run, view: View) -> Deny | None:
    """At the run or plan budget, only read and state tools (SDD §6.7). With nothing recorded, nothing denies."""
    if _read_or_state_tool(call):
        return None
    spent = [s for s in view.state.spend() if s.budget is not None and s.spent >= s.budget]
    if not spent or (call.tool == "shell" and _reads_only(view)):
        return None
    first = spent[0]
    reason = (
        f"the {first.what} is at its budget (${first.spent:.2f} of ${first.budget:.2f}): only reads and state tools "
        "remain; record where you stopped and finish"
    )
    return Deny(reason, "cost-guard")


def limit_guard(call: Call, run: Run, view: View) -> Deny | None:
    """Past the run's turn or tool-call limit, only read and state tools, the same as at the budget (SDD §6.7, D-56):
    the one last model call records where the run stopped. A count at its limit is not past it."""
    if _read_or_state_tool(call):
        return None
    past = [limit for limit in view.state.limits() if limit.count > limit.limit]
    if not past or (call.tool == "shell" and _reads_only(view)):
        return None
    first = past[0]
    reason = (
        f"the run is past its {first.what} limit ({first.count} of {first.limit}): only reads and state tools remain; "
        "record where you stopped and finish"
    )
    return Deny(reason, "limit-guard")


_GATE_TOOLS = ("record_gate", "record_verdict")


def _granted(value: object, allowed: Iterable[object]) -> bool:
    """Equal and of the same type, so 1 is not True."""
    return any(type(value) is type(a) and value == a for a in allowed)


def typed_arguments(call: Call, run: Run, view: View) -> Deny | None:
    """A typed tool takes only the arguments its agent's definition grants (the manifest's narrowings: evidence_attach's
    kind, delivery_verify's build_only, rules_register's subcommand), and an agent records only the gates it produces;
    a person's verdict is the orchestrator's alone (REQ-POL-003; owner 2026-12-22)."""
    for argument, allowed in (view.agent.get("arguments") or {}).get(call.tool, {}).items():
        if not _granted(call.arguments.get(argument), allowed):
            listed = ", ".join(str(a) for a in allowed)
            return Deny(f"{run.agent} may call {call.tool} only with {argument} {listed}", "typed-arguments")
    if call.tool not in _GATE_TOOLS:
        return None
    gate, human = call.arguments.get("gate"), call.arguments.get("human", False)
    if not isinstance(gate, str) or not gate:
        return Deny(f"{call.tool} names no gate", "typed-arguments")
    if not isinstance(human, bool):
        return Deny(f"{call.tool}'s human is not true or false", "typed-arguments")
    if human:
        if view.agent.get("role") == "orchestrator":
            return None
        return Deny("only the orchestrator records a person's verdict, read from their review", "typed-arguments")
    gates = view.agent.get("gates") or []
    if gate not in gates:
        produced = ", ".join(gates) or "none"
        return Deny(
            f"{gate} is not one of {run.agent}'s gates ({produced}): an agent records only its own", "typed-arguments"
        )
    return None


RULES: tuple[Rule, ...] = (
    typed_arguments,
    cost_guard,
    limit_guard,
    mcp_allowlist,
    checkout_scope,
    deny_default_branch,
    deny_direct_merge,
    deny_agent_approval,
    spec_integrity,
    web_destination,
    deny_secrets,
)


# --- stop rules, after the turn (SDD §9.3) ---------------------------------------------------------------------------

_OPEN = frozenset({"running", "awaiting-gates", "failed"})  # dispatched, neither complete nor escalated (`blocked`)


def require_verdict(run: Run, view: View) -> Deny | None:
    """The orchestrator cannot finish with a dispatched node open, unless the plan is at its budget, where nothing can
    complete (cost-guard)."""
    if view.agent.get("role") != "orchestrator":
        return None
    at_budget = any(s.budget is not None and s.spent >= s.budget for s in view.state.spend())
    if at_budget or view.state.plan_status() == "paused-budget":
        return None
    open_nodes = [f"{node} ({status})" for node, status in sorted(view.state.statuses().items()) if status in _OPEN]
    if not open_nodes:
        return None
    reason = (
        f"{run.change_id or 'the change'} has dispatched nodes neither complete nor escalated: {', '.join(open_nodes)};"
        " complete them (node_complete), or report what holds them to a person, before finishing"
    )
    return Deny(reason, "require-verdict")


def verdict_written(run: Run, view: View) -> Deny | None:
    """A reviewer cannot finish in a change until a verdict of the change names its run."""
    if view.agent.get("role") != "reviewer" or not run.change_id or run.run_id in view.state.verdict_runs():
        return None
    reason = f"{run.agent} has not recorded its verdict for {run.change_id}: record it with record_verdict, then finish"
    return Deny(reason, "verdict-written")


def pushed(run: Run, view: View) -> Deny | None:
    """A run in a change cannot finish while its branch has commits origin lacks (critic M1, owner 2026-12-29): its
    workspace goes at its end, and they with it. A run outside a change (an eval's scratch node) never pushes."""
    if not run.change_id:
        return None
    ahead = view.state.unpushed()
    if not ahead:
        return None
    reason = f"{run.agent}'s branch has {ahead} commit(s) origin lacks: push them (push), then finish"
    return Deny(reason, "pushed")


STOP_RULES: tuple[StopRule, ...] = (require_verdict, verdict_written, pushed)
