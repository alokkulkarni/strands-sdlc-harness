"""The eval host (D-73, owner 2026-12-28): the agent that plays the Claude Code session the carried eval cases ran in.

It delegates to the agent a case names, through a `subagent` tool whose presets are the harness's agents, and loads
the skill a skill case names, so it lists every skill. It is read-only, and no plan template dispatches it: only the
eval runner builds it.
"""

import re
from pathlib import Path

from sdlc_core.definitions import load_agent
from sdlc_core.load import parse_frontmatter
from sdlc_core.schemas import validate_schema

ROOT = Path(__file__).resolve().parents[3]
HOST = ROOT / "definitions/agents/sdlc-core/eval-host.md"


def words() -> str:
    return " ".join(load_agent(HOST).prompt.split())


def test_the_eval_host_is_a_valid_read_only_agent() -> None:
    meta, _ = parse_frontmatter(HOST.read_text(encoding="utf-8"))
    assert validate_schema("agent-definition", meta).ok
    agent = load_agent(HOST)
    assert (agent.id, agent.plugin) == ("eval-host", "sdlc-core")
    assert agent.definition["readOnly"] is True
    # reviewer, not orchestrator: no person's verdict to record, no GitHub or Jira grant, and no stop rule that reads a
    # plan an eval run has none of (require-verdict); its one stop rule (verdict-written) applies only in a change
    assert agent.definition["role"] == "reviewer"
    assert agent.definition["model"] == "harness/orchestrator"
    assert agent.definition["outputs"] == []
    assert "Bash" not in agent.definition["tools"] and "Write" not in agent.definition["tools"]


def test_the_eval_host_lists_every_skill() -> None:
    skills = sorted(p.parent.name for p in (ROOT / "definitions/skills").glob("*/SKILL.md"))
    assert load_agent(HOST).definition["skills"] == skills


def test_no_plan_template_dispatches_the_eval_host() -> None:
    for source in (ROOT / "backend/sdlc_state/src/sdlc_state").glob("*.py"):
        assert not re.search(r"""agent\s*=\s*["']eval-host["']""", source.read_text(encoding="utf-8")), source.name


def test_the_eval_host_delegates_unchanged_and_never_does_the_work_itself() -> None:
    text = words()
    assert "call `subagent` with that agent as its agent type" in text
    assert "the task as the case gives it, unchanged" in text
    assert "report the agent's answer as it is" in text
    assert "load it with the `skills` tool" in text
    assert "Never do the named agent's work yourself" in text
