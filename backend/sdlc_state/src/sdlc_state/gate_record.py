"""gate record (carried SDD 02 §5, D-27; REQ-GOV-006, REQ-GOV-002): a verdict, checked and written to
`.harness/changes/<change>/verdicts/<node>.<gate>.json`.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`gateRecord`, `recordInputProblems`). This is the
library function; the `sdlc gate record` command and its `--file` (`verdictFile`) come with the CLI (PR 8). The verdict
arrives as a string, as upstream's stdin. The harness fills the change, node, gate, time, the freeze hash, the model
alias, the squad session and the commit the verdict covers, takes a review's run, squad session and authors from the
agent-session hook's records (`review_sessions`), then applies the verdict rules (`verdict_issues`) before writing.

A person's approval (`human`) cites a GitHub review or Actions run (`ref`), or is read from a pull request's reviews
(`pr`, `approvals.pr_approval`); in the regulated profile GitHub confirms it (`approvals.approval_problems`), and it is
bound to its gate node (`gate_binding.binding_problems`, DEV-099). GitHub is reached through `github.GitHub` (D-50).

A passing tests-red-first is re-checked before it is written (`attestation.attestation_problems`: its red commit and a
failing attached report). Refused, not ported, each until its re-check comes: characterisation-green and equivalence
(M11), delivery-valid (M10). A three-level plan's node and phase PRs (`writerHead`, `gateCuts`, `gatePr`,
`approvalChange`) are `pr_levels`' (PR 7c). A Jira approval (`jiraApproval`) is refused until Jira comes (M13). A
passing clarified is re-checked against the clarifications file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.approvals import approval_problems, pr_approval
from sdlc_state.attestation import DEFERRED_RECHECK, attestation_problems
from sdlc_state.catalogue import Catalogue
from sdlc_state.clarifications import clarified_problems
from sdlc_state.diff_hash import review_diff_hash
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_binding import JIRA, binding_problems
from sdlc_state.git import GitError, git, git_ok
from sdlc_state.github import GitHub
from sdlc_state.governance import governance
from sdlc_state.plan_dag import CHANGES, ActivePlan, active_plan, iso
from sdlc_state.plan_write import commit_state, on_change_branch
from sdlc_state.pr_levels import GATE_PHASE, approval_change, gate_cuts, gate_pr, writer_head
from sdlc_state.repo_files import no_link
from sdlc_state.review_sessions import AGENT_ID, EARLIER_SHOWN, Session, calling_run, review_sessions
from sdlc_state.sessions import Call, squad_session, ulid
from sdlc_state.verdict_shape import WRITTEN, input_problems, summary_limit, verdict_shape
from sdlc_state.verdicts import APPROVAL_REF_HELP, approval_ref, freeze_hash, is_attestation_gate, verdict_issues

PLACEHOLDER_SQS = "SQS-default-00000000000000000000000000"
_AUTHORS = "authors must be a list of agent sessions ({squadSessionId, changeId, agent, agentRunId}), or left out"


@dataclass(frozen=True)
class RecordOptions:
    node: str
    gate: str
    # the verdict JSON, as upstream reads it from stdin (not read with --pr)
    input: str = ""
    # a person's approval (--human), citing `ref` (--ref) or read from pull request `pr`'s reviews (--pr)
    human: bool = False
    ref: str | None = None
    pr: int | None = None


@dataclass(frozen=True)
class Recorded:
    path: str
    verdict: dict[str, Any]
    note: str | None = None


def _object_list(x: object) -> bool:
    return isinstance(x, list) and all(isinstance(i, dict) for i in x)


def _summary_problem(summary: object) -> str | None:
    """A summary over the schema's limit (carried DEV-190), named with its length and where the detail goes; characters
    as the schema counts them (code points)."""
    chars = len(summary) if isinstance(summary, str) else 0
    if chars <= summary_limit():
        return None
    return (
        f"the summary is {chars} characters; the limit is {summary_limit()}: keep the summary to the outcome in a "
        "sentence or two and put the detail in findings (one per issue, each with its id, severity and message)"
    )


def record_input_problems(given: dict[str, Any], change_id: str, node: str, o: RecordOptions) -> list[str]:
    """The verdict a reviewer wrote, checked whole against the schema as the harness will complete it (carried
    DEV-210): the change, node, gate and time, and for a review the session and authors the harness takes from the
    hooks' records, filled in as placeholders, so only what was written is judged, every problem at once."""
    problems: list[str] = []
    reviewer: Any = given.get("reviewer")
    if isinstance(reviewer, dict):
        r = dict(reviewer)
        if o.human:
            r["kind"] = "human"
            r.setdefault("reference", o.ref or "https://github.com/o/r/pull/1#pullrequestreview-1")
        elif r.get("kind") not in ("agent", "tool"):
            problems.append(
                f"reviewer.kind {json.dumps(r.get('kind'), ensure_ascii=False)} is not agent or tool (a person's "
                "approval is recorded with --human)"
            )
            r["kind"] = "tool"
        rid = r.get("id")
        agent = rid if isinstance(rid, str) and AGENT_ID.fullmatch(rid) else "reviewer"
        # the harness completes the session (a review's always, an attestation's when one is given) from the hooks'
        # records and the change: only the keys written are judged
        filled = {"squadSessionId": PLACEHOLDER_SQS, "changeId": change_id, "agent": agent, "agentRunId": "run"}
        if isinstance(r.get("session"), dict):
            r["session"] = {**filled, **r["session"]}
        if r["kind"] == "agent":
            r.setdefault("session", filled)
            r.setdefault("modelAlias", "harness/placeholder")
        reviewer = r
    review = isinstance(reviewer, dict) and reviewer.get("kind") == "agent"
    written = {k: v for k, v in given.items() if k in WRITTEN and k != "reviewer"}
    probe: dict[str, Any] = {
        "schemaVersion": 1,
        "changeId": change_id,
        "node": node,
        "gate": o.gate,
        "createdAt": iso(datetime.now(UTC)),
        "findings": [],
        **written,
        "reviewer": reviewer,
    }
    if review and "authors" not in given:
        probe["authors"] = [
            {"squadSessionId": PLACEHOLDER_SQS, "changeId": change_id, "agent": "author", "agentRunId": "run"}
        ]
    long = _summary_problem(given.get("summary"))
    if long:
        problems.append(long)
    bad_authors = "authors" in given and not _object_list(given["authors"])
    if bad_authors:
        problems.append(f"{_AUTHORS}: the CLI takes a review's authors from the hooks' records")
    problems += [
        p
        for p in input_problems(given, probe)
        if not (long and p.startswith("summary ")) and not (bad_authors and p.startswith("authors"))
    ]
    return problems


def _pasted(runs: list[Session]) -> str:
    more = len(runs) - EARLIER_SHOWN
    listed = json.dumps(runs[:EARLIER_SHOWN], ensure_ascii=False, separators=(",", ":"))
    return f"{listed}{f' (and {more} more)' if more > 0 else ''}"


def _parsed(o: RecordOptions, change_id: str, node: str) -> dict[str, Any]:
    """The verdict as written, every problem of it at once (carried DEV-210), before anything is read or written."""
    try:
        given = parse_json(o.input)
    except DataError:
        raise UsageError("the verdict is not JSON") from None
    if not isinstance(given, dict):
        raise UsageError(f"the verdict is not a JSON object:\n{verdict_shape()}")
    problems = record_input_problems(given, change_id, node, o)
    if problems:
        lines = "\n".join(f"  - {p}" for p in problems)
        raise UsageError(
            f"the verdict is not valid ({len(problems)} problem{'' if len(problems) == 1 else 's'}); fix them all, "
            f"then record it again:\n{lines}\nThe verdict's shape (the reviewers' skills carry an example):\n"
            f"{verdict_shape()}"
        )
    return given


def _agent_or_tool(
    a: ActivePlan,
    node: dict[str, Any],
    o: RecordOptions,
    given: dict[str, Any],
    given_reviewer: dict[str, Any],
    rid: str,
    head: str,
    catalogue: Catalogue,
    *,
    node_head: str | None = None,
    sessions: Path | None = None,
) -> tuple[dict[str, Any], Call | None, list[str], str | None, str | None]:
    """An agent's review or a tool's attestation: its run from the hooks' records, a review's authors, the commit it
    covers (`head`: a three-level writer node's `node_head`, else HEAD). Returns the reviewer, the calling run (its
    record used once on write), session problems, the reviewed commit and a note."""
    note: str | None = None
    reviewed: str | None = given.get("reviewedCommit")
    kind = given_reviewer.get("kind")
    session: dict[str, Any] = dict(given_reviewer.get("session") or {})
    # carried M05e: the run that called gate record, as the agent-session hook recorded it, is the reviewer's run; a
    # review that names another run, or has no such record, is refused (a run ID is never taken on its word), and an
    # attestation with one is bound to the recorded run's agent too. Carried DEV-282: an attestation's reviewer.id is
    # the node's own agent, the one that records it (kind: tool too).
    owner = node.get("agent") if kind == "tool" and is_attestation_gate(node, o.gate, catalogue) else None
    caller = calling_run(a.root, a.change_id, node["id"], o.gate, rid, owner, sessions=sessions)
    if kind == "agent" and caller is None:
        raise UsageError(
            "no record of the calling agent run: a review is recorded from the reviewing agent's own run, which the "
            "agent-session hook records (no wrapper, no variables)"
        )
    if caller and session.get("agentRunId") and session["agentRunId"] != caller.run:
        raise RefusedError(
            f"reviewer.session.agentRunId {session['agentRunId']} is not the run that called gate record ({caller.run})"
        )
    if caller:
        session["agentRunId"] = caller.run
    session_problems: list[str] = []
    if kind == "agent" and caller:
        found = review_sessions(
            a.root,
            a.plan,
            node,
            given.get("authors") or [],
            reviewed or head,
            agent=rid,
            run=caller.run,
            squad_session_id=session.get("squadSessionId"),
            catalogue=catalogue,
            sessions=sessions,
        )
        session_problems = found.problems
        nodes = " or ".join(found.nodes)
        never = "Never name an author that no run record holds, never one you inferred"
        if not found.authors and found.candidates:
            raise UsageError(
                "a review needs the authors' agent sessions: no run the hooks recorded made a commit of "
                f"{nodes} in the reviewed range that changes its outputs. These runs are attributed to it but have no "
                "record of their commits (the hooks before this harness kept none): if one of them made the reviewed "
                "commits, name it in the verdict's authors as written here, ready to paste: "
                f"{_pasted(found.candidates)}. {never}"
            )
        if not found.authors and found.elsewhere:
            runs = ", ".join(f"{r['agent']} {r['agentRunId']}" for r in found.elsewhere)
            raise UsageError(
                f"a review needs the authors' agent sessions: the hooks recorded commits of {runs}, attributed to "
                f"{nodes}, but none of them in {found.range} changes its outputs: merge the node's work into the "
                "change branch (git merge --no-ff <its worktree branch>) and review the commit that holds it"
            )
        if not found.authors and found.silent:
            raise UsageError(
                f"a review needs the authors' agent sessions: the hooks recorded runs attributed to {nodes} but no "
                "commit of theirs (a commit by a line the hook cannot read, such as one through a wrapper, is not "
                "recorded): commit the node's work from its own run with a plain git commit, or, if one of these runs "
                "made the reviewed commits, name it in the verdict's authors as written here, ready to paste: "
                f"{_pasted(found.silent)}. {never}"
            )
        if not found.authors:
            raise UsageError(
                "a review needs the authors' agent sessions: the hooks recorded no run of "
                f"{' or '.join(found.agents) or 'the node agent'} in {a.change_id} (a worktree agent's runs are "
                f"recorded in the main checkout): run the node's agent again with the hooks, then the review. {never}"
            )
        given["authors"] = found.authors
        session["squadSessionId"] = found.squad_session_id
        # rule (e): attributed runs the hooks kept no commit record of are counted, never dropped silently
        if found.candidates:
            note = (
                f"{len(found.candidates)} run(s) attributed to {nodes} have no record of their commits (recorded "
                "before the hooks kept them), so they are not among the authors: if one of them made reviewed "
                f"commits, record the review again naming it in the verdict's authors, ready to paste: "
                f"{_pasted(found.candidates)}"
            )
    model_alias = given_reviewer.get("modelAlias") or catalogue.models.get(rid)
    reviewer: dict[str, Any] = {
        **given_reviewer,
        "kind": kind,
        "id": rid,
        "session": {
            "squadSessionId": session.get("squadSessionId") or squad_session(a.root, a.plan.get("squad") or "default"),
            "changeId": a.change_id,
            "agent": rid,
            "agentRunId": session.get("agentRunId") or f"attest-{ulid().lower()}",
        },
        **({"modelAlias": model_alias} if model_alias else {}),
    }
    # carried D-48: a writer node's review is of its node branch's head, taken from origin, never another commit
    if node_head and kind == "agent" and reviewed is not None and reviewed != node_head:
        raise RefusedError(
            f"a review of {node['id']} covers its node branch's head {node_head[:12]}, not {reviewed[:12]}: leave "
            f"reviewedCommit out (it is taken from {node.get('branch') or 'the node branch'})"
        )
    # carried DEV-210 (item 7): every verdict names the commit it covers, an attestation too; tests-red-first names its
    # red commit itself (carried SDD 02 §5)
    if kind == "agent" or o.gate != "tests-red-first":
        reviewed = reviewed or head
    # carried M11c round 3: gate verify draws the citation sample from this commit; it is HEAD or behind it, never
    # chosen
    if (
        o.gate == "citations"
        and reviewed
        and not git_ok(a.root, ["merge-base", "--is-ancestor", reviewed, node_head or "HEAD"])
    ):
        raise RefusedError(
            f"the citations verdict's reviewed commit {reviewed[:7]} is not HEAD or behind it: the sample is drawn "
            "from it"
        )
    return reviewer, caller, session_problems, reviewed, note


def gate_record(
    root: Any,
    change: str | None,
    o: RecordOptions,
    *,
    catalogue: Catalogue,
    github: GitHub,
    sessions: Path | None = None,
) -> Recorded:
    """Records a verdict (carried SDD 02 §5). UsageError for a verdict that cannot be read or is not valid; RefusedError
    when a rule refuses it. Nothing is written unless every check passes. GitHub (D-50) is read for a person's
    approval: with --pr, and in the regulated profile."""
    a = active_plan(root, change)
    on_change_branch(a)  # a three-level change's state: written only where the library commits it
    node = next((n for n in a.plan["nodes"] if n["id"] == o.node), None)
    if node is None:
        raise UsageError(f"no node {o.node} in {a.change_id}")
    if o.gate not in (node.get("gates") or []):
        raise RefusedError(f"{node['id']} has no gate {o.gate}")
    # carried D-48 and D-53 (3), SDD 02 §6: a gate given on a phase PR is recorded from that PR only, bound to its head
    if o.human and o.pr is None and gate_cuts(a.plan, o.gate):
        raise RefusedError(
            f"{o.gate} is given on its phase's PR in {a.change_id}: record it from that PR with --node {node['id']} "
            f"--gate {o.gate} --human --pr <n> (the PR the plan records for phase {GATE_PHASE[o.gate]})"
        )
    note: str | None = None
    ref = o.ref
    given: dict[str, Any]
    if o.human and ref is not None and JIRA.fullmatch(ref.strip()):
        raise RefusedError(
            "a Jira approval is read from Jira, which comes with M13: record the person's GitHub review (--pr or --ref)"
        )
    if o.pr is not None:
        if o.ref:
            raise UsageError("--pr or --ref, not both")
        if not o.human:
            raise UsageError("--pr reads a person's approval: add --human")
        # carried D-48: a gate given on a phase PR is read from the PR the plan records for it, of its recorded head
        cut = gate_pr(a, o.gate, o.pr)
        approval = pr_approval(
            a.root,
            github,
            o.pr,
            node.get("approvers") or [],
            branch=cut["branch"] if cut else a.plan["branch"],
            base_branch=a.plan["branch"] if cut else a.plan["baseBranch"],
            at=cut["pr"]["head"] if cut else None,
        )
        ref = approval.ref
        given = {
            "verdict": "pass",
            "reviewer": {"kind": "human", "id": approval.approver},
            "reviewedCommit": approval.commit,
            "findings": [],
        }
    else:
        given = _parsed(o, a.change_id, node["id"])
    given_reviewer: dict[str, Any] = given.get("reviewer") or {}
    rid = given_reviewer.get("id") or ""
    if not rid:
        raise UsageError(
            "the verdict needs reviewer.id: "
            + ("your @login" if o.human else "the recording agent's id (e.g. orchestrator, critic)")
        )
    head = git(a.root, ["rev-parse", "HEAD"])
    # carried D-48 (SDD 02 §6): a writer node's review covers its node branch's head, whatever checkout records it
    node_head = None if o.human else writer_head(a, node)
    reviewed: str | None = given.get("reviewedCommit")
    reviewer: dict[str, Any]
    caller: Call | None = None
    session_problems: list[str] = []
    if o.human:
        if not approval_ref(ref):
            raise UsageError(f"--human needs --ref: {APPROVAL_REF_HELP}")
        reviewer = {"kind": "human", "id": rid, "reference": ref}
        # a person's approval names the commit they reviewed (the PR review's commit_id), never HEAD
        if not reviewed:
            raise UsageError("--human needs reviewedCommit: the commit the approver reviewed (the review's commit_id)")
        # a gate given on a phase PR reviews that PR's recorded head, merged into the change branch only afterwards
        on_phase = any((c.get("pr") or {}).get("head") == reviewed for c in gate_cuts(a.plan, o.gate))
        if not on_phase and not git_ok(a.root, ["merge-base", "--is-ancestor", reviewed, "HEAD"]):
            raise RefusedError(f"the reviewed commit {reviewed[:7]} is not in this branch")
    else:
        reviewer, caller, session_problems, reviewed, note = _agent_or_tool(
            a, node, o, given, given_reviewer, rid, node_head or head, catalogue, node_head=node_head, sessions=sessions
        )
    # carried A1/U5 (SDD 02 §5): a review's diffHash is the harness's, from the node's paths at the reviewed commit
    diff_hash: str | None = None
    if reviewer["kind"] == "agent" and reviewed:
        try:
            diff_hash = review_diff_hash(a.root, a.change_id, a.plan["baseBranch"], node, reviewed)
        except (ValueError, GitError) as err:
            raise RefusedError(f"cannot hash the reviewed diff: {err}") from None
    spec_hash = freeze_hash(a)
    verdict: dict[str, Any] = {
        "schemaVersion": 1,
        "changeId": a.change_id,
        "node": node["id"],
        "gate": o.gate,
        "verdict": given.get("verdict"),
        "reviewer": reviewer,
        **({"authors": given["authors"]} if given.get("authors") else {}),
        "createdAt": iso(datetime.now(UTC)),
        **({"specFreezeHash": spec_hash} if spec_hash else {}),
        **({"reviewedCommit": reviewed} if reviewed else {}),
        **({"diffHash": diff_hash} if diff_hash else {}),
        **({"summary": given["summary"]} if given.get("summary") else {}),
        "findings": given.get("findings") or [],
    }
    check = validate_schema("gate-verdict", verdict)
    if not check.ok:
        raise UsageError(f"invalid verdict: {'; '.join(f'{i.path} {i.message}' for i in check.issues)}")
    gov = governance(a.root, a.change_id, a.plan, catalogue=catalogue) if node.get("kind") == "human-gate" else None
    issues = [*verdict_issues(a, gov, node, verdict, catalogue=catalogue), *session_problems]
    # carried REQ-GOV-002: in the regulated profile the approver and the decision come from GitHub, not the verdict
    if o.human and gov and catalogue.is_regulated(gov.profile) and not issues:
        issues += approval_problems(a.root, github, verdict, *approval_change(a.plan, verdict))
    # carried DEV-099: the approval is bound to this gate node (given while it waited; never another node's)
    if not issues:
        issues += binding_problems(a, node, verdict)
    # phase 0 is checked when it passes: nothing after it builds on unanswered questions (carried M05g smoke); so is
    # tests-red-first (its red commit and a failing report; security keeps its profile check in gate verify), so a node
    # never completes on one that does not hold (carried M09c run 5)
    if o.gate == "clarified" and verdict["verdict"] == "pass":
        issues += clarified_problems(a.root, a.change_id, node["id"])
    if o.gate == "tests-red-first" and verdict["verdict"] == "pass" and is_attestation_gate(node, o.gate, catalogue):
        issues += attestation_problems(a, verdict, catalogue=catalogue, **({"head": node_head} if node_head else {}))
    deferred = DEFERRED_RECHECK.get(o.gate)
    if (
        deferred
        and verdict["verdict"] == "pass"
        and (o.gate == "delivery-valid" or is_attestation_gate(node, o.gate, catalogue))
    ):
        issues.append(
            f"a passing {o.gate} is re-checked before it is recorded, and that check comes with {deferred}: it cannot "
            "be recorded yet"
        )
    if issues:
        raise RefusedError("; ".join(issues))
    path = f"{CHANGES}/{a.change_id}/verdicts/{node['id']}.{o.gate}.json"
    no_link(a.root, path, "gate record")
    (a.root / path).parent.mkdir(parents=True, exist_ok=True)
    (a.root / path).write_text(f"{json.dumps(verdict, indent=2, ensure_ascii=False)}\n", encoding="utf-8")
    if caller:
        caller.file.unlink(missing_ok=True)  # the hook's record of this call, used once
    # carried D-48 (SDD 02 §6): a three-level change's verdict is committed and pushed on the change branch
    commit_state(a.root, a.change_id, [path], f"record {node['id']}.{o.gate}")
    return Recorded(path, verdict, note)
