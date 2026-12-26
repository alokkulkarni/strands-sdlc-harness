"""A node's run end to end on one bare origin, as `sdlc run --local` drives it (SDD §6.1, §6.4, §6.6): the real
claim, heartbeat and end writes on the person's checkout, the real workspace (the fake Docker standing in for the
daemon), the composer with the node's real agent definition, the approved bundle's engine, and a scripted model.
The turn commits the node's output, pushes, reads the plan and finishes; a heartbeat moves the change branch while
it works and again after its push (advisor 2026-12-24). Both branch shapes: a one-branch plan, whose writer works on
the change branch the state writes push to, and a three-level plan, whose writer has a node branch of its own."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scratch import onboarded
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_core.definitions import load_agent, load_skills
from sdlc_core.load import parse_frontmatter, read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle
from sdlc_runtime.build import EXTRACTOR
from sdlc_state.audit import audit_verify
from sdlc_state.hook_records import sessions_on_volume
from sdlc_state.plan_claim import heartbeat
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import active_plan
from sdlc_state.review_sessions import attributed_runs, commit_work, recorded_runs
from sdlc_worker.compose import Definitions, Gateway, Identity, checkout_readers, compose
from sdlc_worker.run import Ports, run_node
from sdlc_worker.workspace import DockerWorkspace, Remote
from test_branches import BRANCH, CATALOGUE, save, three  # noqa: F401 - the three-level change fixture
from test_container import FakeDocker

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
ANALYST = load_agent(ROOT / "definitions/agents/sdlc-core/requirements-analyst.md")
SKILLS = load_skills(ROOT / "definitions/skills")
CONTRACT = parse_frontmatter((ROOT / "definitions/agents/_contract.md").read_text())[1].strip()  # D-73
OUTPUT = "docs/specs/CHG-0001/requirements.md"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S607


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


def ready(repo: Path, node_id: str) -> Path:
    """Every node `node_id` depends on, transitively, complete (as their runs and gates would leave them)."""
    p = active_plan(repo, None).plan
    by = {n["id"]: n for n in p["nodes"]}
    todo, seen = list(by[node_id].get("dependsOn") or []), set()
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            by[n]["status"] = "complete"
            todo.extend(by[n].get("dependsOn") or [])
    save(repo, p, "chore: the node's dependencies done (fixture)")
    return repo


@pytest.fixture
def one_branch(tmp_path: Path) -> Path:
    """A brownfield change: one change branch for every writer (carried D-48), on origin."""
    repo, _ = onboarded(tmp_path / "one", remote=True)
    git(repo, "push", "-q", "origin", "develop")
    plan_create(
        repo, PlanCreateOptions(title="Statements", requested_by="@dev", mode="brownfield"), catalogue=CATALOGUE
    )
    git(repo, "push", "-q", "-u", "origin", BRANCH)
    return ready(repo, "N13-requirements")


@dataclass
class Racing(FakeDocker):
    """The daemon, and the person's worker beating while the run works: at the push's pause the change branch moves
    under the run (a heartbeat), and once the push is done it moves again, so the checkout is behind origin. `run`
    plants the node's output in the worktree, as the agent's write would."""

    repo: Path | None = None
    node_id: str = ""
    pauses: int = 0

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[0] == "run":
            source = next(m for m in args if m.startswith("type=bind") and "target=/workspace" in m)
            worktree = Path(next(p.split("=", 1)[1] for p in source.split(",") if p.startswith("source=")))
            (worktree / OUTPUT).parent.mkdir(parents=True, exist_ok=True)
            (worktree / OUTPUT).write_text("# Requirements\n\n## REQ-X-001 X\n- AC-1: works\n")
        if args[0] == "pause":
            self.pauses += 1
            if self.pauses == 2:  # the push's pause: the commit's was the first
                self.beat(minutes=5)
        done = super().__call__(*args, check=check)
        if args[0] == "unpause" and self.pauses == 2:
            self.beat(minutes=10)
        return done

    def beat(self, *, minutes: int) -> None:
        assert self.repo is not None
        node = next(n for n in active_plan(self.repo, None).plan["nodes"] if n["id"] == self.node_id)
        later = datetime.now(UTC) + timedelta(minutes=minutes)
        heartbeat(self.repo, self.node_id, node["claim"]["runId"], catalogue=CATALOGUE, now=lambda: later)


def scripted(name: str, max_tokens: int) -> Any:
    if name == EXTRACTOR:
        return ScriptedModel(*[[Text("[]")]] * 20)
    return ScriptedModel(
        [ToolCall("commit", {"paths": [OUTPUT], "message": "docs(spec): the requirements"})],
        [ToolCall("push", {})],
        [ToolCall("plan_status", {})],
        [Text("The requirements are written and pushed.")],
    )


def run_locally(repo: Path, tmp_path: Path, bundle: Bundle, node_id: str) -> tuple[Any, Racing]:
    docker = Racing(repo=repo, node_id=node_id)
    volume = tmp_path / "volume"
    setup = compose(
        repo,
        node_id,
        definitions=Definitions(ANALYST, SKILLS, commit="a" * 40, contract=CONTRACT),
        gateway=Gateway("http://gateway.test", REGISTER, RULES),
        bundle=bundle,
        identity=Identity(squad="core", profile="lite", requester="@dev"),
        volume=volume,
        memory_root=tmp_path / "memory",
        repository="org/app",
        squad_session_id="SQS-core-01JZ0000000000000000000000",
        readers=checkout_readers(repo),
        prompt="Write the requirements.",
        models=scripted,
    )
    space = DockerWorkspace(
        docker, volume=volume, remote=Remote.local(repo.parent / "origin.git"), image="sdlc-runner:test",
        proxy="egress-proxy", read_only=False,
    )  # fmt: skip
    keys = Keys()
    ran = run_node(repo, node_id, catalogue=CATALOGUE, bundle=bundle, ports=Ports(keys, space), setup=setup)
    assert keys.revoked == ["key-1"]
    return ran, docker


class Keys:
    def __init__(self) -> None:
        self.revoked: list[str] = []

    def mint(self, run_id: str) -> str:
        return "key-1"

    def revoke(self, key: str) -> None:
        self.revoked.append(key)


def finished(repo: Path, tmp_path: Path, ran: Any, node_id: str, branch: str) -> None:
    origin = repo.parent / "origin.git"
    assert (ran.outcome.run, ran.outcome.node, ran.problem) == ("succeeded", "awaiting-gates", None)
    subject = git(origin, "log", "--format=%s%x09%(trailers:key=Harness-Node,valueonly)", branch)
    assert f"docs(spec): the requirements\t{node_id}" in subject.splitlines()
    assert git(origin, "show", f"{branch}:{OUTPUT}").startswith("# Requirements")
    final = json.loads(git(origin, "show", f"{BRANCH}:.harness/changes/CHG-0001/plan.json"))
    assert next(n for n in final["nodes"] if n["id"] == node_id)["status"] == "awaiting-gates"
    report = audit_verify(repo, folder=tmp_path / "volume" / "audit")
    assert report.ok and report.records > 0, report.failures
    attributed(origin, tmp_path / "volume", ran.run_id, node_id, branch)


def attributed(origin: Path, volume: Path, run_id: str, node_id: str, branch: str) -> None:
    """The review readers, given the run volume's records (`sessions=`), find the run, credit it to its node and
    credit it exactly the commit on origin: neither the heartbeats it rebased onto nor the state writes after it."""
    sessions = sessions_on_volume(volume, "CHG-0001")
    runs = recorded_runs(origin, "CHG-0001", sessions=sessions)
    assert [(r["agent"], r["agentRunId"]) for r in runs] == [("requirements-analyst", run_id)]
    node = {"id": node_id, "agent": "requirements-analyst"}
    assert attributed_runs(origin, "CHG-0001", node, runs, sessions=sessions) == runs
    lines = git(origin, "log", "--format=%H %s", branch).splitlines()
    mine = [line.split()[0] for line in lines if line.endswith(" docs(spec): the requirements")]
    plan = {"baseBranch": "develop", "changeId": "CHG-0001"}
    assert commit_work(origin, plan, lines[0].split()[0], sessions=sessions).commits_of(run_id) == mine


def test_a_one_branch_writer_commits_pushes_past_a_heartbeat_and_ends_on_the_moved_branch(
    one_branch: Path, tmp_path: Path, bundle: Bundle
) -> None:
    ran, docker = run_locally(one_branch, tmp_path, bundle, "N13-requirements")
    assert docker.pauses == 2
    finished(one_branch, tmp_path, ran, "N13-requirements", BRANCH)


def test_a_three_level_writer_commits_and_pushes_its_node_branch_and_ends_on_the_change_branch(
    three: Callable[..., Path],  # noqa: F811 - the fixture imported above
    tmp_path: Path,
    bundle: Bundle,
) -> None:
    repo = ready(three(), "N02-requirements")
    ran, docker = run_locally(repo, tmp_path, bundle, "N02-requirements")
    assert docker.pauses == 2
    finished(repo, tmp_path, ran, "N02-requirements", f"{BRANCH}--N02-requirements")
