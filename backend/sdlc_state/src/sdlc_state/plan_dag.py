"""plan validate, next and status, and the active change (REQ-ORC-003, REQ-ORC-004, REQ-SQD-005; carried SDD 02 §2, §3).

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts`: what the plan alone decides, and the lease clock: a
running node whose claim's lease has ended is ready again; a node a verdict or a re-freeze reopened reads as pending
(`readiness`); in a three-level plan a node waits for its writer parents' phases (carried D-48). Not carried yet
(`plan/port-ledger-m04.md`): the views of a merged change (PR 8, with merge_request); the change of a node worktree
and a run's HARNESS_CHANGE_ID (the worker and runs, M06 and M07).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.issues import Issue
from sdlc_core.load import DataError, parse_json
from sdlc_core.plan import validate_plan
from sdlc_core.schemas import validate_schema

from sdlc_state.branching import is_three_level, phase_waits
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError, cat_blobs, git, safe_git
from sdlc_state.governance import REQUESTER_BOUND, Governance, gate_approvers, governance, requester_gap
from sdlc_state.plan_create import load_config, same_login
from sdlc_state.platform import is_login, mapping
from sdlc_state.refs import assert_branch_name
from sdlc_state.state import state_file, state_tip
from sdlc_state.templates import init_fix

CHANGES = ".harness/changes"


@dataclass(frozen=True)
class ActivePlan:
    root: Path
    change_id: str
    path: str
    plan: dict[str, Any]


@dataclass(frozen=True)
class PlanCheck:
    change_id: str
    nodes: int
    issues: list[Issue]

    @property
    def ok(self) -> bool:
        return not self.issues


@dataclass(frozen=True)
class PlanNext:
    change_id: str
    nodes: list[str]
    # each ready node whose claim's lease expired: id, runId, leaseUntil (claim takes it over)
    lease_expired: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class PlanStatus:
    change_id: str
    branch: str
    status: str | None
    spec_freeze: str | None
    counts: dict[str, int]
    nodes: list[dict[str, Any]]
    # who abandoned the change, when and why, from its index entry (carried SH-02 §6, ADR-0012)
    abandonment: dict[str, Any] | None = None
    # the PRs of a three-level change waiting for a person (SDD 02 §6): none once its index entry says merged
    waiting: list[dict[str, Any]] = field(default_factory=list)


def _read_json(file: Path) -> Any:
    """A plan file as JSON; DataError when it is not (not UTF-8 included)."""
    try:
        return parse_json(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as err:
        raise DataError(str(err)) from None


def load_plan(root: Path, change_id: str) -> ActivePlan:
    """A change's plan, schema-checked, in the directory of its own change ID."""
    path = f"{CHANGES}/{change_id}/plan.json"
    try:
        plan = _read_json(root / path)
    except DataError:
        raise UsageError(f"{path} is invalid: not JSON") from None
    schema = validate_schema("harness-plan", plan)
    if not schema.ok:
        raise UsageError(f"{path} is invalid: {'; '.join(f'{i.path} {i.message}' for i in schema.issues)}")
    if plan["changeId"] != change_id:
        raise UsageError(f"{path} is invalid: changeId {plan['changeId']} in the {change_id} directory")
    return ActivePlan(root, change_id, path, plan)


def active_plan(root: Path | str, change: str | None = None) -> ActivePlan:
    """The active change (carried SDD 02 §2): the plan in `.harness/changes/*` whose `branch` is the current branch,
    or the one `change` names. The selected plan is schema-checked; unreadable plans of other changes are skipped."""
    root = Path(root)
    folder = root / CHANGES
    ids = sorted(d.name for d in folder.iterdir() if (d / "plan.json").is_file()) if folder.is_dir() else []
    if change:
        if change not in ids:
            raise UsageError(
                f"no plan for {change} in this checkout: its plan is committed on its branch; "
                f"{switch_hint(root, change)}"
            )
        return load_plan(root, change)
    try:
        branch = git(root, ["branch", "--show-current"])
    except GitError:
        branch = ""
    for change_id in ids:
        try:
            own = mapping(_read_json(folder / change_id / "plan.json")).get("branch")
        except DataError:
            continue  # another change's unreadable plan must not break this one
        if branch and own == branch:
            return load_plan(root, change_id)
    raise UsageError(
        f"no active change on {branch or 'this checkout'}: switch to the change's feature branch (git switch "
        "feature/<change>-…), where its plan is committed (--change names a change whose plan is in this checkout)"
    )


def switch_hint(root: Path, change: str) -> str:
    """How to reach a change's branch: `git switch <branch>` when the state branch's record names one (the last fetched
    copy: no fetch for a message), else the words. The record is outsider-writable text: only a well-formed feature/
    or bugfix/ branch name is printed."""
    generic = "switch to that branch first"
    if not re.fullmatch(r"[A-Z][A-Z0-9]*-[0-9]+", change):
        return generic
    try:
        state = assert_branch_name(
            root, mapping(load_config(root).get("git")).get("stateBranch", "harness-state"), "git.stateBranch"
        )
        tip = state_tip(root, state, fetch=False)
        text = state_file(root, tip, f"features/{change}.json") if tip else None
        branch = mapping(mapping(parse_json(text or "{}")).get("links")).get("branch")
    except Exception:  # as upstream's bare catch: a message never fails on outsider-writable text
        return generic
    # a change's branch only (carried SDD 02 §6: feature/… or bugfix/…), in plain characters
    if (
        isinstance(branch, str)
        and re.fullmatch(r"(feature|bugfix)/[A-Za-z0-9][A-Za-z0-9._/-]*", branch)
        and ".." not in branch
    ):
        return f"git switch {branch} first"
    return generic


def check_plan(plan: Mapping[str, Any], catalogue: Catalogue) -> list[Issue]:
    """The plan DAG rules (carried SDD 02 §3), with each agent's gates from the catalogue."""
    return validate_plan(plan, agents=list(catalogue.agents), agent_gates=catalogue.agents).issues


def squad_plan_issues(root: Path, a: ActivePlan, catalogue: Catalogue) -> list[Issue]:
    """What carried SDD 02 §12 and §3 add for a squad's plan (REQ-SQD-005, REQ-GOV-006), read from outside the change
    (carried D-35): every agent node's agent is in the squad's roster or the platform's shared teams, and every
    human-gate approver may give that gate; in the regulated profile, not the requester. Anything it cannot read is an
    issue (fails closed)."""
    try:
        gov: Governance = governance(root, a.change_id, a.plan, catalogue=catalogue)
    except Exception as err:  # policy fails closed: whatever stops the read is the issue
        return [Issue("governance", "/", str(err))]
    out: list[Issue] = []
    squad = a.plan.get("squad")
    if squad is not None and squad != gov.squad:
        out.append(
            Issue(
                "squad",
                "/squad",
                f"plan.json names squad {squad}, but {a.change_id}'s record on harness-state names {gov.squad}",
            )
        )
    allowed = {agent for agents in gov.roster.values() for agent in agents} | set(gov.shared_agents)
    regulated = catalogue.is_regulated(gov.profile)
    for i, n in enumerate(a.plan["nodes"]):
        if n["kind"] != "human-gate":
            agent = n.get("agent")
            if agent is not None and agent not in allowed:
                # single-team mode (M04): the fix is sdlc init (sdlc-harness SDD 09 §4); a platform's squad file
                # comes in M13
                out.append(
                    Issue(
                        "roster",
                        f"/nodes/{i}/agent",
                        f"{n['id']}: {agent} is not in squad {gov.squad}'s roster or the platform's shared teams "
                        f"({gov.integration}): {init_fix(a.plan.get('mode'), a.plan.get('template'))}",
                    )
                )
            continue
        approvers: list[str] = n.get("approvers") or []
        for gate in n["gates"]:
            owners = gate_approvers(gate, gov.owners)
            if not owners:
                continue  # a gate with no modelled owners yet is checked when its verdict is recorded
            # regulated: the gate passes only by a GitHub review, so some approver must be a login other than the
            # requester (jira: entries are contacts and teams are not resolved; carried owner decision 59)
            if regulated and not any(is_login(who) and not same_login(who, gov.requester) for who in approvers):
                out.append(
                    Issue(
                        "approver",
                        f"/nodes/{i}/approvers",
                        f"{n['id']}: no approver of {gate} is a GitHub login other than the requester: the regulated "
                        "profile takes it only as a GitHub review by a listed login (carried owner decision 59); add a "
                        f"GitHub login to that gate's owners on {gov.integration} (squad {gov.squad}'s gate owners), "
                        "then re-plan",
                    )
                )
            for who in approvers:
                if not any(same_login(o, who) for o in owners):
                    out.append(
                        Issue(
                            "approver",
                            f"/nodes/{i}/approvers",
                            f"{n['id']}: approver {who} may not give {gate} (squad {gov.squad} on {gov.integration})",
                        )
                    )
                elif regulated and same_login(who, gov.requester):
                    out.append(
                        Issue(
                            "approver",
                            f"/nodes/{i}/approvers",
                            f"{n['id']}: approver {who} is the requester: the regulated profile needs another person "
                            "(carried SDD 10 §5)",
                        )
                    )
                elif (
                    regulated and gate in REQUESTER_BOUND and (gap := requester_gap(gov.requester, [who], strict=True))
                ):
                    out.append(
                        Issue(
                            "approver",
                            f"/nodes/{i}/approvers",
                            f"{n['id']}: requester {gov.requester} cannot be compared with approver {who} ({gap}): the "
                            "regulated profile needs approver ≠ requester checked (carried spike b2)",
                        )
                    )
    return out


def plan_validate(root: Path | str, *, catalogue: Catalogue, change: str | None = None) -> PlanCheck:
    """`plan validate`: the plan DAG rules, then the squad's roster, shared teams and gate owners from the base."""
    a = active_plan(root, change)
    issues = [*check_plan(a.plan, catalogue), *squad_plan_issues(a.root, a, catalogue)]
    return PlanCheck(a.change_id, len(a.plan["nodes"]), issues)


def is_build_node(node: Mapping[str, Any]) -> bool:
    """A build node (carried SDD 02 §13): phase 5, not a human gate."""
    return bool(node["phase"] == "5" and node["kind"] != "human-gate")


def phase4_waits(plan: Mapping[str, Any], node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The phase-4 nodes not yet complete while `node` is a build node: it waits for all of them, whatever its
    dependsOn says, so a phase-4 node's merge cannot fall in a build node's window."""
    if not is_build_node(node):
        return []
    return [n for n in plan["nodes"] if n["phase"] == "4" and n["status"] != "complete"]


def iso(t: datetime) -> str:
    """A time as plan.json writes one: UTC, milliseconds, `Z` (JavaScript's toISOString, as upstream)."""
    t = t.astimezone(UTC)
    return f"{t:%Y-%m-%dT%H:%M:%S}.{t.microsecond // 1000:03d}Z"


def instant(text: object) -> datetime | None:
    """A time read from plan.json; None when it is not one (a lease that cannot be read is no live lease)."""
    if not isinstance(text, str):
        return None
    try:
        t = datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def live_until(node: Mapping[str, Any], now: datetime) -> bool:
    """The node's claim holds a lease that has not ended at `now`."""
    until = instant((node.get("claim") or {}).get("leaseUntil"))
    return until is not None and until > now


def lease_expired(node: Mapping[str, Any], now: datetime) -> bool:
    """A running node whose claim's lease has ended at `now` (nobody renewed it): claim takes it over, so it is ready
    again. Never a node dispatched to the Copilot cloud agent: it cannot renew its lease, and works on."""
    claim = node.get("claim")
    return (
        node["status"] == "running"
        and claim is not None
        and node.get("dispatch") is None
        and claim.get("executor") != "copilot-cloud"
        and not live_until(node, now)
    )


def next_nodes(plan: Mapping[str, Any], now: datetime | None = None) -> list[Mapping[str, Any]]:
    """Nodes whose parents are all complete (REQ-ORC-004); phase 3 to 8 only once the spec is frozen. A running node
    whose lease has expired at `now` is ready too: claim takes it over. Callers pass `readiness(a)`, so a node a
    re-freeze reopened is neither done nor skipped (carried DEV-180). In a three-level plan a node also waits for its
    writer parents' phases of other phases to merge (`phase_waits`)."""
    at = now or datetime.now(UTC)
    done = {n["id"] for n in plan["nodes"] if n["status"] == "complete"}
    return [
        n
        for n in plan["nodes"]
        if (n["status"] in ("pending", "ready") or lease_expired(n, at))
        and all(d in done for d in n.get("dependsOn") or [])
        and not (re.fullmatch(r"[3-8]", n["phase"]) and plan["specFreeze"] is None)
        and not phase4_waits(plan, n)
        # carried D-48: a writer parent of another phase is merged through its phase's PR first
        and not phase_waits(plan, n)
    ]


def plan_next(root: Path | str, change: str | None = None, now: datetime | None = None) -> PlanNext:
    """`plan next`: the active change's ready nodes, naming each one whose lease expired with its run. An abandoned
    change refuses (carried SH-02 §6)."""
    a = active_plan(root, change)
    problem = abandoned_problem(a.root, a.change_id, a.plan)
    if problem:
        raise RefusedError(problem)
    from sdlc_state.readiness import readiness  # readiness reads verdicts, which read the plan

    at = now or datetime.now(UTC)
    ready = next_nodes(readiness(a), at)  # carried DEV-180: a node a re-freeze reopened is ready again
    expired = [
        {"id": n["id"], "runId": n["claim"]["runId"], "leaseUntil": n["claim"]["leaseUntil"]}
        for n in ready
        if lease_expired(n, at)
    ]
    return PlanNext(a.change_id, [n["id"] for n in ready], expired)


def change_record(root: Path | str, change_id: str) -> tuple[str, dict[str, Any] | None]:
    """The state branch's name and the change's index entry on it, fetched from origin when there is one; the entry is
    None when it cannot be read."""
    state_branch = assert_branch_name(
        root, mapping(load_config(Path(root)).get("git")).get("stateBranch", "harness-state"), "git.stateBranch"
    )
    tip = state_tip(root, state_branch)
    text = state_file(root, tip, f"features/{change_id}.json") if tip else None
    try:
        entry = mapping(parse_json(text)) if text else {}
    except DataError:
        entry = {}
    return state_branch, dict(entry) or None


def abandoned_problem(root: Path | str, change_id: str, plan: Mapping[str, Any]) -> str | None:
    """Why the change may not be written, if it is abandoned (carried SH-02 §6): once its index entry or its plan says
    so, nothing but `plan abandon`'s own re-run writes it again. An entry it cannot read refuses too (fails closed)."""
    never = "an abandoned change is never resumed; its work goes in a new change"
    if plan.get("status") == "abandoned":
        return f"{change_id} is abandoned (plan.json): {never}"
    state_branch, entry = change_record(root, change_id)
    if entry is None:
        return f"cannot read {change_id}'s record on {state_branch}: a write first checks the change is not abandoned"
    if entry.get("status") == "abandoned":
        return f"{change_id} is abandoned (features/{change_id}.json on {state_branch}): {never}"
    return None


def downgrade_problem(root: Path | str, change_id: str, plan: Mapping[str, Any]) -> str | None:
    """Why a plan without `branching` is a three-level change that dropped it, or None (upstream's owner decision
    121: a change finishes as it began). A version of its plan.json in any commit reachable from HEAD said
    three-level, or the plan keeps a three-level record (phases, a change PR, a node's branch, PR or history). A
    history it cannot read refuses (fails closed); a plan.json never committed has none to compare."""
    if is_three_level(plan):
        return None
    restore = "a change finishes as it began: restore branching: three-level"
    traces = [k for k in ("phases", "pr") if plan.get(k) is not None]
    traces += sorted({k for n in plan["nodes"] for k in ("branch", "pr", "history") if n.get(k) is not None})
    if traces:
        return (
            f"{change_id}'s plan.json has no branching but keeps three-level records ({', '.join(traces)}): {restore}"
        )
    path = f"{CHANGES}/{change_id}/plan.json"
    try:
        # every commit reachable from HEAD whose tree holds plan.json (merges against each parent): a tree-level
        # comparison, which no .gitattributes changes
        listed = safe_git(root, ["log", "--full-history", "-m", "--diff-filter=d", "--format=%H", "HEAD", "--", path])
        shas = list(dict.fromkeys(listed.split()))
        # each blob as committed (cat-file runs no textconv or filter), all in one git, read by the plan's parser
        for sha, blob in zip(shas, cat_blobs(root, [f"{sha}:{path}" for sha in shas]), strict=True):
            if blob is None:
                raise GitError(["cat-file", "--batch"], f"{sha[:12]} lists {path} and holds none")
            if is_three_level(mapping(parse_json(blob.decode("utf-8")))):
                return (
                    f"{change_id} was planned three-level (its plan.json says branching: three-level in {sha[:12]}), "
                    f"and its plan.json no longer says so: {restore}"
                )
    except (GitError, DataError, UnicodeDecodeError) as err:
        return f"the history of {path} cannot be read ({err}): it says how the change branches"
    return None


def plan_status(root: Path | str, change: str | None = None, now: datetime | None = None) -> PlanStatus:
    """`plan status`: the active change's nodes and their count by status; a running node whose lease expired says
    so. A node a re-freeze reopened shows as pending, with the reason (carried DEV-180, DEV-250)."""
    from sdlc_state.pr_levels import waiting_prs  # pr_levels reads governance, which reads plans
    from sdlc_state.readiness import readiness, reopen_reason  # readiness reads verdicts, which read the plan

    a = active_plan(root, change)
    at = now or datetime.now(UTC)
    view = readiness(a)
    counts: dict[str, int] = {}
    for n in view["nodes"]:
        counts[n["status"]] = counts.get(n["status"], 0) + 1
    shown = []
    for n, was in zip(view["nodes"], a.plan["nodes"], strict=True):
        why = reopen_reason(a, was) if n["status"] != was["status"] else None
        shown.append(
            {
                "id": n["id"],
                "phase": n["phase"],
                "status": n["status"],
                **({"reopened": True, "reopenedBecause": why} if why else {}),
                **({"leaseExpired": True} if lease_expired(n, at) else {}),
            }
        )
    try:
        entry = change_record(a.root, a.change_id)[1] or {}
    except GitError:  # an entry it cannot read shows no abandonment, and does not say the change merged
        entry = {}
    record = entry.get("abandonment") if entry.get("status") == "abandoned" else None
    return PlanStatus(
        a.change_id,
        a.plan["branch"],
        a.plan.get("status"),
        a.plan["specFreeze"],
        counts,
        shown,
        dict(record) if isinstance(record, Mapping) else None,
        [] if entry.get("status") == "merged" else waiting_prs(a.plan),
    )
