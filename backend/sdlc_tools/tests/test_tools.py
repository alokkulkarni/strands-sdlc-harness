"""The typed tools the M06 exit run needs (owner 2026-12-23: the exit-run minimum; SDD §7): `commit` and `push` through
the worker's git port, and `plan_status`. Each has a Pydantic input schema; none takes a credential or a URL; the
worker supplies the ports, which hold what the tools must not (credentials only in sdlc_worker and sdlc_api, SDD §5).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from gate_hooks import CHANGE, drafted
from sdlc_tools import TOOLS, Context, Opened, ToolError, typed_tools_for


@dataclass
class FakeGit:
    """The worker's git port: what was asked of it."""

    commits: list[tuple[list[str], str]] = field(default_factory=list)
    pushes: int = 0
    refuse: str | None = None

    def commit(self, paths: Sequence[str], message: str) -> str:
        if self.refuse:
            raise ToolError(self.refuse)
        self.commits.append((list(paths), message))
        return "0" * 40

    def push(self) -> str:
        self.pushes += 1
        return "feature/CHG-0001-x"


@dataclass
class FakePulls:
    """The worker's PR port: what was asked of it."""

    opened: list[tuple[str, str]] = field(default_factory=list)
    merged: list[int] = field(default_factory=list)

    def open(self, title: str, body: str) -> Opened:
        self.opened.append((title, body))
        return Opened(7, "feature/CHG-0001-x--p1-requirements", "https://github.com/org/app/pull/7")

    def merge(self, number: int) -> str:
        self.merged.append(number)
        return "d" * 40


def context(root: Path = Path("."), git: FakeGit | None = None, pulls: FakePulls | None = None) -> Context:
    return Context(root=root, change=CHANGE, git=git or FakeGit(), pulls=pulls)


def test_each_tool_has_a_kind_a_description_and_a_closed_input_schema() -> None:
    assert {name: t.kind for name, t in TOOLS.items()} == {
        "commit": "write",
        "push": "write",
        "plan_status": "read",
        "pr_open": "write",
        "merge_request": "write",
    }
    for t in TOOLS.values():
        schema = t.input_schema()
        assert t.description and schema["type"] == "object" and schema.get("additionalProperties") is False
        assert not {"token", "url", "credential", "password"} & set(schema.get("properties", {}))  # SDD §7


def test_commit_passes_its_paths_and_message_to_the_git_port() -> None:
    git = FakeGit()
    assert TOOLS["commit"].call({"paths": ["docs/a.md"], "message": "docs(spec): a"}, context(git=git)) == (
        "committed 000000000000"
    )
    assert git.commits == [(["docs/a.md"], "docs(spec): a")]


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"paths": [], "message": "m"},
        {"paths": ["a"], "message": ""},
        {"paths": [""], "message": "m"},
        {"paths": ["a"], "message": "m", "amend": True},
    ],
)
def test_commit_refuses_arguments_outside_its_schema(arguments: dict[str, object]) -> None:
    git = FakeGit()
    with pytest.raises(ToolError, match="commit: "):
        TOOLS["commit"].call(arguments, context(git=git))
    assert git.commits == []


def test_a_refusal_of_the_port_reaches_the_agent_as_a_tool_error() -> None:
    with pytest.raises(ToolError, match="the container is not frozen"):
        TOOLS["commit"].call(
            {"paths": ["a"], "message": "m"}, context(git=FakeGit(refuse="the container is not frozen"))
        )


def test_push_pushes_the_runs_branch_and_takes_no_argument() -> None:
    git = FakeGit()
    assert TOOLS["push"].call({}, context(git=git)) == "pushed feature/CHG-0001-x"
    assert git.pushes == 1
    with pytest.raises(ToolError, match="push: "):
        TOOLS["push"].call({"remote": "evil"}, context(git=git))


def test_plan_status_reads_the_runs_change(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    shown = TOOLS["plan_status"].call({}, context(root=repo))
    assert f'"changeId": "{CHANGE}"' in shown and '"counts"' in shown and '"nodes"' in shown


def test_typed_tools_for_returns_the_granted_tools_in_order_and_refuses_an_unknown_name() -> None:
    assert [t.name for t in typed_tools_for(["plan_status", "commit"])] == ["commit", "plan_status"]
    with pytest.raises(KeyError, match="pr_edit"):
        typed_tools_for(["pr_edit"])


# --- pr_open and merge_request (D-90: M07 builds them; the orchestrator that calls them is M10's) -------------------


def test_pr_open_opens_the_runs_pr_with_its_title_and_body_and_names_it() -> None:
    pulls = FakePulls()
    shown = TOOLS["pr_open"].call({"title": "N02: the requirements", "body": "Evidence: …"}, context(pulls=pulls))
    assert shown == (
        "PR #7 into feature/CHG-0001-x--p1-requirements, a draft until its gates pass: https://github.com/org/app/pull/7"
    )
    assert pulls.opened == [("N02: the requirements", "Evidence: …")]


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"title": "", "body": "b"},
        {"title": "t" * 257, "body": "b"},
        {"title": "t", "body": "b" * 65537},
        {"title": "t", "body": "b", "base": "main"},  # the base is the plan's, never the agent's
        {"title": "t", "body": "b", "draft": False},
    ],
)
def test_pr_open_refuses_arguments_outside_its_schema(arguments: dict[str, object]) -> None:
    pulls = FakePulls()
    with pytest.raises(ToolError, match="pr_open: "):
        TOOLS["pr_open"].call(arguments, context(pulls=pulls))
    assert pulls.opened == []


def test_merge_request_merges_the_pr_it_names_and_shows_the_merge_commit() -> None:
    pulls = FakePulls()
    assert TOOLS["merge_request"].call({"pr": 3}, context(pulls=pulls)) == f"merged PR #3 ({'d' * 12})"
    assert pulls.merged == [3]


@pytest.mark.parametrize("arguments", [{}, {"pr": 0}, {"pr": "3"}, {"pr": True}, {"pr": 3, "squash": True}])
def test_merge_request_refuses_arguments_outside_its_schema(arguments: dict[str, object]) -> None:
    pulls = FakePulls()
    with pytest.raises(ToolError, match="merge_request: "):
        TOOLS["merge_request"].call(arguments, context(pulls=pulls))
    assert pulls.merged == []


def test_a_run_without_a_pr_port_opens_and_merges_nothing() -> None:
    with pytest.raises(ToolError, match="this run opens no PR"):
        TOOLS["pr_open"].call({"title": "t", "body": "b"}, context())
    with pytest.raises(ToolError, match="this run merges no PR"):
        TOOLS["merge_request"].call({"pr": 3}, context())
