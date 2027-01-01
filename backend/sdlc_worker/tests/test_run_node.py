"""A node's run, end to end over the worker's ports (SDD §6.1 steps 2-6; owner 2026-12-23 and 24): claim with the
start record's fields, mint the run's key, prepare its workspace, build and run the turn under a heartbeat, end the
run and its node as `outcome` says, then revoke the key and remove the workspace whatever happened."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from local_sandbox import NotASandboxLocalEnvironment
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import Run
from sdlc_runtime.build import NodeAgent
from sdlc_runtime.plugin import Limits
from sdlc_runtime.routes import BUNDLED
from sdlc_runtime.wiring import Readers
from sdlc_state.errors import RefusedError
from sdlc_state.plan_claim import heartbeat, release
from sdlc_worker.run import Grant, KeyAsk, Ports, Prepared, Setup, Started, WallTime, run_node
from test_plan_claim import CATALOGUE, edit, node, plan, take
from test_run_records import record

pytestmark = pytest.mark.usefixtures("no_actor")

FIELDS = {
    "model": {"alias": "harness/coding", "route": "harness/coding"},
    "definitionsCommit": "a" * 40,
    "strandsVersion": "1.69.0",
    "policyBundle": "b" * 64,
}
CHAIN = ["eu.anthropic.claude-sonnet-5-5"]
AUTHOR = Limits(100, 300)  # SDD §6.7's author row
GRANT = Grant(squad="payments/accounts", models=("harness/bounded", "harness/coding"), minutes=135)
PRICE = BUNDLED[CHAIN[0]]


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


class Keys:
    def __init__(self) -> None:
        self.minted: list[str] = []
        self.revoked: list[str] = []
        self.asks: list[KeyAsk] = []

    def mint(self, ask: KeyAsk) -> str:
        self.asks.append(ask)
        self.minted.append(f"key-{ask.run_id}")
        return self.minted[-1]

    def revoke(self, key: str) -> None:
        self.revoked.append(key)


class Workspace:
    def __init__(self, root: Path, fails: bool = False, ahead: bool | None = False) -> None:
        self.root, self.fails, self.ahead = root, fails, ahead  # ahead None: the count cannot be read
        self.prepared: list[str] = []
        self.branches: list[str] = []  # the branch each workspace was prepared on
        self.bases: list[str] = []  # and the base branch it fetched for the policy's config (owner 2026-12-24)
        self.ends: list[str] = []  # stop: the container goes, the worktree stays; discard: all goes

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        if self.fails:
            raise OSError("the run container did not start")
        self.prepared.append(run_id)
        self.branches.append(branch)
        self.bases.append(base)
        (self.root / "worktree").mkdir(parents=True, exist_ok=True)
        return Prepared(self.root / "worktree", NotASandboxLocalEnvironment())

    def stop(self) -> None:
        self.ends.append("stop")

    def discard(self) -> None:
        self.ends.append("discard")

    def expired(self) -> bool:
        return False

    def stop_processes(self) -> None:
        self.ends.append("stop_processes")

    def unpushed(self) -> bool:
        if self.ahead is None:
            raise OSError("git rev-list failed")
        return self.ahead


class Expiring(Workspace):
    """A workspace whose container has had its wall time once the model has started writing."""

    def __init__(self, root: Path, started: threading.Event) -> None:
        super().__init__(root)
        self.started = started

    def expired(self) -> bool:
        return self.started.is_set()


def setup(
    repo: Path, tmp_path: Path, model: ScriptedModel, limits: Limits = AUTHOR, seen: list[str] | None = None
) -> Setup:
    def identity(run_id: str, branch: str) -> Run:
        if seen is not None:
            seen.append(branch)
        return Run(run_id, "sdlc-core/spec-author", "core", "lite", branch)

    def agent(started: Started) -> NodeAgent:
        return NodeAgent(
            model=model,
            instructions="Write the spec.",
            engine=started.engine,
            run=started.run,
            alias="harness/coding",
            sandbox=started.prepared.sandbox,
            session_id=started.run.run_id,
            session_dir=tmp_path / "volume" / "sessions",
            memory_root=tmp_path / "memory",
            repository="org/app",
            extractor=ScriptedModel(*[[Text("[]")]] * 20),
            limits=limits,
            tally=started.tally,
        )

    return Setup(
        run=identity,
        fields=FIELDS,
        chain=CHAIN,
        run_budget=10.0,
        volume=tmp_path / "volume",
        squad_session_id="SQS-core-01JZ0000000000000000000000",
        readers=Readers(changes=lambda: repo / ".harness" / "changes"),
        agent=agent,
        prompt="Write the spec for N01-clarify.",
        grant=GRANT,
    )


def ran(repo: Path, tmp_path: Path, bundle: Bundle, model: ScriptedModel, **ports: Any) -> Any:
    keys, workspace = ports.pop("keys", Keys()), ports.pop("workspace", Workspace(tmp_path))
    limits, seen = ports.pop("limits", AUTHOR), ports.pop("seen", None)
    result = run_node(
        repo,
        ports.pop("node_id", "N01-clarify"),
        catalogue=CATALOGUE,
        bundle=bundle,
        ports=Ports(keys, workspace, **ports),
        setup=setup(repo, tmp_path, model, limits, seen),
    )
    return result, keys, workspace


def test_a_finished_turn_ends_the_run_succeeded_and_its_node_awaiting_its_gates(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    result, keys, workspace = ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]))
    assert (result.outcome.run, result.outcome.node, result.problem) == ("succeeded", "awaiting-gates", None)
    doc = record(repo, result.run_id)
    assert doc["status"] == "succeeded"
    assert {key: doc[key] for key in FIELDS} == FIELDS
    # the turn's one call, and the memory extractor's after it (owner 2026-12-24: tallied under harness/bounded)
    assert [(s["model"], s["calls"]) for s in doc["served"]] == [("harness/bounded", 1), ("harness/coding", 1)]
    assert doc["spend"]["costUsd"] == round(result.taken.usd, 6) and result.taken.usd > 0  # USD to 6 places
    assert node(repo, "N01-clarify")["status"] == "awaiting-gates"
    assert keys.revoked == keys.minted == [f"key-{result.run_id}"]
    assert (workspace.prepared, workspace.ends) == ([result.run_id], ["discard"])


def first_text(model: ScriptedModel) -> str:
    return str(model.requests[0].messages[0]["content"][0]["text"])


def test_a_writer_node_of_a_three_level_plan_runs_on_its_node_branch_with_its_claims_notes_first(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Carried D-48 and D-51 (4): the claim cuts the node branch, the run works on it (its policy identity, its
    workspace), and what the claim tells its agent to do first comes before the prompt."""
    import sdlc_state.plan_claim as claiming
    from sdlc_state.branching import cut_for_claim as real

    repo = change()
    assert plan(repo)["branching"] == "three-level"
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == "N01-clarify").update(status="complete"))
    told = "Merge the change branch into your node branch first."
    monkeypatch.setattr(claiming, "cut_for_claim", lambda root, p, n: [*real(root, p, n), told])
    model, seen = ScriptedModel([Text("done")]), list[str]()
    result, _, workspace = ran(repo, tmp_path, bundle, model, node_id="N02-requirements", seen=seen)
    branch = "feature/CHG-0001-statements--N02-requirements"
    assert result.outcome.run == "succeeded"
    assert node(repo, "N02-requirements")["branch"] == branch
    assert seen == [branch] and workspace.branches == [branch]
    assert first_text(model) == f"{told}\n\nWrite the spec for N01-clarify."


def test_a_node_without_a_branch_of_its_own_runs_on_the_change_branch_with_the_prompt_as_composed(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    model, seen = ScriptedModel([Text("done")]), list[str]()
    _, _, workspace = ran(repo, tmp_path, bundle, model, seen=seen)
    assert seen == [plan(repo)["branch"]] and workspace.branches == seen
    assert workspace.bases == [plan(repo)["baseBranch"]]
    assert first_text(model) == "Write the spec for N01-clarify."


def test_a_refused_claim_mints_no_key_and_prepares_nothing(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    take(repo, "N01-clarify", run_id="run-other", executor="strands")
    keys, workspace = Keys(), Workspace(tmp_path)
    with pytest.raises(RefusedError):
        ran(repo, tmp_path, bundle, ScriptedModel(), keys=keys, workspace=workspace)
    assert (keys.minted, workspace.prepared, workspace.ends) == ([], [], [])


def test_a_workspace_that_fails_to_start_fails_the_run_sends_its_node_back_and_revokes_its_key(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    keys, workspace = Keys(), Workspace(tmp_path, fails=True)
    result, _, _ = ran(repo, tmp_path, bundle, ScriptedModel(), keys=keys, workspace=workspace)
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert record(repo, result.run_id)["status"] == "failed"
    assert {key: record(repo, result.run_id)[key] for key in FIELDS} == FIELDS  # named from its claim
    assert node(repo, "N01-clarify")["status"] == "pending"
    assert keys.revoked == keys.minted
    assert workspace.ends == []  # nothing was prepared


class Streaming(ScriptedModel):
    """A model that answers its scripted turns first, then writes for `seconds` (or until cancelled), and says when it
    has started writing."""

    def __init__(self, *turns: Any, seconds: float = 10.0) -> None:
        super().__init__(*turns)
        self.seconds, self.started = seconds, threading.Event()

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        import asyncio

        if self.turns:
            async for event in super().stream(*args, **kwargs):
                yield event
            return

        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        for _ in range(int(self.seconds / 0.01)):
            yield {"contentBlockDelta": {"delta": {"text": "."}}}
            self.started.set()
            await asyncio.sleep(0.01)
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {"metadata": {"usage": {"inputTokens": 3, "outputTokens": 2, "totalTokens": 5}, "metrics": {}}}


def test_a_run_that_loses_its_claim_is_cancelled_its_end_refused_and_reported_and_cleanup_still_runs(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()

    def lost(root: Path, node_id: str, run_id: str, **options: Any) -> str:
        release(root, node_id, run_id, catalogue=CATALOGUE)  # another worker's release, say, while the turn runs
        raise RefusedError(f"{node_id} is not running under {run_id}")

    from scripted_model import ToolCall

    model = Streaming([ToolCall("read_file", {"path": "/workspace/README.md"})])  # one priced call, then the long one
    result, keys, workspace = ran(repo, tmp_path, bundle, model, heartbeat=lost, beat=0.3)
    assert (result.outcome.run, result.outcome.node) == ("aborted", "pending")
    assert result.problem is not None and "is not running under" in result.problem
    # what the run spent is reported with the refused end, not dropped: the call that answered, the cancelled one
    # (Strands reports it with no usage) and the memory extractor's after the turn
    one_call = 3 * PRICE["input_cost_per_token"] + 2 * PRICE["output_cost_per_token"]
    assert [(s["model"], s["calls"]) for s in result.taken.served] == [("harness/bounded", 1), ("harness/coding", 2)]
    assert result.taken.usd == pytest.approx(2 * one_call)
    # owner 2026-12-24: it goes on the ended record, as a late addition, and on the plan
    doc = record(repo, result.run_id)
    assert (doc["status"], doc["spend"]["costUsd"]) == ("released", round(result.taken.usd, 6))
    assert [(s["model"], s["calls"]) for s in doc["served"]] == [("harness/bounded", 1), ("harness/coding", 2)]
    assert plan(repo)["spentUsd"] == round(result.taken.usd, 6)
    assert keys.revoked == keys.minted and workspace.ends == ["discard"]


def test_a_run_past_its_wall_time_is_cancelled_its_processes_stopped_and_it_ends_aborted(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """REQ-RUN-004, SDD §6.5 (critic 2026-12-29): the container's wall time is enforced. The worker cancels the turn
    and stops the container's processes, so a call blocked on a runaway process returns; the run ends `aborted` and
    its node goes back to `pending` (outcome.py)."""
    repo = change()
    model = Streaming(seconds=30.0)  # would write for 30 s
    workspace = Expiring(tmp_path, model.started)
    started = time.monotonic()
    result, _, workspace = ran(repo, tmp_path, bundle, model, workspace=workspace, watch=0.05)
    assert time.monotonic() - started < 10
    assert (result.outcome.run, result.outcome.node) == ("aborted", "pending")
    assert workspace.ends == ["stop_processes", "discard"]
    assert node(repo, "N01-clarify")["status"] == "pending"


class Unreadable(Workspace):
    """A workspace whose wall-time clock raises, and whose processes cannot be stopped."""

    def expired(self) -> bool:
        raise OSError("docker inspect failed")

    def stop_processes(self) -> None:
        self.ends.append("stop_processes failed")
        raise OSError("docker restart failed")

    def stop(self) -> None:  # the first removal fails: the watcher tries again at its next check
        if "stop failed" not in self.ends:
            self.ends.append("stop failed")
            raise OSError("docker rm failed")
        super().stop()


def test_a_wall_time_that_cannot_be_read_or_enforced_fails_closed(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Security review 2026-12-29: the watcher never dies quietly. A clock that cannot be read counts as expired, and a
    restart that fails falls back to removing the container, tried again until it goes, so the limit holds."""
    repo = change()
    model = Streaming(seconds=30.0)
    started = time.monotonic()
    result, _, workspace = ran(repo, tmp_path, bundle, model, workspace=Unreadable(tmp_path), watch=0.05)
    assert time.monotonic() - started < 10
    assert (result.outcome.run, result.outcome.node) == ("aborted", "pending")
    assert workspace.ends[:2] == ["stop_processes failed", "stop failed"] and workspace.ends[-1] == "discard"


def test_the_watcher_tries_a_failed_removal_again_while_a_blocked_turn_runs(tmp_path: Path) -> None:
    """A turn blocked on a call in the container does not end at the cancel: the watcher removes it, trying again at
    each check until it goes."""
    workspace, cancelled = Unreadable(tmp_path), threading.Event()
    with WallTime(workspace, 0.01, cancelled.set):
        deadline = time.monotonic() + 5
        while "stop" not in workspace.ends and time.monotonic() < deadline:
            time.sleep(0.01)
    assert cancelled.is_set()
    assert workspace.ends == ["stop_processes failed", "stop failed", "stop"]


def test_a_cancel_that_raises_still_stops_the_containers_processes(tmp_path: Path) -> None:
    """Critic 2026-12-29: the limit holds when the turn's cancel fails; the watcher goes on to the stop."""
    workspace = Unreadable(tmp_path)

    def failing() -> None:
        raise RuntimeError("cancel failed")

    with WallTime(workspace, 0.01, failing):
        deadline = time.monotonic() + 5
        while "stop" not in workspace.ends and time.monotonic() < deadline:
            time.sleep(0.01)
    assert workspace.ends == ["stop_processes failed", "stop failed", "stop"]


def test_a_long_turn_renews_its_lease_until_the_turn_ends(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    beats: list[str] = []

    def counted(root: Path, node_id: str, run_id: str, **options: Any) -> str:
        beats.append(run_id)
        return heartbeat(root, node_id, run_id, **options)

    result, _, _ = ran(repo, tmp_path, bundle, Streaming(seconds=0.6), heartbeat=counted, beat=0.1)
    assert result.outcome.run == "succeeded"
    assert len(beats) >= 2 and set(beats) == {result.run_id}


def test_ctrl_c_ends_the_run_aborted_and_its_node_pending(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-24."""
    import _thread

    repo = change()
    model = Streaming()

    def ctrl_c() -> None:
        if model.started.wait(10):
            _thread.interrupt_main()

    threading.Thread(target=ctrl_c).start()
    result, keys, workspace = ran(repo, tmp_path, bundle, model)
    assert (result.outcome.run, result.outcome.node, result.problem) == ("aborted", "pending", None)
    assert record(repo, result.run_id)["status"] == "aborted"
    assert node(repo, "N01-clarify")["status"] == "pending"
    assert keys.revoked == keys.minted and workspace.ends == ["discard"]


def test_every_decision_of_the_run_is_on_its_chain_on_the_run_volume(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    from scripted_model import ToolCall

    repo = change()
    model = ScriptedModel([ToolCall("read_file", {"path": "/workspace/README.md"})], [Text("done")])
    result, _, _ = ran(repo, tmp_path, bundle, model)
    chain = tmp_path / "volume" / "audit" / "SQS-core-01JZ0000000000000000000000" / f"{result.run_id}.jsonl"
    tools = [json.loads(line)["tool"] for line in chain.read_text().splitlines()]
    assert "read_file" in tools


class Interrupted(Workspace):
    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        raise KeyboardInterrupt


def test_ctrl_c_before_the_turn_starts_also_aborts_the_run_and_revokes_its_key(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    keys, workspace = Keys(), Interrupted(tmp_path)
    result, _, _ = ran(repo, tmp_path, bundle, ScriptedModel(), keys=keys, workspace=workspace)
    assert (result.outcome.run, result.outcome.node) == ("aborted", "pending")
    assert keys.revoked == keys.minted and workspace.ends == []


@pytest.mark.parametrize(
    ("expires", "ahead", "outcome"),
    [
        (False, True, ("succeeded", "awaiting-gates")),
        (True, True, ("aborted", "pending")),  # its wall time passed: cancelled
        (False, None, ("succeeded", "awaiting-gates")),  # the count cannot be read: kept
    ],
)
def test_a_run_that_ends_with_commits_origin_lacks_keeps_its_workspace_and_names_where(
    change: Callable[..., Path],
    tmp_path: Path,
    bundle: Bundle,
    expires: bool,
    ahead: bool | None,
    outcome: tuple[str, str],
) -> None:
    """Critic M1 (owner 2026-12-29): a run that ends anyway (its hold's bound passed, a failure, a cancel) with
    commits origin lacks keeps its workspace, stopped, never discarded, and says where it is."""
    repo = change()
    if expires:
        started = threading.Event()
        started.set()
        space: Workspace = Expiring(tmp_path, started)
        model: ScriptedModel = Streaming(seconds=30.0)
    else:
        space, model = Workspace(tmp_path), ScriptedModel([Text("done")])
    space.ahead = ahead
    result, _, workspace = ran(repo, tmp_path, bundle, model, workspace=space, watch=0.05)
    assert (result.outcome.run, result.outcome.node) == outcome
    assert workspace.ends[-1] == "stop" and "discard" not in workspace.ends
    assert result.kept == tmp_path / "worktree"


def test_a_run_that_pushed_everything_is_discarded_and_keeps_nothing(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    result, _, workspace = ran(change(), tmp_path, bundle, ScriptedModel([Text("done")]))
    assert workspace.ends == ["discard"] and result.kept is None


class Lingering(Workspace):
    """A workspace whose container is still there after its removal (`RunContainer.remove` raises)."""

    def discard(self) -> None:
        self.ends.append("discard")
        raise OSError("a container of run run-1 is still there after its removal")


def test_a_container_left_after_the_run_raises_once_its_end_is_written(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Security review 2026-12-29: a container still there is never reported as a clean end. The run's end is written
    first, so the record and the node say how it ended; then the removal's failure is raised to the caller."""
    repo, keys = change(), Keys()
    with pytest.raises(OSError, match="still there"):
        ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]), keys=keys, workspace=Lingering(tmp_path))
    assert node(repo, "N01-clarify")["status"] == "awaiting-gates"
    assert keys.revoked == keys.minted  # the key goes before the workspace


class NoKeys(Keys):
    def mint(self, ask: KeyAsk) -> str:
        raise ConnectionError("the gateway did not answer")


def test_a_key_that_cannot_be_minted_fails_the_run_and_prepares_nothing(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo = change()
    keys, workspace = NoKeys(), Workspace(tmp_path)
    result, _, _ = ran(repo, tmp_path, bundle, ScriptedModel(), keys=keys, workspace=workspace)
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert result.outcome.reason == "the run raised ConnectionError"  # by type: an error's text stays off the record
    assert (keys.revoked, workspace.prepared, workspace.ends) == ([], [], [])


def test_a_run_at_its_turn_limit_ends_paused_limit_and_its_node_keeps_the_claim(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """M06's exit row: the real plugin and engine; the one last call is made, the next is cancelled."""
    from scripted_model import ToolCall

    repo = change()
    model = ScriptedModel(*[[ToolCall("read_file", {"path": "/workspace/README.md"})]] * 4, [Text("done")])
    result, keys, workspace = ran(repo, tmp_path, bundle, model, limits=Limits(2, 300))
    assert (result.outcome.run, result.outcome.node, result.outcome.paused_reason) == (
        "paused-limit",
        "paused-limit",
        "turn-limit",
    )
    doc, n = record(repo, result.run_id), node(repo, "N01-clarify")
    assert (doc["status"], doc["pausedReason"]) == ("paused-limit", "turn-limit")
    assert (n["status"], n["pausedReason"], n["claim"]["runId"]) == ("paused-limit", "turn-limit", result.run_id)
    assert keys.revoked == keys.minted and workspace.ends == ["stop"]  # SDD §6.1 5a: raising its limits resumes it here


def test_a_finished_turn_whose_own_last_call_reaches_the_budget_finishes_though_the_extractor_spends_after_it(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-23: a finish wins when the turn's last call takes the tally to the budget; the memory extractor's
    call after the turn is not the turn's last call (advisor 2026-12-24)."""
    repo = change()
    one_call = 3 * PRICE["input_cost_per_token"] + 2 * PRICE["output_cost_per_token"]
    run_setup = setup(repo, tmp_path, ScriptedModel([Text("done")]))
    result = run_node(
        repo,
        "N01-clarify",
        catalogue=CATALOGUE,
        bundle=bundle,
        ports=Ports(Keys(), Workspace(tmp_path)),
        setup=replace(run_setup, run_budget=one_call / 2),
    )
    assert [s["model"] for s in result.taken.served] == ["harness/bounded", "harness/coding"]
    assert (result.outcome.run, result.outcome.node) == ("succeeded", "awaiting-gates")


def test_one_transient_heartbeat_error_does_not_stop_the_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-24: a transient renewal error retries at the next beat."""
    repo = change()
    calls: list[str] = []

    def flaky(root: Path, node_id: str, run_id: str, **options: Any) -> str:
        calls.append(run_id)
        if len(calls) == 1:
            raise OSError("git push: the remote hung up")
        return heartbeat(root, node_id, run_id, **options)

    result, _, _ = ran(repo, tmp_path, bundle, Streaming(seconds=0.6), heartbeat=flaky, beat=0.1)
    assert result.outcome.run == "succeeded" and len(calls) >= 2


class Held(ScriptedModel):
    """A model whose call holds past a cancel, as a long shell tool does, until it is let go."""

    def __init__(self) -> None:
        super().__init__()
        self.started, self.let_go = threading.Event(), threading.Event()

    async def stream(self, *args: Any, **kwargs: Any) -> Any:
        import asyncio

        yield {"messageStart": {"role": "assistant"}}
        self.started.set()
        while not self.let_go.is_set():  # no event in between: no safe point to stop at
            await asyncio.sleep(0.01)
        yield {"contentBlockStart": {"start": {}}}
        yield {"contentBlockDelta": {"delta": {"text": "done"}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}


def test_a_second_ctrl_c_quits_after_cleanup_and_leaves_the_run_to_its_lease(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-24: the key is revoked and the container stopped, its worktree kept; the end is not written, so
    the node stays running until its lease expires and the next claim takes it over."""
    import _thread

    from sdlc_runtime.turn import Quit

    repo = change()
    model = Held()

    def twice() -> None:
        if model.started.wait(10):
            _thread.interrupt_main()
            time.sleep(0.3)
            _thread.interrupt_main()

    threading.Thread(target=twice).start()
    keys, workspace = Keys(), Workspace(tmp_path)
    try:
        with pytest.raises(Quit):
            ran(repo, tmp_path, bundle, model, keys=keys, workspace=workspace)
    finally:
        model.let_go.set()
    run_id = keys.minted[0].removeprefix("key-")
    assert record(repo, run_id)["status"] == "running"
    n = node(repo, "N01-clarify")
    assert (n["status"], n["claim"]["runId"]) == ("running", run_id)
    assert keys.revoked == keys.minted and workspace.ends == ["stop"]


def test_a_refused_end_with_nothing_spent_writes_nothing_more(change: Callable[..., Path]) -> None:
    from sdlc_runtime.tally import Taken
    from sdlc_worker.run import _lost

    repo = change()
    assert _lost(repo, "run-1", Taken([], 0.0), "refused", catalogue=CATALOGUE, change=None) == "refused"
    assert plan(repo).get("spentUsd", 0) == 0


def test_a_lost_spend_that_cannot_be_written_is_reported_with_the_refusal(change: Callable[..., Path]) -> None:
    from sdlc_runtime.tally import Taken
    from sdlc_worker.run import _lost

    repo = change()  # run-9 has no record
    problem = _lost(repo, "run-9", Taken([], 0.5), "refused", catalogue=CATALOGUE, change=None)
    assert problem.startswith("refused; its spend (0.500000 USD) was not written either: no record of run run-9")


# --- resume: a paused or asked run runs again under its run ID (owner 2026-12-23; SDD §6.1 5a, §6.7) ----------------


def resumed(repo: Path, tmp_path: Path, bundle: Bundle, model: ScriptedModel, **ports: Any) -> Any:
    from sdlc_worker.run import resume_node

    keys, workspace = ports.pop("keys", Keys()), ports.pop("workspace", Workspace(tmp_path))
    run_setup = setup(repo, tmp_path, model, ports.pop("limits", AUTHOR))
    run_setup = replace(run_setup, **ports.pop("setup", {}))
    node_id = ports.pop("node_id", "N01-clarify")
    result = resume_node(
        repo, node_id, catalogue=CATALOGUE, bundle=bundle, ports=Ports(keys, workspace, **ports), setup=run_setup
    )
    return result, keys, workspace


def test_a_run_paused_at_its_limit_reopened_with_raised_limits_finishes_under_its_run_id(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """M06's exit row: "raising the node's limits resumes it". The same run, its served models and spend adding up."""
    from scripted_model import ToolCall

    repo = change()
    reads = ScriptedModel(*[[ToolCall("read_file", {"path": "/workspace/README.md"})]] * 4)
    first, _, _ = ran(repo, tmp_path, bundle, reads, limits=Limits(2, 300))
    assert first.outcome.run == "paused-limit"
    second, keys, workspace = resumed(repo, tmp_path, bundle, ScriptedModel([Text("done")]), limits=Limits(10, 300))
    assert (second.run_id, second.outcome.run, second.outcome.node) == (first.run_id, "succeeded", "awaiting-gates")
    doc = record(repo, first.run_id)
    assert (doc["status"], doc["attempt"], "pausedReason" in doc) == ("succeeded", 1, False)
    both = round(round(first.taken.usd, 6) + second.taken.usd, 6)  # each write keeps USD to 6 places
    assert doc["spend"]["costUsd"] == both and plan(repo)["spentUsd"] == both
    assert keys.revoked == keys.minted == [f"key-{first.run_id}"] and workspace.ends == ["discard"]


def test_a_resume_composed_for_another_model_than_the_records_is_refused_before_anything_is_written(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """D-55, a running node keeps its model; the setup's chain prices that model, so a setup composed for another
    route is refused, never silently corrected (security review 2026-12-24)."""
    from scripted_model import ToolCall

    repo = change()
    reads = ScriptedModel(*[[ToolCall("read_file", {"path": "/workspace/README.md"})]] * 4)
    first, _, _ = ran(repo, tmp_path, bundle, reads, limits=Limits(2, 300))
    economy = {**FIELDS, "model": {"alias": "harness/coding", "route": "harness/economy"}}
    keys = Keys()
    with pytest.raises(RefusedError, match="composed for harness/economy, not the record's harness/coding"):
        resumed(repo, tmp_path, bundle, ScriptedModel(), keys=keys, limits=Limits(10, 300), setup={"fields": economy})
    assert keys.minted == [] and node(repo, "N01-clarify")["status"] == "paused-limit"
    assert record(repo, first.run_id)["status"] == "paused-limit"


def test_a_resumed_turn_records_the_definitions_and_bundle_it_ran_under(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The record describes the run's last turn: its model is the record's, the rest the resumed turn's own."""
    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)  # an asked run: still running
    newer = {**FIELDS, "definitionsCommit": "e" * 40, "policyBundle": "f" * 64}
    result, _, _ = resumed(repo, tmp_path, bundle, ScriptedModel([Text("done")]), setup={"fields": newer})
    assert (result.run_id, result.outcome.run) == ("run-1", "succeeded")
    doc = record(repo, "run-1")
    assert {key: doc[key] for key in newer} == newer


@pytest.mark.parametrize(
    "broken",
    [
        lambda doc: None,  # no record
        lambda doc: {k: v for k, v in doc.items() if k != "model"},  # no model to keep
        lambda doc: {**doc, "runId": "run-2"},  # another run's
        lambda doc: "{not json",
    ],
)
def test_a_resume_without_a_sound_record_of_its_run_is_refused_before_anything_is_written(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, broken: Callable[[dict[str, Any]], Any]
) -> None:
    """Fail closed (security review 2026-12-24): the record names the run's model and spend so far."""
    from sdlc_state.run_records import run_path

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)
    path = repo / run_path("CHG-0001", "run-1")
    doc = broken(json.loads(path.read_text()))
    if doc is None:
        path.unlink()
    else:
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    keys = Keys()
    with pytest.raises(RefusedError, match="run-1"):
        resumed(repo, tmp_path, bundle, ScriptedModel(), keys=keys)
    assert keys.minted == []


@pytest.mark.parametrize(
    ("fetched_as", "why"),
    [
        (lambda doc: {**doc, "model": {"alias": "harness/coding", "route": "harness/economy"}}, "not the record's"),
        (lambda doc: {**doc, "attempt": 0}, "no valid record"),  # invalid
        (lambda doc: None, "no valid record"),  # gone
    ],
)
def test_a_record_the_claims_fetch_changed_is_read_again_and_fails_the_run_before_its_turn(
    change: Callable[..., Path],
    tmp_path: Path,
    bundle: Bundle,
    monkeypatch: pytest.MonkeyPatch,
    fetched_as: Callable[[dict[str, Any]], Any],
    why: str,
) -> None:
    """The plan write fetches first: the record the turn starts from is read again after it (security review
    2026-12-24). One whose model changed, or that is no longer valid, fails the run: its node back to pending with
    no claim, no key minted, and the refusal reported."""
    import sdlc_worker.run as worker
    from sdlc_state.plan_claim import claim as real
    from sdlc_state.run_records import run_path

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)

    def fetched(*args: Any, **kwargs: Any) -> Any:
        claimed = real(*args, **kwargs)
        path = repo / run_path("CHG-0001", "run-1")
        doc = fetched_as(json.loads(path.read_text()))
        if doc is None:
            path.unlink()
        else:
            path.write_text(json.dumps(doc))
        return claimed

    monkeypatch.setattr(worker, "claim", fetched)
    keys = Keys()
    with pytest.raises(RefusedError, match=why):
        resumed(repo, tmp_path, bundle, ScriptedModel(), keys=keys)
    assert keys.minted == []
    assert node(repo, "N01-clarify")["status"] == "pending" and "claim" not in node(repo, "N01-clarify")
    assert record(repo, "run-1")["status"] == "failed"  # the end writes the record it finds valid, else a new one


def test_an_asked_writer_nodes_resume_puts_what_its_renewed_claim_tells_it_first(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Advisor 2026-12-24: the renewed claim checks the fork again (carried D-51 (4)); a parent phase that merged while
    the run waited for its answer gives a note its session never saw."""
    import sdlc_state.plan_claim as claiming
    from sdlc_state.branching import cut_for_claim as real

    repo = change()
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == "N01-clarify").update(status="complete"))
    take(repo, "N02-requirements", run_id="run-1", executor="strands", fields=FIELDS)  # asked: still running
    told = "Merge the change branch into your node branch first."
    monkeypatch.setattr(claiming, "cut_for_claim", lambda root, p, n: [*real(root, p, n), told])
    model = ScriptedModel([Text("done")])
    result, _, workspace = resumed(repo, tmp_path, bundle, model, node_id="N02-requirements")
    assert (result.run_id, result.outcome.run) == ("run-1", "succeeded")
    assert workspace.branches == ["feature/CHG-0001-statements--N02-requirements"]
    assert first_text(model) == f"{told}\n\nWrite the spec for N01-clarify."


def test_a_paused_writer_nodes_resume_puts_what_its_reopen_tells_it_first(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owner 2026-12-24: the reopen checks the fork as a claim does (carried D-51 (4))."""
    import sdlc_state.node_run as node_run
    from sdlc_state.branching import cut_for_claim as real
    from sdlc_state.node_run import RunEnd, end_agent_run

    repo = change()
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == "N01-clarify").update(status="complete"))
    take(repo, "N02-requirements", run_id="run-1", executor="strands", fields=FIELDS)
    pause = RunEnd("paused-limit", "paused-limit", paused_reason="turn-limit", fields=FIELDS)
    end_agent_run(repo, "N02-requirements", "run-1", pause, catalogue=CATALOGUE)
    told = "Merge the change branch into your node branch first."
    monkeypatch.setattr(node_run, "cut_for_claim", lambda root, p, n: [*real(root, p, n), told])
    model = ScriptedModel([Text("done")])
    result, _, _ = resumed(repo, tmp_path, bundle, model, node_id="N02-requirements")
    assert (result.run_id, result.outcome.run) == ("run-1", "succeeded")
    assert first_text(model) == f"{told}\n\nWrite the spec for N01-clarify."


@pytest.mark.parametrize("status", ["pending", "awaiting-gates"])
def test_only_a_paused_or_running_node_resumes(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, status: str
) -> None:
    repo = change()
    if status == "awaiting-gates":
        ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]))
    keys = Keys()
    with pytest.raises(RefusedError, match=f"N01-clarify is {status}"):
        resumed(repo, tmp_path, bundle, ScriptedModel(), keys=keys)
    assert keys.minted == []


def test_a_run_records_itself_and_its_node_for_the_review_readers(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Carried SDD 02 §5, D-27 (owner 2026-12-23): after its claim, the run's session and node records on the run
    volume, which the review readers take with `sessions=` (review-authors.test.ts:137, m22b-hooks.test.ts:233)."""
    from sdlc_state.hook_records import sessions_on_volume
    from sdlc_state.review_sessions import attributed_runs, recorded_runs

    repo = change()
    result, _, _ = ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]))
    sessions = sessions_on_volume(tmp_path / "volume", "CHG-0001")
    runs = recorded_runs(repo, "CHG-0001", sessions=sessions)
    assert [(r["agent"], r["agentRunId"]) for r in runs] == [("orchestrator", result.run_id)]
    assert runs[0]["squadSessionId"] == "SQS-core-01JZ0000000000000000000000"
    assert attributed_runs(repo, "CHG-0001", {"id": "N01-clarify", "agent": "x"}, runs, sessions=sessions) == runs


def test_a_run_whose_records_cannot_be_written_fails_and_sends_its_node_back(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """Owner 2026-12-24: never silent; a run with no record of itself is not attributed later."""
    repo = change()
    (tmp_path / "volume").mkdir(parents=True, exist_ok=True)
    (tmp_path / "volume" / "changes").write_text("not a directory\n")
    result, keys, _ = ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]))
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert keys.revoked == keys.minted


# --- D-70, D-72: the run's spans carry the change's trace, none of its content ----------------------------------------


def test_the_runs_spans_carry_the_changes_trace_and_none_of_its_content(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exit row's markers: one in the turn's input, one in a tool call and its result; the allowlisted export
    holds neither, while the same spans unfiltered do (the control), and every span is under the plan's trace."""
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from scripted_model import ToolCall
    from sdlc_runtime.telemetry import ContentFree, RunTraceIds

    provider = trace.get_tracer_provider()  # the runtime's, as sdlc run installs it (the run_telemetry plugin)
    assert isinstance(provider, TracerProvider) and isinstance(provider.id_generator, RunTraceIds)
    kept, raw = InMemorySpanExporter(), InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(ContentFree(kept)))
    provider.add_span_processor(SimpleSpanProcessor(raw))
    traced = "4bf92f3577b34da6a3ce929d0e0e4736"
    repo = change()
    (tmp_path / "worktree").mkdir(parents=True, exist_ok=True)
    (tmp_path / "worktree" / "notes.md").write_text("RESULT-91c2\n")  # the result the tool returns
    monkeypatch.chdir(tmp_path / "worktree")  # where the local sandbox's shell runs
    # the full marker is only in the result: the call searches for its tail
    model = ScriptedModel([ToolCall("shell", {"command": "grep -r 91c2 ."})], [Text("done")])
    s = replace(
        setup(repo, tmp_path, model),
        prompt="Write the spec for N01-clarify. INPUT-7f3a",
        run=lambda run_id, branch: Run(run_id, "sdlc-core/spec-author", "core", "lite", branch, trace_id=traced),
    )
    result = run_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=Ports(Keys(), Workspace(tmp_path)), setup=s
    )
    assert result.problem is None
    spans = kept.get_finished_spans()
    ours = [s for s in spans if format(s.context.trace_id, "032x") == traced]
    names = {s.name for s in ours}
    assert "sdlc.policy.decision" in names and any(n.startswith("invoke_agent") for n in names)
    assert any(n.startswith("execute_tool") for n in names)  # the tool ran: its result is in the turn
    assert "memory.extract" in names  # Strands' forced root, and its model call, in the trace too
    assert {format(s.context.trace_id, "032x") for s in spans} == {traced}
    exported = "".join(s.to_json() for s in spans)
    assert "INPUT-7f3a" not in exported and "RESULT-91c2" not in exported
    unfiltered = "".join(s.to_json() for s in raw.get_finished_spans())
    assert "INPUT-7f3a" in unfiltered and "RESULT-91c2" in unfiltered  # the control: the turn held both


def with_code_intel(base: Setup, *, build: Callable[[], None] | None = None, servers: Any = None) -> Setup:
    """`base` with what compose adds for code-intel (SDD §6.8): the graph built first, then the server's entry."""

    def agent(started: Started) -> NodeAgent:
        if build is not None:
            build()
        return replace(base.agent(started), mcp_servers=servers)

    return replace(base, agent=agent)


def test_a_graph_that_cannot_be_built_fails_the_run_before_its_first_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The owner (2026-12-25): a required server's failure fails the run; the node goes back to pending, its record
    says failed, and the outcome names the error by its type (never its text)."""
    from sdlc_worker.container import DockerError

    def build() -> None:
        raise DockerError("docker exec failed (1): extract")

    repo, model, keys, workspace = change(), ScriptedModel([Text("done")]), Keys(), Workspace(tmp_path)
    configured = with_code_intel(setup(repo, tmp_path, model), build=build)
    result = run_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=Ports(keys, workspace), setup=configured
    )
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert result.outcome.reason == "the run raised DockerError" and result.problem is None
    assert model.requests == []  # no turn
    assert record(repo, result.run_id)["status"] == "failed" and node(repo, "N01-clarify")["status"] == "pending"
    assert keys.revoked == keys.minted and workspace.ends == ["discard"]


def test_a_code_intel_server_that_does_not_start_fails_the_run_before_its_first_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The entry compose gives (continue_on_error off): a server whose process exits at once raises at load (Strands'
    registry re-raises it as ValueError), where its own default would skip it and run the agent without the tools its
    definition requires. It fails at once, not at the client's 30 s startup timeout. The same entry with Strands'
    default finishes without the server's tools: the flag alone decides."""
    import sys

    servers = {"code-intel": {"command": sys.executable, "args": ["-c", "pass"], "continue_on_error": False}}
    repo, model, keys, workspace = change(), ScriptedModel([Text("done")]), Keys(), Workspace(tmp_path)
    configured = with_code_intel(setup(repo, tmp_path, model), servers=servers)
    started = time.monotonic()
    result = run_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=Ports(keys, workspace), setup=configured
    )
    assert time.monotonic() - started < 15
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert result.outcome.reason == "the run raised ValueError" and model.requests == []
    assert keys.revoked == keys.minted and workspace.ends == ["discard"]
    skipped = {"code-intel": servers["code-intel"] | {"continue_on_error": True}}
    control = ScriptedModel([Text("done")])
    again = run_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=Ports(Keys(), Workspace(tmp_path)),
        setup=with_code_intel(setup(repo, tmp_path, control), servers=skipped),
    )  # fmt: skip
    assert (again.outcome.run, again.outcome.node) == ("succeeded", "awaiting-gates")
    assert not any(name.startswith("code-intel_") for name in control.requests[0].tool_names)


# --- operation keys on resume (REQ-RUN-015, D-95, ADR-0014 decision 1) ----------------------------------------------

PUSH_KEY = "push:feature/CHG-0001-statements:" + "a" * 40
SQS = "SQS-core-01JZ0000000000000000000000"


class LandingGit:
    """A git port whose push reconcile finds `landed` (a SHA, None for nothing, an error to raise), noting when."""

    def __init__(self, landed: str | Exception | None, order: list[str]) -> None:
        self.landed_as, self.order = landed, order

    def landed(self) -> str | None:
        self.order.append("landed")
        if isinstance(self.landed_as, Exception):
            raise self.landed_as
        return self.landed_as


class Landing(Workspace):
    def __init__(self, root: Path, git: LandingGit) -> None:
        super().__init__(root)
        self.git = git

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        return replace(super().prepare(node, run_id, branch, base), git=cast(Any, self.git))


def resumed_with_open_push(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, landed: str | Exception | None
) -> tuple[Path, Any, list[str]]:
    from sdlc_state.operations import begin_operation
    from sdlc_worker.run import resume_node

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)  # an asked run: still running
    begin_operation(repo, "N01-clarify", "run-1", PUSH_KEY, "push", catalogue=CATALOGUE)  # killed after its key
    order: list[str] = []
    run_setup = setup(repo, tmp_path, ScriptedModel([Text("done")]))
    built = run_setup.agent

    def agent(started: Started) -> NodeAgent:
        order.append("build")
        return built(started)

    run_setup = replace(run_setup, agent=agent)
    ports = Ports(Keys(), Landing(tmp_path, LandingGit(landed, order)))
    result = resume_node(repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=ports, setup=run_setup)
    return repo, result, order


def test_a_resumed_runs_open_push_key_is_reconciled_before_its_first_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo, result, order = resumed_with_open_push(change, tmp_path, bundle, "d" * 40)
    assert order == ["landed", "build"]
    assert record(repo, "run-1")["operations"] == [
        {
            **record(repo, "run-1")["operations"][0],
            "result": {"ref": "refs/heads/feature/CHG-0001-statements", "sha": "d" * 40},
        }
    ]
    assert result.outcome.run == "succeeded"


def test_an_open_push_key_with_nothing_landed_is_dropped_on_the_runs_audit_chain(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo, _, order = resumed_with_open_push(change, tmp_path, bundle, None)
    assert order == ["landed", "build"] and record(repo, "run-1")["operations"] == []
    chain = tmp_path / "volume" / "audit" / SQS / "run-1.jsonl"
    dropped = [r for r in map(json.loads, chain.read_text().splitlines()) if r["event"] == "operation-dropped"]
    assert [(r["tool"], r["key"], r["why"], r["agentRunId"], r["changeId"]) for r in dropped] == [
        ("push", PUSH_KEY, "nothing found", "run-1", "CHG-0001")
    ]


def test_a_resume_that_cannot_reconcile_a_key_runs_no_turn_and_keeps_the_key(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    from sdlc_tools import ToolError

    repo, result, order = resumed_with_open_push(change, tmp_path, bundle, ToolError("origin cannot be read"))
    assert order == ["landed"]  # no agent built: nothing sent
    assert (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert [("result" in o) for o in record(repo, "run-1")["operations"]] == [False]


def test_a_resume_with_an_open_push_key_and_no_git_to_reconcile_it_runs_no_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    from sdlc_state.operations import begin_operation
    from sdlc_worker.run import resume_node

    repo = change()
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)
    begin_operation(repo, "N01-clarify", "run-1", PUSH_KEY, "push", catalogue=CATALOGUE)
    model = ScriptedModel([Text("done")])
    ports = Ports(Keys(), Workspace(tmp_path))  # a reader's workspace: no git port
    result = resume_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=ports, setup=setup(repo, tmp_path, model)
    )
    assert result.outcome.run == "failed" and model.requests == []


def resumed_with_open_pr_key(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle, *, github: bool
) -> tuple[Path, Any, list[str], str]:
    """A two-level change's N01 resumed with its change PR's open key (killed after the key): PR #6 is on GitHub with
    that head and base when `github`, the squad's App configured; else the worker has no GitHub."""
    from github_fake import FakeGitHub
    from sdlc_state.github import PullRequest
    from sdlc_state.operations import begin_operation
    from sdlc_worker.run import resume_node
    from test_gate_levels import SLUG, on_github

    repo = change(remote=True)
    take(repo, "N01-clarify", run_id="run-1", executor="strands", fields=FIELDS)
    p = plan(repo)
    key = f"pr_open:{p['branch']}:{p['baseBranch']}"
    begin_operation(repo, "N01-clarify", "run-1", key, "pr_open", catalogue=CATALOGUE)
    on_github(repo)
    order: list[str] = []
    run_setup = setup(repo, tmp_path, ScriptedModel([Text("done")]))
    built = run_setup.agent

    def agent(started: Started) -> NodeAgent:
        order.append("build")
        return built(started)

    gh = FakeGitHub(repo=SLUG, prs=[PullRequest(6, p["branch"], p["baseBranch"], "open", False, head_repo=SLUG)])
    ports = Ports(Keys(), Landing(tmp_path, LandingGit(None, order)), github=gh if github else None)
    result = resume_node(
        repo, "N01-clarify", catalogue=CATALOGUE, bundle=bundle, ports=ports, setup=replace(run_setup, agent=agent)
    )
    return repo, result, order, key


@pytest.mark.usefixtures("earlier_model")  # a two-level change: its change PR is found on GitHub, recorded nowhere
def test_a_resumed_runs_open_pr_key_is_reconciled_from_the_squads_github_before_its_first_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo, _, order, key = resumed_with_open_pr_key(change, tmp_path, bundle, github=True)
    assert order == ["build"]
    [op] = record(repo, "run-1")["operations"]
    assert (op["key"], op["result"]) == (key, {"number": 6, "url": "https://github.com/acme/shop/pull/6"})


@pytest.mark.usefixtures("earlier_model")
def test_a_resume_with_an_open_pr_key_and_no_github_to_reconcile_it_runs_no_turn(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    repo, result, order, _ = resumed_with_open_pr_key(change, tmp_path, bundle, github=False)
    assert order == [] and (result.outcome.run, result.outcome.node) == ("failed", "pending")
    assert [("result" in o) for o in record(repo, "run-1")["operations"]] == [False]


# --- the run's gateway key: asked of the key broker with its limits (ADR-0015 decision 7, SDD §12) ------------------


def test_the_runs_key_is_asked_for_with_its_squad_models_budget_expiry_and_metadata(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The caller composes the squad, models and minutes; the run adds its ID, the run budget less its spend so far,
    and the metadata the gateway's spend logs carry. No gateway MCP server is granted until a run calls one."""
    repo = change()
    result, keys, _ = ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]))
    (ask,) = keys.asks
    assert ask == KeyAsk(
        run_id=result.run_id,
        squad="payments/accounts",
        models=("harness/bounded", "harness/coding"),
        mcp={},
        budget_usd=10.0,
        spent_usd=0.0,
        minutes=135,
        metadata={
            "change": "CHG-0001",
            "node": "N01-clarify",
            "agent": "orchestrator",  # the fixture node's agent
            "squadSession": "SQS-core-01JZ0000000000000000000000",
        },
    )


def test_a_resumed_runs_key_carries_its_spend_so_far_and_one_at_its_budget_mints_none(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """ADR-0015 decision 7: a key minted at a resume does not reset the limit, so its ask carries the run's spend so
    far, which the broker takes off the run budget, or off its ceiling for a run with none. A run already at its
    budget mints no key and ends paused-budget, as the gateway's refusal would (SDD §6.7), never back to pending."""
    from scripted_model import ToolCall

    repo = change()
    reads = ScriptedModel(*[[ToolCall("read_file", {"path": "/workspace/README.md"})]] * 4)
    first, _, _ = ran(repo, tmp_path, bundle, reads, limits=Limits(2, 300))
    spent = record(repo, first.run_id)["spend"]["costUsd"]
    second, keys, _ = resumed(
        repo, tmp_path, bundle, ScriptedModel(*[[ToolCall("read_file", {"path": "/workspace/README.md"})]] * 4),
        limits=Limits(3, 300), setup={"run_budget": spent + 0.5},
    )  # fmt: skip
    assert second.outcome.run == "paused-limit"
    assert (keys.asks[0].budget_usd, keys.asks[0].spent_usd) == (spent + 0.5, spent)  # the broker subtracts
    spent = record(repo, first.run_id)["spend"]["costUsd"]
    third, keys, workspace = resumed(
        repo, tmp_path, bundle, ScriptedModel(), limits=Limits(10, 300), setup={"run_budget": spent}
    )
    assert (third.outcome.run, third.outcome.node) == ("paused-budget", "paused-budget")
    assert keys.minted == [] and node(repo, "N01-clarify")["status"] == "paused-budget"
    assert workspace.prepared == []  # nothing is prepared for a run that cannot spend
    spent = record(repo, first.run_id)["spend"]["costUsd"]
    fourth, keys, _ = resumed(
        repo, tmp_path, bundle, ScriptedModel([Text("done")]), limits=Limits(10, 300), setup={"run_budget": None}
    )
    assert fourth.outcome.run == "succeeded"
    assert (keys.asks[0].budget_usd, keys.asks[0].spent_usd) == (None, spent)  # the ceiling, less what it spent


class StuckKeys(Keys):
    def revoke(self, key: str) -> None:
        raise ConnectionError(f"the broker did not answer for {key}")


def test_a_key_that_cannot_be_revoked_still_cleans_up_and_is_named_by_type(
    change: Callable[..., Path], tmp_path: Path, bundle: Bundle
) -> None:
    """The key ends at its expiry anyway (the container's wall time plus 15 minutes); its workspace is still cleaned
    up, the run's outcome still returned, and the failure named by the error's type, never its text."""
    repo = change()
    keys, workspace = StuckKeys(), Workspace(tmp_path)
    result, _, _ = ran(repo, tmp_path, bundle, ScriptedModel([Text("done")]), keys=keys, workspace=workspace)
    assert (result.outcome.run, result.outcome.node) == ("succeeded", "awaiting-gates")
    assert workspace.ends == ["discard"]
    assert result.unrevoked == "ConnectionError" and "key-" not in result.unrevoked
