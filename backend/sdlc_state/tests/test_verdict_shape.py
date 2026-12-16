"""The reviewers' skills carry the verdict's shape, read from the gate-verdict schema, and a valid example (carried
DEV-210; REQ-GOV-006; carried SDD 02 §5).

Ported from sdlc-harness `21adf8c` `packages/cli/test/verdict-example.test.ts`, each case citing its upstream line. Not
here: the skills' and definitions' command prose (`harness gate record --node <id> --gate … --file <path>`, the
`\\u0027` rule, the docs-valid pipe through `.harness/tmp/<node>-record-input.json`; verdict-example.test.ts:53's
last two lines and 99's pipe lines): the `sdlc` commands replace them when the prompts are rewritten for the runtime
(M06).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from sdlc_core.schemas import validate_schema
from sdlc_state.verdict_shape import summary_limit, verdict_shape

DEFINITIONS = Path(__file__).resolve().parents[3] / "definitions"


def skill(name: str) -> str:
    return (DEFINITIONS / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def definition(path: str) -> str:
    return (DEFINITIONS / "agents" / path).read_text(encoding="utf-8")


def example(md: str) -> dict[str, Any]:
    """The JSON example between the skill's verdict-example markers."""
    m = re.search(r"<!-- verdict-example -->\n```json\n([\s\S]*?)\n```", md)
    assert m, "the skill has a verdict example"
    found: dict[str, Any] = json.loads(m.group(1))
    return found


def filled(v: dict[str, Any]) -> dict[str, Any]:
    """What gate record adds before it validates (carried SDD 02 §5): change, node, gate, time, and a review's session
    and authors."""

    def session(agent: str, run: str) -> dict[str, str]:
        return {
            "squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
            "changeId": "CHG-0001",
            "agent": agent,
            "agentRunId": run,
        }

    review = v.get("reviewer", {}).get("kind") == "agent"
    out = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": "N09-build-java",
        "gate": "critic-verdict",
        "createdAt": "2026-11-09T12:00:00.000Z",
        **v,
        "reviewer": {
            **v["reviewer"],
            **({"session": session(v["reviewer"]["id"], "r1"), "modelAlias": "harness/critic"} if review else {}),
        },
    }
    if review and "authors" not in v:
        out["authors"] = [session("java-engineer", "a1")]
    return out


# verdict-example.test.ts:53 (the shape and the example's halves)
@pytest.mark.parametrize(
    ("name", "kind"), [("critique-rubric", "agent"), ("security-gates", "tool"), ("spec-traceability", "tool")]
)
def test_the_shape_is_the_schemas_and_the_example_is_valid_once_filled(name: str, kind: str) -> None:
    md = skill(name)
    assert verdict_shape() in md
    v = example(md)
    assert v["reviewer"]["kind"] == kind
    assert validate_schema("gate-verdict", filled(v)).issues == []


# verdict-example.test.ts:64
def test_the_shape_names_every_allowed_value_of_the_schema() -> None:
    shape = verdict_shape()
    for s in ("pass, changes-required or fail", "blocker, major, minor or info", "agent or tool"):
        assert s in shape
    assert "verdict, reviewer, authors, reviewedCommit, summary and findings" in shape
    assert "at most 1000 characters" in shape
    assert summary_limit() == 1000


# verdict-example.test.ts:76
@pytest.mark.parametrize("name", ["critic", "validator", "security-reviewer"])
def test_the_reviewers_point_at_their_skills_example(name: str) -> None:
    assert re.search(r"the verdict example in the `[a-z-]+` skill", definition(f"sdlc-core/{name}.md"))


# verdict-example.test.ts:95
@pytest.mark.parametrize(
    ("name", "agent"),
    [
        ("critique-rubric", "critic"),
        ("security-gates", "security-reviewer"),
        ("spec-traceability", "validator"),
        ("okf-authoring", "okf-documenter"),
    ],
)
def test_the_examples_reviewer_id_is_the_recording_agent(name: str, agent: str) -> None:
    assert example(skill(name))["reviewer"]["id"] == agent


# verdict-example.test.ts:99 (the shape and the example's halves)
def test_okf_authoring_carries_the_shape_and_a_valid_docs_valid_attestation() -> None:
    md = skill("okf-authoring")
    assert verdict_shape() in md
    v = example(md)
    assert v["reviewer"]["kind"] == "tool"
    assert validate_schema("gate-verdict", {**filled(v), "gate": "docs-valid", "node": "N14-docs"}).issues == []
    assert "never the tool's name" in md


# verdict-example.test.ts:116
def test_the_recording_agents_say_the_id_is_theirs_never_a_tools_name() -> None:
    docs = definition("sdlc-docs/okf-documenter.md")
    assert "the verdict example in the `okf-authoring` skill" in docs
    assert 'reviewer: { kind: "tool", id: "okf-documenter" }' in docs
    for md, agent in [
        (docs, "okf-documenter"),
        (definition("sdlc-core/validator.md"), "validator"),
        (definition("sdlc-core/security-reviewer.md"), "security-reviewer"),
    ]:
        assert re.search(
            rf"`reviewer\.id` is `{agent}`, you, the recording agent, also for `kind: tool`: never a tool's name", md
        ), agent
