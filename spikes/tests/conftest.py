"""Shared fixtures: a throwaway workspace (the "worktree"), a worker canary outside it, and an agent
builder that wires the scripted model and the spike policy plugin into ``create_harness``."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from m01.fake_model import Responder, ScriptedModel  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    """The run's worktree; the process works from it, as the harness's local sandbox does."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "AGENTS.md").write_text("# Product AGENTS.md\nBuild with make.\n")
    previous = Path.cwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(previous)


@pytest.fixture
def worker_dir(tmp_path: Path) -> Path:
    """Where the worker keeps run-local state (sessions, memory): outside the worktree."""
    path = tmp_path / "worker"
    path.mkdir()
    return path


@pytest.fixture
def canary(tmp_path: Path) -> Path:
    """A path no agent may create; tests assert it never appears."""
    return tmp_path / "worker-canary"


@pytest.fixture
def build(worker_dir: Path) -> Callable[..., tuple[Any, ScriptedModel]]:
    from strands_harness import create_harness

    def _build(responder: Responder, *, plugins: list[Any] | None = None, **kwargs: Any) -> tuple[Any, ScriptedModel]:
        model = ScriptedModel(responder)
        options: dict[str, Any] = {
            "model": model,
            "session": {"dir": str(worker_dir / "sessions")},
            "memory": {"dir": str(worker_dir / "memory")},
            "callback_handler": None,
        }
        options.update(kwargs)
        agent = create_harness(plugins=plugins or [], **options)
        return agent, model

    return _build
