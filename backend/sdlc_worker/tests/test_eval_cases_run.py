"""Every carried eval case on the fake model (D-73, owner 2026-12-28: every case is tested on the fake model in M06).

Each case runs once through the eval runner as a real run would: the eval host is built with every agent as a
delegate and every skill, and its scripted model does what the case asks, delegating the case's prompt unchanged to
the agent it names or loading the skill it names. So each case's delegation or skill grader passes only when the
agent is a preset of the host's `subagent` tool, or the skill one its `skills` tool loads; the judge is scripted to
pass. What a real model makes of the case is M10's paid runs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text, ToolCall
from sdlc_core.definitions import load_agents, load_contract, load_skills
from sdlc_core.evals import Case, load_suite
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle
from sdlc_worker.compose import Gateway
from sdlc_worker.evals import HOST, Harness, run_evals
from test_evals_runner import Local, fake

ROOT = Path(__file__).resolve().parents[3]
RULES = json.loads((ROOT / "governance/router-rules.json").read_text())
REGISTER = Model.model_validate(read_data(ROOT / "governance/models.yaml"))
CASES = [c for c in load_suite(ROOT / "evals") if c.stack is None]
AGENT_TYPE = re.compile(r'"agent_type"\\s\*:\\s\*"([a-z0-9-]+:[a-z0-9-]+)"')
SKILL_NAME = re.compile(r'"skill_name"\\s\*:\\s\*"(?:\(\?:[a-z-]+:\)\?)?([a-z0-9-]+)"')


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> Harness:
    bundle: Bundle = approved_bundle(tmp_path_factory.mktemp("approved"))
    agents = load_agents(ROOT / "definitions/agents")
    skills = load_skills(ROOT / "definitions/skills")
    contract = load_contract(ROOT / "definitions/agents")
    return Harness(agents, skills, contract, "a" * 40, Gateway("http://gateway.test", REGISTER, RULES), bundle)


def doing(case: Case) -> list[Any]:
    """The host's first answer: the case's own step, as the grader reads it."""
    [used] = [g for g in case.graders if g.type == "tool_used"]
    if used.tool == "subagent":
        [agent] = AGENT_TYPE.findall(used.input_match or "")
        return [ToolCall("subagent", {"task": case.prompt, "agent_type": agent})]
    [skill] = SKILL_NAME.findall(used.input_match or "")
    return [ToolCall("skills", {"skill_name": skill})]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.dir)
def test_each_case_runs_on_the_eval_host_and_passes_on_the_fake_model(
    case: Case, harness: Harness, tmp_path: Path
) -> None:
    def host() -> ScriptedModel:
        return ScriptedModel(doing(case), [Text("Waiting for the agent.")], [Text("Reported REQ-ACC-010 as asked.")])

    report = run_evals(
        harness,
        [case],
        cap=5.0,
        scratch=tmp_path / "scratch",
        workspace=Local,
        key="key-eval",
        runs=1,
        models=fake(**{HOST: host}),
    )
    [result] = report.results
    [run] = result.runs
    assert run.error is None, run.error
    assert all(g.passed for g in run.graders), [(g.name, g.detail) for g in run.graders if not g.passed]
    assert result.status == "passed"
