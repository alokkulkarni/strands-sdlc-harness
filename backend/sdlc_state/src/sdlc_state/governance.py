"""Who may approve a change, and who asked for it, read from outside the change (REQ-GOV-006; carried D-35, SDD 10 §5).

Ported from sdlc-harness `21adf8c` `packages/cli/src/governance.ts`: the squad's gate owners from the base branch,
never the change branch; the requester recorded on the state branch when the change was planned. A change cannot
choose who approves it. Not carried yet, each with its first caller: the PR base `harness merge --pr` passes (PR 8 of
M04), cross-squad approvers (M13), `reverseEngineering` (M11) and the squad's monthly budget (M13). `requester_gap`
(carried spike b2) is plan validate's.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json, parse_yaml

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.git import has_remote, ref_exists
from sdlc_state.plan_create import load_config
from sdlc_state.platform import commit_reader, is_login, load_platform, mapping, usable_squad
from sdlc_state.refs import assert_branch_name
from sdlc_state.state import fetch_branch, on_origin, state_file, state_tip
from sdlc_state.templates import GateOwners

# The settings a change cannot move: the branches everything else is read from.
GIT_KEYS = ("integrationBranch", "stateBranch", "protectedBranches", "releaseBranchPrefix")


@dataclass(frozen=True)
class Governance:
    squad: str
    owners: GateOwners
    # the change's base branch, as recorded at plan create
    base: str
    # the integration branch the owners were read from (named in the base branch's config)
    integration: str
    # the requester recorded on the state branch at plan create
    requester: str
    # the profile on the base branch (carried owner decision 15): the one that decides approvals
    profile: str
    # the squad's roster (role → agents) and the platform's shared-team agents on the base branch (REQ-SQD-005)
    roster: Mapping[str, tuple[str, ...]]
    shared_agents: tuple[str, ...]
    # the base branch's github.enforcement (D-49): "github" where GitHub enforces reviews, else the harness's fallback
    enforcement: str = "harness-fallback"
    # the base branch's github.checks (carried D-54): "none" where it declares no PR checks run, else ""
    checks: str = ""
    # the platform the change's squad file names: with the squad, its gateway team `<platform>/<squad>` (ADR-0015)
    platform: str = ""


@dataclass(frozen=True)
class _Record:
    base_branch: str
    requested_by: str
    squad: str | None


@dataclass(frozen=True)
class SquadAt:
    squad: str
    owners: GateOwners
    roster: Mapping[str, tuple[str, ...]]
    shared_agents: tuple[str, ...]
    platform: str = ""  # the platform the squad file names: with the squad, its gateway team (`<platform>/<squad>`)


def base_ref(root: Path | str, branch: str) -> str:
    """The branch as origin has it, fetched now; with no remote, the local branch. A remote without the branch refuses:
    approvers are never read from a branch only this checkout has."""
    if not has_remote(root):
        if not ref_exists(root, f"refs/heads/{branch}"):
            raise RefusedError(f"{branch} does not exist: approvers are read from there (carried D-35)")
        return f"refs/heads/{branch}"
    if not on_origin(root, branch):
        raise RefusedError(f"{branch} is not on origin: approvers are read from there (carried D-35)")
    fetch_branch(root, branch)
    return f"refs/remotes/origin/{branch}"


def _strings(x: object) -> tuple[str, ...]:
    return tuple(a for a in x if isinstance(a, str)) if isinstance(x, list) else ()


def squad_at(
    root: Path | str,
    ref: str,
    where: str,
    squad_id: str | None = None,
    profile: str | None = None,
    *,
    catalogue: Catalogue,
) -> SquadAt:
    """A squad of the platform as committed at `ref` (carried SDD 12 §1, §8): the change's squad by ID, or the single
    team's. The platform and that squad must be valid there. `profile` is the governing one (the base's); left out,
    the platform file's own governs."""
    found = load_platform(commit_reader(root, ref), catalogue, where=where, profile=profile)
    squad = usable_squad(found, squad_id, where)
    roster = {str(role): _strings(mapping(slot).get("agents")) for role, slot in mapping(squad.get("roster")).items()}
    shared = mapping(mapping(mapping(found.platform).get("sharedTeams")).get("release")).get("agents")
    platform = squad.get("platform")
    return SquadAt(
        squad["id"],
        GateOwners.of(squad["gateOwners"]),
        roster,
        _strings(shared),
        platform if isinstance(platform, str) else "",
    )


def _plan_record(root: Path | str, state_branch: str, change_id: str) -> _Record:
    """The change's record on the state branch (fetched from origin), or refuses when there is none."""
    tip = state_tip(root, state_branch)
    text = state_file(root, tip, f"features/{change_id}.json") if tip else None
    try:
        record = mapping(parse_json(text)) if text else {}
    except DataError:
        record = {}
    base = record.get("baseBranch")
    if not isinstance(base, str):
        raise RefusedError(
            f"cannot read {change_id}'s record on {state_branch}: who may approve it is anchored there (carried D-35)"
        )
    requested_by = record.get("requestedBy")
    squad = record.get("squad")
    return _Record(
        base, requested_by if isinstance(requested_by, str) else "", squad if isinstance(squad, str) else None
    )


def _differ(own: Mapping[str, Any], base: Mapping[str, Any], key: str) -> bool:
    """As upstream's JSON comparison: a key one side leaves out differs from one the other sets, null included."""
    return (key in own, own.get(key)) != (key in base, base.get(key))


def _enforcement(config: Mapping[str, Any]) -> Any:
    value = mapping(config.get("github")).get("enforcement")
    return "harness-fallback" if value is None else value


def governance(root: Path | str, change_id: str, plan: Mapping[str, Any] | None, *, catalogue: Catalogue) -> Governance:
    """The change's governance, read from outside the change (carried D-35, SDD 10 §5). The anchor a change cannot
    choose is its PR's base (CI's GITHUB_BASE_REF). Without one, the anchors are refs the operator controls, so a local
    run is a convenience check, never the enforcement point:
    - the base branch and the requester from the change's record on the state branch, fetched from origin; plan.json
      must agree, and so must the PR's base when it is known;
    - the change's `git` settings, profile, enforcement and checks must equal the base branch's, so it cannot rename
      the branches the rest is read from;
    - the squad's gate owners from the integration branch named in the base branch's config.
    Anything it cannot read refuses; it never falls back to the change. Without a plan (plan abandon --change, for a
    change whose branch exists nowhere) only the plan's own agreement is not checked."""
    config = load_config(Path(root))
    own_git = mapping(config.get("git"))
    state_branch = assert_branch_name(root, own_git.get("stateBranch", "harness-state"), "git.stateBranch")
    record = _plan_record(root, state_branch, change_id)
    base = assert_branch_name(root, record.base_branch, f"{state_branch} baseBranch")
    if plan is not None and plan.get("baseBranch") != base:
        raise RefusedError(
            f"{change_id} was planned on {base} ({state_branch}), not {plan.get('baseBranch')}: plan.json cannot move "
            "its base"
        )
    pr = os.environ.get("GITHUB_BASE_REF")
    if pr and pr != base:
        raise RefusedError(f"the PR targets {pr}, but {change_id}'s base is {base}")

    base_at = base_ref(root, base)
    got = commit_reader(root, base_at)(".harness/config.yaml")
    if got.text is None:
        if got.problem == "does not exist":
            raise RefusedError(f".harness/config.yaml is not on {base}: approvers are read from there (carried D-35)")
        raise RefusedError(f".harness/config.yaml on {base} {got.problem}")
    try:
        base_config = mapping(parse_yaml(got.text))
    except DataError:
        raise RefusedError(f".harness/config.yaml on {base} is not valid YAML") from None
    base_git = mapping(base_config.get("git"))
    # carried owner decision 15: the profile and enforcement (and carried D-54's github.checks) are governance too, and
    # change only on the base
    changed = [f"git.{k}" for k in GIT_KEYS if _differ(own_git, base_git, k)]
    if _differ(config, base_config, "profile"):
        changed.append("profile")
    if _enforcement(config) != _enforcement(base_config):
        changed.append("github.enforcement")
    if _differ(mapping(config.get("github")), mapping(base_config.get("github")), "checks"):
        changed.append("github.checks")
    if changed:
        raise RefusedError(
            f".harness/config.yaml on this branch changes {', '.join(changed)} from {base}: these settings change only "
            f"on {base}, through a person's reviewed PR into {base}, outside any change; merge {base} into this branch "
            "to take its settings (or undo this branch's edit)"
        )
    base_profile = base_config.get("profile")
    if plan is not None and plan.get("profile") != base_profile:
        raise RefusedError(
            f"plan.json says profile {plan.get('profile') or 'none'}, but {base}'s config says {base_profile}: the "
            "plan cannot change its profile (a base that changed its profile needs the change re-planned)"
        )
    # a profile the base names in no readable way governs as regulated (fails closed)
    profile = base_profile if isinstance(base_profile, str) else "(unreadable)"
    if catalogue.is_regulated(profile) and not record.requested_by:
        raise RefusedError(
            f"{change_id}'s record on {state_branch} names no requester: the regulated profile needs one (carried D-35)"
        )
    integration = assert_branch_name(
        root,
        base_git["integrationBranch"] if isinstance(base_git.get("integrationBranch"), str) else "develop",
        f"git.integrationBranch on {base}",
    )
    owners_at = base_at if integration == base else base_ref(root, integration)
    # the change's squad as its record on the state branch names it (written when the change was planned)
    s = squad_at(root, owners_at, integration, record.squad, profile, catalogue=catalogue)
    enforcement = _enforcement(base_config)
    return Governance(
        s.squad,
        s.owners,
        base,
        integration,
        record.requested_by,
        profile,
        s.roster,
        s.shared_agents,
        enforcement if isinstance(enforcement, str) else "(unreadable)",
        "none" if mapping(base_config.get("github")).get("checks") == "none" else "",
        s.platform,
    )


# the gates whose approver must not be the requester in the regulated profile and that a plan names (carried SDD 10 §5)
REQUESTER_BOUND = frozenset({"spec-freeze-approval", "pr-approval"})
_JIRA = re.compile(r"jira:[A-Za-z0-9:_.@-]{1,128}")


def _kind(x: str) -> str:
    return "jira" if _JIRA.fullmatch(x) else "login" if is_login(x) else "other"


def requester_gap(requester: str, people: Sequence[str], *, strict: bool = False) -> str | None:
    """Why approver ≠ requester cannot be checked between `requester` and `people` (carried spike b2: only like with
    like), or None when it can: the requester is neither a GitHub login nor a `jira:` account, or one of the people is
    the other kind (a `jira:` requester and a GitHub approver may be the same person). `strict` (regulated) also
    returns one for a team or an email among the people: its members are not resolved, so it could be the requester.
    In `strict`, `jira:` people are left out: a regulated approval is a GitHub review (carried owner decision 59), so
    they are contacts, never approvers of the gates the rule binds."""
    unresolved = next((p for p in people if _kind(p) == "other"), None) if strict else None
    if unresolved is not None:
        return (
            f"{unresolved} is a team or an email: team owners can't be compared with a requester until teams are "
            "resolved: list people"
        )
    k = _kind(requester)
    if k == "other":
        return f"{requester or '(none)'} is neither a GitHub login nor a jira: account"
    approvers = [p for p in people if _kind(p) != "jira"] if strict else list(people)
    other = next((p for p in approvers if _kind(p) not in ("other", k)), None)
    if other is not None:
        return f"{other} is {'a GitHub login' if _kind(other) == 'login' else 'a Jira account'}"
    if strict and k == "jira":
        return (
            f"{requester} is a Jira account: the regulated profile compares GitHub logins only, as its approvals are "
            "GitHub reviews (carried owner decision 59)"
        )
    return None


def gate_approvers(gate: str, owners: GateOwners) -> list[str]:
    """Who may pass a human gate, from the gate owners (carried SDD 02 §3): the spec freeze takes a product owner or a
    tech lead; pr-approval a tech lead; sme-* and parallel-run-approval an SME. Any other gate has no approver here
    yet, so nobody passes it (fails closed); cross-squad-approval's come with squads (M13)."""
    if gate == "spec-freeze-approval":
        return list(dict.fromkeys([*owners.product_owners, *owners.tech_leads]))
    if gate == "pr-approval":
        return list(owners.tech_leads)
    if gate.startswith("sme-") or gate == "parallel-run-approval":
        return list(owners.smes or ())
    return []
