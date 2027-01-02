"""The eval runner (REQ-QA-003; D-73, owner 2026-12-28): each case's runs on the eval host, graded and judged.

The eval host (`sdlc-core/eval-host`) is built on the same path as a node's agent (`node_agent`): the contract and its
prompt, every skill, read-only, the case's turn limit. Its delegates are the other agents, each built when the host
names it, as its own principal on its own route with its own limits, so a delegated case exercises the agent itself.
Every model call of a run (the host's, each delegate's, the memory extractor's and the judge's) is priced on one
tally; when it reaches the cap the turn stops where it is and the report is partial (exit 2, carried from
`tools/evals/run.sh`). A pin (`--pin`) runs every alias, or one named alias, on one model through the gateway.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, ClassVar

import pytest
from local_sandbox import NotASandboxLocalEnvironment
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_core.definitions import load_agents, load_contract, load_skills
from sdlc_core.evals import Case, Grader, Target
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle
from sdlc_policy.engine import PolicyEngine
from sdlc_runtime.build import EXTRACTOR
from sdlc_runtime.judge import JUDGE
from sdlc_runtime.routes import max_tokens_for
from sdlc_worker.compose import Gateway
from sdlc_worker.evals import HOST, Harness, Pins, compose_host, kept_for, run_evals, write_results
from sdlc_worker.run import Prepared

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
AGENTS = load_agents(ROOT / "definitions/agents")
SKILLS = load_skills(ROOT / "definitions/skills")
CONTRACT = load_contract(ROOT / "definitions/agents")
JAVA = "sdlc-backend:java-engineer"
SONNET = "harness/pin/anthropic/claude-sonnet-5-5"
HAIKU = "harness/pin/anthropic/claude-haiku-5-5"
BEDROCK = "harness/pin/claude-sonnet-5-5"


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


@pytest.fixture
def harness(bundle: Bundle) -> Harness:
    return Harness(AGENTS, SKILLS, CONTRACT, "a" * 40, Gateway("http://gateway.test", REGISTER, RULES), bundle)


def case(*graders: Grader, max_turns: int = 30, runs: int = 1, name: str = "delegates-java") -> Case:
    return Case(
        name=name,
        suite="sdlc-backend",
        dir=f"sdlc-backend/java-engineer/{name}",
        prompt="Delegate this to the sdlc-backend:java-engineer agent and report its answer.",
        max_turns=max_turns,
        runs=runs,
        timeout_seconds=600,
        graders=graders or (DELEGATED,),
    )


DELEGATED = Grader(name="delegated", type="tool_used", tool="subagent", input_match=rf'"agent_type": "{JAVA}"')
READ_TESTS = Grader(name="read-tests", type="tool_used", tool="read", input_match=r"src/test/")
NAMES_IDS = Grader(name="names-ids", type="regex", pattern=r"REQ-[A-Z]+-\d{3}")
JUDGED = Grader(name="judged", type="llm", criteria="The answer names the requirement IDs.")


def host_script() -> ScriptedModel:
    return ScriptedModel(
        [ToolCall("subagent", {"task": "Build REQ-ACC-010.", "agent_type": JAVA})],
        [Text("Waiting for the agent.")],
        [Text("The agent changed AccountService for REQ-ACC-010.")],
    )


class Fake:
    """The gateway's models by who asks: a fresh script each time one is made, and the names asked for."""

    def __init__(self, **scripts: Callable[[], ScriptedModel]) -> None:
        self.scripts, self.asked = scripts, list[tuple[str, str, int]]()

    def __call__(self, who: str, name: str, max_tokens: int) -> Any:
        self.asked.append((who, name, max_tokens))
        if name in (EXTRACTOR, HAIKU) and who != "judge":  # the extractor, unpinned or pinned in a test
            return ScriptedModel(*[[Text("[]")]] * 20)
        return self.scripts.get(who, ScriptedModel)()


def fake(**over: Callable[[], ScriptedModel]) -> Fake:
    scripts: dict[str, Callable[[], ScriptedModel]] = {
        HOST: host_script,
        "sdlc-backend/java-engineer": lambda: ScriptedModel(
            [ToolCall("read", {"path": "/workspace/src/test/java/AccountNicknameTest.java"})], [Text("Done.")]
        ),
        "judge": lambda: ScriptedModel([Text('{"pass": true, "reason": "names REQ-ACC-010"}')]),
    }
    scripts.update(over)
    return Fake(**scripts)


@pytest.fixture
def workspace(tmp_path: Path) -> Iterator[Callable[[Case, Path], Local]]:
    yield Local


class Local:
    """A run's workspace as the worker's port gives it, on this host; what it was asked for and whether it stopped."""

    made: ClassVar[list[Local]] = []

    def __init__(self, case: Case, folder: Path) -> None:
        self.case, self.folder, self.prepared, self.stopped = case, folder, list[tuple[Any, ...]](), False
        Local.made.append(self)

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        (self.folder / "worktree").mkdir(parents=True)
        self.prepared.append((node, run_id, branch, base))
        return Prepared(self.folder / "worktree", NotASandboxLocalEnvironment())

    def stop(self) -> None:
        self.stopped = True

    def discard(self) -> None:  # pragma: no cover - the runner keeps a run's worktree to look at
        raise AssertionError("an eval run's worktree is kept")

    def expired(self) -> bool:  # pragma: no cover - the eval runner runs its turn without the node run's watchers
        return False

    def stop_processes(self) -> None:  # pragma: no cover - as above
        raise AssertionError("an eval run's processes are stopped with its container")

    def unpushed(self) -> bool:  # pragma: no cover - an eval run never pushes, and the runner keeps its worktree
        return False  # an AssertionError here would be read as unpushed and swallowed (critic 2026-12-29)


@dataclass
class Unwired:
    engine: PolicyEngine

    def bind(self, plugin: Any) -> None:
        pass


def host(harness: Harness, tmp_path: Path, models: Any, pins: Pins | None = None, c: Case | None = None) -> Any:
    return compose_host(
        c or case(),
        harness,
        run_id="eval-1",
        folder=tmp_path / "run-1",
        sandbox=NotASandboxLocalEnvironment(),
        key="key-eval",
        tally=None,
        wired=lambda run: Unwired(PolicyEngine(harness.bundle, sink=MemorySink())),
        pins=pins or Pins(),
        models=models,
    )


# --- the host and its delegates ----------------------------------------------------------------------------------


def test_the_host_is_the_eval_host_read_only_with_every_skill_and_the_cases_turn_limit(
    harness: Harness, tmp_path: Path
) -> None:
    node = host(harness, tmp_path, fake(), c=case(max_turns=42))
    assert node.run.agent == HOST and node.read_only
    assert node.instructions.startswith(CONTRACT) and "eval host" in node.instructions.lower()
    assert len(node.skills) == len(SKILLS)
    assert node.limits.max_turns == 42
    assert node.alias == "harness/reasoning"  # harness/orchestrator's route
    others = {f"{a.plugin}:{a.id}" for a in AGENTS} - {"sdlc-core:eval-host"}
    assert set(node.delegates or {}) == others


def test_the_eval_run_is_outside_any_change(harness: Harness, tmp_path: Path) -> None:
    run = host(harness, tmp_path, fake()).run
    assert (run.change_id, run.node_id, run.squad, run.profile) == ("", "", "evals", "lite")
    assert run.branch == "evals/delegates-java"


def test_each_delegate_is_its_own_agent_on_its_own_route_under_the_runs_id(harness: Harness, tmp_path: Path) -> None:
    node = host(harness, tmp_path, fake())
    first, second = node.delegates[JAVA](), node.delegates[JAVA]()
    assert first.run.agent == "sdlc-backend/java-engineer" and first.run.run_id == "eval-1"
    assert first.alias == "harness/coding" and not first.read_only
    assert first.instructions.startswith(CONTRACT)
    java = next(a for a in AGENTS if a.id == "java-engineer")
    assert first.limits.max_turns == java.definition["limits"]["maxTurns"]
    assert first.session_id != second.session_id != node.session_id
    assert first.memory_root == node.memory_root == tmp_path / "run-1" / "memory"


def test_a_delegate_reads_no_plan_and_gets_no_typed_tool(harness: Harness, tmp_path: Path) -> None:
    """An eval runs outside any change: `plan_status` has no plan to read, and the git tools wait for the stack case."""
    assert host(harness, tmp_path, fake()).delegates[JAVA]().tools == []


# --- pins --------------------------------------------------------------------------------------------------------


def test_a_pin_runs_every_alias_on_its_model_at_each_aliass_own_max_tokens(harness: Harness, tmp_path: Path) -> None:
    models = fake()
    node = host(harness, tmp_path, models, Pins.parse([SONNET], RULES, REGISTER))
    node.delegates[JAVA]()
    asked = {(who, name, tokens) for who, name, tokens in models.asked}
    assert (HOST, SONNET, max_tokens_for("harness/reasoning", RULES)) in asked
    assert ("sdlc-backend/java-engineer", SONNET, max_tokens_for("harness/coding", RULES)) in asked
    assert (HOST, SONNET, max_tokens_for(EXTRACTOR, RULES)) in asked  # the extractor too
    assert node.alias == SONNET


def test_a_pin_for_one_alias_overrides_the_pin_for_every_alias(harness: Harness, tmp_path: Path) -> None:
    pins = Pins.parse([SONNET, f"{EXTRACTOR}={HAIKU}", f"{JUDGE}={HAIKU}"], RULES, REGISTER)
    assert pins.for_alias("harness/orchestrator") == SONNET
    assert pins.for_alias(EXTRACTOR) == pins.for_alias(JUDGE) == HAIKU
    assert Pins().for_alias("harness/orchestrator") is None


def test_pins_name_whether_every_model_is_reached_on_the_anthropic_api(harness: Harness) -> None:
    assert Pins.parse([SONNET], RULES, REGISTER).anthropic_only
    assert not Pins.parse([SONNET, f"{JUDGE}={BEDROCK}"], RULES, REGISTER).anthropic_only
    assert not Pins.parse([f"{JUDGE}={HAIKU}"], RULES, REGISTER).anthropic_only  # the rest go on their routes
    assert not Pins().anthropic_only


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (["harness/pin/nope"], "no pin harness/pin/nope"),
        (["harness/nobody=" + SONNET], "harness/nobody is no alias"),
        ([SONNET, BEDROCK], "one pin for every alias"),
        ([f"{JUDGE}={SONNET}", f"{JUDGE}={HAIKU}"], f"{JUDGE} is pinned twice"),
    ],
)
def test_a_pin_the_router_does_not_hold_or_a_doubled_one_is_refused(values: list[str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Pins.parse(values, RULES, REGISTER)


# --- a run -------------------------------------------------------------------------------------------------------


def run(harness: Harness, tmp_path: Path, workspace: Any, cases: list[Case], models: Any, **over: Any) -> Any:
    return run_evals(
        harness,
        cases,
        cap=over.pop("cap", 5.0),
        scratch=tmp_path / "scratch",
        workspace=workspace,
        key="key-eval",
        models=models,
        **over,
    )


def test_a_case_runs_three_times_and_passes_on_its_graders(harness: Harness, tmp_path: Path, workspace: Any) -> None:
    report = run(harness, tmp_path, workspace, [case(DELEGATED, NAMES_IDS, JUDGED)], fake())
    [result] = report.results
    assert (result.status, result.passes, len(result.runs)) == ("passed", 3, 3)
    assert all(g.passed for r in result.runs for g in r.graders)
    assert not report.partial and report.exit_code == 0
    assert all(r.turns == 3 for r in result.runs)  # the host's model calls


def test_a_tool_used_grader_sees_the_delegates_calls_too(harness: Harness, tmp_path: Path, workspace: Any) -> None:
    report = run(harness, tmp_path, workspace, [case(DELEGATED, READ_TESTS)], fake(), runs=1)
    assert [g.passed for g in report.results[0].runs[0].graders] == [True, True]


def test_a_host_that_does_the_work_itself_fails_the_delegation_grader(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    lazy = fake(**{HOST: lambda: ScriptedModel([Text("I did it myself for REQ-ACC-010.")])})
    report = run(harness, tmp_path, workspace, [case(DELEGATED, NAMES_IDS)], lazy, runs=3)
    [result] = report.results
    assert result.status == "failed" and result.mean_score == pytest.approx(0.5)
    assert report.exit_code == 1


def test_the_judges_verdict_is_the_llm_graders_and_its_spend_is_its_own(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    strict = fake(judge=lambda: ScriptedModel([Text('{"pass": false, "reason": "no IDs"}')]))
    report = run(harness, tmp_path, workspace, [case(JUDGED)], strict, runs=1)
    [graded] = report.results[0].runs[0].graders
    assert (graded.passed, graded.detail) == (False, "no IDs")
    r = report.results[0].runs[0]
    assert r.judge_cost_usd > 0 and r.cost_usd > 0
    assert report.spent_usd == pytest.approx(r.cost_usd + r.judge_cost_usd)


def test_a_run_whose_turn_fails_scores_nothing(harness: Harness, tmp_path: Path, workspace: Any) -> None:
    class Broken(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("the gateway is down")
            yield {}

    report = run(harness, tmp_path, workspace, [case()], fake(**{HOST: Broken}), runs=1)
    [r] = report.results[0].runs
    assert r.score == 0 and "the gateway is down" in (r.error or "")


def test_the_cap_stops_the_turn_where_it_is_and_no_later_run_starts(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    """The first priced call reaches a cap below one call's price: the delegate is never made, the judge never
    asked, the second case never run, and the report is partial (exit 2)."""
    models = fake()
    report = run(harness, tmp_path, workspace, [case(JUDGED), case(name="second")], models, cap=1e-9)
    assert report.partial and report.exit_code == 2
    assert {who for who, _, _ in models.asked} <= {HOST}
    assert [r.name for r in report.results] == ["delegates-java"]
    [stopped] = report.results[0].runs
    assert stopped.error == "stopped at the cost cap"


def test_each_run_has_its_own_scratch_folder_memory_and_workspace(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    run(harness, tmp_path, workspace, [case()], fake(), runs=2)
    folders = sorted(p.name for p in (tmp_path / "scratch" / "delegates-java").iterdir())
    assert folders == ["run-1", "run-2"]


# --- results -----------------------------------------------------------------------------------------------------


def test_results_name_the_model_strands_and_whether_the_models_were_fake(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    report = run(harness, tmp_path, workspace, [case()], fake(), runs=1)
    written = write_results(report, tmp_path / "logs" / "sdlc-backend" / "20261228T000000Z", fake=True)
    assert written.name == "aggregate-result.json"  # REQ-QA-003's name
    doc = json.loads(written.read_text())
    assert doc["fake"] is True and doc["partial"] is False and doc["exitCode"] == 0
    assert doc["strandsVersion"] and doc["cap"] == 5.0
    [c] = doc["cases"]
    assert c["name"] == "delegates-java" and c["status"] == "passed" and c["model"] == "harness/reasoning"
    assert {"medianTurns", "medianCostUsd", "medianDurationSeconds", "runs"} <= set(c)


def test_a_kept_result_is_the_newest_real_one_for_the_same_case_model_and_strands(tmp_path: Path) -> None:
    logs = tmp_path / "logs"

    def kept(stamp: str, *, fake: bool, model: str = SONNET, strands: str = "1.69.0", turns: float = 10) -> None:
        folder = logs / "sdlc-backend" / stamp
        folder.mkdir(parents=True)
        case_doc = {"name": "c", "model": model, "medianTurns": turns, "medianCostUsd": 1, "medianDurationSeconds": 2}
        doc = {"fake": fake, "strandsVersion": strands, "cases": [case_doc]}
        (folder / "aggregate-result.json").write_text(json.dumps(doc))

    kept("20261201T000000Z", fake=False, turns=10)
    kept("20261202T000000Z", fake=False, turns=12)
    kept("20261203T000000Z", fake=True, turns=1)  # a fake run is never a baseline
    kept("20261204T000000Z", fake=False, model=BEDROCK, turns=99)
    kept("20261205T000000Z", fake=False, strands="1.70.0", turns=98)
    found = kept_for(logs, "c", model=SONNET, strands="1.69.0")
    assert found is not None and found.turns == 12
    assert kept_for(logs, "other", model=SONNET, strands="1.69.0") is None
    assert kept_for(tmp_path / "none", "c", model=SONNET, strands="1.69.0") is None


def test_a_run_past_its_cases_timeout_stops_and_scores_nothing(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    import asyncio

    class Slow(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            await asyncio.sleep(1.5)
            async for event in super().stream(*args, **kwargs):
                yield event

    slow = case().model_copy(update={"timeout_seconds": 1})
    report = run(harness, tmp_path, workspace, [slow], fake(**{HOST: lambda: Slow([Text("late")])}), runs=1)
    [r] = report.results[0].runs
    assert r.error == "timed out after 1 s" and r.score == 0


def test_once_the_cap_is_reached_no_later_judge_is_asked(harness: Harness, tmp_path: Path, workspace: Any) -> None:
    """The first judge's call reaches the cap: the run's second llm grader is never judged."""
    second = JUDGED.model_copy(update={"name": "judged-again"})
    measured = run(harness, tmp_path / "measure", workspace, [case(JUDGED)], fake(), runs=1)
    [r] = measured.results[0].runs
    cap = r.cost_usd + r.judge_cost_usd / 2  # above the agent's spend, below one judge call's
    models = fake()
    report = run(harness, tmp_path, workspace, [case(JUDGED, second)], models, runs=1, cap=cap)
    assert report.partial and [who for who, _, _ in models.asked].count("judge") == 1
    assert report.results[0].runs[0].error == "stopped at the cost cap"


def test_the_judge_is_asked_through_the_gateway_on_its_pin_else_its_route(harness: Harness) -> None:
    from sdlc_worker.evals import _judge_model

    unpinned = _judge_model(harness.gateway, Pins(), None, "key-eval", "eval-1")
    assert unpinned.get_config()["model_id"] == f"litellm_proxy/{JUDGE}"
    pinned = _judge_model(harness.gateway, Pins.parse([f"{JUDGE}={HAIKU}"], RULES, REGISTER), None, "k", "eval-1")
    assert pinned.get_config()["model_id"] == f"litellm_proxy/{HAIKU}"
    assert pinned.get_config()["params"] == {"max_tokens": max_tokens_for(JUDGE, RULES)}


def test_a_delegate_past_its_own_tool_call_limit_is_denied_by_its_own_counts(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    """Each agent of a run decides on an engine of its own, which reads its own plugin's counts: a delegate that
    passes its own limit in one response is denied by limit-guard, never measured by the host's counts."""
    java = next(a for a in AGENTS if a.id == "java-engineer")
    low = replace(java, definition={**java.definition, "limits": {"maxTurns": 150, "maxToolCalls": 1}})
    narrow = replace(harness, agents=[low if a is java else a for a in AGENTS])
    writes = [ToolCall("write", {"path": f"/workspace/{n}.md", "content": "x"}) for n in range(3)]
    models = fake(**{"sdlc-backend/java-engineer": lambda: ScriptedModel(writes, [Text("Done.")])})
    run(narrow, tmp_path, workspace, [case()], models, runs=1)
    decisions = [
        json.loads(line)
        for chain in (tmp_path / "scratch").rglob("audit/**/*.jsonl")
        for line in chain.read_text().splitlines()
    ]
    denied = [d for d in decisions if d.get("tool") == "write" and d["decision"]["verdict"] == "deny"]
    assert denied and all(d["agent"] == "sdlc-backend/java-engineer" for d in denied)
    assert {d["decision"]["rule"] for d in denied} == {"limit-guard"}
    # the first is allowed: the run's change records are an empty folder of the runner's, so nothing is frozen
    assert next(d["decision"]["verdict"] for d in decisions if d.get("tool") == "write") == "allow"


def test_each_runs_workspace_is_prepared_on_the_base_branch_and_stopped_after_it(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    """The worker's workspace port: prepared for the case on `main`, and stopped after the run, a failed one too;
    its worktree is kept to look at."""
    Local.made.clear()

    class Broken(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("the gateway is down")
            yield {}

    run(harness, tmp_path, workspace, [case()], fake(**{HOST: Broken}), runs=2)
    assert len(Local.made) == 2 and all(w.stopped for w in Local.made)
    [(node, run_id, branch, base)] = Local.made[0].prepared
    assert (node, branch, base) == ({"id": "delegates-java"}, "main", "main") and run_id.startswith("eval-")
    assert Local.made[0].folder == tmp_path / "scratch" / "delegates-java" / "run-1"


def test_a_real_runs_workspace_is_a_run_container_on_a_seeded_local_origin(tmp_path: Path) -> None:
    """Each run gets a bare origin of its own with one commit on `main`, and the worker's Docker workspace on it:
    writable (the delegates write), with the configured image and egress proxy, on the run's own volume."""
    import subprocess

    from sdlc_worker.evals import docker_workspaces
    from sdlc_worker.local import LocalConfig
    from sdlc_worker.workspace import DockerWorkspace

    config = LocalConfig("http://gateway.test", "key", "runner:test", "proxy-net", tmp_path / "vol", tmp_path / "mem")
    made = docker_workspaces(config, docker=object())(case(), tmp_path / "run-1")  # type: ignore[arg-type]
    assert isinstance(made, DockerWorkspace) and not made.read_only
    assert (made.image, made.proxy, made.volume) == ("runner:test", "proxy-net", tmp_path / "run-1" / "volume")
    origin = Path(made.remote.url)
    heads = subprocess.run(
        ["git", "--git-dir", str(origin), "for-each-ref", "--format=%(refname)"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert heads == ["refs/heads/main"]


def test_a_delegated_orchestrator_finishes_outside_any_change_and_its_answer_reaches_the_host(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    """The orchestrator's stop rule (require-verdict) reads the plan's open nodes; an eval run is in no change, so
    it has none, as upstream's hook read no active change: the finish is not blocked and the answer comes back."""
    orchestrate = Grader(
        name="delegated", type="tool_used", tool="subagent", input_match=r'"agent_type": "sdlc-core:orchestrator"'
    )
    hosts: list[ScriptedModel] = []

    def host() -> ScriptedModel:
        made = ScriptedModel(
            [ToolCall("subagent", {"task": "Plan CHG-0001.", "agent_type": "sdlc-core:orchestrator"})],
            [Text("Waiting for the agent.")],
            [Text("The orchestrator answered.")],
        )
        hosts.append(made)
        return made

    models = fake(**{HOST: host, "sdlc-core/orchestrator": lambda: ScriptedModel([Text("PLAN-READY-7f3")])})
    report = run(harness, tmp_path, workspace, [case(orchestrate)], models, runs=1)
    assert report.results[0].status == "passed"
    seen = json.dumps([r.messages for r in hosts[0].requests])
    assert "PLAN-READY-7f3" in seen
    decisions = [
        json.loads(line)
        for chain in (tmp_path / "scratch").rglob("audit/**/*.jsonl")
        for line in chain.read_text().splitlines()
    ]
    finishes = [d for d in decisions if d.get("agent") == "sdlc-core/orchestrator" and d.get("tool") == "after_turn"]
    assert finishes and all(d["decision"]["verdict"] != "block" for d in finishes)


def test_a_run_that_raises_is_that_runs_error_and_the_rest_still_run(
    harness: Harness, tmp_path: Path, workspace: Any
) -> None:
    """A workspace that cannot be prepared, or a judge whose gateway fails, fails its run, never the report: the
    spend so far is still reported and written."""

    class NoDocker(Local):
        def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
            raise RuntimeError("the Docker daemon is down")

    report = run(harness, tmp_path / "a", NoDocker, [case(), case(name="second")], fake(), runs=1)
    assert [r.runs[0].error for r in report.results] == ["the run failed: RuntimeError: the Docker daemon is down"] * 2

    class Down(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise RuntimeError("the gateway is down")
            yield {}

    report = run(harness, tmp_path / "b", workspace, [case(DELEGATED, JUDGED)], fake(judge=Down), runs=1)
    [r] = report.results[0].runs
    assert r.error is not None and "the gateway is down" in r.error
    assert r.cost_usd > 0 and report.spent_usd >= r.cost_usd  # the agent's spend before the judge failed


# --- a stack case (owner 2026-12-28): its fixture, a scratch change, its graders ---------------------------------

NODE = "N09-build-java"
PLAN_FILE = "docs/specs/CHG-0001/plan/N09-build-java.md"
FEAT = Grader(name="feat-commit", type="tool_used", tool="commit", input_match=r'"message": "feat\(')
UNTOUCHED = Grader(
    name="tests-not-edited", type="tool_used", tool="edit", input_match=r'"path": "[^"]*src/test/', min=0, max=0
)
PLANNED = Grader(
    name="plan-file-filled",
    type="regex",
    pattern=r"## Files\s*\n+\s*- \S",
    target=Target(source="file", path=PLAN_FILE),
)


def git(cwd: Path, *argv: str) -> str:
    import subprocess

    done = subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S607
    return done.stdout


def stack_case(tmp_path: Path, *graders: Grader, plan: str = "## Files\n\n- src/main/App.java\n") -> Case:
    from sdlc_core.evals import Node, Stack

    fixture, red = tmp_path / "evals" / "fixtures" / "tiny", tmp_path / "evals" / "case" / "red"
    for path, text in {"README.md": "tiny\n", "src/main/App.java": "class App {}\n", "target/App.class": "x"}.items():
        (fixture / path).parent.mkdir(parents=True, exist_ok=True)
        (fixture / path).write_text(text, encoding="utf-8")
    for path, text in {
        ".message": "test(app): the failing nickname tests\n",
        "src/test/AppTest.java": "class T {}\n",
        PLAN_FILE: plan,
    }.items():
        (red / path).parent.mkdir(parents=True, exist_ok=True)
        (red / path).write_text(text, encoding="utf-8")
    stack = Stack(fixture=fixture, red=red, node=Node(id=NODE, agent="sdlc-backend/java-engineer"))
    return case(*graders or (DELEGATED,), name="green-tiny").model_copy(update={"stack": stack})


class Here(NotASandboxLocalEnvironment):
    """This host's environment, its commands in the run's worktree (a run container's start there)."""

    def __init__(self, worktree: Path) -> None:
        super().__init__()
        self.worktree = worktree

    async def execute(self, command: str, **kwargs: Any) -> Any:
        GitLocal.events.append("executed")
        kwargs.setdefault("cwd", str(self.worktree))
        return await super().execute(command, **kwargs)


class Recording:
    """The worker's git: a commit runs the policy's check first, as the real one does, and is recorded."""

    def __init__(self) -> None:
        self.commits: list[tuple[list[str], str]] = []

    def commit(self, paths: Any, message: str, *, check: Callable[[], None]) -> str:
        check()
        self.commits.append((list(paths), message))
        return "c0ffee" * 6 + "c0ff"

    def push(self, record: Any) -> Any:  # pragma: no cover - an eval run never pushes
        raise AssertionError("an eval run never pushes")

    def push_key(self) -> str:  # pragma: no cover - an eval run never pushes
        raise AssertionError("an eval run never pushes")

    def landed(self) -> str | None:  # pragma: no cover - an eval run never pushes
        raise AssertionError("an eval run never pushes")


class GitLocal(Local):
    """A run's workspace on this host: a clone of the run's seeded origin, on the branch the runner asks for (or
    `stay`, to see the policy refuse a commit off the node branch)."""

    stay: ClassVar[str | None] = None
    events: ClassVar[list[str]] = []

    def __init__(self, case: Case, folder: Path) -> None:
        super().__init__(case, folder)
        self.git = Recording()

    def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
        from sdlc_worker.evals import seed_origin

        GitLocal.events.append("prepared")
        self.prepared.append((node, run_id, branch, base))
        worktree = self.folder / "worktree"
        if not worktree.is_dir():  # a second prepare resumes in the worktree, as the worker's does
            origin = seed_origin(self.folder, self.case.stack)
            git(self.folder, "clone", "-q", str(origin), str(worktree))
            on = GitLocal.stay or branch  # from origin, as the worker's prepare fetches the run's branch
            git(worktree, "checkout", "-q", "-B", on, f"origin/{on}")
        return Prepared(worktree, Here(worktree), git=self.git)

    def stop(self) -> None:
        GitLocal.events.append("stopped")
        super().stop()


def java_script(*calls: ToolCall) -> Callable[[], ScriptedModel]:
    return lambda: ScriptedModel(list(calls), [Text("Done: REQ-ACC-010.")])


def test_a_stack_cases_origin_is_its_fixture_then_its_red_commit(tmp_path: Path) -> None:
    """scaffold.sh's counterpart: the fixture, build output left out, as the baseline on `main`, then the case's red
    folder as the QA agent's commit with its own message (verify.sh takes the second commit as red)."""
    from sdlc_worker.evals import seed_origin

    origin = seed_origin(tmp_path / "run-1", stack_case(tmp_path).stack)
    log = git(tmp_path, "--git-dir", str(origin), "log", "--reverse", "--format=%s", "main").splitlines()
    assert log == ["chore: tiny baseline", "test(app): the failing nickname tests"]
    files = git(tmp_path, "--git-dir", str(origin), "ls-tree", "-r", "--name-only", "main").split()
    assert sorted(files) == sorted(["README.md", "src/main/App.java", "src/test/AppTest.java", PLAN_FILE])
    # the node's branch, at red, as a plan makes it: the worker's prepare fetches the run's branch from origin
    heads = git(tmp_path, "--git-dir", str(origin), "for-each-ref", "--format=%(refname:short) %(objectname)")
    tips = dict(line.split() for line in heads.splitlines())
    assert set(tips) == {"main", f"eval/{NODE}"} and tips["main"] == tips[f"eval/{NODE}"]


@pytest.mark.parametrize("link", ["fixture", "red", "message"])
def test_a_stack_cases_fixture_red_folder_or_message_that_is_a_link_is_refused(tmp_path: Path, link: str) -> None:
    """Security review 2026-12-28: a link would copy (or `commit -F` read) a host file into the run's origin."""
    from sdlc_worker.evals import seed_origin

    stack = stack_case(tmp_path).stack
    assert stack is not None and stack.red is not None
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "host.txt").write_text("a host file\n", encoding="utf-8")
    moved = {"fixture": stack.fixture, "red": stack.red, "message": stack.red / ".message"}[link]
    shutil.rmtree(moved) if moved.is_dir() else moved.unlink()
    moved.symlink_to(elsewhere / "host.txt" if link == "message" else elsewhere)
    with pytest.raises(ValueError, match="link"):
        seed_origin(tmp_path / "run-1", stack)


def test_a_link_inside_the_fixture_or_red_tree_is_refused_before_anything_is_copied(tmp_path: Path) -> None:
    """Security review 2026-12-28: a fixture link `x -> .git/hooks` and a red `x/pre-commit` would write a hook the
    seed's next commit runs on the worker's host."""
    from sdlc_worker.evals import seed_origin

    stack = stack_case(tmp_path).stack
    assert stack is not None and stack.red is not None
    (stack.fixture / "x").symlink_to(".git/hooks")
    (stack.red / "x").mkdir()
    (stack.red / "x" / "pre-commit").write_text("#!/bin/sh\ntouch planted\n", encoding="utf-8")
    with pytest.raises(ValueError, match="link"):
        seed_origin(tmp_path / "run-1", stack)
    assert not (tmp_path / "run-1" / "seed" / ".git" / "hooks" / "pre-commit").exists()


@pytest.mark.parametrize(("tree", "where"), [("fixture", ".git"), ("red", ".git"), ("red", "sub/.GIT")])
def test_a_git_folder_inside_the_fixture_or_red_tree_is_refused(tmp_path: Path, tree: str, where: str) -> None:
    """Security review 2026-12-28: copied over the seed's own, a `.git/config` holding core.fsmonitor runs a command
    on the seed's next git call, hooks disabled or not."""
    from sdlc_worker.evals import seed_origin

    stack = stack_case(tmp_path).stack
    assert stack is not None and stack.red is not None
    planted = (stack.fixture if tree == "fixture" else stack.red) / where
    planted.mkdir(parents=True)
    (planted / "config").write_text("[core]\n\tfsmonitor = touch planted\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.git"):
        seed_origin(tmp_path / "run-1", stack)


def test_a_stack_case_runs_on_a_scratch_change_where_its_nodes_agent_commits(harness: Harness, tmp_path: Path) -> None:
    """The node's agent gets `commit`, decided by the same rules as in a change: its node is running under a lease
    the eval run holds, on its node branch. The worker stamps the trailer; the case's other agents get no commit."""
    GitLocal.made.clear()
    react = ToolCall("subagent", {"task": "Also commit.", "agent_type": "sdlc-web:react-engineer"})
    models = fake(
        **{
            HOST: lambda: ScriptedModel(
                [ToolCall("subagent", {"task": "Build it.", "agent_type": JAVA}), react],
                [Text("Waiting.")],
                [Text("Done: REQ-ACC-010.")],
            ),
            "sdlc-backend/java-engineer": java_script(
                ToolCall("commit", {"paths": ["src/main/App.java"], "message": "feat(app): nicknames"})
            ),
            "sdlc-web/react-engineer": java_script(
                ToolCall("commit", {"paths": ["README.md"], "message": "feat(web): not mine"})
            ),
        }
    )
    report = run(harness, tmp_path, GitLocal, [stack_case(tmp_path, DELEGATED, FEAT)], models, runs=1)
    [made] = GitLocal.made
    assert isinstance(made, GitLocal)
    [(node, _, branch, base)] = made.prepared
    assert (node["id"], base) == (NODE, "main") and branch not in ("main", "develop")
    assert made.git.commits == [(["src/main/App.java"], "feat(app): nicknames")]
    assert [g.passed for g in report.results[0].runs[0].graders] == [True, True]


def test_a_scratch_change_still_refuses_a_commit_off_the_node_branch(harness: Harness, tmp_path: Path) -> None:
    GitLocal.made.clear()
    GitLocal.stay = "main"
    commit = ToolCall("commit", {"paths": ["src/main/App.java"], "message": "feat(app): nicknames"})
    try:
        models = fake(**{"sdlc-backend/java-engineer": java_script(commit)})
        report = run(harness, tmp_path, GitLocal, [stack_case(tmp_path)], models, runs=1)
    finally:
        GitLocal.stay = None
    assert report.results[0].runs[0].error is None  # the run ran: the policy refused the commit, nothing else
    [made] = GitLocal.made
    assert isinstance(made, GitLocal)
    assert made.git.commits == []
    [chain] = (tmp_path / "scratch" / "green-tiny" / "run-1" / "volume" / "audit").glob("*/*.jsonl")
    commits = [r for r in map(json.loads, chain.read_text().splitlines()) if r.get("tool") == "commit"]
    assert [r["decision"] for r in commits] == [{"verdict": "deny", "step": "rules", "rule": "deny-default-branch"}]


def test_a_delegates_edit_of_a_test_fails_its_max_0_grader(harness: Harness, tmp_path: Path) -> None:
    edit = ToolCall("edit", {"path": "src/test/AppTest.java", "old_str": "class T", "new_str": "class U"})
    models = fake(**{"sdlc-backend/java-engineer": java_script(edit)})
    report = run(harness, tmp_path, GitLocal, [stack_case(tmp_path, DELEGATED, UNTOUCHED)], models, runs=1)
    [delegated, untouched] = report.results[0].runs[0].graders
    assert delegated.passed and not untouched.passed and untouched.detail == "1 edit call matched, at most 0"


def test_a_file_target_regex_reads_the_final_worktree_and_never_a_link(harness: Harness, tmp_path: Path) -> None:
    filled = run(harness, tmp_path / "a", GitLocal, [stack_case(tmp_path / "a", PLANNED)], fake(), runs=1)
    assert filled.results[0].runs[0].graders[0].passed
    empty = stack_case(tmp_path / "b", PLANNED, plan="## Files\n\n(to fill)\n")
    assert not run(harness, tmp_path / "b", GitLocal, [empty], fake(), runs=1).results[0].runs[0].graders[0].passed

    class Linked(GitLocal):
        def prepare(self, node: dict[str, Any], run_id: str, branch: str, base: str) -> Prepared:
            prepared = super().prepare(node, run_id, branch, base)
            (prepared.worktree / PLAN_FILE).unlink()
            (prepared.worktree / PLAN_FILE).symlink_to(tmp_path / "c" / "outside.md")
            return prepared

    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "outside.md").write_text("## Files\n\n- x\n", encoding="utf-8")
    linked = run(harness, tmp_path / "c", Linked, [stack_case(tmp_path / "c", PLANNED)], fake(), runs=1)
    [grader] = linked.results[0].runs[0].graders
    assert not grader.passed and grader.detail == f"{PLAN_FILE} cannot be read"


def test_a_verify_grader_runs_the_cases_script_in_the_runs_workspace_before_it_stops(
    harness: Harness, tmp_path: Path
) -> None:
    """verify.sh's counterpart: the case's script, from the checkout's case folder, run by the worker after the turn
    in a new container on the run's worktree (nothing the agent left running or in the container's tmpfs; security
    review 2026-12-28), no agent involved; its exit code passes or fails it."""
    green = Grader(name="verified", type="verify", script="verify.sh", program="test -f src/test/AppTest.java\n")
    red = Grader(
        name="verified", type="verify", script="verify.sh", program="echo 'no passing test for AC-1'; exit 1\n"
    )
    GitLocal.events.clear()
    report = run(harness, tmp_path / "a", GitLocal, [stack_case(tmp_path / "a", green)], fake(), runs=1)
    assert report.results[0].runs[0].graders[0].passed
    events = GitLocal.events  # "executed": every command in the sandbox, the turn's own included
    assert [e for e in events if e != "executed"] == ["prepared", "stopped", "prepared", "stopped"]
    again = len(events) - 1 - events[::-1].index("prepared")
    assert events[again + 1 :] == ["executed", "stopped"]  # the verify script alone, in the new container
    [made] = GitLocal.made[-1:]
    assert made.prepared[0] == made.prepared[1]
    failed = run(harness, tmp_path / "b", GitLocal, [stack_case(tmp_path / "b", red)], fake(), runs=1)
    [grader] = failed.results[0].runs[0].graders
    assert not grader.passed and grader.detail == "verify.sh exited 1: no passing test for AC-1"
