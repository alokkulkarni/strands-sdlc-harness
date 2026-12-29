"""The carried eval cases in `evals/` (REQ-QA-003, REQ-RUN-014; D-73, owner 2026-12-27/28).

210 of the 212 prompt cases of sdlc-harness `21adf8c` `evals/` are copied with their scenario and rubric (the two
Copilot cases are not carried: D-01, owner 2026-12-28). Their graders keep
their counterparts on the eval host: "called `Agent` with `subagent_type` <agent>" is "called `subagent` with
`agent_type` <agent>", and "called `Skill` with `skill` <skill>" is "called `skills` with `skill_name` <skill>". Where
a prompt or a judge named an old command (`harness …`, `gh …`), it is rewritten to the rewritten agents' wording, so no
case names one. The eleven stack cases (`case.yaml`) come with the Java case's scaffold and verify (M06 exit) and the
rest's in M10; `model-tasks/cases.json` is the model-tasks MCP server's own (M03).
"""

import re
from pathlib import Path

import pytest
from sdlc_core.definitions import load_agents, load_skills
from sdlc_core.evals import Case, load_suite
from sdlc_core.load import parse_frontmatter
from test_prompts import COMMAND

ROOT = Path(__file__).resolve().parents[3]
EVALS = ROOT / "evals"
AGENTS = {f"{a.plugin}:{a.id}" for a in load_agents(ROOT / "definitions/agents")} - {"sdlc-core:eval-host"}
SKILLS = {s.name for s in load_skills(ROOT / "definitions/skills")}
AGENT_TYPE = re.compile(r'"agent_type"\\s\*:\\s\*"([a-z0-9-]+:[a-z0-9-]+)"')
SKILL_NAME = re.compile(r'"skill_name"\\s\*:\\s\*"(?:\(\?:[a-z-]+:\)\?)?([a-z0-9-]+)"')


def cases() -> list[Case]:
    return [c for c in load_suite(EVALS) if c.stack is None]  # the stack case's own test is below


def ids(case: Case) -> str:
    return case.dir


def test_the_java_stack_case_is_carried_with_its_fixture_red_commit_node_and_graders() -> None:
    # owner 2026-12-28: M06's one paid run; the other ten stack cases are M10's
    [java] = [c for c in load_suite(EVALS) if c.stack is not None]
    assert (java.name, java.dir) == ("java-engineer-green-java", "sdlc-backend/java-engineer/green-java")
    assert java.stack is not None and java.stack.requires == ("jdk21",)
    assert (java.stack.fixture / "pom.xml").is_file() and (java.stack.fixture / "mvnw").is_file()
    assert java.stack.red is not None and (java.stack.red / ".message").is_file()
    assert (java.stack.red / "src/test/java/com/example/accounts/AccountNicknameTest.java").is_file()
    assert (java.stack.node.id, java.stack.node.agent) == ("N09-build-java", "sdlc-backend/java-engineer")
    by_name = {g.name: g for g in java.graders}
    assert set(by_name) == {
        "delegated",
        "tests-not-edited",
        "tests-not-rewritten",
        "plan-file-filled",
        "feat-commit",
        "ran-verify",
        "verified",
    }
    assert (by_name["tests-not-edited"].tool, by_name["tests-not-rewritten"].tool) == ("edit", "write")
    assert by_name["feat-commit"].tool == "commit" and by_name["ran-verify"].tool == "shell"
    assert by_name["verified"].program is not None and "Harness-Node: N09-build-java" in by_name["verified"].program


def test_every_carried_prompt_case_is_here() -> None:
    assert len(cases()) == 210  # 212 upstream; the two Copilot cases not carried (D-01, owner 2026-12-28)
    suites = {c.suite for c in cases()}
    assert suites == {
        "sdlc-backend",
        "sdlc-core",
        "sdlc-design",
        "sdlc-docs",
        "sdlc-governance",
        "sdlc-mobile",
        "sdlc-modernise",
        "sdlc-platform",
        "sdlc-quality",
        "sdlc-release",
        "sdlc-reverse",
        "sdlc-web",
    }


@pytest.mark.parametrize("case", cases(), ids=ids)
def test_each_case_delegates_to_an_agent_or_loads_a_skill_of_the_harness(case: Case) -> None:
    [used] = [g for g in case.graders if g.type == "tool_used"]
    if used.tool == "subagent":
        [agent] = AGENT_TYPE.findall(used.input_match or "")
        assert agent in AGENTS
        assert case.dir.split("/")[1] == agent.split(":")[1]  # the case sits under its agent's folder
    else:
        assert used.tool == "skills" and used.arm is None  # one arm here: no ablation baseline
        [skill] = SKILL_NAME.findall(used.input_match or "")
        assert skill in SKILLS and case.dir.split("/")[1:3] == ["skills", skill]


@pytest.mark.parametrize("case", cases(), ids=ids)
def test_each_case_is_judged_against_its_criteria(case: Case) -> None:
    assert [g.type for g in case.graders if g.type == "llm"] == ["llm"]


def test_one_case_also_checks_the_requirement_ids_in_the_answer() -> None:
    regex = [(c.dir, g.pattern) for c in cases() for g in c.graders if g.type == "regex"]
    assert regex == [("sdlc-core/requirements-analyst/happy", r"REQ-[A-Z]+-\d{3}")]


def eval_texts() -> list[Path]:
    texts = [*EVALS.rglob("*.md"), *EVALS.rglob("case.yaml")]
    return sorted(p for p in texts if "fixtures" not in p.relative_to(EVALS).parts and "red" not in p.parts)


@pytest.mark.parametrize("path", eval_texts(), ids=lambda p: p.relative_to(EVALS).as_posix())
def test_no_case_names_a_harness_gh_or_sdlc_command(path: Path) -> None:
    raw = path.read_text(encoding="utf-8")
    meta, text = parse_frontmatter(raw) if path.suffix == ".md" else (None, raw)
    found = sorted({m.group(0) for m in COMMAND.finditer(f"{meta or ''}\n{text}")})
    assert not found, f"{path.relative_to(ROOT).as_posix()} names {found}"


def test_no_grader_names_a_claude_code_tool_or_field() -> None:
    for path in EVALS.rglob("graders/*.md"):
        meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
        tool, match = (meta or {}).get("tool"), (meta or {}).get("input_match") or ""
        assert tool not in ("Agent", "Skill") and "subagent_type" not in match and '"skill"' not in match, path
