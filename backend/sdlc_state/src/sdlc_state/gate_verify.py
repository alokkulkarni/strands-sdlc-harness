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

from sdlc_state.approvals import approval_problems
from sdlc_state.catalogue import Catalogue
from sdlc_state.chain import stale_upstreams
from sdlc_state.clarifications import clarified_problems
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.freeze import _freeze_record, _unfrozen, is_spec_file, spec_folder, walk
from sdlc_state.gate_binding import binding_problems
from sdlc_state.gate_record import DEFERRED_RECHECK
from sdlc_state.git import GitError
from sdlc_state.github import GitHub
from sdlc_state.governance import Governance, governance
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, ActivePlan, active_plan
from sdlc_state.refreeze_draft import draft_root, file_sha256, next_supersede
from sdlc_state.verdicts import is_attestation_gate, read_verdict, stale_issue, verdict_issues

# upstream's POST_MERGE_PREFIX: a merged change's post-merge plan runs on `docs/<change branch>`
POST_MERGE_PREFIX = "docs/"


def gate_verify(
    root: Path | str,
    change: str | None,
    *,
    catalogue: Catalogue,
    github: GitHub,
    gate: str | None = None,
    skip: Iterable[str] = (),
) -> list[str]:
    """Every failure of the change's gates, one line each; [] when they all hold. `gate` selects one gate's checks,
    `skip` leaves gates out."""
    a = active_plan(root, change)
    plan = a.plan
    skipped = set(skip)

    def want(g: str) -> bool:
        return (not gate or gate == g) and g not in skipped

    if plan.get("branching") != "three-level" and plan["branch"].startswith(POST_MERGE_PREFIX):
        return ["post-merge: a merged change's post-merge plan is verified from M04 PR 7 (D-52)"]
    failures = _spec_integrity(a) if want("spec-integrity") else []
    gov: Governance | None = None
    try:
        gov = governance(a.root, a.change_id, plan, catalogue=catalogue)
    except (RefusedError, GitError, UsageError) as err:
        failures.append(f"governance: {err}")
    failures += _verdicts(a, gov, catalogue, github, want)
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    for node in plan["nodes"]:
        if node["status"] != "complete":
            continue
        for g in filter(want, node["gates"]):
            v = read_verdict(a.root, f"{vdir}/{node['id']}.{g}.json")
            if not v:
                failures.append(f"{node['id']} is complete but {g} has no verdict")
            elif v["verdict"] != "pass":
                failures.append(f"{node['id']} is complete but {g} is {v['verdict']}")
    if plan.get("intent") and want("intent-accepted") and gov:
        failures.append("intent-accepted: intents come in M13 (D-52)")
    if want("chain"):
        failures += [f"chain: {p}" for p in stale_upstreams(a.root, a.change_id)]
    if want("evidence-complete") and gov and catalogue.needs_gate(gov.profile, "evidence-complete"):
        failures.append("evidence-complete: the evidence pack comes in M04 PR 5b (D-52)")
    if plan.get("branching") == "three-level" and want("branching") and gov:
        failures.append("branching: three-level changes come with three-level branching (M04 PR 7, D-52)")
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
    a: ActivePlan, gov: Governance | None, catalogue: Catalogue, github: GitHub, want: Callable[[str], bool]
) -> list[str]:
    """Every recorded verdict of the change against the verdict rules, attestations re-checked (carried SDD 02 §5)."""
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    folder = a.root / vdir
    names = sorted(f for f in os.listdir(folder) if f.endswith(".json")) if folder.is_dir() else []
    nodes = {n["id"]: n for n in a.plan["nodes"]}
    out: list[str] = []
    for f in names:
        v = read_verdict(a.root, f"{vdir}/{f}")
        if not v:
            out.append(f"{f}: not a valid verdict")
            continue
        if not want(v["gate"]):
            continue
        label = f.removesuffix(".json")
        node = nodes.get(v["node"])
        human_gate = node is not None and node.get("kind") == "human-gate"
        if human_gate and not gov:
            continue  # reported as the governance failure
        issues = verdict_issues(a, gov, node, v, catalogue=catalogue, file=f"{vdir}/{f}")
        # carried REQ-GOV-002: a regulated approval is read again from GitHub on every verify
        if not issues and human_gate and gov and catalogue.is_regulated(gov.profile):
            issues += approval_problems(a.root, github, v, a.plan["branch"], a.plan["baseBranch"])
        if not issues:
            issues += binding_problems(a, node, v)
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
        if is_attestation_gate(node, v["gate"], catalogue) or v["gate"] == "delivery-valid":
            out += _attestation(a, v)
    return out


def _attestation(a: ActivePlan, v: Mapping[str, Any]) -> list[str]:
    """An attestation's mechanical re-check (carried SDD 02 §5 table)."""
    label = f"{v['node']}.{v['gate']}"
    match v["gate"]:
        case "clarified":
            return clarified_problems(a.root, a.change_id, v["node"])
        case "tests-red-first":
            return [] if v.get("reviewedCommit") else [f"{label}: no red commit (reviewedCommit)"]
        case g if g in DEFERRED_RECHECK:
            return [f"{label}: its re-check comes in {DEFERRED_RECHECK[g]} (D-52)"]
    return []


def _enforcement(root: Path, catalogue: Catalogue) -> list[str]:
    """REQ-GOV-008 (carried SDD 10 §8): the profile's allowed enforcement, whatever the gate. Governance refused a
    change whose profile or enforcement differ from the base branch's, so these are the base's."""
    config = load_config(root)
    profile = config.get("profile")
    enforcement = (config.get("github") or {}).get("enforcement", "harness-fallback")
    if enforcement in catalogue.allowed_enforcement.get(str(profile), ()):
        return []
    return [
        f"enforcement: profile {profile} requires enforcement: github (REQ-GOV-008), not {enforcement}; set up branch "
        "protection and environment reviewers, then run sdlc init"
    ]
