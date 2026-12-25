"""plan create (REQ-ORC-003, REQ-ORC-007, REQ-ORC-008; carried SDD 02 §3, §6; sdlc-harness D-26, D-28).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-create.ts`: allocate the change ID on the state branch, cut
the feature branch from the up-to-date base branch, write and commit the plan. Refuses to start from main. Everything
that can be checked is checked before the ID is allocated; a failure after it rolls back (record abandoned, branch
and files removed). Not carried yet: `--from-intent` (intents, M13), `--squad` (squads, M13), and `feature start` (M06).
A greenfield plan is three-level (carried D-48, `new_plan_model`); `branching` asks for it by name.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.issues import Result
from sdlc_core.load import DataError, parse_yaml, read_data
from sdlc_core.plan import validate_plan
from sdlc_core.schemas import validate_schema

from sdlc_state.branching import THREE_LEVEL, as_three_level, new_plan_model
from sdlc_state.catalogue import Catalogue
from sdlc_state.change_trace import mint_trace_id
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError, git, has_remote, ref_exists
from sdlc_state.platform import (
    PLATFORM_FILE,
    checkout_profile,
    checkout_reader,
    commit_reader,
    load_platform,
    mapping,
    profile_of,
    usable_squad,
)
from sdlc_state.refs import assert_branch_name, assert_release_prefix
from sdlc_state.state import abandon_change, allocate_change_id, fetch_branch, on_origin
from sdlc_state.templates import LATER_PHASES, GateOwners, front_nodes, plan_mode, solution_arch_decision

# A plain relative path: letters, digits, `._-/`, no `..` segment, not absolute (it reaches a prompt).
SAFE_PATH = re.compile(r"(?!/)(?!.*(^|/)\.\.(/|$))[A-Za-z0-9._/-]+")


@dataclass(frozen=True)
class PlanCreateOptions:
    title: str
    mode: str = "greenfield"
    template: str | None = None
    base: str | None = None
    requested_by: str | None = None
    # a committed feature-request file the run reads as data: stored as the clarify node's input
    request: str | None = None
    # `three-level` (carried D-48): node, phase and change branches, a greenfield plan's default; a brownfield plan
    # keeps one change branch and PR, and is refused it.
    branching: str | None = None


@dataclass(frozen=True)
class PlanCreateResult:
    change_id: str
    branch: str
    base_branch: str
    plan: str
    later_phases: list[str]
    # why the plan has no solution-arch node though its template has a design phase, and the fix (SDD 02 §13)
    notice: str | None = None


@dataclass(frozen=True)
class Squad:
    squad: str
    platform: str
    owners: GateOwners


def slug(title: str) -> str:
    """Branch slug from a title: lowercase words joined by dashes, at most 40 characters."""
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].rstrip("-")
    return s or "change"


def inside_root(root: Path, rel: str) -> bool:
    """Whether `rel`, as the checkout resolves it (through links), stays inside the repository; absent is fine."""
    full = root / rel
    if not full.exists():
        return True
    top = os.path.realpath(root)
    real = os.path.realpath(full)
    return real == top or real.startswith(top + os.sep)


def _issues(r: Result) -> str:
    return "; ".join(f"{i.path} {i.message}" for i in r.issues)


def load_config(root: Path) -> dict[str, Any]:
    """`.harness/config.yaml`, checked against its schema (which also refuses a gateway bypass when regulated)."""
    path = root / ".harness/config.yaml"
    if not path.exists():
        raise UsageError(".harness/config.yaml not found; run sdlc init")
    try:
        config = read_data(path)
    except DataError as err:
        raise UsageError(f".harness/config.yaml is invalid: {err}") from None
    except UnicodeDecodeError:
        raise UsageError(".harness/config.yaml is invalid: it is not UTF-8 text") from None
    check = validate_schema("harness-config", config)
    if not check.ok:
        raise UsageError(
            f".harness/config.yaml is invalid: {'; '.join(i.message for i in check.issues)}; fix the fields named"
        )
    return dict(config)


def load_squad(root: Path, catalogue: Catalogue) -> Squad:
    """The checkout's squad: single-team mode has one (owners and roster from its file, SDD 12 §8)."""
    found = load_platform(checkout_reader(root), catalogue, profile=checkout_profile(root))
    if found.platform is None:
        texts = [p.text for p in found.problems]
        if any(re.search(r"does not exist|is missing", t) for t in texts):
            raise UsageError(f"{PLATFORM_FILE} not found; run sdlc init")
        raise UsageError(f"{PLATFORM_FILE} is invalid: {'; '.join(texts)}")
    whole = [p.text for p in found.problems if not p.squads]
    if whole:
        raise UsageError(f"{PLATFORM_FILE} is invalid: {'; '.join(whole)}")
    if not found.squads:
        raise UsageError(f"{PLATFORM_FILE} lists 0 squads")
    entry = found.squads[0]
    if entry.data is None:
        raise UsageError(f"squad {entry.id} is not in {PLATFORM_FILE}: pick a squad it lists")
    own = list(dict.fromkeys(p.text for p in found.problems if entry.id in p.squads))
    if own:
        raise UsageError(f"{entry.file} is invalid: {'; '.join(own)}")
    return Squad(entry.data["id"], found.platform["id"], GateOwners.of(entry.data["gateOwners"]))


def _login(x: str) -> str:
    return x if x.startswith("@") else f"@{x}"


def same_login(a: str, b: str) -> bool:
    """One login form for comparisons: `@name`, lower case (squad files may omit the `@`)."""
    return bool(a) and bool(b) and f"@{a.removeprefix('@').lower()}" == f"@{b.removeprefix('@').lower()}"


def planned_owners(owners: GateOwners, requester: str, regulated: bool) -> GateOwners:
    """In the regulated profile the requester never approves their own change's gates."""
    if not regulated:
        return owners
    return GateOwners(
        tuple(p for p in owners.product_owners if not same_login(p, requester)),
        tuple(p for p in owners.tech_leads if not same_login(p, requester)),
        owners.smes,
    )


def _with_request(nodes: list[dict[str, Any]], request: str | None) -> list[dict[str, Any]]:
    """The clarify node reads the request: its path joins that node's inputs."""
    if request is not None:
        for n in nodes:
            if "clarified" in n["gates"]:
                n["inputs"] = list(dict.fromkeys([request, *n["inputs"]]))
    return nodes


def _check_request(root: Path, request: str, base: str, base_ref: str) -> None:
    """A feature-request file committed on the base: its path reaches the run, never its text."""
    if not SAFE_PATH.fullmatch(request):
        raise UsageError(
            f"--request takes a plain relative path (letters, digits, ._-/ and no ..): {json.dumps(request)}"
        )
    # ls-tree names each entry's mode and path: exactly one entry, the path itself, a regular file (100644/100755),
    # never a link (120000), a directory (040000, or its contents for a trailing /)
    try:
        listed = git(root, ["ls-tree", "-z", base_ref, "--", request])
    except GitError:
        listed = ""
    entries = [e for e in listed.split("\0") if e]
    if not entries:
        raise RefusedError(
            f"--request {request} is not committed on {base}: commit it to {base} through a reviewed PR first"
        )
    meta, _, path = entries[0].partition("\t")
    if len(entries) != 1 or path != request or meta.split(" ")[0] not in ("100644", "100755"):
        raise RefusedError(
            f"--request {request} is not a regular file on {base}: name a committed file, not a folder or link"
        )
    # the checkout's copy, when present, must not lead outside the repository (a linked parent folder)
    if not inside_root(root, request):
        raise RefusedError(f"--request {request} leads outside the repository in this checkout: name a file inside it")


def plan_create(root: Path | str, o: PlanCreateOptions, *, catalogue: Catalogue) -> PlanCreateResult:
    """Allocates the change ID, cuts the feature branch from the up-to-date base and commits the plan."""
    root = Path(root)
    config = load_config(root)
    g = config.get("git") or {}
    integration = assert_branch_name(root, g.get("integrationBranch", "develop"), "git.integrationBranch")
    release_prefix = assert_release_prefix(root, g.get("releaseBranchPrefix", "release/"))
    state_branch = assert_branch_name(root, g.get("stateBranch", "harness-state"), "git.stateBranch")
    base = assert_branch_name(root, o.base if o.base is not None else integration, "--base")
    if base == "main":
        raise RefusedError(
            "a change starts from the integration branch or a release branch, never from main (carried D-26): "
            "leave --base out"
        )
    if base != integration and not base.startswith(release_prefix):
        raise RefusedError(
            f"--base must be the integration branch or {release_prefix}* (carried D-26), not {base}: leave --base out "
            f"for {integration}"
        )
    recorded_mode = plan_mode(o.mode, o.template)
    if o.branching is not None and o.branching != THREE_LEVEL:
        raise UsageError(
            f"branching takes three-level only, not {o.branching!r}: leave it out and a greenfield change plans "
            "three-level, any other one change branch and PR"
        )
    # a brownfield change has no three-level path yet: refused before anything is written (never a change that
    # dead-ends)
    if o.mode == "brownfield" and o.branching == THREE_LEVEL:
        raise UsageError(
            "branching three-level is not available for a brownfield change (mode brownfield, and the docs-only, "
            "migration and upgrade templates) yet: its rule and migration-plan reviews and the upgrade recipe run "
            "only with one change branch and PR; leave branching out and the change plans that way"
        )
    squad = load_squad(root, catalogue)
    remote = has_remote(root)
    if remote and on_origin(root, base):
        fetch_branch(root, base)
    remote_ref = f"refs/remotes/origin/{base}"
    base_ref = remote_ref if remote and ref_exists(root, remote_ref) else f"refs/heads/{base}"
    if not ref_exists(root, base_ref):
        raise UsageError(
            f"base branch {base} does not exist: run sdlc init (it creates the integration branch), or git fetch origin"
        )
    if o.request is not None:
        _check_request(root, o.request, base, base_ref)
    if not o.title:
        raise UsageError("plan create needs --title: pass --title <text>")
    arch_add, notice = _solution_arch_at(root, base, base_ref, release_prefix, o, squad.squad, catalogue)

    # The requester is a GitHub login (approvers are logins, SDD 12 §2): in lite --requested-by, the Actions actor,
    # and only then the git email; in the regulated profile only the actor, as a login.
    regulated = catalogue.is_regulated(config.get("profile"))
    if regulated and o.requested_by is not None:
        raise UsageError(
            "--requested-by is refused in the regulated profile: the requester is the person running it "
            "(GITHUB_ACTOR), so approver ≠ requester can be checked; leave --requested-by out"
        )
    actor = os.environ.get("GITHUB_ACTOR")
    if o.requested_by:
        requested_by = _login(o.requested_by)
    elif actor:
        requested_by = _login(actor)
    else:
        try:
            requested_by = git(root, ["config", "user.email"])
        except GitError:
            requested_by = "unknown"
    if regulated and not re.fullmatch(r"@[A-Za-z0-9][A-Za-z0-9-]*", requested_by):
        raise UsageError(
            "the regulated profile needs the requester's GitHub login (GITHUB_ACTOR) so approver ≠ requester can be "
            "checked: set GITHUB_ACTOR=<your login>, or start the change from a workflow"
        )
    title = o.title
    owners = planned_owners(squad.owners, requested_by, regulated)

    def feature(change_id: str) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "changeId": change_id,
            "title": title,
            "baseBranch": base,
            "squad": squad.squad,
            "platform": squad.platform,
            "status": "analysis",
            "requestedBy": requested_by,
            "footprint": {},
            "links": {"branch": f"feature/{change_id}-{slug(title)}"},
        }

    trace = {"traceId": mint_trace_id()}  # D-70: the change's trace, minted once

    def plan_for(change_id: str, branch: str) -> dict[str, Any]:
        budget = (config.get("budgets") or {}).get("perPlanUsd")
        nodes = front_nodes(change_id, o.mode, o.template, owners, catalogue, solution_arch=arch_add)
        made = {
            "schemaVersion": 1,
            "changeId": change_id,
            "title": title,
            "mode": recorded_mode,
            **({"template": o.template} if o.template else {}),
            "profile": config["profile"],
            "specFreeze": None,
            "intent": None,
            "trace": trace,
            "status": "active",
            "branch": branch,
            "baseBranch": base,
            "squad": squad.squad,
            **({"budgetUsd": budget} if budget is not None else {}),
            "nodes": _with_request(nodes, o.request),
        }
        return as_three_level(made) if o.branching == THREE_LEVEL else new_plan_model(made)

    # Preflight with a placeholder ID: template, approvers, plan and record shape.
    draft = validate_plan(plan_for("CHG-0000", "feature/CHG-0000-draft"), agents=list(catalogue.agents))
    if not draft.ok:
        raise UsageError(f"invalid plan: {_issues(draft)}")
    draft_feature = validate_schema("feature", feature("CHG-0000"))
    if not draft_feature.ok:
        raise UsageError(f"invalid feature record: {_issues(draft_feature)}")
    if git(root, ["status", "--porcelain", "--untracked-files=no"]):
        raise RefusedError("the working tree has uncommitted changes to tracked files; commit or stash them first")

    change_id = allocate_change_id(root, state_branch=state_branch, feature=feature)
    branch = f"feature/{change_id}-{slug(title)}"
    plan_path = f".harness/changes/{change_id}/plan.json"
    folder = root / ".harness/changes" / change_id
    try:
        git(root, ["switch", "-q", "-c", branch, "--no-track", base_ref])
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(root / plan_path, plan_for(change_id, branch))
        _write_json(folder / "feature.json", feature(change_id))
        git(root, ["add", "--", f".harness/changes/{change_id}"])
        message = f"chore(harness): plan {change_id} — {title}"
        git(root, ["commit", "-q", "-m", message, "--", f".harness/changes/{change_id}"])
    except BaseException:
        _roll_back(root, branch, folder, state_branch, change_id)
        raise
    return PlanCreateResult(
        change_id, branch, base, plan_path, list(LATER_PHASES.get(o.template or o.mode, [])), notice
    )


def _write_json(path: Path, data: Any) -> None:
    path.write_text(f"{json.dumps(data, indent=2, ensure_ascii=False)}\n", encoding="utf-8")


def _solution_arch_at(
    root: Path,
    base: str,
    base_ref: str,
    release_prefix: str,
    o: PlanCreateOptions,
    squad: str,
    catalogue: Catalogue,
) -> tuple[bool, str | None]:
    """The solution-arch decision from the base branch's tip (SDD 02 §13): its config's plugins, and the squad's roster
    and the platform's shared teams there. Read only when the base and template allow the node; a base it cannot read
    refuses (the plan's shape depends on it)."""
    decide = functools.partial(
        solution_arch_decision, base=base, release_prefix=release_prefix, mode=o.mode, template=o.template, squad=squad
    )
    if not decide(plugins=["sdlc-design"], agents=["drawio-architect"]).add:
        return False, None
    read = commit_reader(root, base_ref)
    got = read(".harness/config.yaml")
    try:
        config = parse_yaml(got.text) if got.text is not None else None
    except DataError:
        raise UsageError(f".harness/config.yaml at {base_ref} is not valid YAML") from None
    if not isinstance(config, dict):
        raise RefusedError(
            f".harness/config.yaml is not on {base}: the plan's steps are decided from there "
            "(merge the onboarding first)"
        )
    plugins = [str(p) for p in config["plugins"]] if isinstance(config.get("plugins"), list) else []
    # the base's config governs its squads: a profile it cannot read counts as regulated (fail closed)
    found = load_platform(read, catalogue, where=base, profile=profile_of(got))
    at = usable_squad(found, squad, base)
    shared = mapping(mapping(mapping(found.platform).get("sharedTeams")).get("release")).get("agents")
    roster = [a for slot in mapping(at.get("roster")).values() for a in mapping(slot).get("agents") or []]
    decision = decide(plugins=plugins, agents=[*roster, *(shared if isinstance(shared, list) else [])])
    return decision.add, decision.notice


def _roll_back(root: Path, branch: str, folder: Path, state_branch: str, change_id: str) -> None:
    """Compensation after a failure past allocation: leave the branch, delete it, abandon the record."""
    with contextlib.suppress(GitError):
        if git(root, ["branch", "--show-current"]) == branch:
            # discard what the attempt staged (the plan) so nothing follows us back
            with contextlib.suppress(GitError):
                git(root, ["reset", "-q", "--hard"])
            with contextlib.suppress(GitError):
                git(root, ["switch", "-q", "-"])
    shutil.rmtree(folder, ignore_errors=True)
    with contextlib.suppress(GitError):
        git(root, ["branch", "-q", "-D", branch])
    with contextlib.suppress(Exception):
        abandon_change(root, state_branch, change_id, "plan create failed")
