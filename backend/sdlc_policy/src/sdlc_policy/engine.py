"""The policy engine (SDD §9.1, §9.2, §9.5; REQ-POL-001, -002, -006, -007; ADR-0005). Strands-free.

`decide(call, run)` runs the steps in order and writes exactly one decision record per call:

1. **Fail closed.** No bundle, a bundle that does not load, an unknown agent, arguments it cannot read, a shell line
   it cannot read: deny.
2. **Cedar.** One request per command of a shell line, each carrying every context key (a `forbid` that reads a
   missing key is skipped silently, M01 S-07); the bundle and schema are parsed once, the principal once per run.
   A Cedar error denies, even when a permit matched.
3. **Stateful rules** (SDD §9.3; 5b adds them), only for calls Cedar allowed: a rule's deny is final.

Any exception denies; so does a decision over its time budget (50 ms; 2 s for a commit or push, which read git; owner
2026-12-22) and a sink that cannot take the record. Step 4 (a person, or the smart profile's classifier) is 5c.
"""

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast
from urllib.parse import urlsplit

import cedarpy

from sdlc_policy import paths, secret_shapes, shell
from sdlc_policy.audit import DecisionRecord, Sink
from sdlc_policy.compile import Bundle
from sdlc_policy.state import NO_STATE, State

BUDGET_SECONDS = 0.050
GIT_BUDGET_SECONDS = 2.0  # a decision that reads the worktree's git (owner 2026-12-22)
GIT_TOOLS = frozenset({"commit", "push"})
CONTEXT_KEYS = ("command", "paths", "pathRoots", "pathAncestors", "pathSegments", "branch", "risk", "destination")
Step = Literal["fail-closed", "cedar", "rules"]
_PATH_ARGUMENT = ("read", "write", "edit")  # the built-in file tools take one absolute `path`
_SEPARATORS = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Run:
    """The run a call belongs to: its id, agent (`<plugin>/<agent>`), squad, profile and branch, and the change and
    node `init_agent` bound it to (SDD §9.1; empty for a run outside a change)."""

    run_id: str
    agent: str
    squad: str
    profile: str
    branch: str
    trace_id: str = ""
    change_id: str = ""
    node_id: str = ""


@dataclass(frozen=True)
class Call:
    """A tool call: the tool's name (`mcp:<server>:<tool>` for MCP) and its arguments."""

    tool: str
    arguments: Mapping[str, object]
    span_id: str = ""


@dataclass(frozen=True)
class Allow:
    pass


@dataclass(frozen=True)
class Deny:
    reason: str
    rule: str


@dataclass(frozen=True)
class Finish:
    """After the turn: the run may finish."""


@dataclass(frozen=True)
class Resume:
    """After the turn: a stop rule holds the finish; the plugin re-prompts with the reason (SDD §9.1)."""

    reason: str
    rule: str


@dataclass(frozen=True)
class Block:
    """After the turn: the hold outlasted its bound, or the finish could not be judged; the run ends `blocked`."""

    reason: str
    rule: str


RESUME_BOUND = 2  # SDD §9.1: resumes before a held finish ends the run blocked


@dataclass(frozen=True)
class View:
    """A call as the engine read it, for the rules: its shell commands (split once), every path it names, normalised
    against the worktree, and the run's state."""

    segments: tuple[shell.Segment, ...]
    paths: frozenset[str]
    state: State
    scopes: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # each scoped MCP server's dimensions
    agent: Mapping[str, Any] = field(default_factory=dict)  # the calling agent's manifest entry


Rule = Callable[[Call, Run, View], Deny | None]
StopRule = Callable[[Run, View], Deny | None]  # a Deny holds the finish


class _ArgumentError(ValueError):
    """Arguments the engine cannot turn into a request."""


def _string(call: Call, name: str) -> str:
    value = call.arguments.get(name)
    if not isinstance(value, str):
        raise _ArgumentError(f"{call.tool} needs a string {name}")
    return value


def _context(run: Run, command: str, path_words: Sequence[str], risk: str, destination: str) -> dict[str, object]:
    found = paths.facts(path_words)
    return {
        "command": command,
        "paths": sorted(found.paths),
        "pathRoots": sorted(found.roots),
        "pathAncestors": sorted(found.ancestors),
        "pathSegments": sorted(found.segments),
        "branch": run.branch,
        "risk": risk,
        "destination": destination,
    }


def contexts_for(
    call: Call, run: Run, risk: Mapping[str, str], segments: Sequence[shell.Segment] | None = None
) -> list[dict[str, object]]:
    """The Cedar contexts of a call: one per command of a shell line (its `segments`, split here when not given), one
    for any other tool, each with every key. Raises `shell.UnreadableError` for a shell line it cannot read and
    `_ArgumentError` for arguments it cannot read."""
    if call.tool == "shell":
        if segments is None:
            segments = shell.split(_string(call, "command"))
        return [_context(run, " ".join(s.words), s.paths, "", "") for s in segments]
    path_words: list[str] = []
    destination = ""
    if call.tool in _PATH_ARGUMENT:
        path_words = [_string(call, "path")]
    elif call.tool == "commit":
        named = call.arguments.get("paths", [])
        if not isinstance(named, list) or not all(isinstance(p, str) for p in named):
            raise _ArgumentError("commit needs a list of string paths")
        path_words = named
    elif call.tool == "web_fetch":
        destination = urlsplit(_string(call, "url")).hostname or ""
    return [_context(run, "", path_words, risk.get(call.tool, ""), destination)]


def _policy_ids(result: cedarpy.AuthzResult) -> list[str]:
    """The `@id`s of the policies that decided: the permits behind an allow, the forbids behind a deny (none for a
    default deny), sorted."""
    annotations = result.diagnostics.id_annotations_by_reason
    return sorted(annotations.get(reason, reason) for reason in result.diagnostics.reasons)


def _verdict(result: cedarpy.AuthzResult, subject: str, agent: str) -> Deny | None:
    """What one Cedar answer means: None when the request is allowed, else the deny, with rule "fail-closed" when
    Cedar reported an error, the forbid ids, or "default-deny" when nothing granted the request."""
    if result.diagnostics.errors:  # before `allowed`: an erroring forbid is skipped while a permit matches (M01 S-07)
        return Deny("policy error: " + "; ".join(result.diagnostics.errors), "fail-closed")
    if result.allowed:
        return None
    forbids = _policy_ids(result)
    if forbids:
        return Deny(f"{subject} is forbidden ({', '.join(forbids)})", ", ".join(forbids))
    return Deny(f"{agent} has no grant for {subject}", "default-deny")


def _subject(call: Call, context: Mapping[str, object]) -> str:
    return f"shell `{context['command']}`" if call.tool == "shell" else call.tool


@dataclass(frozen=True)
class _Loaded:
    bundle_hash: str
    policies: cedarpy.PolicySet
    schema: cedarpy.Schema
    agents: Mapping[str, Mapping[str, Any]]
    risk: Mapping[str, str]
    scopes: Mapping[str, tuple[str, ...]]


class PolicyEngine:
    """Decides tool calls with one bundle; parsed once, the principal once per run."""

    def __init__(
        self,
        bundle: Bundle | None,
        *,
        sink: Sink,
        rules: Sequence[Rule] = (),
        stop_rules: Sequence[StopRule] = (),
        resume_bound: int = RESUME_BOUND,
        state: Callable[[Run], State] | None = None,
        budget: float = BUDGET_SECONDS,
        git_budget: float = GIT_BUDGET_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sink, self._rules, self._budget, self._clock = sink, tuple(rules), budget, clock
        self._stop_rules, self._resume_bound, self._git_budget = tuple(stop_rules), resume_bound, git_budget
        self._state = state  # the runtime's per-run reader of what the rules read (SDD §9.3)
        self._loaded: _Loaded | None = None
        self._error = "no policy bundle"
        self._entities: dict[Run, cedarpy.Entities] = {}
        if bundle is not None:
            try:
                manifest = json.loads(bundle.manifest)
                self._loaded = _Loaded(
                    bundle.hash,
                    cedarpy.PolicySet.from_str(bundle.policies),
                    cedarpy.Schema.from_json_str(bundle.schema),
                    manifest["agents"],
                    manifest["risk"],
                    {server: tuple(dims) for server, dims in manifest["scopes"].items()},
                )
            except Exception as error:  # fail closed: every call denies
                self._error = f"the policy bundle does not load: {type(error).__name__}: {error}"

    def after_turn(self, run: Run, resumes: int) -> Finish | Resume | Block:
        """Whether the run may finish after its turn, given how often a hold has already resumed it: a stop rule's hold
        resumes it up to the bound, then blocks; a finish that cannot be judged blocks (fail closed)."""
        try:
            loaded = self._loaded
            if loaded is None:
                return Block(self._error, "fail-closed")
            agent = loaded.agents.get(run.agent)
            if agent is None:
                return Block(f"{run.agent} is not a harness agent", "fail-closed")
            state = NO_STATE if self._state is None else self._state(run)
            view = View((), frozenset(), state, loaded.scopes, agent)
            for rule in self._stop_rules:
                hold = rule(run, view)
                if hold is not None:
                    if resumes < self._resume_bound:
                        return Resume(hold.reason, hold.rule)
                    return Block(f"{hold.reason} (still held after {resumes} resumes)", hold.rule)
            return Finish()
        except Exception as error:
            return Block(f"the finish could not be judged: {type(error).__name__}: {error}", "fail-closed")

    def decide(self, call: Call, run: Run) -> Allow | Deny:
        start = self._clock()
        try:
            decision, step, grants = self._decide(call, run)
        except Exception as error:  # fail closed (REQ-POL-006)
            decision, step, grants = (
                Deny(f"policy error: {type(error).__name__}: {error}", "fail-closed"),
                "fail-closed",
                "",
            )
        elapsed = self._clock() - start
        limit = self._git_budget if call.tool in GIT_TOOLS else self._budget
        if isinstance(decision, Allow) and elapsed > limit:
            took, budget = round(elapsed * 1000), round(limit * 1000)
            decision, step = (
                Deny(f"the decision took {took} ms, over its {budget} ms budget", "fail-closed"),
                "fail-closed",
            )
        try:
            self._sink.write(self._record(call, run, decision, step, grants))
        except Exception as error:  # an unaudited allow is not an allow (REQ-POL-007)
            return Deny(f"the decision could not be audited: {type(error).__name__}: {error}", "fail-closed")
        return decision

    def decide_memory_write(self, entry: str, run: Run) -> Allow | Deny:
        """A long-term memory entry the harness's extractor would store for `run`'s agent (SDD §8: there is no write
        tool, so our store asks here). Only deny-secrets judges it; a deny drops the entry. Its record keeps the
        entry's SHA-256, never its content, so each entry traces to the run that wrote it."""
        decision: Allow | Deny
        step: Step = "rules"
        if self._loaded is None:
            decision, step = Deny(self._error, "fail-closed"), "fail-closed"
        elif run.agent not in self._loaded.agents:
            decision, step = Deny(f"unknown agent {run.agent}", "fail-closed"), "fail-closed"
        else:
            kind = secret_shapes.find(entry)
            decision = Allow() if kind is None else Deny(f"the memory entry looks like it holds {kind}", "deny-secrets")
        record = DecisionRecord(
            run_id=run.run_id,
            agent=run.agent,
            tool="memory_write",
            decision="deny" if isinstance(decision, Deny) else "allow",
            step=step,
            rule=decision.rule if isinstance(decision, Deny) else "",
            arguments_sha256=hashlib.sha256(entry.encode("utf-8")).hexdigest(),
            bundle_hash=self._loaded.bundle_hash if self._loaded else "",
            trace_id=run.trace_id,
            span_id="",
        )
        try:
            self._sink.write(record)
        except Exception as error:  # an unaudited write is not stored (REQ-POL-007)
            return Deny(f"the decision could not be audited: {type(error).__name__}: {error}", "fail-closed")
        return decision

    def _decide(self, call: Call, run: Run) -> tuple[Allow | Deny, Step, str]:
        """The decision, the step that made it and, for an allow, the grants behind it (for the record only)."""
        loaded = self._loaded
        if loaded is None:
            return Deny(self._error, "fail-closed"), "fail-closed", ""
        if run.agent not in loaded.agents:
            return Deny(f"unknown agent {run.agent}", "fail-closed"), "fail-closed", ""
        try:
            segments = tuple(shell.split(_string(call, "command"))) if call.tool == "shell" else ()
            contexts = contexts_for(call, run, loaded.risk, segments)
        except shell.UnreadableError as error:
            return Deny(f"the shell line cannot be read: it holds {error}", "shell-unreadable"), "fail-closed", ""
        except (_ArgumentError, paths.PathTooLongError) as error:
            return Deny(str(error), "fail-closed"), "fail-closed", ""
        if call.tool == "shell" and loaded.agents[run.agent]["readOnly"]:  # owner 2026-12-22
            written = [w for s in segments for w in s.writes]
            if written:
                reason = f"{run.agent} is read-only and the shell line writes {', '.join(written)}"
                return Deny(reason, "read-only-shell-write"), "fail-closed", ""
        principal = {"type": "Agent", "id": run.agent}
        entities = self._entities_for(run, loaded)
        grants: set[str] = set()
        for context in contexts:
            request = {
                "principal": principal,
                "action": {"type": "Action", "id": call.tool},
                "resource": {"type": "Resource", "id": "call"},
                "context": context,
            }
            result = cedarpy.is_authorized(request, loaded.policies, entities, schema=loaded.schema)
            denial = _verdict(result, _subject(call, context), run.agent)
            if denial is not None:
                return denial, "fail-closed" if denial.rule == "fail-closed" else "cedar", ""
            if call.tool == "shell":
                denial = self._glued_forbid(request, context, loaded, entities)
                if denial is not None:
                    return denial, "fail-closed" if denial.rule == "fail-closed" else "cedar", ""
            grants.update(_policy_ids(result))
        if not self._rules:
            return Allow(), "cedar", ", ".join(sorted(grants))
        named = frozenset(p for context in contexts for p in cast(list[str], context["paths"]))
        state = NO_STATE if self._state is None else self._state(run)
        view = View(segments, named, state, loaded.scopes, loaded.agents[run.agent])
        for rule in self._rules:
            denial = rule(call, run, view)
            if denial is not None:
                return denial, "rules", ""
        return Allow(), "cedar", ", ".join(sorted(grants))

    def _glued_forbid(
        self, request: Mapping[str, object], context: Mapping[str, object], loaded: _Loaded, entities: cedarpy.Entities
    ) -> Deny | None:
        """The command once more with every separator a shell or program may split on made a space
        (`--call='x;git push'` → `call x git push`), and in lower case: only a forbid counts, so this can deny, never
        allow."""
        command = str(context["command"])
        spaced = _SEPARATORS.sub(" ", command).strip().lower()
        if spaced == command:
            return None
        again = {**request, "context": {**context, "command": spaced}}
        result = cedarpy.is_authorized(again, loaded.policies, entities, schema=loaded.schema)
        if result.diagnostics.errors:
            return Deny("policy error: " + "; ".join(result.diagnostics.errors), "fail-closed")
        forbids = [] if result.allowed else _policy_ids(result)
        if forbids:
            return Deny(f"shell `{command}` is forbidden ({', '.join(forbids)})", ", ".join(forbids))
        return None

    def _entities_for(self, run: Run, loaded: _Loaded) -> cedarpy.Entities:
        entities = self._entities.get(run)
        if entities is None:
            agent = loaded.agents[run.agent]
            attrs = {"squad": run.squad, "role": agent["role"], "profile": run.profile, "readOnly": agent["readOnly"]}
            document = [{"uid": {"type": "Agent", "id": run.agent}, "attrs": attrs, "parents": []}]
            entities = cedarpy.Entities.from_json_str(json.dumps(document), schema=loaded.schema)
            self._entities[run] = entities
        return entities

    def _record(self, call: Call, run: Run, decision: Allow | Deny, step: Step, grants: str) -> DecisionRecord:
        """Hashes and pointers, never content (SDD §9.5): the deny's reason, which quotes the call, stays out."""
        arguments = json.dumps(call.arguments, sort_keys=True, separators=(",", ":"), default=repr)
        denied = isinstance(decision, Deny)
        return DecisionRecord(
            run_id=run.run_id,
            agent=run.agent,
            tool=call.tool,
            decision="deny" if denied else "allow",
            step=step,
            rule=decision.rule if isinstance(decision, Deny) else grants,
            arguments_sha256=hashlib.sha256(arguments.encode("utf-8")).hexdigest(),
            bundle_hash=self._loaded.bundle_hash if self._loaded else "",
            trace_id=run.trace_id,
            span_id=call.span_id,
        )
