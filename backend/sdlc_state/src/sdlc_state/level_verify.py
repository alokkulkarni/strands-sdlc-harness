"""gate verify `--node` and `--phase` in a three-level change (carried D-48, SH-ADR-0018, SDD 02 §6 "Merging at each
level"; REQ-ORC-014, REQ-GOV-005): a node's or a phase cut's verify at its head, the one merge_request runs before it
merges that level's PR.

Ported from sdlc-harness `21adf8c` `packages/cli/src/pr-levels.ts` (`phaseOfNode`, `nodeVerifyProblems`,
`coveredAt`, `phaseVerifyProblems`, `phaseGateProblems`, `archReviewProblems`) and `packages/cli/src/gates.ts`
(`levelVerify`). Upstream also refused a node worktree with work not in its PR's head; node worktrees are the
worker's (M07).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from sdlc_state.attestation import attestation_problems
from sdlc_state.branching import (
    branched_node,
    is_refreeze_branch,
    is_three_level,
    phase_branch_name,
    remote_ref,
    tip_of,
)
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import has_remote
from sdlc_state.github import GitHub, origin_repo
from sdlc_state.governance import Governance
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.plan_md import build_node_problems
from sdlc_state.pr_levels import (
    GATE_PHASE,
    _ancestor,
    _nodes_of_cut,
    _read,
    _short,
    branching_problems,
    draft_run,
    level_approvers,
    node_commit_problems,
    phase_history_problems,
    writer_head,
)
from sdlc_state.solution_arch import SOLUTION_DOC, solution_arch_node
from sdlc_state.verdicts import read_verdict, requester

_DRAFT_SUFFIX = re.compile(r"-s([1-9][0-9]*)$")


def phase_of_node(plan: Mapping[str, Any], node: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The phase cut a node's PR goes into: its re-freeze's `-s<n>` cut, else its phase's cut not yet merged."""
    cuts = plan.get("phases") or []
    s = _DRAFT_SUFFIX.search(node.get("branch") or "")
    if s:
        branch = phase_branch_name(plan, "2", f"-s{s[1]}")
        return next((c for c in cuts if c["branch"] == branch), None)
    return next(
        (
            c
            for c in reversed(cuts)
            if c["phase"] == node["phase"] and c["status"] != "merged" and not is_refreeze_branch(c["branch"])
        ),
        None,
    )


def _tips(a: ActivePlan) -> tuple[str, str]:
    """The change branch's and the base's tips, origin's where there is one."""
    remote = has_remote(a.root)
    return tip_of(a.root, a.plan["branch"], remote), tip_of(a.root, a.plan["baseBranch"], remote)


def node_verify_problems(
    a: ActivePlan,
    node: Mapping[str, Any],
    head: str,
    *,
    catalogue: Catalogue,
    profile: str | None,
    onto: str | None = None,
) -> list[str]:
    """`gate verify --node` at `head` (SDD 02 §6): the node's gates pass with each verdict's commit on the node branch
    and its outputs unchanged since the review, its attestations hold there, its own commits carry its trailer and leave
    the change's state alone, a re-freeze's amended architecture is reviewed at its head, and a build node's plan file
    and window hold at it. `onto`: after its PR merged, the phase branch's commit the merge went onto."""
    nid = node["id"]
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    outputs = [
        o
        for o in node.get("outputs") or []
        if o and not o.startswith(".harness/") and o != f"docs/specs/{a.change_id}/conformance.md"
    ]
    out: list[str] = []
    for gate in node["gates"]:
        v = read_verdict(a.root, f"{vdir}/{nid}.{gate}.json")
        if not v:
            out.append(f"{nid} has no {gate} verdict: its reviewer records it (gate record)")
            continue
        if v["verdict"] != "pass":
            out.append(f"{nid}.{gate} is {v['verdict']}: fix the findings and record {gate} again")
            continue
        out += _covered_at(a, node, v, head, outputs)
        if (gate == "tests-red-first" and v["reviewer"]["kind"] != "agent") or gate == "delivery-valid":
            out += attestation_problems(a, v, catalogue=catalogue, profile=profile, head=head)
    cut = phase_of_node(a.plan, node)
    change, base = _tips(a)
    phase_tip = onto or (tip_of(a.root, cut["branch"], has_remote(a.root)) if cut else "")
    not_ = [x for x in (phase_tip, change, base) if x]
    out += node_commit_problems(a, node, head, not_)
    if draft_run(node):
        out += arch_review_problems(a, head)
    # a build node's plan file and commit window (SDD 02 §13), read at the head that merges
    if node["phase"] == "5" and node.get("kind") != "human-gate":
        ids = [n["id"] for n in a.plan["nodes"] if n["phase"] == "5"]
        found = build_node_problems(a.root, a.change_id, nid, a.plan["baseBranch"], ids, not_=not_, head=head)
        out += [f"{nid}: {p}" for p in found]
    return out


def _covered_at(
    a: ActivePlan, node: Mapping[str, Any], v: Mapping[str, Any], head: str, outputs: Sequence[str]
) -> list[str]:
    """A verdict covers the node at `head`: its commit is on the node branch, and for a review its outputs unchanged
    since."""
    from sdlc_state.plan_complete import output_pathspecs

    commit = v.get("reviewedCommit")
    label = f"{node['id']}.{v['gate']}"
    # a departure (8b security review): upstream passes a verdict that names no commit; gate record always names one,
    # but for tests-red-first's attestation, which names its red commit and is checked as an attestation
    if not commit:
        if v["gate"] == "tests-red-first" and v["reviewer"]["kind"] != "agent":
            return []
        return [f"{label} names no reviewed commit: record the review again of the node branch's head"]
    if not _ancestor(a.root, commit, head):
        return [
            f"{label}'s commit {_short(commit)} is not on {node.get('branch') or 'the node branch'} at "
            f"{_short(head)}: record the review again of the node branch's head"
        ]
    if v["reviewer"]["kind"] != "agent" or not outputs:
        return []
    diff = ["diff", "--name-only", "--no-renames", f"{commit}..{head}", "--", *output_pathspecs(outputs)]
    changed = [p for p in _read(a.root, ["-c", "core.quotePath=false", *diff]).split("\n") if p]
    if not changed:
        return []
    return [
        f"{label} is stale: the node's outputs changed after the review ({', '.join(changed[:10])}): record the "
        "review again"
    ]


def arch_review_problems(a: ActivePlan, head: str) -> list[str]:
    """A re-freeze that amends the solution architecture (SDD 02 §7): when `head` changes it against the change branch,
    the solution-arch node's `critic-verdict` passes on a commit on `head` the change branch does not have (a fresh
    review of the draft run's head), the document unchanged since."""
    change, _ = _tips(a)
    arch = solution_arch_node(a.plan)
    if not change or arch is None:
        return []
    doc = f":(literal){SOLUTION_DOC}"
    if not _read(a.root, ["diff", "--name-only", change, head, "--", doc]):
        return []
    v = read_verdict(a.root, f"{CHANGES}/{a.change_id}/verdicts/{arch['id']}.critic-verdict.json")
    seen = str((v or {}).get("reviewedCommit") or "")
    reviewed = (
        v is not None
        and v["verdict"] == "pass"
        and bool(seen)
        and _ancestor(a.root, seen, head)
        and not _ancestor(a.root, seen, change)
        and not _read(a.root, ["diff", "--name-only", seen, head, "--", doc])
    )
    if reviewed:
        return []
    return [
        f"the re-freeze amends {SOLUTION_DOC}: {arch['id']}'s critic-verdict must review the re-freeze's head (its "
        "critic records it again before the spec node's PR merges)"
    ]


def phase_gate_problems(a: ActivePlan, cut: Mapping[str, Any], head: str) -> list[str]:
    """The human gates given on a phase cut's PR (SDD 02 §6): each recorded, passing, its review of the cut's head."""
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    out: list[str] = []
    for n in (x for x in a.plan["nodes"] if x.get("kind") == "human-gate"):
        for gate in n["gates"]:
            if GATE_PHASE.get(gate) != cut["phase"]:
                continue
            v = read_verdict(a.root, f"{vdir}/{n['id']}.{gate}.json")
            number = (cut.get("pr") or {}).get("number", "<n>")
            how = f"gate record --node {n['id']} --gate {gate} --human --pr {number}"
            if not v or v["verdict"] != "pass":
                out.append(f"{gate} is not recorded on {cut['branch']}'s PR: its approver approves the PR, then {how}")
            elif v.get("reviewedCommit") != head:
                out.append(
                    f"{gate}'s approval is of {_short(v.get('reviewedCommit'))}, not {cut['branch']}'s head "
                    f"{_short(head)}: its approver approves the head, then {how}"
                )
    return out


def phase_verify_problems(
    a: ActivePlan,
    cut: Mapping[str, Any],
    head: str,
    gov: Governance,
    github: GitHub,
    catalogue: Catalogue,
    onto: str | None = None,
) -> list[str]:
    """`gate verify --phase` at `head` (SDD 02 §6): every writer node of the cut complete with passing verdicts, the
    human gates given on it recorded and bound to `head`, and its branch only merges of approved node PRs. `onto`:
    after its PR merged, the change branch's commit the merge went onto."""
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    out: list[str] = []
    for n in _nodes_of_cut(a.plan, cut):
        if not is_refreeze_branch(cut["branch"]) and n["status"] != "complete":
            out.append(f"{n['id']} is {n['status']}: every writer node of {cut['branch']} merges its PR first")
        for gate in n["gates"]:
            v = read_verdict(a.root, f"{vdir}/{n['id']}.{gate}.json")
            if not v or v["verdict"] != "pass":
                out.append(f"{n['id']}.{gate} {f'is {v["verdict"]}' if v else 'has no verdict'}")
    out += phase_gate_problems(a, cut, head)
    if is_refreeze_branch(cut["branch"]):
        out += arch_review_problems(a, head)
    if not origin_repo(a.root):
        return [*out, "this repository's origin is not on GitHub, so its PRs and reviews cannot be read"]
    change, _ = _tips(a)
    who = level_approvers(gov, catalogue, requester(a))
    if who.gap:
        out.append(f"approver ≠ requester cannot be checked: {who.gap} (ADR-0004)")
    base_ref = remote_ref(a.plan["baseBranch"], has_remote(a.root))
    return out + phase_history_problems(a, cut, head, [onto or change], github, who, base_ref)


def level_verify(
    a: ActivePlan,
    gov: Governance,
    github: GitHub,
    catalogue: Catalogue,
    *,
    node: str | None = None,
    phase: str | None = None,
) -> list[str]:
    """`gate verify --node <id>` or `--phase <p>` (D-48, SDD 02 §6): the level's verify at its head on origin. A merged
    node PR is read through the branching check (only the history bounds its window)."""
    if node is not None and phase is not None:
        raise UsageError("a level verify names a node or a phase, not both")
    if not is_three_level(a.plan):
        flag = "--node" if node is not None else "--phase"
        raise RefusedError(f"gate verify {flag} is for a three-level change: {a.change_id} plans two levels")
    if node is not None:
        n = next((x for x in a.plan["nodes"] if x["id"] == node), None)
        if n is None:
            raise UsageError(f"no node {node} in {a.change_id}")
        if not branched_node(a.plan, n) or not n.get("branch"):
            raise RefusedError(f"{node} has no node branch: only a claimed writer node has a level verify")
        if n["status"] == "complete" and (n.get("pr") or {}).get("head"):
            return branching_problems(a, gov, github, catalogue)
        head = writer_head(a, n)
        if not head:
            raise RefusedError(f"{n['branch']} is not on origin: push the node's work first")
        return node_verify_problems(a, n, head, catalogue=catalogue, profile=gov.profile)
    cuts = list(a.plan.get("phases") or [])
    cut = next((c for c in reversed(cuts) if c["phase"] == phase and c["status"] != "merged"), None) or next(
        (c for c in reversed(cuts) if c["phase"] == phase), None
    )
    if cut is None:
        raise RefusedError(f"phase {phase} has no phase branch in {a.change_id}: plan status lists them")
    recorded = (cut.get("pr") or {}).get("head") or ""
    tip = "" if cut["status"] == "merged" else tip_of(a.root, cut["branch"], has_remote(a.root))
    moved = (
        [
            f"{cut['branch']} moved since its PR's head was recorded ({_short(recorded)}, now {_short(tip)}): open "
            "its PR again, which records the new head"
        ]
        if recorded and tip and tip != recorded
        else []
    )
    head = recorded if cut["status"] == "merged" else tip
    if not head:
        raise RefusedError(f"{cut['branch']} has no head to verify: it is not on origin, nor is a merged head recorded")
    return moved + phase_verify_problems(a, cut, head, gov, github, catalogue)
