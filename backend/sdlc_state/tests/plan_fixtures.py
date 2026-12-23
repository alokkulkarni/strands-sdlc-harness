"""Fixtures the plan tests share, loaded as a pytest plugin (`-p plan_fixtures` in pyproject.toml): a second `conftest`
module would clash with sdlc_core's under repo-wide mypy. A `-p` plugin is imported before coverage starts, so this
module imports no `sdlc_*` code at its top: the fixtures import what they use when they run."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """GitHub Actions sets GITHUB_ACTOR and GITHUB_BASE_REF (a pull request's base): every test starts without them, so
    a run in CI reads what a local run reads, and a test that needs either sets it."""
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    yield


@pytest.fixture
def earlier_model(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A plan plan create writes without `branching` keeps the model it had before M04 PR 8c made a greenfield plan
    three-level (one change branch and PR): the tests of that model's mechanics plan it, as a plan written before keeps
    its model (carried owner decision 121; upstream's earlier-model.ts)."""
    import sdlc_state.plan_create

    monkeypatch.setattr(sdlc_state.plan_create, "new_plan_model", lambda plan: plan)
    yield


@pytest.fixture
def change(tmp_path: Path) -> Callable[..., Path]:
    """An onboarded repository with CHG-0001 "Statements" planned by @dev (upstream's `change`); with `remote`, a bare
    origin too."""

    from scratch import onboarded
    from sdlc_state.catalogue import load_catalogue
    from sdlc_state.plan_create import PlanCreateOptions, plan_create

    catalogue = load_catalogue(Path(__file__).resolve().parents[3] / "definitions")

    def make(*, remote: bool = False) -> Path:
        repo, _ = onboarded(tmp_path / f"scratch-{remote}", remote=remote)
        plan_create(repo, PlanCreateOptions(title="Statements", requested_by="@dev"), catalogue=catalogue)
        return repo

    return make
