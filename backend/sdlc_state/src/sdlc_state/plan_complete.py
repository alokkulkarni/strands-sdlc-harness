"""`plan complete` (carried SDD 02 §3, §5; REQ-ORC-004, REQ-GOV-006): a node completes once every gate has a passing
verdict that counts.

Ported from sdlc-harness `21adf8c` `packages/cli/src/plan-dag.ts` (`complete`, `completeIn`, `gateProblems`,
`coverageProblems`). A missing or invalid verdict refuses without spending an attempt (no review happened). Each failing
verdict counts one attempt and is archived to `verdicts/history/`, so the reviewer records a fresh one; after
`maxAttempts` (default 3) the node is blocked. A complete node's verdicts and changed outputs are committed with the
plan: the PR's checks re-read them. In a three-level plan (carried D-48) a writer node is read on its pushed node
branch and, its gates passed, awaits its PR's merge (`awaiting-merge`) instead. Completing, or awaiting the merge, ends
the claim's run as succeeded, and blocking ends it as failed, in its run record (`run_records`, D-52). Checks that come
with later work are listed in `plan/port-ledger-m04.md`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.branching import NodeCheckout, node_checkout
from sdlc_state.catalogue import Catalogue
from sdlc_state.conformance import register_problems
from sdlc_state.errors import RefusedError
from sdlc_state.gate_binding import binding_problems
from sdlc_state.git import git, git_ok
from sdlc_state.governance import Governance, governance
from sdlc_state.node_outputs import output_problems
from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_dag import CHANGES, ActivePlan, next_nodes
from sdlc_state.plan_md import build_node_problems
from sdlc_state.plan_write import Change, by_id, write_plan
from sdlc_state.readiness import REFREEZE, readiness, reopen_reason
from sdlc_state.repo_files import MAX_FILE_BYTES, no_link, read_text
from sdlc_state.run_records import end_run
from sdlc_state.solution_arch import drawio_node_problems
from sdlc_state.verdicts import is_attestation_gate, read_verdict, stale_issue, verdict_issues

# git reads pathspec magic only when the environment does not turn it off (GIT_LITERAL_PATHSPECS and kin)
PATHSPEC_ENV = {
    "GIT_LITERAL_PATHSPECS": "0",
    "GIT_GLOB_PATHSPECS": "0",
    "GIT_NOGLOB_PATHSPECS": "0",
    "GIT_ICASE_PATHSPECS": "0",
}
# a diagram folder's export manifest records its exports' hashes: a change to it alone changes no reviewed content
MANIFEST_EXCLUDE = ":(exclude,glob)**/diagram-exports.json"
_GLOB = re.compile(r"[*?]")
# an operating system's stray file (Finder, Explorer): never a node's output
_OS_JUNK = re.compile(r"(^|/)(\.DS_Store|Thumbs\.db|desktop\.ini)$", re.IGNORECASE)


def output_pathspecs(outputs: Sequence[str]) -> list[str]:
    """Outputs as git pathspecs: a glob read as one (`**` across directories), any other output literally; with a glob,
    the harness's own files (`.harness/`: the plan, verdicts) are left out, so a glob never takes them for outputs."""
    specs = [f":(glob){o}" if _GLOB.search(o) else f":(literal){o}" for o in outputs]
    return [*specs, ":(exclude,literal).harness/"] if any(_GLOB.search(o) for o in outputs) else specs


def register_paths(change_id: str) -> list[str]:
    """The conformance register (carried SDD 02 §13): its JSON and its rendering."""
    return [f"{CHANGES}/{change_id}/conformance.json", f"docs/specs/{change_id}/conformance.md"]


def validator_of(plan: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The plan's phase 6 validator node, the register's node; none in a docs-only plan."""
    return next((n for n in plan["nodes"] if n.get("agent") == "validator" and n["phase"] == "6"), None)


def node_outputs(plan: Mapping[str, Any], node: Mapping[str, Any]) -> list[str]:
    """A node's outputs as plan complete reads them: the validator node's include the register."""
    own: list[str] = list(node.get("outputs") or [])
    validator = validator_of(plan)
    if not validator or validator["id"] != node["id"]:
        return own
    return [*own, *(p for p in register_paths(plan["changeId"]) if p not in own)]


def verdict_path(change_id: str, node_id: str, gate: str) -> str:
    return f"{CHANGES}/{change_id}/verdicts/{node_id}.{gate}.json"


@dataclass(frozen=True)
class GateProblem:
    gate: str
    kind: str  # missing, invalid or failed
    detail: str
    file: str
    verdict: Mapping[str, Any] | None = None


def gate_problems(
    a: ActivePlan, gov: Governance | None, node: Mapping[str, Any], catalogue: Catalogue
) -> list[GateProblem]:
    """Each gate's verdict: missing, invalid (not JSON, the schema, the verdict rules, stale) or failed."""
    problems = []
    for gate in node["gates"]:
        file = verdict_path(a.change_id, node["id"], gate)
        if not (a.root / file).is_file():
            problems.append(GateProblem(gate, "missing", "missing", file))
            continue
        try:
            raw = parse_json(read_text(a.root, file, MAX_FILE_BYTES))
        except (OSError, UnicodeDecodeError, DataError):
            problems.append(GateProblem(gate, "invalid", "invalid (not JSON)", file))
            continue
        schema = validate_schema("gate-verdict", raw)
        if not schema.ok:
            problems.append(GateProblem(gate, "invalid", f"invalid ({schema.issues[0].message})", file))
            continue
        issues = verdict_issues(a, gov, node, raw, catalogue=catalogue, file=file)
        stale = stale_issue(a, node, raw)
        if stale:
            issues.append(stale)
        if issues:
            problems.append(GateProblem(gate, "invalid", f"invalid ({'; '.join(issues)})", file))
        elif raw["verdict"] != "pass":
            problems.append(GateProblem(gate, "failed", raw["verdict"], file, raw))
    return problems


def coverage_problems(a: ActivePlan, node: Mapping[str, Any], head: str = "HEAD") -> list[GateProblem]:
    """A passing verdict's reviewed commit is in this branch, and a review covers the node's outputs as they are: none
    changed after it (attestations name their own commits; the plan's files, verdicts, evidence and the register are
    not the node's reviewed content). `head`: a three-level writer node's node branch head (carried D-48); the verdicts
    are read from this checkout."""
    own = f"{CHANGES}/{a.change_id}/"
    register = register_paths(a.change_id)
    outputs = [
        o
        for o in node.get("outputs") or []
        if in_repo(a.root, o) and not o.startswith((f"{own}verdicts/", f"{own}evidence/")) and o not in register
    ]
    out = []
    for gate in node["gates"]:
        file = verdict_path(a.change_id, node["id"], gate)
        v = read_verdict(a.root, file)
        if not v or v["verdict"] != "pass":
            continue
        commit = v.get("reviewedCommit")
        if not commit:
            # gate record always names it: a review without it covers nothing (fails closed)
            if v["reviewer"]["kind"] == "agent":
                out.append(GateProblem(gate, "invalid", "a review names the commit it reviewed (reviewedCommit)", file))
            continue
        if not git_ok(a.root, ["merge-base", "--is-ancestor", commit, head]):
            detail = (
                f"the verdict's commit {commit[:7]} is not in this branch: merge the node's branch with git merge "
                "--no-ff (a cherry-pick copies the commits, so the verdict no longer names one of them)"
            )
            out.append(GateProblem(gate, "invalid", detail, file))
            continue
        if v["reviewer"]["kind"] != "agent" or not outputs:
            continue
        diff = ["diff", "--name-only", "--no-renames", f"{commit}..{head}", "--", *output_pathspecs(outputs)]
        changed = [f for f in git(a.root, [*diff, MANIFEST_EXCLUDE], env=PATHSPEC_ENV).split("\n") if f]
        if changed:
            detail = f"the node's outputs changed after the review ({', '.join(changed)}): record a new review"
            out.append(GateProblem(gate, "invalid", detail, file))
    return out


def binding_holds(a: ActivePlan, node: Mapping[str, Any]) -> list[GateProblem]:
    """Carried DEV-099: a human gate's passing approval is bound to this node: given while it waited, and no other
    node's."""
    if node.get("kind") != "human-gate":
        return []
    out = []
    for gate in node["gates"]:
        file = verdict_path(a.change_id, node["id"], gate)
        v = read_verdict(a.root, file)
        if v and v["verdict"] == "pass":
            out += [GateProblem(gate, "invalid", detail, file) for detail in binding_problems(a, node, v)]
    return out


def attestation_holds(
    a: ActivePlan, node: Mapping[str, Any], catalogue: Catalogue, head: str = "HEAD"
) -> list[GateProblem]:
    """The node's own tests-red-first still passes its re-check (gate verify's), so it never completes on one that does
    not hold (carried M09c run 5); clarified is re-checked at record, the rest (security's thresholds) by gate
    verify."""
    from sdlc_state.attestation import attestation_problems  # attestation reads plan create, which reads this module

    out = []
    for gate in node["gates"]:
        if gate != "tests-red-first" or not is_attestation_gate(node, gate, catalogue):
            continue
        file = verdict_path(a.change_id, node["id"], gate)
        v = read_verdict(a.root, file)
        if v and v["verdict"] == "pass":
            label = f"{node['id']}.{gate}: "
            out += [
                GateProblem(gate, "invalid", detail.removeprefix(label), file)
                for detail in attestation_problems(a, v, catalogue=catalogue, head=head)
            ]
    return out


def _changed_outputs(a: ActivePlan, node: Mapping[str, Any]) -> list[str]:
    """The node's outputs that differ from HEAD (new, modified or deleted), inside the repository, never an operating
    system's stray file."""
    mine = [o for o in node_outputs(a.plan, node) if in_repo(a.root, o)]
    if not mine:
        return []
    listed = git(
        a.root,
        ["ls-files", "-z", "--others", "--modified", "--deleted", "--exclude-standard", "--", *output_pathspecs(mine)],
        env=PATHSPEC_ENV,
    )
    return [f for f in listed.split("\0") if f and not _OS_JUNK.search(f)]


def _summary(node_id: str, drawio: list[str], problems: list[GateProblem]) -> str:
    return f"{node_id} cannot complete: {'; '.join([*drawio, *(f'{p.gate}: {p.detail}' for p in problems)])}"


def _not_passed(
    a: ActivePlan, node: dict[str, Any], problems: list[GateProblem], drawio: list[str], at: datetime
) -> Change[dict[str, Any]]:
    """The failing reviews spend one attempt and go to `verdicts/history/`; the node blocks at its last attempt, which
    ends its run as failed. The write lands, then refuses with the findings (and the layout lint's, which never loses a
    failed review)."""
    failed = [p for p in problems if p.kind == "failed"]
    summary = _summary(node["id"], drawio, problems)
    attempt = node.get("attempts", 0) + 1  # the attempt under review: a lost record's claim-time one is not known
    node["attempts"] = attempt
    history = a.root / CHANGES / a.change_id / "verdicts/history"
    moves = [
        (p.file, f"{CHANGES}/{a.change_id}/verdicts/history/{node['id']}.{p.gate}.attempt-{node['attempts']}.json")
        for p in failed
    ]
    for _, dst in moves:
        no_link(a.root, dst, "plan complete")  # before the first move: a refused complete moves nothing
    blocked = node["attempts"] >= node.get("maxAttempts", 3)
    held = node.get("claim")
    ended = end_run(a, node, held, "failed", at=at, who="plan complete", attempt=attempt) if blocked and held else None
    try:
        history.mkdir(parents=True, exist_ok=True)
        for src, dst in moves:
            (a.root / src).replace(a.root / dst)
    except BaseException:
        if ended:
            ended.undo()  # the moves already made stay, as before run records
        raise

    def undo() -> None:
        for src, dst in moves:
            (a.root / dst).replace(a.root / src)
        with suppress(OSError):
            history.rmdir()  # only when the moves made it
        if ended:
            ended.undo()

    if blocked:
        node["status"] = "blocked"
        node["blockedReason"] = "attempts-exhausted"
        node.pop("claim", None)
    else:
        node["status"] = "running"
    findings = [
        {"gate": p.gate, "id": f["id"], "severity": f["severity"], "message": f["message"]}
        for p in failed
        for f in (p.verdict or {}).get("findings", [])
    ]
    shown = "".join(f"\n  {f['gate']} {f['severity']} {f['id']}: {f['message']}" for f in findings)
    tail = f" — blocked after {node['attempts']} attempts" if blocked else ""
    return Change(
        f"chore(harness): {node['id']} gates not passed (attempt {node['attempts']})",
        node,
        paths=[*(p for move in moves for p in move), *(ended.paths if ended else [])],
        undo=undo,
        refusal=RefusedError(
            f"{summary}{tail}{shown}",
            {"findings": findings, "attempts": node["attempts"], "status": node["status"]},
        ),
    )


def _checked(
    a: ActivePlan,
    node: dict[str, Any],
    held: dict[str, Any] | None,
    human: bool,
    on: NodeCheckout | None,
    catalogue: Catalogue,
    clock: Callable[[], datetime],
) -> Change[dict[str, Any]]:
    """`complete`'s checks and its record, once the node may complete: `on` is a three-level writer node's node
    checkout, read in place of this one for its own work."""
    node_id = node["id"]
    at = on.path if on else a.root
    head = on.head if on else "HEAD"
    not_ = list(on.not_) if on else None
    # a build node shows its plan first and records its departures (carried SDD 02 §13); a phase-5 human gate is
    # no build node: it is never claimed and writes no plan file
    if node["phase"] == "5" and not human:
        build = [str(n["id"]) for n in a.plan["nodes"] if n["phase"] == "5"]
        why = build_node_problems(at, a.change_id, node_id, a.plan["baseBranch"], build, not_)
        if why:
            raise RefusedError("; ".join(f"{node_id}: {p}" for p in why))
    # D-44 (7), (12), carried SDD 07 §6: a drawio-architect node's changed .drawio files pass the layout lint. Read
    # here, refused only after the gates (carried DEV-189): a failed review is counted and archived first; an error
    # reading the diagrams is a lint problem too, so it never loses a failed review either
    try:
        drawio = drawio_node_problems(at, a, node)
    except Exception as err:
        drawio = [f"the diagrams could not be linted: {err}"]
    gov = governance(a.root, a.change_id, a.plan, catalogue=catalogue) if human else None
    problems = (
        gate_problems(a, gov, node, catalogue)
        or coverage_problems(a, node, head)
        or binding_holds(a, node)
        or attestation_holds(a, node, catalogue, head)
    )
    if problems:
        if not any(p.kind == "failed" for p in problems):
            raise RefusedError(_summary(node_id, drawio, problems))
        return _not_passed(a, node, problems, drawio, clock())
    # the layout lint refuses a node whose gates pass, never spending an attempt (no review failed)
    if drawio:
        raise RefusedError(_summary(node_id, drawio, []))
    # carried DEV-211: the phase 6 validator node completes only with a current conformance register, so the gate
    # is caught at the node, not at merge; refused without spending an attempt (no review failed)
    register = register_problems(a.root, a, node)
    if register:
        raise RefusedError(f"{node_id} cannot complete: {'; '.join(register)}")
    # carried DEV-170, DEV-171: the node's Harness-Node commits stay in its outputs and its diagrams' exports are
    # current; refused without spending an attempt
    stray = output_problems(at, a, node, catalogue=catalogue, not_=not_)
    if stray:
        raise RefusedError("; ".join(f"{node_id}: {p}" for p in stray))
    passing = [verdict_path(a.change_id, node_id, g) for g in node["gates"]]
    # a three-level writer node's outputs are on its node branch, never committed here
    outputs = [] if on else _changed_outputs(a, node)  # before the record: a failure here writes nothing
    ended = end_run(a, node, held, "succeeded", at=clock(), who="plan complete") if held else None
    # the claim lives only while running: the executor the node ran on stays for the evidence
    if held:
        node["executor"] = held["executor"]
    node.pop("claim", None)
    node.pop("blockedReason", None)
    paths = [*passing, *outputs, *(ended.paths if ended else [])]
    undo = ended.undo if ended else None
    if on:
        # carried D-48 (SDD 02 §3, §6): its gates passed; it is complete once merge_request merges its PR into its
        # phase branch (PR 8), and its run ended here: no lease is held while the PR waits
        node["status"] = "awaiting-merge"
        return Change(f"chore(harness): {node_id} gates passed, awaiting its PR's merge", node, paths=paths, undo=undo)
    # the outputs go with their verdicts: the PR's checks re-read them
    node["status"] = "complete"
    return Change(f"chore(harness): complete {node_id}", node, paths=paths, undo=undo)


def complete(
    root: Path | str,
    node_id: str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    run_id: str | None = None,
    now: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Completes `node_id` once every gate has a passing verdict that counts. With `run_id`, a node running under
    another run is refused: another run claimed it after this run's lease expired (DEV-173). The claim's run ends as
    succeeded, with or without `run_id`."""
    clock = now or (lambda: datetime.now(UTC))

    def mutate(a: ActivePlan) -> Change[dict[str, Any]]:
        node = by_id(a.plan, node_id)
        held = node.get("claim")
        if run_id is not None and held and held.get("runId") != run_id:
            raise RefusedError(
                f"{node_id} is running under {held.get('runId')}, not {run_id}: another run claimed it after "
                f"{run_id}'s lease expired (or {run_id} never held it); stop and report, never complete a node another "
                "run holds"
            )
        # a human gate is never claimed: it completes from its recorded approval once its parents are done
        human = node.get("kind") == "human-gate"
        view = readiness(a)
        ready = human and any(n["id"] == node_id for n in next_nodes(view))
        # carried DEV-180: a node that ran across a re-freeze waits for a parent the re-freeze opened again (no attempt
        # spent); DEV-250: each parent with the reason it is open again
        opened = [
            d
            for d in node["dependsOn"]
            if by_id(a.plan, d)["status"] == "complete" and by_id(view, d)["status"] != "complete"
        ]
        if opened:
            why = [
                f"{d} is open again after the re-freeze"
                if (reason := reopen_reason(a, by_id(a.plan, d))) == REFREEZE
                else f"{d} is open again ({reason})"
                for d in opened
            ]
            raise RefusedError(
                f"{node_id} cannot complete: {', '.join(why)}; complete {'them' if len(opened) > 1 else 'it'} first, "
                f"then review {node_id} again"
            )
        if node["status"] not in ("running", "awaiting-gates") and not ready:
            raise RefusedError(f"{node_id} is {node['status']}; only a running node can complete")
        # carried D-48 (SDD 02 §6 step (4)): a three-level writer node is checked on its node branch's head, in a
        # checkout of its own; its verdicts and the change's state stay in this checkout
        with node_checkout(a.root, a.plan, node) as on:
            return _checked(a, node, held, human, on, catalogue, clock)

    return write_plan(root, change, mutate, catalogue=catalogue)
