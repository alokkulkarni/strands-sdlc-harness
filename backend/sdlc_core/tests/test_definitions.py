"""Agents, skills and profiles from `definitions/` (plan M03: every agent and skill loads).

Agent cases are ported from sdlc-harness `agents.test.ts`, `definitions.test.ts` and `trace-counts-defs.test.ts`.
Skill loading is new here (owner's answer, 2026-12-12): sdlc-harness only copied skill folders, and its plugin-scoped
skill rule (`loader-rules.ts`) goes with the plugins, which are not ported.
"""

import copy
from dataclasses import replace
from pathlib import Path

import pytest
from core_oracle import REPO
from sdlc_core.definitions import (
    LoadedAgent,
    LoadedSkill,
    check_skill_references,
    commits_itself,
    load_agents,
    load_profiles,
    load_skills,
    validate_agent,
    validate_skill,
)

AGENTS = load_agents(REPO / "definitions" / "agents")
IDS = [agent.id for agent in AGENTS]
SKILLS = load_skills(REPO / "definitions" / "skills")


def agent(agent_id: str) -> LoadedAgent:
    return next(a for a in AGENTS if a.id == agent_id)


def with_definition(base: LoadedAgent, **patch: object) -> LoadedAgent:
    return replace(base, definition={**copy.deepcopy(base.definition), **patch})


CRITIC = agent("critic")


# ---- agents (agents.test.ts) ---------------------------------------------------------------------------------


def test_loads_all_29_agents_from_11_plugin_folders_skipping_the_contract() -> None:
    assert len(AGENTS) == 29  # the carried 28 and the eval host (D-73, owner 2026-12-28)
    assert len({a.plugin for a in AGENTS}) == 11
    assert "_contract" not in IDS


def test_keeps_the_prompt_body_without_the_frontmatter() -> None:
    assert any(line.startswith("# ") for line in CRITIC.prompt.splitlines())
    assert "bashAllow:" not in CRITIC.prompt


@pytest.mark.parametrize("loaded", AGENTS, ids=IDS)
def test_every_agent_validates_and_its_id_and_plugin_match_its_path(loaded: LoadedAgent) -> None:
    assert validate_agent(loaded, known_agents=IDS).issues == []
    assert loaded.definition["id"] == loaded.id
    assert loaded.definition["plugin"] == loaded.plugin


def test_rejects_a_description_longer_than_300_characters() -> None:
    result = validate_agent(with_definition(CRITIC, description="x" * 301))
    assert any(i.path == "/description" and "300" in i.message for i in result.issues)


def test_rejects_read_only_with_edit() -> None:
    result = validate_agent(with_definition(CRITIC, tools=[*CRITIC.definition["tools"], "Edit"]))
    assert not result.ok
    assert any(i.path.startswith("/tools") for i in result.issues)


def test_rejects_invokes_without_task_at_tools() -> None:
    orchestrator = agent("orchestrator")
    tools = [t for t in orchestrator.definition["tools"] if t != "Task"]
    result = validate_agent(with_definition(orchestrator, tools=tools))
    assert [(i.rule, i.path) for i in result.issues] == [("schema", "/tools")]


def test_rejects_bash_without_bash_allow() -> None:
    definition = copy.deepcopy(CRITIC.definition)
    del definition["bashAllow"]
    result = validate_agent(replace(CRITIC, definition=definition))
    assert not result.ok
    assert any("bashAllow" in i.path + i.message or "bash_allow" in i.message for i in result.issues)


def test_rejects_a_provider_model_id_instead_of_a_harness_alias() -> None:
    result = validate_agent(with_definition(CRITIC, model="claude-opus-5-5"))
    assert any(i.path == "/model" for i in result.issues)


def test_rejects_an_unknown_invokes_target() -> None:
    result = validate_agent(with_definition(agent("orchestrator"), invokes=["no-such-agent"]), known_agents=IDS)
    assert not result.ok
    assert any(i.rule == "invokes-target" for i in result.issues)


def test_rejects_an_id_or_plugin_that_does_not_match_the_file_path() -> None:
    assert any(i.rule == "path" for i in validate_agent(replace(CRITIC, id="someone-else")).issues)
    assert any(i.rule == "path" for i in validate_agent(replace(CRITIC, plugin="sdlc-other")).issues)


def test_a_definition_that_is_not_a_mapping_is_a_schema_issue() -> None:
    result = validate_agent(replace(CRITIC, definition=["not", "a", "mapping"]))  # type: ignore[arg-type]
    assert not result.ok
    assert all(i.rule == "schema" for i in result.issues)


def test_no_bash_allow_entry_is_a_prefix_of_the_budget_command() -> None:
    # definitions.test.ts: no agent may raise a budget; bashAllow entries are command prefixes.
    for loaded in AGENTS:
        for entry in loaded.definition.get("bashAllow", []):
            assert not "harness plan budget".startswith(entry.strip()), f"{loaded.id}: {entry}"


# commitsItself (DEV-170): an agent commits its own files only when its command list grants `git commit`.
@pytest.mark.parametrize(
    ("bash_allow", "expected"),
    [
        (["harness plan status", "git "], True),
        (["git"], True),
        (["git commit"], True),
        (["  git   commit  -m"], True),
        (["git diff", "git log", "git show"], False),
        (["gitleaks ", "git log"], False),
        (["harness docs diagram", "drawio "], False),
        ([], False),
        (None, False),
    ],
)
def test_commits_itself(bash_allow: list[str] | None, expected: bool) -> None:
    assert commits_itself(bash_allow) is expected


def test_commits_itself_matches_the_catalogue() -> None:
    for agent_id in ["drawio-architect", "critic", "validator", "requirements-analyst", "spec-author"]:
        assert commits_itself(agent(agent_id).definition.get("bashAllow")) is False, agent_id
    for agent_id in ["orchestrator", "java-engineer", "backend-qa", "okf-documenter"]:
        assert commits_itself(agent(agent_id).definition.get("bashAllow")) is True, agent_id


def test_load_agent_files_with_no_frontmatter_fail_to_load(tmp_path: Path) -> None:
    from sdlc_core.load import DataError

    (tmp_path / "sdlc-x").mkdir()
    (tmp_path / "sdlc-x" / "a.md").write_text("# no frontmatter\n")
    with pytest.raises(DataError, match="frontmatter"):
        load_agents(tmp_path)


# ---- skills (new: owner's answer, 2026-12-12) ------------------------------------------------------------------


def test_loads_the_63_skills() -> None:
    assert len(SKILLS) == 63
    assert [s.name for s in SKILLS] == sorted(p.name for p in (REPO / "definitions" / "skills").iterdir())


@pytest.mark.parametrize("skill", SKILLS, ids=[s.name for s in SKILLS])
def test_every_skill_validates(skill: LoadedSkill) -> None:
    assert validate_skill(skill).issues == []
    assert skill.body.strip()


def test_a_skill_whose_name_differs_from_its_folder_fails() -> None:
    skill = SKILLS[0]
    result = validate_skill(replace(skill, definition={**skill.definition, "name": "something-else"}))
    assert [i.rule for i in result.issues] == ["skill-name"]


@pytest.mark.parametrize("description", [None, "", "   ", 42])
def test_a_skill_without_a_description_fails(description: object) -> None:
    skill = SKILLS[0]
    definition = {k: v for k, v in skill.definition.items() if k != "description"}
    if description is not None:
        definition["description"] = description
    assert [i.rule for i in validate_skill(replace(skill, definition=definition)).issues] == ["skill-description"]


def test_a_skill_whose_frontmatter_is_not_a_mapping_fails() -> None:
    result = validate_skill(replace(SKILLS[0], definition="just text"))  # type: ignore[arg-type]
    assert {i.rule for i in result.issues} == {"skill-name", "skill-description"}


def test_skill_folders_without_skill_md_fail_to_load(tmp_path: Path) -> None:
    (tmp_path / "empty-skill").mkdir()
    with pytest.raises(FileNotFoundError):
        load_skills(tmp_path)


def test_every_skill_an_agent_names_exists() -> None:
    assert check_skill_references(AGENTS, SKILLS).issues == []


def test_an_agent_naming_a_missing_skill_fails() -> None:
    critic = with_definition(CRITIC, skills=[*CRITIC.definition.get("skills", []), "no-such-skill"])
    issues = check_skill_references([critic], SKILLS).issues
    assert [(i.rule, i.path) for i in issues] == [("skill-reference", "/agents/critic/skills")]
    assert "no-such-skill" in issues[0].message


# ---- profiles ---------------------------------------------------------------------------------------------------


def test_loads_the_three_profiles_by_name() -> None:
    profiles = load_profiles(REPO / "definitions" / "profiles")
    assert sorted(profiles) == ["lite", "regulated", "smart"]
    assert all(profile["name"] == name for name, profile in profiles.items())


def test_a_profile_whose_name_differs_from_its_file_fails_to_load(tmp_path: Path) -> None:
    (tmp_path / "lite.yaml").write_text((REPO / "definitions" / "profiles" / "regulated.yaml").read_text())
    with pytest.raises(ValueError, match=r"lite\.yaml"):
        load_profiles(tmp_path)


def test_a_profile_that_does_not_validate_fails_to_load(tmp_path: Path) -> None:
    (tmp_path / "lite.yaml").write_text("name: lite\nrequiredGates: [no-such-gate]\n")
    with pytest.raises(ValueError, match=r"lite\.yaml"):
        load_profiles(tmp_path)


# trace-counts-defs.test.ts (DEV-232, REQ-AGT-005): the validator reports trace build's counts and reads files with its
# read tool and `find`, `ls` and `grep` (the owner's 2026-12-22 mapping of Read, Glob and Grep), never counting by hand
# with the shell; its allowlist stays read-only, without `git grep`.
VALIDATOR = agent("validator")


# trace-counts-defs 16
def test_the_validator_names_the_counts_trace_build_prints_and_where_json_puts_them() -> None:
    assert "prints the counts you report" in VALIDATOR.prompt
    assert "`--json`: `counts`" in VALIDATOR.prompt


# trace-counts-defs 20
def test_the_validator_never_counts_by_hand_or_with_the_shell() -> None:
    for words in (
        "never count by hand or with the shell",
        "no `cat`, `wc`, `git grep`, pipes or loops",
        "read files with the `read` tool, and find and search them with `find`, `ls` and `grep`",
        "one plain command each (never piped to count)",
        "never count declarations, tests or cases yourself, not even to cross-check",
    ):
        assert words in VALIDATOR.prompt


# trace-counts-defs 31
def test_the_validator_keeps_its_tools_and_a_read_only_allowlist_without_git_grep() -> None:
    assert VALIDATOR.definition["tools"] == ["Read", "Grep", "Glob", "Bash"]
    assert VALIDATOR.definition["readOnly"] is True
    assert "git grep" not in VALIDATOR.definition["bashAllow"]


# trace-counts-defs 37
def test_the_spec_traceability_skill_points_at_the_same_counts() -> None:
    skill = next(s for s in SKILLS if s.name == "spec-traceability")
    assert "`--json` `counts`" in skill.body
    assert "template title" in skill.body


# ---- agent schema version 2 (ADR-0013: D-42, D-45, D-56, D-62) --------------------------------------------------

# SDD §6.7's starting values per role (D-56; the owner confirmed them, D-64): (maxTurns, maxToolCalls).
STARTING_LIMITS = {
    "reviewer": (60, 200),
    "mapper": (80, 300),
    "documenter": (80, 300),
    "analyst": (100, 300),
    "author": (100, 300),
    "designer": (100, 300),
    "coder": (150, 500),
    "tester": (150, 500),
    "release": (150, 500),
    "orchestrator": (300, 1000),
}


def version_2(base: LoadedAgent, **patch: object) -> LoadedAgent:
    definition = {k: v for k, v in copy.deepcopy(base.definition).items() if k not in ("isolation", "executors")}
    definition = {"schemaVersion": 2, **definition, "limits": {"maxTurns": 60, "maxToolCalls": 200}, **patch}
    return replace(base, definition=definition)


@pytest.mark.parametrize("loaded", AGENTS, ids=IDS)
def test_every_agent_is_at_schema_version_2_without_the_claude_code_and_copilot_fields(loaded: LoadedAgent) -> None:
    assert loaded.definition["schemaVersion"] == 2
    assert "executors" not in loaded.definition
    assert "isolation" not in loaded.definition


@pytest.mark.parametrize("loaded", AGENTS, ids=IDS)
def test_every_agent_starts_at_its_roles_limits(loaded: LoadedAgent) -> None:
    turns, tool_calls = STARTING_LIMITS[loaded.definition["role"]]
    assert loaded.definition["limits"] == {"maxTurns": turns, "maxToolCalls": tool_calls}


def test_a_version_2_definition_validates() -> None:
    assert validate_agent(version_2(CRITIC)).issues == []


def test_a_definition_without_schema_version_2_is_refused() -> None:
    v1 = replace(CRITIC, definition={k: v for k, v in version_2(CRITIC).definition.items() if k != "schemaVersion"})
    assert any(i.path == "/schemaVersion" for i in validate_agent(v1).issues)
    assert not validate_agent(version_2(CRITIC, schemaVersion=1)).ok


@pytest.mark.parametrize(
    "patch",
    [
        {"executors": ["claude-code"]},
        {"isolation": "worktree"},
        {"limits": {"maxTurns": 60}},
        {"limits": {"maxToolCalls": 200}},
        {"limits": {"maxTurns": 0, "maxToolCalls": 200}},
        {"limits": {"maxTurns": 60, "maxToolCalls": 200, "maxTokens": 1}},
        {"limits": None},
    ],
)
def test_a_version_2_definition_refuses_the_removed_fields_and_malformed_limits(patch: dict[str, object]) -> None:
    assert not validate_agent(version_2(CRITIC, **patch)).ok


def test_a_version_2_definition_needs_limits() -> None:
    v2 = version_2(CRITIC)
    without = replace(v2, definition={k: v for k, v in v2.definition.items() if k != "limits"})
    assert any(i.path == "/limits" or "limits" in i.message for i in validate_agent(without).issues)
