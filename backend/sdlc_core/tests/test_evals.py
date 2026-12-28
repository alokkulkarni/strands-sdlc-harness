"""The eval cases and their scoring (carried REQ-QA-003 on Strands, D-73).

The carried runner was `claude plugin eval`, whose scoring has no test in sdlc-harness: these cases are written from
REQ-QA-003's acceptance text. A case is `<suite>/<agent or skills>/<case>/prompt.md` (frontmatter and the prompt) with
its graders in `graders/*.md`, or a stack case's `case.yaml`.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError
from sdlc_core.evals import (
    Budget,
    Case,
    GraderResult,
    Kept,
    RunResult,
    ToolCall,
    exit_code,
    grade_regex,
    grade_tool_used,
    judge_case,
    load_case,
    load_suite,
    runs_for,
)

PROMPT = """---
name: critic-ambiguity
tags: [critic, ambiguity]
max_turns: 8
runs: 1
timeout_seconds: 600
allowed_tools: [Read, Glob, Grep, Agent]
---
Delegate this review to the sdlc-core:critic agent and report its verdict.

Review this change.
"""
USED = """---
type: tool_used
tool: subagent
input_match: '"agent_type"\\s*:\\s*"sdlc-core:critic"'
---
"""
JUDGE = """---
type: llm
---
PASS if the critic asks for the requirement. FAIL otherwise.
"""
STACK = """schema_version: "1.0"
name: java-engineer-green-java
tags: [java-engineer, stack]
context:
  scaffold_script: scaffold.sh
execution:
  prompt: >-
    Delegate this to the sdlc-backend:java-engineer agent.
  max_turns: 60
  timeout_seconds: 2400
  allowed_tools: [Agent, Bash]
"""


def write_case(root: Path, rel: str, prompt: str = PROMPT, graders: dict[str, str] | None = None) -> Path:
    folder = root / rel
    (folder / "graders").mkdir(parents=True)
    (folder / "prompt.md").write_text(prompt, encoding="utf-8")
    for name, text in (graders if graders is not None else {"delegated": USED, "judge": JUDGE}).items():
        (folder / "graders" / f"{name}.md").write_text(text, encoding="utf-8")
    return folder


def write_stack(root: Path, rel: str, requires: str | None = "jdk21\n") -> Path:
    folder = root / rel
    (folder / "graders").mkdir(parents=True)
    (folder / "case.yaml").write_text(STACK, encoding="utf-8")
    (folder / "scaffold.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    (folder / "verify.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    if requires is not None:
        (folder / "requires").write_text(requires, encoding="utf-8")
    (folder / "graders" / "delegated.md").write_text(USED.replace("sdlc-core:critic", "sdlc-backend:java-engineer"))
    (folder / "graders" / "judge.md").write_text(JUDGE)
    return folder


def run(
    *passed: bool, turns: int = 4, cost: float = 0.10, duration: float = 30.0, error: str | None = None
) -> RunResult:
    graders = tuple(GraderResult(name=f"g{i}", passed=p) for i, p in enumerate(passed))
    return RunResult(graders=graders, turns=turns, cost_usd=cost, duration_seconds=duration, error=error)


# --- loading -------------------------------------------------------------------------------------------------


def test_a_prompt_case_loads_its_frontmatter_prompt_and_graders(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    assert case.name == "critic-ambiguity"
    assert case.suite == "sdlc-core"
    assert case.dir == "sdlc-core/critic/ambiguity"
    assert case.prompt.startswith("Delegate this review to the sdlc-core:critic agent")
    assert (case.max_turns, case.runs, case.timeout_seconds) == (8, 1, 600)
    assert case.tags == ("critic", "ambiguity")
    assert case.stack is None
    used, judge = case.graders  # sorted by name
    assert (used.name, used.type, used.tool, used.weight) == ("delegated", "tool_used", "subagent", 1.0)
    assert (judge.name, judge.type) == ("judge", "llm")
    assert judge.criteria == "PASS if the critic asks for the requirement. FAIL otherwise."


def test_a_stack_case_loads_from_case_yaml_with_its_scripts_and_requires(tmp_path: Path) -> None:
    write_stack(tmp_path, "sdlc-backend/java-engineer/green-java")
    case = load_case(tmp_path, tmp_path / "sdlc-backend/java-engineer/green-java")
    assert case.name == "java-engineer-green-java"
    assert case.prompt == "Delegate this to the sdlc-backend:java-engineer agent."
    assert (case.max_turns, case.timeout_seconds) == (60, 2400)
    assert case.stack is not None
    assert (case.stack.scaffold, case.stack.verify, case.stack.requires) == ("scaffold.sh", "verify.sh", ("jdk21",))


def test_a_stack_case_without_requires_needs_nothing(tmp_path: Path) -> None:
    write_stack(tmp_path, "sdlc-backend/java-engineer/green-java", requires=None)
    case = load_case(tmp_path, tmp_path / "sdlc-backend/java-engineer/green-java")
    assert case.stack is not None and case.stack.requires == ()


def test_a_case_may_set_its_own_budget(tmp_path: Path) -> None:
    prompt = PROMPT.replace("runs: 1\n", "runs: 1\nbudget: {turns: 6, cost_usd: 0.5, duration_seconds: 120}\n")
    write_case(tmp_path, "sdlc-core/critic/ambiguity", prompt=prompt)
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    assert case.budget == Budget(turns=6, cost_usd=0.5, duration_seconds=120)


def test_a_regex_grader_carries_its_pattern(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/x/y", graders={"ids": "---\ntype: regex\npattern: 'REQ-[A-Z]+-\\d{3}'\n---\n"})
    (grader,) = load_case(tmp_path, tmp_path / "sdlc-core/x/y").graders
    assert (grader.type, grader.pattern) == ("regex", r"REQ-[A-Z]+-\d{3}")


@pytest.mark.parametrize(
    ("graders", "why"),
    [
        ({}, "no grader"),
        ({"g": "---\ntype: file_exists\n---\n"}, "an unknown grader type"),
        ({"g": "---\ntype: tool_used\ntool: skills\n---\n"}, "tool_used without input_match"),
        ({"g": "---\ntype: regex\npattern: '('\n---\n"}, "a regex that does not compile"),
        ({"g": "---\ntype: llm\n---\n   \n"}, "an llm grader with no criteria"),
        ({"g": "---\ntype: llm\nweight: 0\n---\nPASS if x.\n"}, "a weight that is not positive"),
    ],
)
def test_a_case_that_cannot_be_graded_is_refused(tmp_path: Path, graders: dict[str, str], why: str) -> None:
    write_case(tmp_path, "sdlc-core/x/y", graders=graders)
    with pytest.raises((ValidationError, ValueError)):
        load_case(tmp_path, tmp_path / "sdlc-core/x/y")


def test_a_case_without_a_prompt_or_with_no_runs_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/x/empty", prompt=PROMPT.split("---\nDelegate")[0] + "---\n")
    with pytest.raises((ValidationError, ValueError)):
        load_case(tmp_path, tmp_path / "sdlc-core/x/empty")
    write_case(tmp_path, "sdlc-core/x/none", prompt=PROMPT.replace("runs: 1", "runs: 0"))
    with pytest.raises((ValidationError, ValueError)):
        load_case(tmp_path, tmp_path / "sdlc-core/x/none")


def test_a_suite_loads_every_case_in_order_and_ignores_fixture_folders(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/validator/happy", prompt=PROMPT.replace("critic-ambiguity", "validator-happy"))
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    write_stack(tmp_path, "sdlc-backend/java-engineer/green-java")
    (tmp_path / "sdlc-core/critic/ambiguity/fixtures/sub").mkdir(parents=True)  # a fixture is not a case
    assert [c.name for c in load_suite(tmp_path, "sdlc-core")] == ["critic-ambiguity", "validator-happy"]
    assert [c.name for c in load_suite(tmp_path)] == ["java-engineer-green-java", "critic-ambiguity", "validator-happy"]


def test_case_names_are_unique_across_the_cases_loaded(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/a")
    write_case(tmp_path, "sdlc-core/critic/b")  # same frontmatter name
    with pytest.raises(ValueError, match="critic-ambiguity"):
        load_suite(tmp_path, "sdlc-core")


def test_an_unknown_suite_is_refused(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    with pytest.raises(ValueError, match="sdlc-nope"):
        load_suite(tmp_path, "sdlc-nope")


# --- graders -------------------------------------------------------------------------------------------------


def test_tool_used_passes_on_a_call_of_that_tool_whose_input_matches(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    used = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity").graders[0]
    called = [ToolCall("read", {"path": "a"}), ToolCall("subagent", {"task": "t", "agent_type": "sdlc-core:critic"})]
    assert grade_tool_used(used, called).passed
    assert not grade_tool_used(used, [ToolCall("subagent", {"task": "t", "agent_type": "sdlc-core:validator"})]).passed
    assert not grade_tool_used(used, [ToolCall("skills", {"agent_type": "sdlc-core:critic"})]).passed
    assert not grade_tool_used(used, []).passed


def test_regex_searches_the_final_message(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/x/y", graders={"ids": "---\ntype: regex\npattern: 'REQ-[A-Z]+-\\d{3}'\n---\n"})
    (ids,) = load_case(tmp_path, tmp_path / "sdlc-core/x/y").graders
    assert grade_regex(ids, "covers REQ-HLT-001").passed
    assert not grade_regex(ids, "no requirement").passed


# --- scoring -------------------------------------------------------------------------------------------------


def test_a_run_scores_its_graders_weighted_mean_and_passes_at_the_threshold() -> None:
    assert run(True, True).score == 1.0
    assert run(True, False).score == 0.5
    weighted = RunResult(
        graders=(GraderResult("a", True, weight=4), GraderResult("b", False, weight=1)),
        turns=1,
        cost_usd=0,
        duration_seconds=1,
    )
    assert weighted.score == 0.8 and weighted.passed(0.8)
    assert not run(True, False).passed(0.8)


def test_a_run_that_errored_scores_zero_whatever_its_graders_say() -> None:
    errored = run(True, True, error="the model call failed")
    assert errored.score == 0.0 and not errored.passed(0.8)


def test_a_case_passes_when_two_thirds_of_its_runs_pass_and_its_mean_is_at_least_the_threshold(
    tmp_path: Path,
) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    result = judge_case(case, [run(True, True), run(True, True), run(True, True, True, True, False)])
    assert result.status == "passed"
    assert (result.passes, result.pass_rate) == (3, 1.0)
    two_of_three = judge_case(case, [run(True, True), run(True, True), run(True, False)])
    assert two_of_three.passes == 2 and two_of_three.mean_score == pytest.approx(0.8333, abs=1e-3)
    assert two_of_three.status == "passed"


def test_a_case_fails_below_two_thirds_or_below_the_mean(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    assert judge_case(case, [run(True, True), run(False, False), run(False, False)]).status == "failed"
    # two of three pass, but the third scored 0 and pulls the mean to 0.667
    low = judge_case(case, [run(True, True), run(True, True), run(False, False)])
    assert low.passes == 2 and low.status == "failed"
    assert any("mean" in r for r in low.reasons)


def test_one_run_decides_a_case_validated_for_the_first_time(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    assert judge_case(case, [run(True, True)]).status == "passed"
    assert judge_case(case, [run(True, False)]).status == "failed"


def test_runs_per_case_at_least_three_unless_given(tmp_path: Path) -> None:
    # REQ-QA-003: at least three runs a case. A newly added case's one validating run is asked for (--runs 1): which
    # cases a change adds is the CI selection's to know (carried changed.mjs, M10), never inferred from a missing
    # kept result, which every fresh checkout lacks.
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    assert runs_for(case) == 3
    assert runs_for(case.model_copy(update={"runs": 5})) == 5
    assert runs_for(case, override=1) == 1


def test_medians_of_turns_cost_and_duration_are_reported(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    result = judge_case(
        case, [run(True, turns=3, cost=0.1, duration=10), run(True, turns=9, cost=0.5, duration=50), run(True, turns=5)]
    )
    assert (result.median_turns, result.median_cost_usd, result.median_duration_seconds) == (5, 0.1, 30.0)


@pytest.mark.parametrize(
    ("budget", "turns", "status"),
    [
        (Budget(turns=4), 5, "passed"),  # exactly 25% above is allowed
        (Budget(turns=4), 6, "regressed"),
        (Budget(cost_usd=0.08), 4, "passed"),  # 0.10 is 25% above 0.08: allowed
        (Budget(cost_usd=0.07), 4, "regressed"),
        (Budget(duration_seconds=20), 4, "regressed"),
    ],
)
def test_a_median_more_than_25_percent_above_the_cases_budget_regresses(
    tmp_path: Path, budget: Budget, turns: int, status: str
) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity").model_copy(update={"budget": budget})
    assert judge_case(case, [run(True, turns=turns)]).status == status


def test_a_median_more_than_25_percent_above_the_last_kept_result_regresses(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    kept = Kept(turns=4, cost_usd=0.10, duration_seconds=30)
    assert judge_case(case, [run(True, turns=5)], kept=kept).status == "passed"
    regressed = judge_case(case, [run(True, turns=6)], kept=kept)
    assert regressed.status == "regressed"
    assert any("turns" in r for r in regressed.reasons)


def test_a_failing_case_is_failed_not_regressed(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity").model_copy(update={"budget": Budget(turns=1)})
    assert judge_case(case, [run(False, turns=9)]).status == "failed"


def test_the_exit_code_is_two_at_the_cap_one_for_a_failing_case_else_zero(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    passed, failed = judge_case(case, [run(True)]), judge_case(case, [run(False)])
    regressed = judge_case(case.model_copy(update={"budget": Budget(turns=1)}), [run(True, turns=9)])
    assert exit_code([passed], partial=False) == 0
    assert exit_code([passed, failed], partial=False) == 1
    assert exit_code([regressed], partial=False) == 1
    assert exit_code([passed], partial=True) == 2  # never a green run with cases not evaluated
    assert exit_code([failed], partial=True) == 2
    assert exit_code([], partial=False) == 0


def test_a_case_is_frozen(tmp_path: Path) -> None:
    write_case(tmp_path, "sdlc-core/critic/ambiguity")
    case: Case = load_case(tmp_path, tmp_path / "sdlc-core/critic/ambiguity")
    with pytest.raises(ValidationError):
        case.runs = 9
