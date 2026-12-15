"""The platform and its squads, single-team mode only (carried SDD 12 §8; REQ-SQD-001 and -002 are M13).

Ported from sdlc-harness `21adf8c` `packages/cli/src/platform.ts`: `.harness/platform.yaml` and the squad files it
lists under `.harness/`, each checked against its schema, and each squad file's own checks. Platform mode
(`HARNESS_PLATFORM_REPO`) and the checks across squads (path ownership, repositories, Jira projects) come with
squads in M13 (owner, 2026-12-15).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_yaml
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.git import GitError, safe_git

PLATFORM_FILE = ".harness/platform.yaml"
PREFIX = ".harness/"
MAX_BYTES = 2 * 1024 * 1024
MAX_SQUADS = 50  # what one platform holds
MAX_PATTERN = 200

# The how-to when a deciding role of a regulated platform lists no GitHub login (sdlc-harness owner decision 59).
NO_LOGIN = (
    "the regulated profile needs at least one GitHub login (@login) here: every regulated approval is a GitHub review "
    "by a listed login (carried owner decision 59), and jira: entries are contacts in Jira that approve no "
    "GitHub-reviewed gate, while teams are not resolved, so neither counts; add the person's GitHub login (jira: "
    "entries may stay beside it)"
)


@dataclass(frozen=True)
class Got:
    """A file read: its text, or why there is none."""

    text: str | None = None
    problem: str | None = None


Reader = Callable[[str], Got]


@dataclass(frozen=True)
class Problem:
    text: str
    squads: tuple[str, ...] = ()  # none: the whole platform


@dataclass
class SquadEntry:
    file: str
    id: str
    data: dict[str, Any] | None = None


@dataclass
class PlatformSet:
    platform: dict[str, Any] | None = None
    squads: list[SquadEntry] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


def mapping(x: object) -> dict[str, Any]:
    """`x` when it is a mapping, else an empty one: a file's odd shape is reported by its schema, never raised."""
    return x if isinstance(x, dict) else {}


NOT_UTF8 = "is not UTF-8 text"


def _inside(base: str, path: str) -> bool:
    return path == base or path.startswith(base + os.sep)


def repo_file(root: Path | str, file: str, max_bytes: int = MAX_BYTES) -> Got:
    """A file of the checkout: inside the repository, through links too, a regular file, bounded."""
    if not file:
        return Got(problem="is not set")
    base = os.path.realpath(root)
    path = os.path.normpath(os.path.join(base, file))
    if not _inside(base, path):
        return Got(problem="is outside the repository")
    if not os.path.exists(path):
        return Got(problem="does not exist")
    real = os.path.realpath(path)
    if not _inside(base, real):
        return Got(problem="links outside the repository")
    if not os.path.isfile(real):
        return Got(problem="is not a file")
    if os.path.getsize(real) > max_bytes:
        return Got(problem=f"is over {max_bytes} bytes")
    try:
        return Got(text=Path(real).read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return Got(problem=NOT_UTF8)


def checkout_reader(root: Path | str) -> Reader:
    """The checkout's files (what a PR proposes)."""
    return lambda file: repo_file(root, file)


def commit_reader(root: Path | str, commit: str) -> Reader:
    """A commit's files, read without the repository's own git config taking part."""

    def read(file: str) -> Got:
        try:
            text = safe_git(root, ["cat-file", "blob", f"{commit}:{file}"])
        except GitError:
            return Got(problem="does not exist")
        except UnicodeDecodeError:
            return Got(problem=NOT_UTF8)
        return Got(problem=f"is over {MAX_BYTES} bytes") if len(text) > MAX_BYTES else Got(text=text)

    return read


def profile_of(got: Got) -> str | None:
    """A config's profile: None when there is no config, "(unreadable)" (regulated) when it cannot be read."""
    if got.text is None:
        return None if got.problem == "does not exist" else "(unreadable)"
    try:
        data = parse_yaml(got.text)
    except DataError:
        return "(unreadable)"
    profile = data.get("profile") if isinstance(data, dict) else None
    return profile if isinstance(profile, str) else "(unreadable)"


def checkout_profile(root: Path | str) -> str | None:
    return profile_of(repo_file(root, ".harness/config.yaml"))


def _pointer(path: str) -> str:
    return path.lstrip("/").replace("/", ".") or "(root)"


def _at(path: str) -> str:
    return f" {_pointer(path)}" if path else ""


def _is_login(x: object) -> bool:
    """A GitHub user's login (`@user`, the `@` optional); a team or `jira:` entry is not one."""
    return isinstance(x, str) and re.fullmatch(r"@?[A-Za-z0-9][A-Za-z0-9-]{0,38}", x) is not None


def _inside_repo(entry: str) -> bool:
    return entry != "" and not entry.startswith("/") and ".." not in entry.split("/")


class _UnreadableError(Exception):
    pass


def load_platform(
    read: Reader, catalogue: Catalogue, *, where: str | None = None, profile: str | None = None
) -> PlatformSet:
    """Loads the platform file and every squad file it lists, collecting every problem. `where` names the branch a
    decision reads them from; `profile` is the profile that governs them (the config beside them)."""
    found = PlatformSet()

    def problem(text: str, squads: tuple[str, ...] = ()) -> None:
        found.problems.append(Problem(text, squads))

    def missing(file: str, why: str) -> str:
        if why != "does not exist":
            return f"{file}: {why}"
        if where is not None:
            return (
                f"{file} is not on {where}: approvers are read from there (carried D-35); commit and push the "
                f"onboarding to {where} (sdlc init does it)"
            )
        return f"{file}: is missing: run sdlc init"

    def parse(file: str) -> Any:
        got = read(file)
        if got.text is None:
            raise _UnreadableError(missing(file, got.problem or "does not exist"))
        try:
            return parse_yaml(got.text)
        except DataError:
            why = f"{file} on {where} is not valid YAML" if where else f"{file}: is not valid YAML"
            raise _UnreadableError(why) from None

    try:
        platform = parse(PLATFORM_FILE)
    except _UnreadableError as err:
        problem(str(err))
        return found
    for i in validate_schema("platform", platform).issues:
        problem(f"{PLATFORM_FILE}{_at(i.path)}: {i.message}")
    if not isinstance(platform, dict):
        return found
    found.platform = platform
    # judged only where a profile is known: the caller's (the config beside the files) or platform.yaml's own
    regulated = any(isinstance(p, str) and catalogue.is_regulated(p) for p in (profile, platform.get("profile")))
    release = mapping(mapping(platform.get("sharedTeams")).get("release"))
    approvers = release.get("approvers")
    if regulated and isinstance(approvers, list) and not any(_is_login(a) for a in approvers):
        problem(f"{PLATFORM_FILE} sharedTeams.release.approvers: {NO_LOGIN}")
    agents = release.get("agents")
    for n, a in enumerate(agents if isinstance(agents, list) else []):
        if isinstance(a, str) and a not in catalogue.agents:
            problem(f"{PLATFORM_FILE} sharedTeams.release.agents[{n}]: unknown agent {a}")

    entries = platform.get("squads")
    entries = entries if isinstance(entries, list) else []
    if len(entries) > MAX_SQUADS:
        problem(
            f"{PLATFORM_FILE} squads: {len(entries)} squads, over {MAX_SQUADS}: split the platform (one platform holds "
            f"at most {MAX_SQUADS} squads)"
        )
        return found
    for entry in entries:
        if not isinstance(entry, str):
            continue
        file = f"{PREFIX}{entry}"
        fallback = re.sub(r"\.ya?ml$", "", entry.split("/")[-1])
        if not _inside_repo(entry):
            problem(f"squad path {entry} leaves .harness/")  # the platform file is at fault: the whole platform stops
            continue
        try:
            data = parse(file)
        except _UnreadableError as err:
            problem(str(err), (fallback,))
            found.squads.append(SquadEntry(file, fallback))
            continue
        squad_id = data["id"] if isinstance(data, dict) and isinstance(data.get("id"), str) else fallback
        found.squads.append(SquadEntry(file, squad_id, data if isinstance(data, dict) else None))
        for text in _squad_problems(file, data, platform, regulated, catalogue):
            problem(text, (squad_id,))
    return found


def _squad_problems(
    file: str, squad: Any, platform: Mapping[str, Any], regulated: bool, catalogue: Catalogue
) -> list[str]:
    """A squad file's own problems: schema, agents, roles, product owner and tech lead, MCP scope, its platform; in the
    regulated profile every role that decides gates needs a GitHub login."""
    out = [f"{file}{_at(i.path)}: {i.message}" for i in validate_schema("squad", squad).issues]
    if not isinstance(squad, dict):
        return out
    roster = squad.get("roster")
    for role, slot in (roster if isinstance(roster, dict) else {}).items():
        agents = slot.get("agents") if isinstance(slot, dict) else None
        agents = agents if isinstance(agents, list) else []
        if not agents:
            out.append(f"{file} roster.{role}.agents: the role has no agent")
        for i, a in enumerate(agents):
            if isinstance(a, str) and a not in catalogue.agents:
                out.append(f"{file} roster.{role}.agents[{i}]: unknown agent {a}")
    owns = squad.get("owns")
    for i, o in enumerate(owns if isinstance(owns, list) else []):
        paths = o.get("paths") if isinstance(o, dict) else None
        for j, p in enumerate(paths if isinstance(paths, list) else []):
            if isinstance(p, str) and len(p) > MAX_PATTERN:
                out.append(f"{file} owns[{i}].paths[{j}]: over {MAX_PATTERN} characters")
    owners = squad.get("gateOwners")
    owners = owners if isinstance(owners, dict) else {}
    for key in ("productOwners", "techLeads"):
        people = owners.get(key)
        if not isinstance(people, list) or not people:
            out.append(f"{file} gateOwners.{key}: the squad needs at least one")
        elif regulated and not any(_is_login(p) for p in people):
            out.append(f"{file} gateOwners.{key}: {NO_LOGIN}")
    smes = owners.get("smes")
    if regulated and isinstance(smes, list) and not any(_is_login(p) for p in smes):
        out.append(f"{file} gateOwners.smes: {NO_LOGIN}")
    if isinstance(squad.get("platform"), str) and squad["platform"] != platform.get("id"):
        out.append(f"{file} platform: the squad belongs to {squad['platform']}, not {platform.get('id')}")
    # the squad's Atlassian scope never names a project the squad does not work in
    scoped = mapping(mapping(squad.get("mcpScope")).get("atlassian")).get("projects")
    jira = squad.get("jira")
    projects: list[Any] = jira["projects"] if isinstance(jira, dict) and isinstance(jira.get("projects"), list) else []
    for p in scoped if isinstance(scoped, list) else []:
        if p not in projects:
            out.append(f"{file} mcpScope.atlassian.projects: {p} is not one of the squad's jira.projects")
    return list(dict.fromkeys(out))


def usable_squad(found: PlatformSet, squad_id: str | None, where: str) -> dict[str, Any]:
    """The squad a decision reads from `where`: refused when the platform or the squad there is invalid."""
    whole = list(dict.fromkeys(p.text for p in found.problems if not p.squads))
    if whole:
        raise RefusedError(f"{PLATFORM_FILE} on {where} is invalid:\n" + "\n".join(whole))
    wanted = squad_id if squad_id is not None else (found.squads[0].id if found.squads else None)
    entry = next((s for s in found.squads if s.id == wanted), None)
    if entry is None or entry.data is None:
        raise RefusedError(f"squad {wanted or '(none)'} is not in {PLATFORM_FILE} on {where}")
    own = list(dict.fromkeys(p.text for p in found.problems if entry.id in p.squads))
    if own:
        raise RefusedError(f"{entry.file} on {where} is invalid:\n" + "\n".join(own))
    return entry.data
