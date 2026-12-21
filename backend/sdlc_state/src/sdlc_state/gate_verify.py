"""`gate verify` (carried SDD 02 §5, §7, §13): the active change's spec integrity, every recorded verdict re-checked,
complete nodes' passing verdicts, the chain's upstream hashes and the profile's enforcement.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` `gateVerify` and `attestationProblems`. The `sdlc gate
verify` command (its ok line, `--json` and exit codes) comes with the `sdlc` command (M04 PR 8, D-51): here it is the
`gate_verify` library function, which returns the failures. A check that comes in a later PR or milestone fails where
upstream's check would run, naming where it comes (D-52, owner 2026-12-16).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from sdlc_core.gates import VERIFY_NAMES

from sdlc_state.approvals import approval_problems
from sdlc_state.attestation import attestation_problems
from sdlc_state.catalogue import Catalogue
from sdlc_state.chain import stale_upstreams
from sdlc_state.clarifications import MAX_CLARIFICATIONS_BYTES, read_clarifications
from sdlc_state.conformance import conformance_accepted
from sdlc_state.diff_hash import diff_stale_issue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence_pack import evidence_complete
from sdlc_state.freeze import _freeze_record, _unfrozen, is_spec_file, spec_folder, walk
from sdlc_state.gate_binding import ReferenceIndex, binding_problems, reference_index
from sdlc_state.git import GitError, ref_exists, safe_git
from sdlc_state.github import GitHub
from sdlc_state.governance import Governance, governance
from sdlc_state.level_verify import level_verify
from sdlc_state.node_outputs import export_problems, touches_diagrams
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, ActivePlan, abandoned_problem, active_plan, change_record, downgrade_problem
from sdlc_state.post_merge import post_merge_scope
from sdlc_state.post_merge_rules import is_post_merge
from sdlc_state.pr_levels import approval_change, branching_problems
from sdlc_state.readiness import output_stale_issue
from sdlc_state.refreeze_draft import draft_root, file_sha256, next_supersede
from sdlc_state.repo_files import NotRegularError, read_regular
from sdlc_state.solution_arch import first_change_conflict, post_freeze_architecture, render_problems
from sdlc_state.verdicts import is_attestation_gate, read_verdict, stale_issue, verdict_issues

# the reverse-engineered rules register (upstream's `.harness/re` products, `rules/register.json`)
RULES_REGISTER = ".harness/re/rules/register.json"


def gate_verify(
    root: Path | str,
    change: str | None,
    *,
    catalogue: Catalogue,
    github: GitHub,
    gate: str | None = None,
    skip: Iterable[str] = (),
    pr: int | None = None,
    node: str | None = None,
    phase: str | None = None,
) -> list[str]:
    """Every failure of the change's gates, one line each; [] when they all hold. `gate` selects one gate's checks,
    `skip` leaves gates out, `pr` names the change PR (by default, the open pull request from the change's branch).
    `node` or `phase`: that level's verify in a three-level change (`level_verify`, M04 PR 8b) instead."""
    _known_gate(gate)
    a = active_plan(root, change)
    plan = a.plan
    # carried SH-02 §6: an abandoned change fails, so its change PR's required check fails, and each level's verify (a
    # record it cannot read is governance's failure below)
    entry = change_record(a.root, a.change_id)[1] or {}
    if plan.get("status") == "abandoned" or entry.get("status") == "abandoned":
        return [str(abandoned_problem(a.root, a.change_id, plan))]
    if node is not None or phase is not None:
        try:
            level_gov = governance(a.root, a.change_id, a.plan, catalogue=catalogue)
        except (RefusedError, GitError, UsageError) as err:
            return [f"governance: {err}"]
        return level_verify(a, level_gov, github, catalogue, node=node, phase=phase)
    skipped = set(skip)

    def want(g: str) -> bool:
        return (not gate or gate == g) and g not in skipped

    # carried D-56 (owner decision 139 (b)): on a merged change's post-merge branch the merge proved the nodes that ran
    # before it: they are checked against its anchor, never again; the post-merge nodes get every check
    pm = post_merge_scope(a, github) if is_post_merge(plan) else None
    if pm is not None and not pm.anchored:
        return pm.problems
    landed = pm.merged if pm is not None else frozenset()
    failures = list(pm.problems) if pm is not None else []
    failures += _spec_integrity(a) if want("spec-integrity") else []
    gov: Governance | None = None
    try:
        gov = governance(a.root, a.change_id, plan, catalogue=catalogue)
    except (RefusedError, GitError, UsageError) as err:
        failures.append(f"governance: {err}")
    failures += _verdicts(a, gov, catalogue, github, want, landed, pm is not None)
    if want("sme-rule-confirmation") and os.path.lexists(a.root / RULES_REGISTER):
        failures.append("rules: sme-confirmed rules are checked from M11 (D-52)")
    if want("citations") and any(n.get("agent") == "dependency-analyst" for n in plan["nodes"]):
        failures.append("dependencies: the dependency scan's freshness is checked from M11 (D-52)")
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    # carried DEV-171, DEV-248: a complete node's diagram exports stay current, checked only when the change touched a
    # diagram at all, under the node's gates
    diagrams = touches_diagrams(a.root, a)
    for n in plan["nodes"]:
        if n["status"] != "complete" or n["id"] in landed:
            continue
        if diagrams and any(map(want, n["gates"])):
            failures += [f"{n['id']}: {p}" for p in export_problems(a.root, a, n)]
        for g in filter(want, n["gates"]):
            v = read_verdict(a.root, f"{vdir}/{n['id']}.{g}.json")
            if not v:
                failures.append(f"{n['id']} is complete but {g} has no verdict")
            elif pm is not None and (v["node"] != n["id"] or v["gate"] != g):
                failures.append(f"{n['id']} is complete but its {g} verdict file names {v['node']}.{v['gate']}")
            elif v["verdict"] != "pass":
                failures.append(f"{n['id']} is complete but {g} is {v['verdict']}")
    # the merge proved the intent's acceptance, the conformance register and the evidence of the merged change (D-56)
    if plan.get("intent") and want("intent-accepted") and gov and pm is None:
        failures.append("intent-accepted: intents come in M13 (D-52)")
    if want("recipe"):
        failures += _recipe(a, landed)
    if want("chain"):
        failures += [f"chain: {p}" for p in stale_upstreams(a.root, a.change_id)]
    # carried D-44 (5), (7), (13): no commit after the freeze changes the solution architecture, the second of two first
    # changes amends instead, and its render is current
    if want("spec-integrity"):
        failures += [f"spec-integrity: {p}" for p in post_freeze_architecture(a.root, a)]
        conflict = first_change_conflict(a.root, plan)
        if conflict:
            failures.append(f"spec-integrity: {conflict}")
    if want("chain"):
        failures += [f"chain: {p}" for p in render_problems(a.root, a)]
    if want("conformance-accepted") and gov and pm is None:
        found = conformance_accepted(a.root, a, gov, github, catalogue=catalogue, pr=pr)
        failures += [f"conformance-accepted: {p}" for p in found]
    if want("evidence-complete") and gov and catalogue.needs_gate(gov.profile, "evidence-complete") and pm is None:
        failures += [f"evidence-complete: {p}" for p in evidence_complete(a.root, a, pr)]
    if plan.get("branching") == "three-level" and want("branching") and gov:
        failures += branching_problems(a, gov, github, catalogue)
    downgraded = downgrade_problem(a.root, a.change_id, plan) if want("branching") else None
    if downgraded:
        failures.append(f"branching: {downgraded}")
    if gov:
        failures += _enforcement(a.root, catalogue)
    return failures


def _spec_integrity(a: ActivePlan) -> list[str]:
    """No phase 3+ work without a freeze; every frozen file as frozen; nothing else in the spec folder but the files
    written after a freeze (carried SDD 02 §7, D-45 (5))."""
    plan = a.plan
    if not plan.get("specFreeze"):
        dependent = next(
            (
                n
                for n in plan["nodes"]
                if n["status"] == "complete" and ("spec-freeze-approval" in n["gates"] or n["phase"] in tuple("345678"))
            ),
            None,
        )
        return [f"spec-integrity: {dependent['id']} is complete but the plan has no spec freeze"] if dependent else []
    record = _freeze_record(a, plan["specFreeze"])
    if not record:
        return [f"spec-integrity: {plan['specFreeze']} is not a valid freeze record"]
    spec = spec_folder(a.change_id)
    supersede: list[int] = []

    def draft(path: str) -> str:
        supersede[:] = supersede or [next_supersede(a.root, a.change_id)]
        return f"{draft_root(a.change_id)}/supersede-{supersede[0]}/{path[len(spec) + 1 :]}"

    out: list[str] = []
    for path, expected in record["files"].items():
        found = file_sha256(a.root, path)
        if found is None:
            out.append(
                f"spec-integrity: {path} is frozen but missing: restore it (a re-freeze never removes a frozen file)"
            )
        elif found != expected:
            out.append(
                f"spec-integrity: {path} changed since the freeze: restore it and write the new version as a draft in "
                f"{draft(path)}, which a re-freeze applies once it is reviewed and approved"
            )
    try:
        files = walk(a.root, spec)
    except RefusedError as err:
        return [*out, f"spec-integrity: {err}"]
    for path in files:
        if path not in record["files"] and not _unfrozen(a.change_id, path):
            move = f": move it into the draft {draft(path)}" if is_spec_file(a.change_id, path) else ""
            out.append(f"spec-integrity: {path} is not in the freeze{move}")
    return out


def _verdicts(
    a: ActivePlan,
    gov: Governance | None,
    catalogue: Catalogue,
    github: GitHub,
    want: Callable[[str], bool],
    landed: frozenset[str] = frozenset(),
    post_merge: bool = False,
) -> list[str]:
    """Every recorded verdict of the change against the verdict rules, attestations re-checked (carried SDD 02 §5). On
    a post-merge branch a merged node's own verdict file is skipped (`landed`: the node read from the file's name, never
    from its content), and any other names the node and gate it holds."""
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    nodes = {n["id"]: n for n in a.plan["nodes"]}
    out: list[str] = []
    # carried DEV-099: every approval of the change read once; an unreadable history file is reported once here (the
    # loop below reports the top-level ones), not with every human verdict. Beyond upstream (CLAUDE.md rule 21): so is
    # a verdicts or history folder that cannot be read (a file, a link, or reached through one), as gate record refuses
    # it; one is never listed, so never read as empty or through the link
    index = reference_index(a.root, a.change_id)
    history = f"{vdir}/history"
    out += [
        f"{f}: cannot be read (DEV-099)"
        for f in index.unreadable
        if f in (vdir, history) or f.startswith(f"{history}/")
    ]
    folder = a.root / vdir
    listed = vdir not in index.unreadable and folder.is_dir()
    names = sorted(f for f in os.listdir(folder) if f.endswith(".json")) if listed else []
    refs = ReferenceIndex(nodes=index.nodes)
    for f in names:
        v = read_verdict(a.root, f"{vdir}/{f}")
        if not v:
            out.append(f"{f}: not a valid verdict")
            continue
        if not want(v["gate"]):
            continue
        own = f == f"{v['node']}.{v['gate']}.json"
        if own and f.split(".", 1)[0] in landed:
            continue
        label = f.removesuffix(".json")
        if post_merge and not own:
            out.append(f"{label}: the file holds {v['node']}'s {v['gate']} verdict, not {label}'s")
            continue
        node = nodes.get(v["node"])
        human_gate = node is not None and node.get("kind") == "human-gate"
        if human_gate and not gov:
            continue  # reported as the governance failure
        issues = verdict_issues(a, gov, node, v, catalogue=catalogue, file=f"{vdir}/{f}")
        # carried REQ-GOV-002: a regulated approval is read again from GitHub on every verify
        if not issues and human_gate and gov and catalogue.is_regulated(gov.profile):
            issues += approval_problems(a.root, github, v, *approval_change(a.plan, v))
        if not issues:
            issues += binding_problems(a, node, v, refs)
        out += [f"{label}: {i}" for i in issues]
        # carried DEV-208 (4): a verdict that is not pass fails its gate while its node runs (a complete node's below)
        if v["verdict"] != "pass" and node and node["status"] != "complete":
            n = len(v["findings"])
            out.append(
                f"{label}: the verdict is {v['verdict']} ({n} finding{'' if n == 1 else 's'}, recorded "
                f"{v['createdAt']}): fix the findings and record {v['gate']} on {v['node']} again"
            )
        stale = stale_issue(a, node, v)
        if stale:
            out.append(f"{label} is {stale}")
        moved = output_stale_issue(a, node, v)  # carried DEV-208 (5)
        if moved:
            out.append(f"{label} is {moved}")
        # carried DEV-208 (merge-in): the reviewed diff recomputed; a merge-in that changed the node's paths is stale
        diff = diff_stale_issue(a.root, a.change_id, a.plan["baseBranch"], node, v)
        if diff:
            out.append(f"{label}{' is ' if diff.startswith('stale') else ': '}{diff}")
        if is_attestation_gate(node, v["gate"], catalogue) or v["gate"] == "delivery-valid":
            profile = gov.profile if gov else a.plan.get("profile")
            out += attestation_problems(a, v, catalogue=catalogue, profile=profile)
        if node and v["verdict"] == "pass" and gov:
            out += [f"{label}: {what} is checked from M11 (D-52)" for what in _m11_checks(a, node, v)]
    return out


def _m11_checks(a: ActivePlan, node: Mapping[str, Any], v: Mapping[str, Any]) -> list[str]:
    """The re-checks of a passing verdict that come in M11: the SMEs' parallel-run approval (on the approval, and on a
    migration's complete cutover), the SMEs' plan approval and the validator's citation sample."""
    human = node.get("kind") == "human-gate"
    cutover = not human and node.get("agent") == "characterisation-tester" and node["phase"] == "7"
    out = []
    if (human and "parallel-run-approval" in node["gates"]) or (
        cutover
        and "equivalence" in node["gates"]
        and node["status"] == "complete"
        and v["gate"] == "equivalence"
        and a.plan["mode"] == "migration"
    ):
        out.append("the parallel-run approval")
    if human and "sme-plan-approval" in node["gates"]:
        out.append("the SME plan approval")
    if v["gate"] == "citations":
        out.append("the citation sample")
    return out


def _recipe(a: ActivePlan, landed: frozenset[str] = frozenset()) -> list[str]:
    """An upgrade-engineer build node's recipe is re-checked where it ran, and on a complete one of a Maven project
    (M11); a merged node's is not (D-56)."""
    out = []
    for node in a.plan["nodes"]:
        if node.get("agent") != "upgrade-engineer" or node["phase"] != "5" or node["id"] in landed:
            continue
        ran = os.path.lexists(a.root / CHANGES / a.change_id / "evidence/recipe" / node["id"])
        if ran or (node["status"] == "complete" and _maven(a.root, a.plan["baseBranch"])):
            out.append(f"recipe: {node['id']}'s recipe re-check comes in M11 (D-52)")
    return out


def _maven(root: Path, branch: str) -> bool:
    """A root pom.xml where the change forked from its base (upstream's `needsRecipe`); HEAD's without a base ref."""
    for ref in (f"refs/remotes/origin/{branch}", f"refs/heads/{branch}"):
        if ref_exists(root, ref):
            try:
                fork = safe_git(root, ["merge-base", "HEAD", ref])
            except GitError:
                fork = ref
            return _blob(root, f"{fork}:pom.xml")
    return _blob(root, "HEAD:pom.xml")


def _blob(root: Path, spec: str) -> bool:
    try:
        return safe_git(root, ["cat-file", "-t", spec]) == "blob"
    except GitError:
        return False


def _enforcement(root: Path, catalogue: Catalogue) -> list[str]:
    """REQ-GOV-008 (carried SDD 10 §8): the profile's allowed enforcement, whatever the gate. Governance refused a
    change whose profile or enforcement differ from the base branch's, so these are the base's."""
    config = load_config(root)
    profile = config.get("profile")
    enforcement = (config.get("github") or {}).get("enforcement", "harness-fallback")
    if enforcement in catalogue.allowed_enforcement.get(str(profile), ()):
        return []
    return [
        f"enforcement: profile {profile} requires enforcement: github (REQ-GOV-008), not {enforcement}; protect the "
        "integration branch, then run sdlc init (D-49)"
    ]


# the most nodes, and open questions, a note names; the rest are counted
NOTE_SHOWN = 5


def _known_gate(gate: str | None) -> None:
    """gate-integrity 473: a name that is no gate and no check of gate verify's own would select nothing and pass."""
    if gate is not None and gate not in VERIFY_NAMES:
        raise UsageError(f"gate {gate} is no gate: one of {', '.join(VERIFY_NAMES)} (or none, to check every gate)")


def pending_gate_notes(root: Path | str, change: str | None, gate: str, *, catalogue: Catalogue) -> list[str]:
    """Carried DEV-283 (SDD 02 §5, §7): gate verify with `gate` re-checks the recorded verdicts and requires verdicts
    only of complete nodes, so with none recorded there is nothing to re-check. While a node that is not complete (nor
    awaiting its merge, its gates passed) requires `gate` with no verdict for it, the note says so: the nodes (at most
    five named, the rest counted) and who records each verdict. Nothing when every such node has one, or no node carries
    `gate` (a check such as chain)."""
    _known_gate(gate)
    a = active_plan(root, change)
    vdir = a.root / CHANGES / a.change_id / "verdicts"
    waiting = [
        n
        for n in a.plan["nodes"]
        if n["status"] not in ("complete", "awaiting-merge")
        and gate in n["gates"]
        and not os.path.lexists(vdir / f"{n['id']}.{gate}.json")
    ]
    if not waiting:
        return []

    def how(n: Mapping[str, Any]) -> str:
        if n.get("kind") == "human-gate":
            return "a person's approval on the change PR"
        if is_attestation_gate(n, gate, catalogue) and n.get("agent"):
            return f"{n['agent']} records it"
        return "its reviewer records it"

    # a human gate completes from its recorded approval, an agent node through plan complete
    people = all(n.get("kind") == "human-gate" for n in waiting)
    # carried DEV-293: for clarified, the questions the clarifications file shows open, read as gate record reads them
    opened = _open_note(a) if gate == "clarified" else ""
    if len(waiting) == 1:
        first = waiting[0]
        before = "it completes" if people else "plan complete"
        return [f"{gate}: no verdict recorded yet{opened} — {first['id']} needs one before {before}: {how(first)}"]
    named = [f"{n['id']} ({how(n)})" for n in waiting[:NOTE_SHOWN]]
    more = len(waiting) - len(named)
    before = "they complete" if people else "plan complete"
    return [
        f"{gate}: no verdict recorded yet{opened} — {len(waiting)} nodes need one before {before}: {'; '.join(named)}"
        + (f"; and {more} more" if more else "")
    ]


def _open_note(a: ActivePlan) -> str:
    """`; <n> question(s) open in <file> (Q1, Q3 …)`, or "" with none open or no file it reads (a link, or one in a
    linked folder, is never read through)."""
    file = f"{CHANGES}/{a.change_id}/clarifications.md"
    try:
        data = read_regular(a.root / file, MAX_CLARIFICATIONS_BYTES, root=a.root)
        raw = data.decode("utf-8") if data is not None else ""
    except (OSError, NotRegularError, UnicodeDecodeError):
        return ""
    found = read_clarifications(raw).open
    if not found:
        return ""
    more = len(found) - NOTE_SHOWN
    shown = ", ".join(found[:NOTE_SHOWN]) + (f" and {more} more" if more > 0 else "")
    return f"; {len(found)} question{'' if len(found) == 1 else 's'} open in {file} ({shown})"
