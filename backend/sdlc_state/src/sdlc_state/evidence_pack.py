"""evidence build: the change's evidence pack, `evidence/evidence.json`, assembled from its records (carried SDD 02 §6,
§13; REQ-GOV-003, REQ-GOV-009, REQ-MDL-003).

Ported from sdlc-harness `21adf8c` `packages/cli/src/evidence.ts` `evidenceBuild`, the `evidence_build` library
function (the agents' typed tool in M06, D-51): the freeze, the nodes that ran (with the executor they ran on), the
verdicts, the human approvals, the current traceability's results, the attached SARIF scans and SBOM, the conformance
register's hash and who accepted it, and the versions. Nothing is made up. Before the PR the pack has no number; `pr`
adds it.

Not here, each where it comes (D-52): the regulated pack ships the audit log first and references its shipped records
(`auditRefs`), so a regulated build refuses until the audit store comes (M13); the MCP servers the change used are read
from its audit log (M04 PR 6), so until then the pack lists none and says so. `versions.harness` is the installed
sdlc-state's version (upstream's `cliVersion()` is its CLI's build stamp).
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.conformance import conformance_acceptance, register_hash
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence import (
    _confined,
    _write_json,
    current_traceability,
    read_index,
    sarif_scans,
    security_block_on,
)
from sdlc_state.git import GitError, git, has_remote, safe_git_bytes
from sdlc_state.github import GitHub
from sdlc_state.governance import governance
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, ActivePlan, active_plan
from sdlc_state.repo_files import MAX_FILE_BYTES, read_regular, read_text
from sdlc_state.tdd import tdd_commits
from sdlc_state.verdicts import read_verdict

# the largest pull request number a JSON reader takes exactly (JavaScript's Number.MAX_SAFE_INTEGER)
_MAX_PR = 2**53 - 1
# upstream's POST_MERGE_PREFIX (gate verify's): a merged change's post-merge plan runs on `docs/<change branch>`
_POST_MERGE = "docs/"
_REPO = re.compile(r"[/:]([^/:]+/[^/]+?)(\.git)?$")


def evidence_build(
    root: Path | str, change: str | None, *, catalogue: Catalogue, github: GitHub, pr: int | None = None
) -> dict[str, Any]:
    """Writes the change's evidence pack: `{path, evidence, warnings, notes}`. A plan with a freeze node needs its
    freeze; a traceability that is not current refuses (`current_traceability`). With `pr`, who accepted the
    conformance register is read from that pull request (GitHub, D-50); an acceptance that cannot be read is a warning,
    never a refusal (gate verify enforces conformance-accepted itself)."""
    if pr is not None and (isinstance(pr, bool) or not isinstance(pr, int) or not 1 <= pr <= _MAX_PR):
        raise UsageError(f"a pull request number is a whole number from 1 to {_MAX_PR}, not {pr!r}")
    a = active_plan(root, change)
    root = a.root
    plan = a.plan
    # carried DEV-291: on a merged change's post-merge branch the change PR's evidence stands as merged
    if plan.get("branching") != "three-level" and plan["branch"].startswith(_POST_MERGE):
        raise RefusedError(
            f"{a.change_id} has merged, and {plan['branch']} runs only its nodes after the merge: the change's "
            "evidence pack stands as its change PR merged it, so evidence build builds none here (gate verify asks for "
            "none on this branch); nothing was written"
        )
    config = load_config(root)
    # carried SDD 10 §2-3: regulated evidence references the change's shipped audit records (fails closed)
    if catalogue.is_regulated(config.get("profile")):
        raise RefusedError(
            "regulated evidence ships the change's audit log first and references its shipped records (auditRefs): the "
            "audit store comes in M13 (D-52); nothing was written"
        )
    folder = f"{CHANGES}/{a.change_id}"
    record = _read_json(root, plan["specFreeze"]) if plan.get("specFreeze") else None
    if any("spec-freeze-approval" in n["gates"] for n in plan["nodes"]) and not isinstance(record, dict):
        raise RefusedError(f"evidence needs the spec freeze ({a.change_id} is not frozen yet)")
    trace = current_traceability(root, folder)

    verdicts = _verdict_files(root, f"{folder}/verdicts")
    approvals = []
    for path in verdicts:
        v = read_verdict(root, path)
        if v and v["reviewer"]["kind"] == "human":
            reference = v["reviewer"].get("reference")
            approvals.append(
                {
                    "gate": v["gate"],
                    "by": v["reviewer"]["id"],
                    "at": v["createdAt"],
                    **({"reference": reference} if reference else {}),
                }
            )

    entries = read_index(root, a.change_id)
    replaced = {e["replaces"] for e in entries if "replaces" in e}
    attachments = [e for e in entries if e["path"] not in replaced]
    notes = [
        f"{e['replaces']} was replaced by {e['path']}; the evidence lists the newer" for e in entries if "replaces" in e
    ]
    block_on = security_block_on(catalogue, config.get("profile"), (config.get("security") or {}).get("blockOn"))
    scans = [s for e in attachments if e["kind"] == "scan-report" for s in sarif_scans(root, e["path"], block_on)]
    sbom = next((e["path"] for e in attachments if e["kind"] == "sbom"), "")  # "" = no SBOM attached

    results = [
        r
        for req in (trace or {}).get("requirements", [])
        for c in req["acceptanceCriteria"]
        for r in dict(c.get("results") or {}).values()
    ]
    suites = (
        [
            {
                "name": "traceability",
                "kind": "unit",
                "passed": results.count("pass"),
                "failed": results.count("fail"),
                "skipped": results.count("skipped"),
                "report": f"{folder}/traceability.json",
            }
        ]
        if results
        else []
    )
    feature = _read_json(root, f"{folder}/feature.json")
    feature = feature if isinstance(feature, dict) else None

    warnings: list[str] = []
    tdd = tdd_commits(a, attachments, warnings, notes)  # carried REQ-AGT-007: red and green results per criterion
    conformance = _conformance(root, a, folder, catalogue, github, pr, warnings)
    warnings.append("mcp: the MCP servers a change used are read from its audit log, which comes in M04 PR 6 (D-52)")
    github_config = config.get("github") or {}
    marketplace = config.get("marketplace") or {}
    channel = marketplace.get("pin") or f"channel:{marketplace.get('channel') or 'stable'}"
    evidence: dict[str, Any] = {
        "schemaVersion": 1,
        "changeId": a.change_id,
        "profile": config["profile"],
        # until branch protection is recorded, the harness enforces the gates itself (carried SDD 10 §8, D-49)
        "enforcement": github_config.get("enforcement") or "harness-fallback",
        # D-54: the repository runs no PR checks, as its config declares (lite only), so none ran on this change
        **({"checks": "none-configured"} if github_config.get("checks") == "none" else {}),
        **({"requestedBy": feature["requestedBy"]} if feature and feature.get("requestedBy") else {}),
        **({"modelAccess": access} if (access := (config.get("models") or {}).get("access")) else {}),
        "pr": {
            "repo": _repo_name(root),
            "branch": plan["branch"],
            "baseBranch": plan["baseBranch"],
            **({"number": pr} if pr is not None else {}),
        },
        "specFreeze": (
            {"files": record["files"], "approvedBy": record["approvedBy"], "approvedAt": record["approvedAt"]}
            if isinstance(record, dict)
            else None
        ),
        "plan": {"nodes": _ran(plan)},
        # the pack's schema has no `replaces`: the replaced copies are named in the notes (carried DEV-195)
        "attachments": [
            {"kind": e["kind"], "path": e["path"], **({"description": e["description"]} if "description" in e else {})}
            for e in attachments
        ],
        "verdicts": verdicts,
        **({"tddCommits": tdd} if tdd else {}),
        "tests": {"suites": suites},
        "security": {"scans": scans, "sbom": sbom},
        "models": [],
        "versions": {"harness": _harness_version(), "plugins": {p: channel for p in config.get("plugins") or []}},
        "approvals": approvals,
        **({"conformance": conformance} if conformance else {}),
        **({"feature": _feature(feature)} if feature else {}),
    }
    check = validate_schema("evidence-pack", evidence)
    if not check.ok:  # every field is shaped and its inputs validated above
        raise RefusedError(
            f"refusing to write invalid evidence: {'; '.join(f'{i.path} {i.message}' for i in check.issues)}"
        )
    path = f"{folder}/evidence/evidence.json"
    _confined(root, f"{folder}/evidence", f"{folder}/evidence")
    _write_json(root, path, evidence)
    return {"path": path, "evidence": evidence, "warnings": warnings, "notes": notes}


def _read_json(root: Path, path: str) -> Any:
    try:
        return parse_json(read_text(root, path, MAX_FILE_BYTES))
    except (OSError, UnicodeDecodeError, DataError):
        return None


def _verdict_files(root: Path, folder: str) -> list[str]:
    listed = os.path.isdir(root / folder) and not os.path.islink(root / folder)
    return [f"{folder}/{f}" for f in sorted(os.listdir(root / folder)) if f.endswith(".json")] if listed else []


def _ran(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The nodes whose executor is known: while they hold a claim, the claim's; else a node pinned to one."""
    out = []
    for n in plan["nodes"]:
        pinned = n.get("executor") if n.get("executor") not in (None, "any") else None
        executor = (n.get("claim") or {}).get("executor") or pinned
        if executor and n.get("agent"):
            out.append(
                {
                    "id": n["id"],
                    "agent": n["agent"],
                    "executor": executor,
                    "attempts": n.get("attempts") or 0,
                    "status": n["status"],
                }
            )
    return out


def _conformance(
    root: Path,
    a: ActivePlan,
    folder: str,
    catalogue: Catalogue,
    github: GitHub,
    pr: int | None,
    warnings: list[str],
) -> dict[str, Any] | None:
    """The register's content hash and who accepted it on the change PR (carried SDD 02 §13, DEV-268, D-55): the
    committed register, the one reviewers saw; none before the PR exists."""
    register = f"{folder}/conformance.json"
    if not os.path.exists(root / register):
        return None
    accepted_by: list[dict[str, str]] = []
    if pr is not None:
        try:
            gov = governance(root, a.change_id, a.plan, catalogue=catalogue)
            failures, accepted_by = conformance_acceptance(root, a, gov, github, catalogue=catalogue, pr=pr)
        except (RefusedError, UsageError) as err:
            failures = [str(err)]
        warnings += [f"conformance: {f}" for f in failures]
    try:
        text = safe_git_bytes(root, ["cat-file", "blob", f"HEAD:{register}"], limit=MAX_FILE_BYTES)
    except GitError:  # not committed yet: the working tree's, never through a link
        text = read_regular(root / register, MAX_FILE_BYTES, root=root) or b""
    content = register_hash(text)
    if content is None:
        warnings.append(
            f"conformance: {register} is not a JSON object; registerSha256 is the file's own hash, which no acceptance "
            "binds to"
        )
    return {"registerSha256": content or hashlib.sha256(text).hexdigest(), "acceptedBy": accepted_by}


def _repo_name(root: Path) -> str:
    """`owner/repo` from origin's URL; the folder's name for a local origin or none."""
    if has_remote(root):
        url = git(root, ["remote", "get-url", "origin"])
        m = _REPO.search(url)
        if m and not url.startswith(("/", ".")):
            return m[1]
    return root.name


def _harness_version() -> str:
    try:
        return version("sdlc-state")
    except PackageNotFoundError:  # pragma: no cover - the package is installed wherever it runs
        return "unknown"


def _feature(feature: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "squad": feature["squad"],
        **({"platform": feature["platform"]} if feature.get("platform") else {}),
        **({"jiraKey": feature["jiraKey"]} if feature.get("jiraKey") else {}),
    }
