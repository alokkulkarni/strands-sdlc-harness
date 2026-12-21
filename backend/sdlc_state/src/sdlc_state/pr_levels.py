"""The levels of a three-level change (carried D-48, SH-ADR-0018, SDD 02 §6; REQ-ORC-014, REQ-GOV-002, REQ-GOV-005,
REQ-GOV-006): which PR the plan records at each level, the head a writer node's review covers, the PR a human gate is
given on, and gate verify's `branching` check of the branches' history.

Ported from sdlc-harness `21adf8c` `packages/cli/src/pr-levels.ts` (`GATE_PHASE`, `gateCuts`, `draftRun`,
`levelApprovers` for node and phase PRs, `recordedReviewProblems`, `nodeOwnPaths`, `nodeCommitProblems`, `nodePrs`,
`phaseHistoryProblems`, `branchingProblems`, `ownCommitProblem`, `refreezeCopyHolds`) and
`packages/cli/src/gates.ts` (`writerHead`, `gatePr`, `approvalChange`). A plan without branching never reaches the
level rules: `gate_cuts` is empty and `writer_head` None for it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.plan import is_writer_node

from sdlc_state.branching import branched_node, is_refreeze_branch, is_three_level, remote_ref, tip_of
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.git import GitError, clean_merge, has_remote, safe_git_bytes
from sdlc_state.github import GitHub, origin_repo
from sdlc_state.governance import Governance, gate_approvers
from sdlc_state.node_trailer import messages_of, nodes_named
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.refreeze_draft import draft_root
from sdlc_state.solution_arch import SOLUTION_DOC, solution_arch_node
from sdlc_state.verdicts import requester

# Human gates given on the PR of the phase whose output they approve (SDD 02 §6 "Human gates on the PR of what they
# approve"); every other human gate is given on the change PR, as before D-48.
GATE_PHASE: Mapping[str, str] = {
    "spec-freeze-approval": "2",
    "sme-rule-confirmation": "B3",
    "sme-plan-approval": "B6",
    "parallel-run-approval": "6",
}
_PULL = re.compile(r"/pull/(\d+)#")


def gate_cuts(plan: Mapping[str, Any], gate: str) -> list[dict[str, Any]]:
    """The phase cuts a human gate is given on, oldest first; empty when the gate goes on the change PR."""
    phase = GATE_PHASE.get(gate)
    if not is_three_level(plan) or phase is None:
        return []
    return [p for p in plan.get("phases") or [] if p.get("phase") == phase]


def waiting_prs(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The node, phase and change PRs of a three-level plan that wait for a person's approval (SDD 02 §6 "Waiting for a
    person"; upstream's `waitingPrs`), read from the plan alone: awaiting-merge nodes (and a re-freeze draft run) with
    an open PR, phase cuts whose PR is open, and the change PR once the plan is marked complete."""
    if not is_three_level(plan):
        return []
    out: list[dict[str, Any]] = []
    for n in plan["nodes"]:
        pr = n.get("pr") or {}
        if pr and not pr.get("head") and n.get("branch") and (n["status"] == "awaiting-merge" or draft_run(n)):
            out.append({"level": "node", "pr": pr["number"], "branch": n["branch"], "node": n["id"]})
    for c in plan.get("phases") or []:
        if c["status"] == "pr-open" and c.get("pr"):
            out.append({"level": "phase", "pr": c["pr"]["number"], "branch": c["branch"], "phase": c["phase"]})
    if plan.get("pr") and plan.get("status") == "complete":
        out.append({"level": "change", "pr": plan["pr"]["number"], "branch": plan["branch"]})
    return out


def draft_run(node: Mapping[str, Any]) -> bool:
    """A spec node's re-freeze draft run: complete, holding a claim on its `-s<n>` branch (carried D-51 (1))."""
    return node.get("status") == "complete" and is_refreeze_branch(node.get("branch") or "")


def writer_head(a: ActivePlan, node: Mapping[str, Any]) -> str | None:
    """The tip of a three-level writer node's branch on origin (fetched), or None for any other node. A re-freeze
    amending the solution architecture has its document reviewed on the draft run's `-s<n>` branch (SDD 02 §7)."""
    if not branched_node(a.plan, node) or not node.get("branch"):
        return None
    draft = next((n for n in a.plan["nodes"] if n["id"] != node["id"] and draft_run(n) and n.get("claim")), None)
    arch = solution_arch_node(a.plan)
    amended = draft is not None and arch is not None and arch["id"] == node["id"] and (node.get("pr") or {}).get("head")
    branch: str = draft["branch"] if amended and draft else node["branch"]
    tip = tip_of(a.root, branch, has_remote(a.root))
    if not tip:
        raise RefusedError(f"{branch} is not on origin: push the node's work first")
    return tip


def gate_pr(a: ActivePlan, gate: str, pr: int) -> dict[str, Any] | None:
    """The phase cut a human gate is given on and whose PR `pr` must be (SDD 02 §6): None for a gate given on the
    change PR. Refused when the plan records another PR for it, or none is open."""
    cuts = gate_cuts(a.plan, gate)
    if not cuts:
        change_pr = (a.plan.get("pr") or {}).get("number")
        if is_three_level(a.plan) and change_pr is not None and change_pr != pr:
            raise RefusedError(
                f"PR #{pr} is not {a.change_id}'s change PR #{change_pr}, where {gate} is given: record it with "
                f"--pr {change_pr}"
            )
        return None
    cut: dict[str, Any] | None = next(
        (c for c in reversed(cuts) if c.get("status") == "pr-open" and (c.get("pr") or {}).get("head")), None
    )
    if cut is None:
        raise RefusedError(f"{gate} is given on phase {cuts[0]['phase']}'s PR, and none is open with its head recorded")
    number = cut["pr"]["number"]
    if number != pr:
        raise RefusedError(
            f"PR #{pr} is not the PR the plan records for {gate}: PR #{number} ({cut['branch']}); record the approval "
            f"given there (--pr {number})"
        )
    return cut


def approval_change(plan: Mapping[str, Any], v: Mapping[str, Any]) -> tuple[str, str]:
    """The branch and base whose PR a regulated approval is re-read on: a phase-PR gate's cut (D-48), else the
    change's."""
    m = _PULL.search(v["reviewer"].get("reference") or "")
    cut = next(
        (c for c in gate_cuts(plan, v["gate"]) if m and str((c.get("pr") or {}).get("number")) == m[1]),
        None,
    )
    return (cut["branch"], plan["branch"]) if cut else (plan["branch"], plan["baseBranch"])


def recorded_heads(cuts: Sequence[Mapping[str, Any]]) -> str:
    """The cuts and the heads their PRs record, for a message."""
    return ", ".join(f"{c['branch']}: {((c.get('pr') or {}).get('head') or 'none')[:7]}" for c in cuts)


# --- the `branching` check of gate verify (SDD 02 §6 "Enforcement"; D-48) -------------------------------------------

_REVIEW_ID = re.compile(r"#pullrequestreview-(\d+)$")
_SUPERSEDE = re.compile(r"-s([1-9][0-9]*)$")
_LOGIN = re.compile(r"@[A-Za-z0-9][A-Za-z0-9-]{0,38}")
_PLAN_FILE = re.compile(r"N[0-9]{2,}-[a-z0-9-]+\.md")
_REFREEZE = re.compile(r"chore\(harness\): re-freeze \S+ from (docs/proposals/[^/\s]+/supersede-[1-9][0-9]*)")


@dataclass(frozen=True)
class Approvers:
    """Who approves a PR at a level (SDD 02 §6; upstream's `levelApprovers`): the squad's tech leads and product owners,
    pr-approval's approvers for the regulated change PR; never the requester unless GitHub enforces the reviews of a
    lite or smart change (ADR-0004: in harness-fallback mode, approvers other than the requester; regulated, never the
    requester). `gap`: why the requester cannot be kept from approving, in the fallback: a requester that is no GitHub
    login (a git email, "unknown") or none at all never matches a review's login (owner decision 2026-12-21: fails
    closed)."""

    approvers: tuple[str, ...]
    not_by: tuple[str, ...]
    gap: str = ""


def level_approvers(
    gov: Governance, catalogue: Catalogue, requested_by: str | None, *, level: str = "node"
) -> Approvers:
    owners = gov.owners
    if level == "change" and catalogue.is_regulated(gov.profile):
        approvers = tuple(gate_approvers("pr-approval", owners))
    else:
        approvers = tuple(dict.fromkeys([*owners.tech_leads, *owners.product_owners]))
    # fails closed: any mode but exactly "github" is the fallback
    if gov.enforcement == "github" and not catalogue.is_regulated(gov.profile):
        return Approvers(approvers, ())
    # the state branch's record anchors the requester; feature.json (the change branch's word) only adds to it
    not_by = tuple(p for p in (gov.requester, requested_by or "") if p)
    gap = next((f"{p} is not a GitHub login" for p in not_by if not _LOGIN.fullmatch(p)), "")
    return Approvers(
        approvers, not_by, gap if gov.requester else "the change's record on the state branch names no requester"
    )


def _short(s: str | None) -> str:
    return (s or "")[:12] or "none"


def _same(a: str, b: str) -> bool:
    return a.removeprefix("@").lower() == b.removeprefix("@").lower()


def _read(root: Path, args: Sequence[str]) -> str:
    """A safe git read (hooks and config off), a message or path that is not UTF-8 replaced, never a failed read."""
    return safe_git_bytes(root, args).decode("utf-8", "replace").strip()


def _blob(root: Path, spec: str) -> bytes | None:
    try:
        return safe_git_bytes(root, ["show", spec])
    except GitError:
        return None


def _ancestor(root: Path, commit: str, of: str) -> bool:
    try:
        safe_git_bytes(root, ["merge-base", "--is-ancestor", commit, of])
    except GitError:
        return False
    return True


def recorded_review_problems(
    root: Path,
    github: GitHub,
    pr: Mapping[str, Any],
    what: str,
    who: Approvers,
    merge_commit: str | None = None,
) -> list[str]:
    """The recorded review of a merged PR, re-read from GitHub (SDD 02 §6 "Enforcement"): a listed approver's APPROVED
    review of the recorded head, and `merge_commit` GitHub's own merge of the PR. An unreadable GitHub is a problem
    (fail closed)."""
    number, head = pr.get("number"), pr.get("head")
    m = _REVIEW_ID.search(pr.get("review") or "")
    if not head or not m:
        return [f"{what} has no approving review recorded (merge_request records it)"]
    try:
        reviews = list(github.reviews(root, int(number or 0)))
        pull = github.pull_request(root, str(number))
    except Exception as err:  # whatever the GitHub client raises, the check fails
        return [f"{what}: cannot read PR #{number}: {err}"]
    if len(reviews) >= 100:
        return [f"{what}: PR #{number} has 100 reviews or more, beyond the one page read: ask a person to check it"]
    out: list[str] = []
    if merge_commit is not None and (pull.state != "merged" or pull.merge_commit != merge_commit):
        theirs = _short(pull.merge_commit) if pull.state == "merged" else "not merged"
        out.append(
            f"{what}: {_short(merge_commit)} is not GitHub's merge of PR #{number} ({theirs}): a merge made outside "
            "merge_request"
        )
    r = next((x for x in reviews if str(x.id) == m[1]), None)
    if r is None:
        return [*out, f"{what}: its recorded review {pr['review']} is not a review of PR #{number}"]
    if not any(_same(p, r.login) for p in who.approvers) or any(_same(p, r.login) for p in who.not_by):
        out.append(f"{what}: its recorded review is by @{r.login.lower()}, who is not a listed approver")
    if r.state != "APPROVED":
        out.append(f"{what}: its recorded review is {r.state or 'unknown'}, not an approval")
    if r.commit != head:
        out.append(f"{what}: its recorded review covers {_short(r.commit)}, not the merged head {_short(head)}")
    return out


def node_own_paths(a: ActivePlan, node: Mapping[str, Any], branch: str | None = None) -> list[str]:
    """The paths a node's own commits may change: its outputs (a re-freeze run's, its draft folder and the solution
    architecture), the change's state left out."""
    from sdlc_state.plan_complete import node_outputs  # plan_complete imports this module's importers

    s = _SUPERSEDE.search(branch or node.get("branch") or "")
    if s:
        return [f"{draft_root(a.change_id)}/supersede-{s[1]}", SOLUTION_DOC]
    return [p for p in node_outputs(a.plan, node) if p and not p.startswith(".harness/")]


def _touching(root: Path, span: Sequence[str], specs: Sequence[str]) -> list[str]:
    """The non-merge commits of `span` that change a path the pathspecs select, newest first."""
    out = _read(root, ["log", "--no-merges", "--no-renames", "--format=%H", *span, "--", *specs])
    return [c for c in out.split("\n") if c]


def _merged_by_hand(root: Path, c: str, p1: str, p2: str, specs: Sequence[str] = ()) -> tuple[list[str], bool]:
    """What merge `c` of `p1` and `p2` changed beyond git's automatic merge of them (`merge-tree`, its conflicts'
    markers in place), among `specs` when given, and whether that automatic merge was clean: a merge's own content,
    which neither parent brought (SH-02 §6)."""
    tree, _, clean = clean_merge(root, p1, p2)
    changed = _read(root, ["diff-tree", "-r", "-z", "--name-only", "--no-renames", tree, c, "--", *specs])
    return [p for p in changed.split("\0") if p], clean


def node_commit_problems(
    a: ActivePlan, node: Mapping[str, Any], head: str, not_: Sequence[str], branch: str | None = None
) -> list[str]:
    """A node branch's own commits, those of `head` none of `not_` has (SDD 02 §6 "Enforcement"; D-01): every one
    carries the node's `Harness-Node` line, none changes the change's state under `.harness/changes/<id>/`, and none
    changes a path outside the node's outputs and plan file. A merge on the node branch (of its phase, the base or the
    change branch, SH-02 §6) is held to the same paths for what it changes beyond git's automatic merge."""
    from sdlc_state.plan_complete import output_pathspecs

    refs = [r for r in not_ if r]
    span = [head, *(["--not", *refs] if refs else [])]
    msgs = messages_of(_read(a.root, ["log", "-z", "--no-merges", "--format=%H%n%B", *span]))
    merges = [x for x in _read(a.root, ["rev-list", "--merges", "--parents", *span]).split("\n") if x]
    if not msgs and not merges:
        return []

    def listed(shas: Sequence[str]) -> str:
        first = ", ".join(f'{_short(c)} ("{msgs.get(c, "").split(chr(10))[0]}")' for c in shas[:10])
        return first + (f" and {len(shas) - 10} more" if len(shas) > 10 else "")

    nid = node["id"]
    out: list[str] = []
    untagged = [c for c, m in msgs.items() if nid not in nodes_named(m)]
    if untagged:
        out.append(f"{nid}: {listed(untagged)} carry no Harness-Node: {nid} trailer: a node's commits carry it")
    state = f"{CHANGES}/{a.change_id}/"
    in_state = _touching(a.root, span, [f":(literal){state}"])
    if in_state:
        out.append(
            f"{nid}: {listed(in_state)} change the change's state ({state}): state is written only on the change "
            "branch, by the state library"
        )
    own = [*node_own_paths(a, node, branch), f"docs/specs/{a.change_id}/plan/{nid}.md"]
    excludes = [
        re.sub(r"^:\(([a-z]+)\)", r":(exclude,\1)", x) for x in output_pathspecs(own) if not x.startswith(":(exclude")
    ]
    outside_specs = [":(literal).", *excludes, f":(exclude,literal){state}"]
    outside = _touching(a.root, span, outside_specs)
    if outside:
        out.append(
            f"{nid}: {listed(outside)} change paths outside its outputs and plan file: a node's commits change only "
            "what it owns; move other work to the node that owns it"
        )
    for line in merges:
        c, p1, p2, more = _parents(line)
        if more or p2 is None:
            out.append(f"{nid}: {_short(c)} is an octopus merge on its node branch: merge one branch at a time")
            continue
        for specs, what in (
            ([f":(literal){state}"], f"the change's state ({state})"),
            (outside_specs, "paths of its own outside its outputs and plan file"),
        ):
            own_paths, _ = _merged_by_hand(a.root, c, p1, p2, specs)
            if own_paths:
                more_ = f" and {len(own_paths) - 5} more" if len(own_paths) > 5 else ""
                out.append(f"{nid}: merge {_short(c)} changes {what} ({', '.join(own_paths[:5])}{more_})")
    return out


def node_prs(node: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """A node's PR records: every earlier one in its history (carried D-51 (2)), then its current one."""
    return [*((h.get("pr") or {}) for h in node.get("history") or []), *([node["pr"]] if node.get("pr") else [])]


def _nodes_of_cut(plan: Mapping[str, Any], cut: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The nodes whose PRs go into a phase cut: the phase's writer nodes, or a re-freeze's spec node."""
    if is_refreeze_branch(cut["branch"]):
        s = _SUPERSEDE.search(cut["branch"])
        suffix = f"-s{s[1]}" if s else ""
        return [
            n
            for n in plan["nodes"]
            if (n.get("branch") or "").endswith(suffix)
            or any(h.get("branch", "").endswith(suffix) for h in n.get("history") or [])
        ]
    return [n for n in plan["nodes"] if n["phase"] == cut["phase"] and is_writer_node(plan, n)]


def _parents(line: str) -> tuple[str, str, str | None, bool]:
    """A `rev-list --parents` line: the commit, its first and second parents, and whether it has more."""
    parts = line.split(" ")
    return parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else None, len(parts) > 3


def phase_history_problems(
    a: ActivePlan,
    cut: Mapping[str, Any],
    head: str,
    from_: Sequence[str],
    github: GitHub,
    who: Approvers,
    base_ref: str,
) -> list[str]:
    """A phase branch's history from `head` back to `from_` (SDD 02 §6 "Enforcement"): every first-parent commit is a
    merge of a recorded node PR (its second parent the head the plan records, its recorded review a listed approver's
    approval of that head), and each such node's own commits pass `node_commit_problems`."""
    nodes = _nodes_of_cut(a.plan, cut)
    froms = [f for f in from_ if f]
    lines = _read(a.root, ["rev-list", "--first-parent", "--parents", head, *(["--not", *froms] if froms else [])])
    out: list[str] = []
    seen: set[int] = set()
    for line in filter(None, lines.split("\n")):
        c, p1, p2, more = _parents(line)
        if p2 is None or more:
            out.append(
                f"branching: {_short(c)} on {cut['branch']} is no merge of a node PR: a phase branch takes only "
                "merge_request's merges of approved node PRs"
            )
            continue
        owner = next((n for n in nodes if any(p.get("head") == p2 for p in node_prs(n))), None)
        pr = next((p for p in node_prs(owner) if p.get("head") == p2), None) if owner else None
        if owner and pr and pr.get("number") in seen:
            out.append(f"branching: {_short(c)} merges {owner['id']}'s PR #{pr['number']} a second time")
            continue
        if not owner or not pr or not pr.get("review"):
            out.append(
                f"branching: {_short(c)} merges {_short(p2)} into {cut['branch']}, which is no node PR head recorded "
                "by merge_request (a PR merged outside merge_request?)"
            )
            continue
        seen.add(pr["number"])
        what = f"branching: {owner['id']}'s PR #{pr['number']}"
        out += recorded_review_problems(a.root, github, pr, what, who, c)
        current = [{"branch": owner.get("branch"), "pr": owner["pr"]}] if owner.get("pr") else []
        runs = [*(owner.get("history") or []), *current]
        ran = next((h.get("branch") for h in runs if (h.get("pr") or {}).get("head") == p2), None)
        out += node_commit_problems(a, owner, p2, [p1, *froms, base_ref], ran)
    return out


def branching_problems(a: ActivePlan, gov: Governance, github: GitHub, catalogue: Catalogue) -> list[str]:
    """The `branching` check of gate verify (SDD 02 §6 "Enforcement"; D-48): every first-parent commit of the change
    branch after its fork from the base is a merge of a phase PR the plan records as merged (its second parent the
    recorded head, its review re-read from GitHub), a merge of the base, a commit of state paths only, or freeze's
    re-freeze commit; inside each merged phase, `phase_history_problems`. GitHub unreadable fails it (fail closed)."""
    if not is_three_level(a.plan):
        return []
    root, base = a.root, a.plan["baseBranch"]
    remote = has_remote(root)
    if not tip_of(root, base, remote):
        return [f"branching: the base branch {base} is not here: fetch it (git fetch origin)"]
    base_ref = remote_ref(base, remote)
    if not origin_repo(root):
        return ["branching: this repository's origin is not on GitHub, so its PRs and reviews cannot be read"]
    who = level_approvers(gov, catalogue, requester(a))
    try:
        fork = _read(root, ["merge-base", "HEAD", base_ref])
    except GitError:
        fork = ""
    if not fork:
        return [f"branching: {a.plan['branch']} and {base} share no commit"]
    lines = _read(root, ["rev-list", "--first-parent", "--parents", "--reverse", f"{fork}..HEAD"])
    out = [f"branching: approver ≠ requester cannot be checked: {who.gap} (ADR-0004)"] if who.gap else []
    seen: set[int] = set()
    for line in filter(None, lines.split("\n")):
        c, p1, p2, more = _parents(line)
        if more:
            out.append(f"branching: {_short(c)} on {a.plan['branch']} is an octopus merge: merge_request makes none")
            continue
        if p2 is None:
            why = _own_commit_problem(a, c, p1)
            if why:
                out.append(f"branching: {why}")
            continue
        if _ancestor(root, p2, base_ref):
            # a merge of the base: merge_request's own clean merge, nothing of its own (SH-02 §6)
            own_paths, clean = _merged_by_hand(root, c, p1, p2)
            if own_paths or not clean:
                shown = ", ".join(own_paths[:5]) + (f" and {len(own_paths) - 5} more" if len(own_paths) > 5 else "")
                out.append(
                    f"branching: {_short(c)} merges the base with changes of its own ({shown or 'a conflict'}): the "
                    "base reaches the change branch only through merge_request's clean merge, and a conflict is "
                    "resolved on a node branch"
                )
            continue
        cut = next((p for p in a.plan.get("phases") or [] if (p.get("pr") or {}).get("head") == p2), None)
        number = (cut or {}).get("pr", {}).get("number")
        if cut and number in seen:
            out.append(f"branching: {_short(c)} merges phase PR #{number}'s head a second time")
            continue
        if cut is None or cut.get("status") != "merged" or number is None:
            merged = (
                f"phase PR #{number} ({cut['branch']}), which merge_request has not recorded as merged"
                if cut and number is not None
                else f"{_short(p2)}, which is no recorded phase PR's head"
            )
            out.append(
                f"branching: {_short(c)} merges {merged} into {a.plan['branch']}: a PR merged outside merge_request"
            )
            continue
        seen.add(number)
        what = f"branching: phase PR #{number} ({cut['branch']})"
        out += recorded_review_problems(root, github, cut["pr"], what, who, c)
        out += phase_history_problems(a, cut, p2, [p1], github, who, base_ref)
    return out


def _state_path(change_id: str, p: str) -> bool:
    """The change's state the library commits on the change branch: its `.harness/changes/<id>/` and its plan files."""
    spec = f"docs/specs/{change_id}/"
    return (
        p.startswith(f"{CHANGES}/{change_id}/")
        or p in (f"{spec}plan.md", f"{spec}conformance.md")
        or (p.startswith(f"{spec}plan/") and _PLAN_FILE.fullmatch(p[len(spec) + 5 :]) is not None)
    )


def _own_commit_problem(a: ActivePlan, c: str, parent: str) -> str | None:
    """Why the change branch's non-merge commit `c` is not one the state library makes there (SDD 02 §6 "State lives
    on the change branch"): None for a commit of state paths only and for freeze's re-freeze commit (its draft copied
    into the spec folder byte for byte and removed, the spec files hashing to the record it writes)."""
    cid, spec = a.change_id, f"docs/specs/{a.change_id}/"
    subject = _read(a.root, ["log", "-1", "--format=%s", c])
    fields = _read(a.root, ["diff-tree", "-z", "--no-commit-id", "-r", "--name-status", "--no-renames", parent, c])
    pairs = fields.split("\0")
    changed = [(pairs[i], pairs[i + 1]) for i in range(0, len(pairs) - 1, 2)]
    off = [(status, p) for status, p in changed if not _state_path(cid, p)]
    if not off:
        return None
    m = _REFREEZE.fullmatch(subject)
    draft = m[1] if m and m[1].startswith(f"{draft_root(cid)}/supersede-") else None
    if draft is not None:
        rest = [p for status, p in off if not p.startswith(spec) and not (p.startswith(f"{draft}/") and status == "D")]
        if not rest and _refreeze_copy_holds(a, c, parent, draft, [p for _, p in off]):
            return None
    shown = [p for _, p in off]
    more = f" and {len(shown) - 5} more" if len(shown) > 5 else ""
    return (
        f'{_short(c)} ("{subject}") on {a.plan["branch"]} changes {", ".join(shown[:5])}{more}: the change branch '
        "takes only merges of approved phase PRs, merges of the base and the state library's commits; other files "
        "reach it through a node's PR"
    )


def _refreeze_copy_holds(a: ActivePlan, c: str, parent: str, draft: str, paths: Sequence[str]) -> bool:
    """freeze's re-freeze commit copies the draft it removes byte for byte into the spec folder, and every spec file
    it writes hashes to the freeze record it writes (SDD 02 §7)."""
    spec = f"docs/specs/{a.change_id}/"
    try:
        plan = json.loads(_blob(a.root, f"{c}:{CHANGES}/{a.change_id}/plan.json") or b"")
        files = json.loads(_blob(a.root, f"{c}:{plan.get('specFreeze') or ''}") or b"").get("files")
    except (ValueError, AttributeError):
        return False
    if not isinstance(files, dict):
        return False
    for p in (x for x in paths if x.startswith(spec)):
        now, was = _blob(a.root, f"{c}:{p}"), _blob(a.root, f"{parent}:{draft}/{p[len(spec) :]}")
        if now is None or was is None or now != was:
            return False
        if p in files and hashlib.sha256(now).hexdigest() != files[p]:
            return False
    return True
