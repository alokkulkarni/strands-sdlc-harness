"""The typed tools in a node's agent (SDD §6.2, §7): `as_strands_tool` adapts an `sdlc_tools` tool, and every call of
it passes the policy plugin first, so a call the policy denies never reaches the worker's port."""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import Run
from sdlc_policy.state import Branches, Node
from sdlc_runtime.build import NodeAgent, build_agent
from sdlc_runtime.plugin import Limits, policy_engine
from sdlc_runtime.typed import as_strands_tool
from sdlc_tools import TOOLS, Context, ToolError
from strands.sandbox.not_a_sandbox_local_environment import NotASandboxLocalEnvironment

WRITER = "sdlc-backend/java-engineer"  # its `git` row grants the typed commit and push


@dataclass
class FakeGit:
    commits: list[tuple[list[str], str]] = field(default_factory=list)
    refuse: str | None = None

    def commit(self, paths: Sequence[str], message: str) -> str:
        if self.refuse:
            raise ToolError(self.refuse)
        self.commits.append((list(paths), message))
        return "a" * 40

    def push(self) -> str:
        return "feature/CHG-0001-x"


class Running:
    """A writer's run on its node's branch, N01 running with a live lease, nothing frozen or spent; a commit records
    plain source."""

    def branch(self) -> str | None:
        return "feature/CHG-0001-x"

    def branches(self) -> Branches:
        return Branches(("main", "develop", "release/*"), ("harness-state",))

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        return {p: "class A {}\n" for p in paths}

    def scope(self) -> Mapping[str, Mapping[str, Sequence[str]]]:
        return {}

    def node(self, node_id: str) -> Node | None:
        return Node("running", "java-engineer", "feature/CHG-0001-x", live=True) if node_id == "N01" else None

    def statuses(self) -> Mapping[str, str]:
        return {"N01": "running"}

    def plan_status(self) -> str:
        return "active"

    def verdict_runs(self) -> frozenset[str]:
        return frozenset()

    def unpushed(self) -> int:
        return 0

    def spend(self) -> tuple[()]:
        return ()

    def limits(self) -> tuple[()]:
        return ()

    def frozen(self) -> Mapping[str, str]:
        return {}

    def resolve(self, path: str) -> str | None:
        return path


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    previous = Path.cwd()
    os.chdir(root)
    try:
        yield root
    finally:
        os.chdir(previous)


def agent(bundle: Bundle, tmp_path: Path, git: FakeGit, *turns: list[Any]) -> tuple[Any, ScriptedModel, MemorySink]:
    sink = MemorySink()
    engine = policy_engine(bundle, sink=sink, state=lambda run: Running())
    run = Run("run-t", WRITER, "backend", "lite", "feature/CHG-0001-x", change_id="CHG-0001", node_id="N01")
    context = Context(root=tmp_path, change="CHG-0001", git=git)
    model = ScriptedModel(*turns)
    node = NodeAgent(
        model=model,
        instructions="Commit your work.",
        engine=engine,
        run=run,
        alias="harness/coding",
        sandbox=NotASandboxLocalEnvironment(),
        session_id="run-t",
        session_dir=tmp_path / "volume" / "sessions",
        memory_root=tmp_path / "memory",
        repository="org/app",
        extractor=ScriptedModel(*[[Text("[]")]] * 20),
        limits=Limits(100, 300),
        tools=[as_strands_tool(TOOLS[name], context) for name in ("commit", "push")],
    )
    return build_agent(node), model, sink


def result_of(model: ScriptedModel) -> str:
    return "\n".join(item.get("text", "") for r in model.requests[1].tool_results() for item in r["content"])


def test_an_allowed_commit_reaches_the_workers_git_port(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    git = FakeGit()
    built, model, sink = agent(
        bundle, tmp_path, git, [ToolCall("commit", {"paths": ["src/A.java"], "message": "feat: a"})]
    )
    assert {"commit", "push"} <= set(built.tool_names)
    built("commit it")
    assert git.commits == [(["src/A.java"], "feat: a")]
    assert "committed aaaaaaaaaaaa" in result_of(model)
    assert [(r.tool, r.decision) for r in sink.records][:1] == [("commit", "allow")]


def test_a_commit_the_policy_denies_never_reaches_the_port(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    git = FakeGit()
    call = ToolCall("commit", {"paths": [".harness/changes/CHG-0001/plan.json"], "message": "m"})
    built, _, sink = agent(bundle, tmp_path, git, [call])
    built("commit it")
    assert git.commits == []
    [denied] = [r for r in sink.records if r.tool == "commit"]
    assert (denied.decision, denied.rule) == ("deny", "spec-integrity")


def test_a_refusal_comes_back_as_an_error_result(bundle: Bundle, workspace: Path, tmp_path: Path) -> None:
    git = FakeGit(refuse="the container is not frozen")
    built, model, _ = agent(bundle, tmp_path, git, [ToolCall("commit", {"paths": ["src/A.java"], "message": "m"})])
    built("commit it")
    [result] = model.requests[1].tool_results()
    assert result["status"] == "error" and "the container is not frozen" in result_of(model)


def test_the_tool_spec_is_the_typed_tools_own_schema() -> None:
    tool = as_strands_tool(TOOLS["commit"], Context(root=Path("."), change="CHG-0001", git=FakeGit()))
    assert tool.tool_name == "commit"
    assert tool.tool_spec["inputSchema"]["json"] == TOOLS["commit"].input_schema()
