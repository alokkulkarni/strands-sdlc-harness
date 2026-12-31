"""The eval runner (REQ-QA-003; D-73, owner 2026-12-28): each case's runs on the eval host, graded, judged and capped.

A carried case ran in a Claude Code session that delegated to the agent it names; here the eval host
(`sdlc-core/eval-host`) plays that session, built on a node's path (`node_agent`): the contract and its prompt, every
skill, read-only, the case's turn limit. Its delegates are the other agents, each built only when the host names it,
as its own principal on its own route with its own limits, under the run's ID. A run is outside any change: no plan,
no typed tool, a scratch folder of its own (memory, sessions, audit chain) and the workspace the caller prepares. Its
engine is a node run's (`Wired`: the stateful rules and stop rules); each agent of the run has its own, reading its
own counts, and all of them decide onto the run's one chain.

Every model call (the host's, each delegate's, the memory extractor's and the judge's) is priced on one tally across
the whole command. The call that reaches the cap stops the turn where it is (`cancel`, which reaches a working
delegate too); the run is recorded as stopped, no later run starts, and the report is partial (exit 2, carried from
`tools/evals/run.sh`). `tool_used` graders read the host's calls and its delegates', `regex` graders the final
message, `llm` graders the judge (`harness/economy`). A pin (`--pin`) runs every alias, or one named alias, on one
model through the gateway (D-28/D-29), at each alias's own max_tokens.

Results go in `aggregate-result.json` (REQ-QA-003) with the model, the Strands version and whether the models were
fake; only a real run's results are kept results, the baseline of the regression rule.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import re
import shlex
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from sdlc_core.definitions import LoadedAgent, LoadedSkill, load_agents, load_contract, load_skills
from sdlc_core.evals import (
    Case,
    CaseResult,
    Grader,
    GraderResult,
    Kept,
    Node,
    RunResult,
    Stack,
    exit_code,
    grade_regex,
    grade_tool_used,
    grade_verify,
    judge_case,
    load_suite,
    runs_for,
)
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model as Register
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_policy.engine import PolicyEngine, Run
from sdlc_runtime.build import EXTRACTOR, STRANDS_VERSION, Built, NodeAgent, build
from sdlc_runtime.gateway import GatewayModel
from sdlc_runtime.judge import JUDGE, judge
from sdlc_runtime.plugin import Limits
from sdlc_runtime.routes import chains, max_tokens_for, prices, route_for, routed
from sdlc_runtime.tally import PricedTally, Tallied, Tally
from sdlc_runtime.turn import Turn, cancel, run_turn
from sdlc_runtime.typed import as_strands_tool
from sdlc_runtime.wiring import Readers, wire
from sdlc_state.audit import RunChain
from sdlc_state.errors import UsageError
from sdlc_state.hook_records import HookRecords
from sdlc_state.sessions import ulid
from sdlc_tools import Context, typed_tools_for

from sdlc_worker.compose import Decided, Definitions, Gateway, node_agent
from sdlc_worker.container import Docker, DockerCli
from sdlc_worker.local import LocalConfig, head
from sdlc_worker.operations import NoOperations
from sdlc_worker.run import Prepared, Workspace
from sdlc_worker.workspace import DockerWorkspace, Remote

HOST = "sdlc-core/eval-host"
SQUAD, PROFILE = "evals", "lite"  # an eval run's identity: no squad of the platform's, the profile with no regulation
CAPPED = "stopped at the cost cap"
RESULTS = "aggregate-result.json"

Models = Callable[[str, str, int], Any]  # who asks (an agent's id, or "judge"), the gateway name, max_tokens
Workspaces = Callable[[Case, Path], Workspace]  # a run's workspace, from its case and its folder
BASE = "main"  # the branch an eval workspace is prepared on


class Wiring(Protocol):
    """A run principal's engine and the binder of its policy plugin (`Wired`)."""

    engine: PolicyEngine

    def bind(self, plugin: Any) -> None: ...


@dataclass(frozen=True)
class Harness:
    """What every eval run is built from: the definitions, the commit they were read at, the gateway and the bundle."""

    agents: Sequence[LoadedAgent]
    skills: Sequence[LoadedSkill]
    contract: str
    commit: str
    gateway: Gateway
    bundle: Bundle


@dataclass(frozen=True)
class Pins:
    """`--pin <pin>` for every alias, `--pin <alias>=<pin>` for one (the extractor's and the judge's included)."""

    every: str | None = None
    by_alias: Mapping[str, str] = field(default_factory=dict)
    anthropic_only: bool = False  # every model call reaches the Anthropic API (D-29), none a route's chain

    @classmethod
    def parse(cls, values: Sequence[str], rules: Mapping[str, Any], register: Register) -> Pins:
        anthropic = rules["anthropic"]["pins"]
        known = {**rules["pins"], **anthropic}
        aliases = {*register.aliases, EXTRACTOR, JUDGE}
        every: str | None = None
        by_alias: dict[str, str] = {}
        for value in values:
            alias, _, pin = value.rpartition("=")
            if pin not in known:
                raise ValueError(f"the router's rules hold no pin {pin}")
            if not alias:
                if every is not None:
                    raise ValueError("--pin takes one pin for every alias: name the alias of another (<alias>=<pin>)")
                every = pin
            elif alias not in aliases:
                raise ValueError(
                    f"{alias} is no alias of the model register, nor the extractor's ({EXTRACTOR}) or the judge's "
                    f"({JUDGE})"
                )
            elif alias in by_alias:
                raise ValueError(f"{alias} is pinned twice")
            else:
                by_alias[alias] = pin
        only = every in anthropic and all(pin in anthropic for pin in by_alias.values())
        return cls(every, by_alias, only)

    def for_alias(self, alias: str) -> str | None:
        return self.by_alias.get(alias, self.every)


class Capped:
    """The command's tally, which stops the turn in progress once it reaches the cap."""

    def __init__(self, tally: PricedTally, cap: float) -> None:
        self.tally, self.cap, self.hit = tally, cap, False
        self.stop: Callable[[], None] = lambda: None
        self._lock = threading.Lock()

    def add(self, run: Run, alias: str, usage: Mapping[str, int], served: Any = None, *, side: bool = False) -> None:
        self.tally.add(run, alias, usage, served, side=side)
        with self._lock:
            reached = not self.hit and self.reached()
            self.hit = self.hit or reached
        if reached:
            self.stop()

    def reached(self) -> bool:
        return self.tally.total() >= self.cap


def compose_host(
    case: Case,
    harness: Harness,
    *,
    run_id: str,
    folder: Path,
    sandbox: Any,
    key: str,
    tally: Tally | None,
    wired: Callable[[Run], Wiring],
    pins: Pins,
    models: Models | None = None,
    scratch: Scratch | None = None,
) -> NodeAgent:
    """The eval host for one run of `case`, its delegates every other agent, made when the host names one. `wired`
    gives each the engine it decides on, bound to its own policy plugin when built (its own counts). On a `scratch`
    change, its node's agent runs as the node (on its branch) with the typed tools `scratch.tools` makes."""
    gateway, sessions = harness.gateway, itertools.count(1)

    def agent(loaded: LoadedAgent, limits: Limits | None = None, **more: Any) -> NodeAgent:
        agent_id = f"{loaded.plugin}/{loaded.id}"
        alias = str(loaded.definition["model"])
        choice = route_for(alias, gateway.register, spent=0.0, budget=None, pin=pins.for_alias(alias))
        defined = loaded.definition["limits"]
        node = scratch is not None and scratch.node.agent == agent_id
        if scratch is not None and node:
            run = Run(run_id, agent_id, SQUAD, PROFILE, scratch.branch, node_id=scratch.node.id)
        else:
            run = Run(run_id, agent_id, SQUAD, PROFILE, f"evals/{case.name}")
        wiring = wired(run)
        if scratch is not None and node:
            more["tools"] = lambda _on_gateway: scratch.tools(run, wiring)
        return node_agent(
            Definitions(loaded, harness.skills, harness.commit, harness.contract),
            gateway,
            routed(choice, gateway.rules, gateway.register),
            run=run,
            engine=wiring.engine,
            bind=wiring.bind,
            sandbox=sandbox,
            key=key,
            volume=folder / "volume",
            memory_root=folder / "memory",
            repository=f"evals/{case.name}",
            limits=limits or Limits(defined["maxTurns"], defined["maxToolCalls"]),
            tally=tally,
            models=None if models is None else lambda name, tokens: models(agent_id, name, tokens),
            extractor=pins.for_alias(EXTRACTOR) or EXTRACTOR,
            **more,
        )

    def delegate(loaded: LoadedAgent) -> Callable[[], NodeAgent]:
        return lambda: agent(loaded, session_id=f"{run_id}-{next(sessions)}")

    host = next(a for a in harness.agents if f"{a.plugin}/{a.id}" == HOST)
    others = {f"{a.plugin}:{a.id}": delegate(a) for a in harness.agents if a is not host}
    return agent(host, Limits(case.max_turns, host.definition["limits"]["maxToolCalls"]), delegates=others)


@dataclass(frozen=True)
class Scratch:
    """A stack case's scratch change (owner 2026-12-28): its node, the node branch the run is prepared on, and the
    node's agent's typed tools for a run and its wiring."""

    node: Node
    branch: str
    tools: Callable[[Run, Wiring], list[Any]]


SCRATCH_CHANGE = "CHG-EVAL"  # the scratch change's ID, for the node's records on the eval's own volume
LEASE_MARGIN = timedelta(minutes=15)  # nothing heartbeats in an eval: the lease outlives the case's timeout


def scratch_plan(scratch: Scratch, run_id: str, case: Case, now: datetime) -> dict[str, Any]:
    """The plan the policy reads on a scratch change: the node running under a lease the eval run holds, on its
    branch, the base `main`. The runner's own, never written under `.harness/`."""
    until = now + timedelta(seconds=case.timeout_seconds) + LEASE_MARGIN
    node = {
        "id": scratch.node.id,
        "agent": scratch.node.agent.rsplit("/", 1)[-1],  # plan.json names the agent bare
        "status": "running",
        "branch": scratch.branch,
        "claim": {"runId": run_id, "leaseUntil": until.isoformat()},
    }
    return {"baseBranch": BASE, "branch": scratch.branch, "nodes": [node]}


@dataclass(frozen=True)
class Report:
    results: tuple[CaseResult, ...]
    models: Mapping[str, str]  # each case's host model: its route, or its pin
    partial: bool
    spent_usd: float
    cap: float

    @property
    def exit_code(self) -> int:
        return exit_code(self.results, partial=self.partial)


def run_evals(
    harness: Harness,
    cases: Sequence[Case],
    *,
    cap: float,
    scratch: Path,
    workspace: Workspaces,
    key: str,
    runs: int | None = None,
    pins: Pins | None = None,
    models: Models | None = None,
    kept: Callable[[Case, str], Kept | None] | None = None,
) -> Report:
    """Each case's runs in order, until the cap. `kept` gives a case's last kept result on a model (a real run's)."""
    pins = pins or Pins()
    rules = harness.gateway.rules
    priced = sorted({m for chain in chains(rules).values() for m in chain} | _pinned(rules))
    capped = Capped(PricedTally(priced, None, 0.0, None, prices=prices(rules)), cap)
    session = f"SQS-{SQUAD}-{ulid()}"
    results: list[CaseResult] = []
    models_of: dict[str, str] = {}
    for case in cases:
        if capped.reached():
            break
        done: list[RunResult] = []
        for n in range(1, runs_for(case, runs) + 1):
            if capped.reached():
                break
            result, model = _run_once(case, n, harness, capped, session, scratch, workspace, key, pins, models)
            done.append(result)
            models_of[case.name] = model
        results.append(judge_case(case, done, kept=kept(case, models_of[case.name]) if kept and done else None))
    partial = capped.hit or capped.reached()
    return Report(tuple(results), models_of, partial, capped.tally.total(), cap)


def _pinned(rules: Mapping[str, Any]) -> set[str]:
    return {*rules["pins"].values(), *rules["anthropic"]["pins"].values()}


def _run_once(
    case: Case,
    n: int,
    harness: Harness,
    capped: Capped,
    session: str,
    scratch: Path,
    workspace: Workspaces,
    key: str,
    pins: Pins,
    models: Models | None,
) -> tuple[RunResult, str]:
    run_id = f"eval-{ulid().lower()}"
    folder = scratch / case.name / f"run-{n}"
    port = workspace(case, folder)
    before = capped.tally.total()
    try:
        return _in_workspace(case, harness, capped, session, folder, run_id, port, key, pins, models)
    except Exception as error:  # a run that cannot be made or graded fails, never the report: its spend is kept
        why = f"the run failed: {type(error).__name__}: {error}"
        return RunResult((), 0, capped.tally.total() - before, 0.0, error=why), _host_model(harness, pins)
    finally:
        port.stop()  # its worktree is kept, to look at


def _host_model(harness: Harness, pins: Pins) -> str:
    """The eval host's gateway name: its pin, else its alias's route."""
    alias = next(str(a.definition["model"]) for a in harness.agents if f"{a.plugin}/{a.id}" == HOST)
    register, rules = harness.gateway.register, harness.gateway.rules
    return routed(route_for(alias, register, spent=0.0, budget=None, pin=pins.for_alias(alias)), rules, register).name


def _in_workspace(
    case: Case,
    harness: Harness,
    capped: Capped,
    session: str,
    folder: Path,
    run_id: str,
    port: Workspace,
    key: str,
    pins: Pins,
    models: Models | None,
) -> tuple[RunResult, str]:
    stack = case.stack
    scratch = None if stack is None else Scratch(stack.node, scratch_branch(stack.node), lambda r, w: [])
    where = ({"id": case.name}, BASE) if scratch is None else ({"id": scratch.node.id}, scratch.branch)
    prepared = port.prepare(where[0], run_id, where[1], BASE)
    host_run = Run(run_id, HOST, SQUAD, PROFILE, f"evals/{case.name}")
    chain = RunChain.on_volume(folder / "volume", session, run_id)  # one chain for the run, every agent's decisions
    # An eval run is in no change. Its plan is empty: no open nodes (require-verdict), as upstream's hooks read no
    # active change, and no base branch, so the rules that need one still deny. Its change records are a folder of
    # the runner's, never the worktree's (critic F-4), and empty, so nothing is frozen.
    changes = folder / "changes"
    changes.mkdir(parents=True, exist_ok=True)
    plan: dict[str, Any] = {}
    if scratch is not None:
        plan = scratch_plan(scratch, run_id, case, datetime.now(UTC))
        scratch = Scratch(scratch.node, scratch.branch, lambda r, w: _node_tools(prepared, folder, session, r, w))

    def wired(run: Run) -> Wiring:
        return wire(
            harness.bundle,
            run=run,
            worktree=prepared.worktree,
            git_dir=prepared.git_dir,
            chain=chain,
            squad_session_id=session,
            change_id="",
            tally=capped.tally,
            readers=Readers(plan=lambda: plan, changes=lambda: changes),
        )

    node = compose_host(
        case,
        harness,
        run_id=run_id,
        folder=folder,
        sandbox=prepared.sandbox,
        key=key,
        tally=capped,
        wired=wired,
        pins=pins,
        models=models,
        scratch=scratch,
    )
    built = build(node)
    capped.stop = lambda: cancel(built)
    before = capped.tally.total()
    turn, seconds, timed_out = _timed(built, case)
    cost = capped.tally.total() - before
    turns = next((limit.count for limit in built.plugin.limits() if limit.what == "turn"), 0)

    def stopped(why: str) -> tuple[RunResult, str]:
        return RunResult((), turns, cost, seconds, error=why), node.alias

    why = _failed(turn, capped, timed_out, case)
    if why is not None:
        return stopped(why)
    if any(grader.type == "verify" for grader in case.graders):
        # verify runs in a new container on the same worktree: nothing the agent left running, nor in the
        # container's tmpfs, reaches it (security review 2026-12-28); a prepare again is the worker's resume
        port.stop()
        prepared = port.prepare(where[0], run_id, where[1], BASE)
    graders: list[GraderResult] = []
    for grader in case.graders:
        if grader.type == "tool_used":
            graders.append(grade_tool_used(grader, (*turn.tool_calls, *turn.delegated)))
        elif grader.type == "regex":
            graders.append(grade_regex(grader, turn.text, lambda path: worktree_file(prepared.worktree, path)))
        elif grader.type == "verify":
            graders.append(grade_verify(grader, *_verify(prepared, grader, case.timeout_seconds)))
        else:
            if capped.hit:
                return stopped(CAPPED)
            model = _judge_model(harness.gateway, pins, models, key, run_id)
            passed, detail = judge(
                Tallied(model, capped, host_run, JUDGE), grader.criteria or "", task=case.prompt, answer=turn.text
            )
            graders.append(GraderResult(grader.name, passed, grader.weight, detail))
    judged = capped.tally.total() - before - cost
    return RunResult(tuple(graders), turns, cost, seconds, judge_cost_usd=judged), node.alias


def _timed(built: Built, case: Case) -> tuple[Turn, float, bool]:
    """The turn, its seconds, and whether the case's timeout stopped it."""
    fired = threading.Event()

    def timeout() -> None:
        fired.set()
        cancel(built)

    timer = threading.Timer(case.timeout_seconds, timeout)
    timer.daemon = True
    started = time.monotonic()
    timer.start()
    try:
        turn = run_turn(built, case.prompt)
    finally:
        timer.cancel()
    return turn, time.monotonic() - started, fired.is_set()


def _failed(turn: Turn, capped: Capped, timed_out: bool, case: Case) -> str | None:
    if capped.hit:
        return CAPPED
    if timed_out:
        return f"timed out after {case.timeout_seconds} s"
    if turn.error is not None:
        return f"the turn failed: {turn.error}"
    ended = turn.ended
    reason = ended.limited or ended.blocked or ended.failed
    return f"the turn ended at {reason}" if reason else None


def _judge_model(gateway: Gateway, pins: Pins, models: Models | None, key: str, run_id: str) -> Any:
    name, tokens = pins.for_alias(JUDGE) or JUDGE, max_tokens_for(JUDGE, gateway.rules)
    if models is not None:
        return models("judge", name, tokens)
    return GatewayModel(name, base_url=gateway.base_url, key=key, run_id=run_id, agent_id=HOST, max_tokens=tokens)


# --- results -----------------------------------------------------------------------------------------------------


def write_results(report: Report, folder: Path, *, fake: bool) -> Path:
    """`<folder>/aggregate-result.json`: the report, the Strands version and whether the models were fake."""
    doc = {
        "fake": fake,
        "strandsVersion": STRANDS_VERSION,
        "cap": report.cap,
        "spentUsd": report.spent_usd,
        "partial": report.partial,
        "exitCode": report.exit_code,
        "cases": [_case_doc(r, report.models.get(r.name, "")) for r in report.results],
    }
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / RESULTS
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def _case_doc(r: CaseResult, model: str) -> dict[str, Any]:
    return {
        "name": r.name,
        "model": model,
        "status": r.status,
        "passes": r.passes,
        "passRate": r.pass_rate,
        "meanScore": r.mean_score,
        "medianTurns": r.median_turns,
        "medianCostUsd": r.median_cost_usd,
        "medianDurationSeconds": r.median_duration_seconds,
        "reasons": list(r.reasons),
        "runs": [
            {
                "score": run.score,
                "turns": run.turns,
                "costUsd": run.cost_usd,
                "judgeCostUsd": run.judge_cost_usd,
                "durationSeconds": run.duration_seconds,
                "error": run.error,
                "graders": [
                    {"name": g.name, "passed": g.passed, "weight": g.weight, "detail": g.detail} for g in run.graders
                ],
            }
            for run in r.runs
        ],
    }


def kept_for(logs: Path, case: str, *, model: str, strands: str) -> Kept | None:
    """The newest real run's medians for `case` on `model` and Strands `strands` under `logs` (`<suite>/<UTC>/`)."""
    for path in sorted(logs.glob(f"*/*/{RESULTS}"), key=lambda p: p.parent.name, reverse=True):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("fake") is not False or doc.get("strandsVersion") != strands:
            continue
        for c in doc.get("cases") or []:
            if c.get("name") == case and c.get("model") == model:
                return Kept(c["medianTurns"], c["medianCostUsd"], c["medianDurationSeconds"])
    return None


# --- a real run's workspace --------------------------------------------------------------------------------------


def docker_workspaces(config: LocalConfig, docker: Docker) -> Workspaces:
    """A run container per run (the worker's `DockerWorkspace`), writable, on a bare origin of the run's own whose
    `main` holds one commit."""

    def make(case: Case, folder: Path) -> Workspace:
        return DockerWorkspace(
            docker,
            volume=folder / "volume",
            remote=Remote.local(seed_origin(folder, case.stack)),
            image=config.image,
            proxy=config.proxy,
            read_only=False,
        )

    return make


_BUILD_OUTPUT = ("node_modules", "target", "build", "bin", "obj", ".gradle", ".kotlin", ".build", ".dart_tool")
_FIXTURE = ("-c", "user.name=Eval Fixture", "-c", "user.email=eval-fixture@example.invalid", "commit", "-q")


def _plain(stack: Stack) -> None:
    """The fixture and red folders are real folders and the red message a regular file, never links: copytree follows
    a linked root and `commit -F` a linked message, either taking a host file into the run's origin (security review
    2026-12-28). No link inside them either: the red overlay would write through one the fixture's copy made."""
    folders = [("fixture", stack.fixture)] + ([("red folder", stack.red)] if stack.red is not None else [])
    for what, path in folders:
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f"the stack case's {what} {path} is a link or not a folder")
        for inside in path.rglob("*"):  # an overlay writes through a link the first copy made (x -> .git/hooks)
            if inside.is_symlink():
                raise ValueError(f"the stack case's {what} holds a link: {inside.relative_to(path).as_posix()}")
            if inside.name.lower() == ".git":  # copied over the seed's own: its config could name a program
                raise ValueError(f"the stack case's {what} holds a .git: {inside.relative_to(path).as_posix()}")
    if stack.red is not None:
        message = stack.red / ".message"
        if message.is_symlink() or not message.is_file():
            raise ValueError(f"the stack case's red message {message} is a link or not a regular file")


def scratch_branch(node: Node) -> str:
    """A stack case's node branch on its scratch change (never a protected or state branch)."""
    return f"eval/{node.id}"


def seed_origin(folder: Path, stack: Stack | None = None) -> Path:
    """The run's bare origin. A prompt case's `main` holds one empty commit; a stack case's holds its fixture (build
    output left out) as the baseline, then its red folder as the QA agent's commit with its own message (scaffold.sh's
    counterpart, owner 2026-12-28: verify takes the second commit as red)."""
    seed, origin = folder / "seed", folder / "origin.git"
    seed.mkdir(parents=True)
    _git(seed, "init", "-q", "-b", BASE)
    if stack is None:
        _git(seed, *_FIXTURE, "--allow-empty", "-m", "chore: the eval workspace")
    else:
        _plain(stack)
        ignore = shutil.ignore_patterns(*_BUILD_OUTPUT, "test-results")
        shutil.copytree(stack.fixture, seed, symlinks=True, ignore=ignore, dirs_exist_ok=True)
        _git(seed, "add", "-A")
        _git(seed, *_FIXTURE, "-m", f"chore: {stack.fixture.name} baseline")
        if stack.red is not None:
            shutil.copytree(
                stack.red, seed, symlinks=True, ignore=shutil.ignore_patterns(".message"), dirs_exist_ok=True
            )
            _git(seed, "add", "-A")
            _git(seed, *_FIXTURE, "-F", str(stack.red / ".message"))
        _git(seed, "branch", scratch_branch(stack.node))  # the node's branch, as a plan makes it, at red
    _git(folder, "clone", "-q", "--bare", str(seed), str(origin))
    return origin


def _node_tools(prepared: Prepared, folder: Path, session: str, run: Run, wiring: Wiring) -> list[Any]:
    """The node's agent's `commit` on a scratch change, through the worker's git and decided by the run's engine as in
    a change (push is not needed: an eval run never pushes). None where the workspace gives no git."""
    if prepared.git is None:
        return []
    hooks = HookRecords.on_volume(
        folder / "volume",
        squad_session_id=session,
        change_id=SCRATCH_CHANGE,
        agent=run.agent.rsplit("/", 1)[-1],
        run_id=run.run_id,
    )
    context = Context(folder, SCRATCH_CHANGE, Decided(prepared.git, wiring.engine, run, hooks, NoOperations()))
    return [as_strands_tool(typed, context) for typed in typed_tools_for(["commit"])]


MAX_FILE = 1 << 20  # a file target's text is at most 1 MiB


def worktree_file(worktree: Path, path: str) -> str | None:
    """A file of the run's final worktree for a regex grader: a regular file inside it, reached through no link,
    at most 1 MiB; None otherwise."""
    root, current = worktree.resolve(), worktree
    for part in Path(path).parts:
        current = current / part
        if current.is_symlink():
            return None
    if not current.is_file() or not current.resolve().is_relative_to(root) or current.stat().st_size > MAX_FILE:
        return None
    return current.read_text(encoding="utf-8", errors="replace")


def _verify(prepared: Prepared, grader: Grader, timeout: int) -> tuple[int, str]:
    """The case's verify script, run by the worker in the run's workspace after the turn, no agent involved; a
    failure to run it fails the grader (fails closed)."""
    command = f"bash -c {shlex.quote(grader.program or '')}"
    try:
        result = asyncio.run(prepared.sandbox.execute(command, timeout=timeout))
    except Exception as error:  # the sandbox's own failure, a timeout included: not a pass
        return -1, f"{type(error).__name__}: {error}"
    return int(result.exit_code), f"{result.stdout}\n{result.stderr}"


def _git(cwd: Path, *args: str) -> None:
    """A host-side git call of the runner's, with no hook (the seed's trees are a case's files; security review
    2026-12-28)."""
    command = ["git", "-c", "core.hooksPath=/dev/null", *args]
    subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S603


# --- the command -------------------------------------------------------------------------------------------------

MAX_CAP = 10.0  # USD: the owner's rule for a paid run, carried from `changed.mjs`
DEFAULT_CAP = 5.0  # carried from `tools/evals/run.sh`
_AMOUNT = re.compile(r"\d+(\.\d{1,2})?")


def parse_cap(value: str) -> float:
    cap = float(value) if _AMOUNT.fullmatch(value) else 0.0
    if not 0 < cap <= MAX_CAP:
        raise UsageError(f"--max-cost-usd {value}: a positive amount in USD, at most {MAX_CAP:g} (the owner's rule)")
    return cap


@dataclass(frozen=True)
class EvalsRan:
    report: Report
    results: Path
    pins: Pins


def evals_run(
    harness_root: Path,
    *,
    env: Mapping[str, str],
    suite: str | None,
    names: Sequence[str] = (),
    runs: int | None = None,
    cap: float = DEFAULT_CAP,
    pin: Sequence[str] = (),
    models: Models | None = None,
    workspaces: Workspaces | None = None,
    root: Path | None = None,
    logs: Path | None = None,
    bundle: Bundle | None = None,
) -> EvalsRan:
    """`sdlc evals run`: the cases of `suite` (or every suite) under `root` (the checkout's `evals/`), configured
    from `env` as local mode is; `models`, `workspaces` and `bundle` stand in for the gateway's models, the run
    containers and the checkout's bundle (a test's), and a run on `models` is fake. Everything is checked before
    anything runs or is written."""
    registers = harness_root / "governance"
    register = Register.model_validate(read_data(registers / "models.yaml"))
    rules = json.loads((registers / "router-rules.json").read_text(encoding="utf-8"))
    try:
        pins = Pins.parse(pin, rules, register)
        cases = load_suite(root or harness_root / "evals", suite)
    except ValueError as error:
        raise UsageError(str(error)) from None
    unknown = sorted(set(names) - {c.name for c in cases})
    if unknown:
        raise UsageError(f"no eval case {', '.join(unknown)}{f' in {suite}' if suite else ''}")
    chosen = [c for c in cases if not names or c.name in names]
    config = LocalConfig.from_env(env)
    definitions = harness_root / "definitions"
    harness = Harness(
        load_agents(definitions / "agents"),
        load_skills(definitions / "skills"),
        load_contract(definitions / "agents"),
        head(harness_root),
        Gateway(config.gateway_url, register, rules),
        bundle or compile_bundle(harness_root),
    )
    fake, logs = models is not None, logs or harness_root / ".build-logs" / "evals"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    report = run_evals(
        harness,
        chosen,
        cap=cap,
        scratch=config.volume / "evals" / stamp,
        workspace=workspaces or docker_workspaces(config, DockerCli()),
        key=config.gateway_key,
        runs=runs,
        pins=pins,
        models=models,
        kept=None if fake else lambda c, model: kept_for(logs, c.name, model=model, strands=STRANDS_VERSION),
    )
    return EvalsRan(report, write_results(report, logs / (suite or "all") / stamp, fake=fake), pins)
