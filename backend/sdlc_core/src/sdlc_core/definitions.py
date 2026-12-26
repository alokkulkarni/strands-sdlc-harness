"""Agents, skills and profiles from `definitions/` (SDD §5; plan M03).

Agents are ported from sdlc-harness `packages/core/src/agents.ts` (21adf8c). Skills are checked as the owner
decided for M03: SKILL.md frontmatter names its folder and has a description, and every skill an agent names
exists. Profiles are read by file name and validated as `profile`.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.issues import Issue, Result
from sdlc_core.load import parse_frontmatter, read_data
from sdlc_core.schemas import validate_schema


@dataclass(frozen=True)
class LoadedAgent:
    """A canonical agent: its frontmatter definition plus the markdown body, which is its prompt."""

    id: str
    plugin: str
    file: Path
    definition: dict[str, Any]
    prompt: str


@dataclass(frozen=True)
class LoadedSkill:
    """A skill folder: its SKILL.md frontmatter and body."""

    name: str
    file: Path
    definition: dict[str, Any]
    body: str


def load_agent(file: Path) -> LoadedAgent:
    """Loads `definitions/agents/<plugin>/<agent>.md`; the id and plugin come from the path."""
    definition, prompt = parse_frontmatter(file.read_text(encoding="utf-8"))
    return LoadedAgent(id=file.stem, plugin=file.parent.name, file=file, definition=definition, prompt=prompt)


def load_contract(directory: Path) -> str:
    """The shared agent contract's body (`definitions/agents/_contract.md`), prepended to every agent (D-73)."""
    return parse_frontmatter((directory / "_contract.md").read_text(encoding="utf-8"))[1].strip()


def load_agents(directory: Path) -> list[LoadedAgent]:
    """Every agent under `definitions/agents`: plugin folders only (`_contract.md` is not an agent)."""
    return [
        load_agent(file)
        for plugin in sorted(p for p in directory.iterdir() if p.is_dir())
        for file in sorted(plugin.glob("*.md"))
    ]


def validate_agent(agent: LoadedAgent, *, known_agents: Sequence[str] | None = None) -> Result:
    """The agent-definition schema, plus: id and plugin match the file path, and every `invokes` target is known."""
    issues = list(validate_schema("agent-definition", agent.definition).issues)
    definition = agent.definition
    if not isinstance(definition, dict):  # the schema has said all there is to say
        return Result(issues)
    if definition.get("id") != agent.id or definition.get("plugin") != agent.plugin:
        issues.append(
            Issue(
                "path",
                "/id",
                f"definition {definition.get('plugin')}/{definition.get('id')} does not match its file "
                f"{agent.plugin}/{agent.id}.md",
            )
        )
    if known_agents is not None:
        for target in definition.get("invokes") or []:
            if target not in known_agents:
                issues.append(Issue("invokes-target", "/invokes", f"{agent.id} invokes unknown agent {target}"))
    return Result(issues)


def commits_itself(bash_allow: Sequence[str] | None) -> bool:
    """Whether an agent commits its own files (DEV-170): its command list grants all of git (`git `) or
    `git commit`. The orchestrator commits the files of an agent that does not."""
    for entry in bash_allow or []:
        words = entry.split()
        if words[:1] == ["git"] and (len(words) == 1 or words[1] == "commit"):
            return True
    return False


def load_skill(folder: Path) -> LoadedSkill:
    """Loads `definitions/skills/<name>/SKILL.md`; a folder without one fails."""
    file = folder / "SKILL.md"
    definition, body = parse_frontmatter(file.read_text(encoding="utf-8"))
    return LoadedSkill(name=folder.name, file=file, definition=definition, body=body)


def load_skills(directory: Path) -> list[LoadedSkill]:
    """Every skill folder under `definitions/skills`, in folder order."""
    return [load_skill(folder) for folder in sorted(p for p in directory.iterdir() if p.is_dir())]


def validate_skill(skill: LoadedSkill) -> Result:
    """A skill's frontmatter: `name` equals its folder (`skill-name`) and `description` is non-empty text
    (`skill-description`)."""
    definition = skill.definition if isinstance(skill.definition, dict) else {}
    issues: list[Issue] = []
    if definition.get("name") != skill.name:
        issues.append(Issue("skill-name", "/name", f"SKILL.md names {definition.get('name')}, not {skill.name}"))
    description = definition.get("description")
    if not isinstance(description, str) or not description.strip():
        issues.append(Issue("skill-description", "/description", f"{skill.name} has no description"))
    return Result(issues)


def check_skill_references(agents: Iterable[LoadedAgent], skills: Iterable[LoadedSkill]) -> Result:
    """Every skill an agent names is a skill folder."""
    names = {skill.name for skill in skills}
    issues = [
        Issue("skill-reference", f"/agents/{agent.id}/skills", f"{agent.id} names unknown skill {name}")
        for agent in agents
        for name in agent.definition.get("skills") or []
        if name not in names
    ]
    return Result(issues)


def load_profiles(directory: Path) -> dict[str, Any]:
    """Every `<name>.yaml` under `definitions/profiles`, keyed by name. A profile that does not validate, or
    whose `name` is not its file's, fails to load."""
    profiles: dict[str, Any] = {}
    for file in sorted(directory.glob("*.yaml")):
        data = read_data(file)
        result = validate_schema("profile", data)
        if not result.ok:
            raise ValueError(f"{file.name}: " + "; ".join(f"{i.path} {i.message}" for i in result.issues))
        if data["name"] != file.stem:
            raise ValueError(f"{file.name}: names profile {data['name']}")
        profiles[file.stem] = data
    return profiles
