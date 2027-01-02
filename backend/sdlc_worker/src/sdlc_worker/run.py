"""A node's run over the worker's ports (SDD §6.1 steps 2-6; owner 2026-12-23 and 24).

1. Claim the node, the start record naming the agent run's fields (REQ-RUN-002). A refused claim raises: nothing
   else happens.
2. Mint the run's gateway key and prepare its workspace (git directory, worktree, container).
3. Wire the run's engine (its tally, its plugin's counts, its chain on the run volume), build the agent and run its
   turn under a heartbeat that renews the lease; a refused renewal (the claim is lost), or transient errors
   until the lease would end, cancel the turn.
4. End the run and its node as `outcome` says, with the turn's served models and spend. An end the plan refuses (the
   claim was lost) is reported in `Ran.problem`, never raised, so step 5 runs; what the run spent then goes on its
   ended record and the plan (owner 2026-12-24).
5. Revoke the key and stop the workspace (a run that goes on keeps its worktree) or discard it, whatever happened.

An error before or during the turn is the turn's error: the run ends `failed` and its node goes back to `pending`.
Ctrl-C ends it `aborted`; a second Ctrl-C quits after step 5, writing no end, so the node waits for its lease to
expire (owner 2026-12-24).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from sdlc_policy.compile import Bundle
from sdlc_policy.engine import PolicyEngine, Run
from sdlc_runtime.build import Built, NodeAgent, build
from sdlc_runtime.gateway import BudgetRefused
from sdlc_runtime.outcome import Outcome, outcome
from sdlc_runtime.plugin import Ended
from sdlc_runtime.routes import BUNDLED
from sdlc_runtime.tally import PricedTally, Taken
from sdlc_runtime.telemetry import traced
from sdlc_runtime.turn import Quit, Turn, cancel, run_turn
from sdlc_runtime.wiring import Readers, wire
from sdlc_state.audit import RunChain
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.hook_records import HookRecords
from sdlc_state.node_run import RunEnd, add_lost_spend, end_agent_run, reopen_run
from sdlc_state.plan_claim import LEASE_MINUTES, claim, heartbeat
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from sdlc_state.run_records import PAUSED, resumable_record

from sdlc_worker.operations import Keyed, RunOperations, push_reconciler
from sdlc_worker.pulls import Opener, RunPulls

EXECUTOR = "strands"


@dataclass(frozen=True)
class Grant:
    """What the caller composes for a run's gateway key (SDD §12): the squad whose team it joins, the gateway names of
    the models its calls ask for, its MCP grants (gateway server → tools; none until a run calls a gateway server) and
    its life in minutes, the container's wall time (ADR-0015 decision 7)."""

    squad: str = ""
    models: tuple[str, ...] = ()
    minutes: int = 0
    mcp: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class KeyAsk:
    """One run's key as the key broker is asked for it: the grant, with the run's ID, its run budget (None: the
    broker's ceiling), its spend so far, which the broker takes off that budget so a key minted at a resume does not
    reset the limit, and the metadata the gateway's spend logs carry."""

    run_id: str
    squad: str
    models: tuple[str, ...]
    mcp: Mapping[str, tuple[str, ...]]
    budget_usd: float | None
    spent_usd: float
    minutes: int
    metadata: Mapping[str, str]


class Keys(Protocol):
    """The run's gateway key (SDD §12): asked of the key broker for the run, revoked at a pause and at its end."""

    def mint(self, ask: KeyAsk) -> str: ...
    def revoke(self, key: str) -> None: ...


class CheckedGit(Protocol):
    """The worker's git for the run's worktree. `commit` takes the policy's decision on the call as `check`, which it
    runs again while the sandbox is frozen (SDD §6.6), so no caller commits what policy did not see; the typed tools'
    `GitPort` is made from it where the engine is in hand."""

    def commit(self, paths: Sequence[str], message: str, *, check: Callable[[], None]) -> str: ...
    def push(self, record: Callable[[str, str], None]) -> Pushed: ...
    def push_key(self) -> str: ...
    def landed(self) -> str | None: ...


@dataclass(frozen=True)
class Pushed:
    """A push: the branch, its tip as fetched just before, and the commit pushed, the move the hook records keep (owner
    decision 115), so a commit the push rebased onto is never the run's."""

    branch: str
    start: str
    to: str


@dataclass(frozen=True)
class Prepared:
    """The run's worktree on the host, the sandbox its agent's shell and file tools run in, the worker's git for the
    worktree (the `commit` and `push` typed tools'; None where no tool needs it), and the worker's git directory, which
    the policy reads by name (None: the worktree's own repository). `code_intel` builds the run's code graph and gives
    the `mcpServers` entry of its code-intel server (SDD §6.8); None where the run has none (a read-only worktree)."""

    worktree: Path
    sandbox: Any
    git: CheckedGit | None = None
    git_dir: Path | None = None
    code_intel: Callable[[], Mapping[str, Any]] | None = None


class Workspace(Protocol):
    """The run's git directory, worktree and container (SDD §6.1 step 3, §6.5). `stop` removes the container and keeps
    the worktree on the run volume, for a run that goes on (paused, asked, or quit): it resumes there (§6.1 5a).
    `discard` removes both, for a run that ended. `expired` is true once the container has had its wall time, and
    `stop_processes` stops every process in it (REQ-RUN-004). `unpushed` is true while the branch has commits origin
    lacks, or they cannot be counted: an ended run's workspace is then stopped and kept, never discarded (critic M1)."""

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared: ...
    def stop(self) -> None: ...
    def discard(self) -> None: ...
    def expired(self) -> bool: ...
    def stop_processes(self) -> None: ...
    def unpushed(self) -> bool: ...


CHANGED = "its record changed under its claim"  # a resume whose record the claim's fetch changed
GOES_ON = ("running", "paused-limit", "paused-budget")  # the node of a run that resumes under its run ID


@dataclass(frozen=True)
class Ports:
    keys: Keys
    workspace: Workspace
    github: Opener | None = None  # the squad App's GitHub (M07): the run's PR keys are reconciled through it
    heartbeat: Callable[..., Any] = heartbeat
    beat: float = 300.0  # seconds between lease renewals; the lease is LEASE_MINUTES
    watch: float = 5.0  # seconds between checks of the container's wall time


@dataclass(frozen=True)
class Started:
    """What the agent factory builds the node's agent from."""

    run: Run
    node: dict[str, Any]
    prepared: Prepared
    key: str
    engine: PolicyEngine
    tally: PricedTally
    fields: Mapping[str, Any]  # the run's agent fields; its model (on a resume, the record's) is the model to build
    hooks: HookRecords  # the review readers' records the run wrote once prepared; its pushes append their moves
    operations: Keyed  # the run's keyed calls (REQ-RUN-015): its push, PR and merge go out under their keys


@dataclass(frozen=True)
class Setup:
    """What the caller composes for one node's run."""

    run: Callable[[str, str], Run]  # the run's policy identity, from its run ID and the branch the plan gives it
    fields: Mapping[str, Any]  # the record's agent fields (run_records.AGENT_FIELDS)
    chain: Sequence[str]  # the route's models, best first, for the tally
    run_budget: float | None
    volume: Path  # the run volume: sessions, and the run's audit chain
    squad_session_id: str
    readers: Readers
    agent: Callable[[Started], NodeAgent]
    prompt: str
    prices: Mapping[str, Mapping[str, Any]] = field(default_factory=lambda: BUNDLED)  # routes.prices(rules) in a run
    lease_minutes: int = LEASE_MINUTES
    grant: Grant = field(default_factory=Grant)  # the run key's limits the caller composes (ADR-0015 decision 7)


@dataclass(frozen=True)
class Ran:
    """How the run ended: its outcome, what its turn spent, and why its end could not be written, if it could not.
    `kept`: the worktree of an ended run kept on the run volume for its commits origin lacks (critic M1)."""

    run_id: str
    outcome: Outcome
    taken: Taken
    problem: str | None = None
    kept: Path | None = None
    unrevoked: str | None = None  # the type of the error its key's revoke raised; the key ends at its expiry


class Heartbeat:
    """Renews the lease every `every` seconds until stopped (owner 2026-12-24): a refusal (the claim is lost) calls
    `lost` at once; a transient error retries at the next beat, unless the lease, `lease` seconds from the last
    renewal, would end before that try, when it calls `lost`."""

    def __init__(self, renew: Callable[[], Any], every: float, lease: float, lost: Callable[[], None]) -> None:
        self._renew, self._every, self._lease, self._lost = renew, every, lease, lost
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="heartbeat", daemon=True)

    def _run(self) -> None:
        ends = time.monotonic() + self._lease
        while not self._stop.wait(self._every):
            try:
                self._renew()
            except RefusedError:
                self._lost()
                return
            except Exception:
                if time.monotonic() + self._every >= ends:
                    self._lost()
                    return
                continue
            ends = time.monotonic() + self._lease

    def __enter__(self) -> Heartbeat:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()  # no plan write of the heartbeat's races the run's end


class WallTime:
    """Checks the container's wall time every `every` seconds while the turn runs (REQ-RUN-004, SDD §6.5): once it has
    passed, cancels the turn, then stops the container's processes, so a call blocked on one returns and the turn
    reaches its safe point; it ends `cancelled`, so the run `aborted` and its node `pending`. It fails closed (security
    review, 2026-12-29): a clock that cannot be read counts as passed, and a stop that fails removes the container,
    tried again at each check until it goes or the turn ends (the run's discard then tries, and raises)."""

    def __init__(self, workspace: Workspace, every: float, expire: Callable[[], None]) -> None:
        self._workspace, self._every, self._expire = workspace, every, expire
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="wall-time", daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self._every):
            if self._passed():
                break
        else:
            return  # the turn ended first
        _done(self._expire)  # a cancel that fails still stops the processes: the limit holds
        if _done(self._workspace.stop_processes):
            return
        while not _done(self._workspace.stop) and not self._stop.wait(self._every):
            pass  # a restart that failed: no sandbox process may outlive its limit

    def _passed(self) -> bool:
        try:
            return self._workspace.expired()
        except Exception:  # fail closed: a wall time that cannot be read has passed
            return True

    def __enter__(self) -> WallTime:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()


def _unpushed(workspace: Workspace) -> bool:
    try:
        return workspace.unpushed()
    except Exception:  # fail closed: commits that cannot be counted are kept
        return True


def _done(step: Callable[[], None]) -> bool:
    try:
        step()
    except Exception:
        return False
    return True


def run_node(
    root: Path | str,
    node_id: str,
    *,
    catalogue: Catalogue,
    bundle: Bundle | None,
    ports: Ports,
    setup: Setup,
    change: str | None = None,
) -> Ran:
    """A new run of `node_id`: claimed with the setup's agent fields; what the claim tells its agent to do first (a
    three-level writer node's merge of the change branch, carried D-51 (4)) comes before the prompt."""
    notes: list[str] = []
    claimed = claim(
        root,
        node_id,
        catalogue=catalogue,
        change=change,
        executor=EXECUTOR,
        lease_minutes=setup.lease_minutes,
        fields=setup.fields,
        notes=notes,
    )
    return _run(
        root,
        node_id,
        claimed,
        setup.fields,
        0.0,
        catalogue=catalogue,
        bundle=bundle,
        ports=ports,
        setup=setup,
        change=change,
        notes=notes,
    )


def resume_node(
    root: Path | str,
    node_id: str,
    *,
    catalogue: Catalogue,
    bundle: Bundle | None,
    ports: Ports,
    setup: Setup,
    change: str | None = None,
) -> Ran:
    """The run `node_id` holds, again under its run ID (owner 2026-12-23): a paused one reopened once its limits or
    budget were raised, an asked one (still running, §6.1 5a) under its renewed claim. Its record must be sound and
    name its model, and the setup must be composed for that model (D-55: a running node keeps its model; the setup's
    chain prices it): anything else is refused before anything is written. The resumed turn's end records the
    setup's fields, so the record names the definitions and bundle of the run's last turn; the tally starts from the
    record's spend."""
    a = active_plan(root, change)
    n = by_id(a.plan, node_id)
    held = (n.get("claim") or {}).get("runId")
    if not held or (n["status"] not in PAUSED and n["status"] != "running"):
        raise RefusedError(f"{node_id} is {n['status']}: only a paused or running node resumes under its run")
    _same_model(setup, resumable_record(a, node_id, held, statuses=(n["status"],)), held)  # refused: nothing written
    notes: list[str] = []  # a renewed claim or a reopen checks the fork again (carried D-51 (4))
    if n["status"] in PAUSED:
        reopen_run(root, node_id, held, catalogue=catalogue, change=change, lease=setup.lease_minutes, notes=notes)
        claimed = by_id(active_plan(root, change).plan, node_id)
    else:
        claimed = claim(
            root,
            node_id,
            catalogue=catalogue,
            change=change,
            run_id=held,
            executor=EXECUTOR,
            lease_minutes=setup.lease_minutes,
            notes=notes,
        )
    try:  # the plan write fetched first: the turn starts from the record as it is now
        doc = resumable_record(active_plan(root, change), node_id, held, statuses=("running",))
        _same_model(setup, doc, held)
    except RefusedError:
        end_agent_run(
            root, node_id, held, RunEnd("failed", "pending", reason=CHANGED), catalogue=catalogue, change=change
        )
        raise
    earlier = float((doc.get("spend") or {}).get("costUsd", 0.0))
    return _run(
        root,
        node_id,
        claimed,
        setup.fields,
        earlier,
        catalogue=catalogue,
        bundle=bundle,
        ports=ports,
        setup=setup,
        change=change,
        notes=notes,
    )


def _same_model(setup: Setup, doc: Mapping[str, Any], run_id: str) -> None:
    composed, recorded = setup.fields.get("model") or {}, doc["model"]
    if composed != recorded:
        raise RefusedError(
            f"run {run_id}'s setup is composed for {_model(composed)}, not the record's {_model(recorded)}: a running "
            "node keeps its model (D-55)"
        )


def _model(model: Mapping[str, Any]) -> str:
    return str(model.get("route") or model.get("pin") or model.get("alias") or "no model")


def _run(
    root: Path | str,
    node_id: str,
    claimed: dict[str, Any],
    fields: Mapping[str, Any],
    earlier: float,
    *,
    catalogue: Catalogue,
    bundle: Bundle | None,
    ports: Ports,
    setup: Setup,
    change: str | None,
    notes: Sequence[str] = (),
) -> Ran:
    run_id = claimed["claim"]["runId"]
    a = active_plan(root, change)
    tally = PricedTally(
        chain=setup.chain,
        run_budget=setup.run_budget,
        plan_spent=float(a.plan.get("spentUsd", 0.0)),
        plan_budget=a.plan.get("budgetUsd"),
        earlier=earlier,
        prices=setup.prices,
    )
    key: str | None = None
    prepared = False
    goes_on = True  # until the run's end is written: a quit leaves it to its lease
    unrevoked: str | None = None
    try:
        try:
            if tally.at_budget():  # a run that cannot spend gets no key: paused as the gateway's refusal would pause it
                raise BudgetRefused("the run is at its budget: no key is minted")
            key = ports.keys.mint(_ask(run_id, node_id, claimed, earlier, a.change_id, setup))
            branch = claimed.get("branch") or a.plan["branch"]  # carried D-48: its node branch, else the change's
            where = ports.workspace.prepare(claimed, run_id, branch, a.plan["baseBranch"])  # base: policy's config
            prepared = True
            hooks = HookRecords.on_volume(  # the review readers' records of the run (carried D-27; owner 2026-12-23)
                setup.volume,
                squad_session_id=setup.squad_session_id,
                change_id=a.change_id,
                agent=str(claimed.get("agent") or ""),
                run_id=run_id,
            )
            hooks.started()
            hooks.node(node_id)
            run = setup.run(run_id, branch)
            chain = RunChain.on_volume(setup.volume, setup.squad_session_id, run_id)
            operations = RunOperations(
                root,
                node_id,
                run_id,
                catalogue=catalogue,
                change=change,
                audit=_audited(chain, run, setup.squad_session_id, a.change_id),
            )
            # before the first turn, every key left without a result (ADR-0014 decision 1); one that cannot be
            # reconciled fails the run before its agent exists, so nothing is sent
            pulls = (
                None
                if ports.github is None
                else RunPulls(
                    Path(root),
                    node_id,
                    run_id,
                    catalogue=catalogue,
                    github=ports.github,
                    operations=operations,
                    change=change,
                )
            )
            operations.reconcile(_reconcilers(where, branch, pulls))
            wired = wire(
                bundle,
                run=run,
                worktree=where.worktree,
                git_dir=where.git_dir,
                chain=chain,
                squad_session_id=setup.squad_session_id,
                change_id=a.change_id,
                tally=tally,
                readers=setup.readers,
            )
            built = build(
                setup.agent(Started(run, claimed, where, key, wired.engine, tally, fields, hooks, operations))
            )
            wired.bind(built.plugin)
            prompt = "\n\n".join(["\n".join(notes), setup.prompt]) if notes else setup.prompt
            with traced(run):  # D-70: the turn's spans and gateway calls under the change's trace
                turn = _turn(
                    root, node_id, run_id, built, prompt, catalogue=catalogue, change=change, ports=ports, setup=setup
                )
        except Quit:
            raise  # a second Ctrl-C: clean up, write no end; the lease expires (owner 2026-12-24)
        except KeyboardInterrupt:
            turn = Turn("cancelled", Ended(), None)
        except Exception as error:
            turn = Turn(None, Ended(), error)
        ran = _end(root, node_id, run_id, turn, tally, fields, catalogue=catalogue, change=change)
        goes_on = ran.problem is None and ran.outcome.node in GOES_ON
        if prepared and not goes_on and _unpushed(ports.workspace):  # the owner, 2026-12-29: kept, never discarded
            goes_on = True
            ran = replace(ran, kept=where.worktree)
    finally:
        if key is not None:
            try:
                ports.keys.revoke(key)
            except Exception as error:  # by its type: its text may hold the key
                unrevoked = type(error).__name__
        if prepared:
            (ports.workspace.stop if goes_on else ports.workspace.discard)()
    return ran if unrevoked is None else replace(ran, unrevoked=unrevoked)


def _ask(run_id: str, node_id: str, claimed: Mapping[str, Any], earlier: float, change_id: str, setup: Setup) -> KeyAsk:
    """The run's key ask (ADR-0015 decision 7): its run budget and its spend so far, which the broker subtracts."""
    grant = setup.grant
    return KeyAsk(
        run_id=run_id,
        squad=grant.squad,
        models=grant.models,
        mcp=grant.mcp,
        budget_usd=setup.run_budget,
        spent_usd=earlier,
        minutes=grant.minutes,
        metadata={
            "change": change_id,
            "node": node_id,
            "agent": str(claimed.get("agent") or ""),
            "squadSession": setup.squad_session_id,
        },
    )


def _audited(chain: RunChain, run: Run, squad_session_id: str, change_id: str) -> Callable[[dict[str, Any]], object]:
    """A dropped key's record on the run's audit chain (ADR-0014 decision 1), in the chain's record shape."""

    def append(fields: dict[str, Any]) -> object:
        return chain.append(
            {
                "platform": "strands",
                "agent": run.agent,
                "agentRunId": run.run_id,
                "squadSessionId": squad_session_id,
                "changeId": change_id,
                **fields,
            }
        )

    return append


def _reconcilers(
    where: Prepared, branch: str, pulls: RunPulls | None
) -> dict[str, Callable[[str], Mapping[str, Any] | None]]:
    """How the run finds what an open key's call did: a push by its git, a PR open or merge through the squad's
    GitHub (none for a run without them: a key of theirs then fails the resume closed)."""
    found: dict[str, Callable[[str], Mapping[str, Any] | None]] = {}
    if where.git is not None:
        found["push"] = push_reconciler(where.git, branch)
    if pulls is not None:
        found.update(pulls.reconcilers())
    return found


def _turn(
    root: Path | str,
    node_id: str,
    run_id: str,
    built: Built,
    prompt: str,
    *,
    catalogue: Catalogue,
    change: str | None,
    ports: Ports,
    setup: Setup,
) -> Turn:
    def renew() -> Any:
        return ports.heartbeat(
            root, node_id, run_id, catalogue=catalogue, change=change, lease_minutes=setup.lease_minutes
        )

    with (
        Heartbeat(renew, ports.beat, setup.lease_minutes * 60.0, lambda: cancel(built)),
        WallTime(ports.workspace, ports.watch, lambda: cancel(built)),
    ):
        return run_turn(built, prompt)


def _end(
    root: Path | str,
    node_id: str,
    run_id: str,
    turn: Turn,
    tally: PricedTally,
    fields: Mapping[str, Any],
    *,
    catalogue: Catalogue,
    change: str | None,
) -> Ran:
    taken = tally.take()
    refused = isinstance(turn.error, BudgetRefused)
    out = outcome(turn.stop_reason, turn.ended, error=turn.error, at_budget=tally.at_budget(refused=refused))
    end = RunEnd(out.run, out.node, out.paused_reason, out.reason, fields, taken.served, taken.usd)
    try:
        end_agent_run(root, node_id, run_id, end, catalogue=catalogue, change=change)
    except Exception as error:  # reported: the key and workspace are still cleaned up
        return Ran(run_id, out, taken, _lost(root, run_id, taken, str(error), catalogue=catalogue, change=change))
    return Ran(run_id, out, taken)


def _lost(
    root: Path | str, run_id: str, taken: Taken, problem: str, *, catalogue: Catalogue, change: str | None
) -> str:
    """The run's end was refused: what it spent goes on its ended record and the plan (owner 2026-12-24)."""
    if not taken.served and not taken.usd:
        return problem
    try:
        add_lost_spend(root, run_id, taken.served, taken.usd, catalogue=catalogue, change=change)
    except Exception as error:
        return f"{problem}; its spend ({taken.usd:.6f} USD) was not written either: {error}"
    return problem
