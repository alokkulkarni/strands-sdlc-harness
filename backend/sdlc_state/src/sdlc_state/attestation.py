"""An attestation's mechanical re-check (carried SDD 02 §5 table), as gate record, gate verify and plan complete run it.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` `attestationProblems`: clarified's questions,
tests-red-first's red commit and a failing attached test report (REQ-AGT-007), the validator's traceability, and the
security gate's attached scans at the profile's blocking severities in the regulated profile (carried SDD 10 §1,
REQ-GOV-001). Each reads the newest report of a kind: a replaced copy is a superseded round's (carried DEV-195).

Not here, each failing where upstream's check runs, naming where it comes (D-52): an image's Trivy JSON scans of a plan
with a delivery node (D-57 (14), M10), characterisation-green and equivalence (M11), delivery-valid (M10), docs-valid
(not placed in the build plan yet). Upstream's hint naming `harness evidence attach` is dropped: evidence attach is a
library function, not an `sdlc` command (D-51).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import Any

from sdlc_state.catalogue import Catalogue
from sdlc_state.clarifications import clarified_problems
from sdlc_state.errors import UsageError
from sdlc_state.evidence import readable_sarif, replaced_attachments, sarif_scans, security_block_on
from sdlc_state.freeze import walk
from sdlc_state.git import git_ok, ref_exists
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.repo_files import MAX_FILE_BYTES, read_regular

# a passing attestation of these gates is re-checked before it is written; until that check is ported it is refused
DEFERRED_RECHECK = {
    "characterisation-green": "M11",
    "equivalence": "M11",
    "delivery-valid": "M10",
}
# a failing test in a JUnit, NUnit or TRX report (upstream's pattern)
_FAILING = re.compile(rb'failures="[1-9]|errors="[1-9]|<failure[\s/>]|outcome="Failed"')


def attestation_problems(
    a: ActivePlan, v: Mapping[str, Any], *, catalogue: Catalogue, profile: str | None = None, head: str = "HEAD"
) -> list[str]:
    """Why attestation `v` does not hold, if it does not. `profile` decides the security gate's thresholds; none given
    is the regulated profile's (fails closed). `head`: the commit the red commit must be on, a three-level writer node's
    node branch head (carried D-48)."""
    label = f"{v['node']}.{v['gate']}"
    match v["gate"]:
        case "clarified":
            return clarified_problems(a.root, a.change_id, v["node"])
        case "tests-red-first":
            return _red_first(a, v, label, head)
        case "validator":
            attached = os.path.isfile(trace := a.root / CHANGES / a.change_id / "traceability.json")
            return [] if attached and not os.path.islink(trace) else [f"{label}: traceability.json is not attached"]
        case "security":
            return _security(a, v, label, catalogue, profile)
        case "docs-valid":
            return [f"{label}: its re-check, docs validate, is not placed in the build plan yet (D-52)"]
        case g if g in DEFERRED_RECHECK:
            return [f"{label}: its re-check comes in {DEFERRED_RECHECK[g]} (D-52)"]
    return []


def _current(a: ActivePlan, kind: str, label: str) -> list[str] | str:
    """The kind's attached copies, less the replaced ones; an index that cannot be read is the problem instead."""
    try:
        replaced = replaced_attachments(a.root, a.change_id)
    except UsageError as err:
        return f"{label}: {err}"
    return [p for p in walk(a.root, f"{CHANGES}/{a.change_id}/evidence/{kind}") if p not in replaced]


def _red_first(a: ActivePlan, v: Mapping[str, Any], label: str, head: str = "HEAD") -> list[str]:
    """tests-red-first names its red commit: a commit of this branch, not of the base it came from; and the node's
    attached test report shows a failing test."""
    red = v.get("reviewedCommit")
    if not red:
        return [f"{label}: no red commit (reviewedCommit)"]
    if not (git_ok(a.root, ["cat-file", "-e", f"{red}^{{commit}}"]) and _ancestor(a, red, head)):
        where = "this branch" if head == "HEAD" else "the node branch"
        return [f"{label}: red commit {red[:7]} is not in {where}"]
    branch = a.plan["baseBranch"]
    remote = f"refs/remotes/origin/{branch}"
    base = remote if ref_exists(a.root, remote) else f"refs/heads/{branch}"
    if ref_exists(a.root, base) and _ancestor(a, red, base):
        return [f"{label}: red commit {red[:7]} is from {branch}, not this change"]
    current = _current(a, "test-report", label)
    if isinstance(current, str):
        return [current]
    reports = [p for p in current if PurePosixPath(p).name.startswith(f"{v['node']}.")]
    if not reports:
        return [f"{label}: no test report attached"]
    # a report over the 16 MiB read bound is not read: it shows no failing test (fails closed)
    failing = any(_FAILING.search(read_regular(a.root / p, MAX_FILE_BYTES, root=a.root) or b"") for p in reports)
    return [] if failing else [f"{label}: the attached report shows no failing test"]


def _security(a: ActivePlan, v: Mapping[str, Any], label: str, catalogue: Catalogue, profile: str | None) -> list[str]:
    """A scan report is attached; in the regulated profile a passing verdict leaves no finding at the profile's
    blocking severities in the attached scans, each of which must read as SARIF (a report that cannot be counted is
    never zero findings)."""
    from sdlc_state.plan_extend import is_delivery_node  # plan extend reads plan complete, which reads this module

    reports = _current(a, "scan-report", label)
    if isinstance(reports, str):
        return [reports]
    if not reports:
        return [f"{label}: no scan report attached"]
    images = [
        f"{label}: {n['id']}'s delivery report images are matched to Trivy JSON scans from M10 (D-52)"
        for n in a.plan["nodes"]
        if is_delivery_node(n)
    ]
    if v["verdict"] != "pass" or not catalogue.is_regulated(profile):
        return images
    unreadable = [p for p in reports if not readable_sarif(a.root / p)]
    if unreadable:
        why = "is not a readable SARIF report: its findings cannot be counted (attach it again)"
        return [*images, *(f"{label}: {p} {why}" for p in unreadable)]
    configured = (load_config(a.root).get("security") or {}).get("blockOn")
    block_on = security_block_on(catalogue, profile, configured)
    scans = [s for p in reports for s in sarif_scans(a.root, p, block_on)]
    total = sum(s["blocking"] for s in scans)
    if not total:
        return images
    tools = ", ".join(f"{s['tool']} {s['blocking']}" for s in scans if s["blocking"])
    return [
        *images,
        f"{label}: {total} blocking finding(s) at {', '.join(block_on)} in the attached scans ({tools}): the "
        f"{profile or 'regulated'} profile blocks them",
    ]


def _ancestor(a: ActivePlan, commit: str, of: str) -> bool:
    return git_ok(a.root, ["merge-base", "--is-ancestor", commit, of])
