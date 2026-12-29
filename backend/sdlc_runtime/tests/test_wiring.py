"""How a run's policy engine reads its state (SDD §9.3, §6.7): the run's tally for cost-guard, its plugin's counts for
limit-guard, the worker's readers for the rest, every decision on the run's own chain. One function wires them, so
the worker's run and these cases share it (advisor 2026-12-24)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from policy_bundles import approved_bundle
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import Allow, Call, Deny, Run
from sdlc_policy.state import Limit
from sdlc_runtime.gateway import Served
from sdlc_runtime.tally import PricedTally
from sdlc_runtime.wiring import Readers, Wired, wire
from sdlc_state.audit import RunChain

RUN = Run("run-1", "sdlc-core/spec-author", "core", "lite", "feature/CHG-0001-x")
CHAIN = ["eu.anthropic.claude-sonnet-5-5"]
WRITE = Call("write", {"path": "/workspace/docs/spec.md", "content": "# Spec"})
USAGE = {"inputTokens": 1000, "outputTokens": 200}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


class Counts:
    def __init__(self, *limits: Limit) -> None:
        self.counts = limits

    def limits(self) -> tuple[Limit, ...]:
        return self.counts


def wired(bundle: Bundle, tmp_path: Path, *, run_budget: float | None = None) -> tuple[Wired, PricedTally, Path]:
    worktree = tmp_path / "worktree"
    (worktree / "docs").mkdir(parents=True)
    changes = tmp_path / "coordination" / ".harness" / "changes"
    changes.mkdir(parents=True)
    tally = PricedTally(chain=CHAIN, run_budget=run_budget, plan_spent=0.0, plan_budget=None)
    chain = RunChain.on_volume(tmp_path / "volume", "sess-1", RUN.run_id)
    w = wire(
        bundle,
        run=RUN,
        worktree=worktree,
        git_dir=None,
        chain=chain,
        squad_session_id="sess-1",
        change_id="CHG-0001",
        tally=tally,
        readers=Readers(changes=lambda: changes),
    )
    return w, tally, tmp_path / "volume" / "audit" / "sess-1" / f"{RUN.run_id}.jsonl"


def test_a_write_passes_under_the_runs_limits_and_budget(bundle: Bundle, tmp_path: Path) -> None:
    w, _, _ = wired(bundle, tmp_path, run_budget=10.0)
    w.bind(Counts(Limit("turn", 3, 100), Limit("tool-call", 5, 300)))
    assert w.engine.decide(WRITE, RUN) == Allow()


def test_past_a_limit_the_write_is_denied_by_limit_guard(bundle: Bundle, tmp_path: Path) -> None:
    w, _, _ = wired(bundle, tmp_path, run_budget=10.0)
    w.bind(Counts(Limit("turn", 101, 100), Limit("tool-call", 5, 300)))
    decision = w.engine.decide(WRITE, RUN)
    assert isinstance(decision, Deny) and decision.rule == "limit-guard"


def test_at_the_budget_the_write_is_denied_by_cost_guard_from_the_runs_own_tally(
    bundle: Bundle, tmp_path: Path
) -> None:
    w, tally, _ = wired(bundle, tmp_path, run_budget=0.0001)
    w.bind(Counts(Limit("turn", 3, 100), Limit("tool-call", 5, 300)))
    assert w.engine.decide(WRITE, RUN) == Allow()
    tally.add(RUN, "harness/coding", USAGE, Served(None, CHAIN[0], "bedrock"))
    decision = w.engine.decide(WRITE, RUN)
    assert isinstance(decision, Deny) and decision.rule == "cost-guard"


def test_before_its_plugin_is_bound_a_write_is_denied_never_read_as_no_limits(bundle: Bundle, tmp_path: Path) -> None:
    """Fail closed: an unbound limits reader is an error, which the engine turns into a denial."""
    w, _, _ = wired(bundle, tmp_path, run_budget=10.0)
    assert isinstance(w.engine.decide(WRITE, RUN), Deny)


def test_every_decision_is_on_the_runs_own_chain(bundle: Bundle, tmp_path: Path) -> None:
    w, _, chain = wired(bundle, tmp_path, run_budget=10.0)
    w.bind(Counts(Limit("turn", 3, 100), Limit("tool-call", 5, 300)))
    w.engine.decide(WRITE, RUN)
    lines = [json.loads(line) for line in chain.read_text().splitlines()]
    assert [(r["event"], r["tool"], r["changeId"], r["squadSessionId"]) for r in lines] == [
        ("decision", "write", "CHG-0001", "sess-1")
    ]


def test_a_run_never_writes_another_runs_chain(bundle: Bundle, tmp_path: Path) -> None:
    chain = RunChain.on_volume(tmp_path / "volume", "sess-1", "run-2")
    with pytest.raises(ValueError, match="run run-1 cannot write the chain of run run-2"):
        wire(
            bundle,
            run=RUN,
            worktree=tmp_path,
            git_dir=None,
            chain=chain,
            squad_session_id="sess-1",
            change_id="CHG-0001",
            tally=PricedTally(chain=CHAIN, run_budget=None, plan_spent=0.0, plan_budget=None),
            readers=Readers(),
        )


def test_the_engine_reads_the_runs_git_directory_by_name(
    bundle: Bundle, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker's git directory, given to every decision's `RepoState` (security review of 8f10dc8)."""
    import sdlc_runtime.wiring as wiring
    from sdlc_policy.repo_state import RepoState

    seen: list[object] = []
    real = RepoState

    def spy(*args: object, **kwargs: object) -> object:
        seen.append(kwargs.get("git_dir"))
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(wiring, "RepoState", spy)
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    w = wire(
        bundle,
        run=RUN,
        worktree=worktree,
        git_dir=tmp_path / "run.git",
        chain=RunChain.on_volume(tmp_path / "volume", "sess-1", RUN.run_id),
        squad_session_id="sess-1",
        change_id="CHG-0001",
        tally=PricedTally(chain=CHAIN, run_budget=None, plan_spent=0.0, plan_budget=None),
        readers=Readers(),
    )
    w.bind(Counts())
    w.engine.decide(WRITE, RUN)
    assert seen and set(seen) == {tmp_path / "run.git"}
