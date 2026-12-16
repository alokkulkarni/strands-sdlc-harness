"""The verdict rules (carried SDD 02 §3, §5; D-27; REQ-GOV-006): what makes a recorded verdict not count.

Ported from sdlc-harness `21adf8c` `packages/cli/src/verdicts.ts`. `plan complete` applies them before it relies on a
verdict; `gate record` (PR 4) applies them before writing one and `gate verify` (PR 5) on every committed file, since
the files can be edited by hand. A person's approval cites GitHub only until Jira transitions come with M13.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.governance import Governance, gate_approvers
from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_create import same_login
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.repo_files import MAX_FILE_BYTES, read_regular, read_text

# A person's approval is a PR review or an environment approval on its Actions run (carried SDD 02 §5): never the PR
# itself, its merge or a comment.
APPROVAL_REF = re.compile(
    r"https://github\.com/[^/\s]+/[^/\s]+/(pull/\d+#pullrequestreview-\d+|actions/runs/\d+)", re.ASCII
)
APPROVAL_REF_HELP = (
    "a review (…/pull/<n>#pullrequestreview-<id>) or an environment approval (…/actions/runs/<id>) on GitHub; a pull "
    "request, its merge or a comment is not an approval"
)


def approval_ref(ref: object) -> bool:
    """A reference a person's approval may cite (APPROVAL_REF), the whole string."""
    return isinstance(ref, str) and APPROVAL_REF.fullmatch(ref) is not None


def requester(a: ActivePlan) -> str | None:
    """The change's requester from its feature record (carried SDD 12 §2); None when the record cannot be read."""
    try:
        record = json.loads(read_text(a.root, f"{CHANGES}/{a.change_id}/feature.json", MAX_FILE_BYTES))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    who = record.get("requestedBy") if isinstance(record, dict) else None
    return who if isinstance(who, str) else None


def read_verdict(root: Path | str, path: str) -> dict[str, Any] | None:
    """A schema-valid verdict from a repo-relative path, or None (a link, or one in a linked folder, included)."""
    try:
        v = parse_json(read_text(Path(root), path, MAX_FILE_BYTES))
    except (OSError, UnicodeDecodeError, DataError):
        return None
    return v if isinstance(v, dict) and validate_schema("gate-verdict", v).ok else None


def is_attestation_gate(node: Mapping[str, Any] | None, gate: str, catalogue: Catalogue) -> bool:
    """An attestation is defined by gate and node, not by label (carried SDD 02 §5): a gate in the node agent's own
    `gates.produces`, other than `critic-verdict`, which is always a review."""
    if not node or node.get("kind") == "human-gate" or not node.get("agent") or gate == "critic-verdict":
        return False
    agent = catalogue.agents.get(node["agent"])
    return agent is not None and gate in agent.produces


def freeze_hash(a: ActivePlan) -> str | None:
    """SHA-256 of the change's freeze record, when there is one it can read (a link, or one over its size, is not)."""
    path = a.plan.get("specFreeze")
    if not isinstance(path, str) or not path or not in_repo(a.root, path):
        return None
    try:
        data = read_regular(a.root / path, MAX_FILE_BYTES, root=a.root)
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest() if data is not None else None


def stale_issue(a: ActivePlan, node: Mapping[str, Any] | None, v: Mapping[str, Any]) -> str | None:
    """A phase 3+ verdict must be recorded against the current freeze (carried SDD 02 §5, §7). A freeze record the plan
    names but the checkout cannot read makes it stale (fails closed)."""
    record = a.plan.get("specFreeze")
    if not node or node.get("phase") not in tuple("345678") or not record:
        return None
    current = freeze_hash(a)
    if current is None:
        return f"stale: the freeze record {record} cannot be read"
    if v.get("specFreezeHash") == current:
        return None
    return f"stale: recorded against {'an earlier freeze' if v.get('specFreezeHash') else 'no freeze'}"


def _produces(catalogue: Catalogue, agent: str) -> tuple[str, ...]:
    found = catalogue.agents.get(agent)
    return found.produces if found else ()


def _human_issues(
    a: ActivePlan, gov: Governance, node: Mapping[str, Any], v: Mapping[str, Any], catalogue: Catalogue
) -> list[str]:
    """A human gate's approval: by a listed approver who owns the gate on the integration branch (carried D-35: the
    change's own plan and squad file cannot add one), citing an approval, and in the regulated profile (any profile not
    known to allow it) not by the requester."""
    r, out = v["reviewer"], []
    owners = gate_approvers(v["gate"], gov.owners)
    listed = node.get("approvers") or []
    if not any(same_login(x, r["id"]) and any(same_login(o, x) for o in owners) for x in listed):
        out.append(f"{r['id']} is not an approver of {node['id']} on {gov.integration}")
    if not approval_ref(r.get("reference")):
        out.append(f"the approval's reference is not {APPROVAL_REF_HELP}")
    asked = (requester(a) or "", gov.requester)
    if catalogue.is_regulated(gov.profile) and any(same_login(who, r["id"]) for who in asked):
        out.append(f"the requester {r['id']} cannot approve in the regulated profile")
    return out


def _review_issues(a: ActivePlan, v: Mapping[str, Any], catalogue: Catalogue) -> list[str]:
    """A review: by an agent that produces the gate, in its own session of this change, of authors from this change
    none of whom is the reviewer's agent or agent run."""
    r, out = v["reviewer"], []
    if v["gate"] not in _produces(catalogue, r["id"]):
        out.append(f"{r['id']} may not record {v['gate']}: it is not in its gates.produces")
    s = r.get("session")
    if not s:
        return [*out, "a review needs the reviewer's session"]
    if s.get("agent") != r["id"]:
        out.append(f"the session belongs to {s.get('agent')}, not {r['id']}")
    if s.get("changeId") != a.change_id:
        out.append(f"the session is from {s.get('changeId')}")
    authors = v.get("authors") or []
    if not authors:
        out.append("a review needs its authors")
    for au in authors:
        if au.get("changeId") != a.change_id:
            out.append(f"author from {au.get('changeId')}")
        if au.get("agent") == r["id"]:
            out.append(f"reviewer {r['id']} is also an author")
        if au.get("agentRunId") == s.get("agentRunId"):
            out.append(f"agent run {s.get('agentRunId')} is also an author's")
    return out


def verdict_issues(
    a: ActivePlan,
    gov: Governance | None,
    node: Mapping[str, Any] | None,
    v: Mapping[str, Any],
    *,
    catalogue: Catalogue,
    file: str | None = None,
) -> list[str]:
    """Everything that makes a schema-valid verdict not count, one line each (carried SDD 02 §3, §5; D-27):

    - the file is named after the verdict's own node and gate, for this change and a gate the node has;
    - a human-gate node takes only a person's approval (`_human_issues`);
    - an attestation (`reviewer.kind` tool) is a gate in the recording agent's own `gates.produces`, on that agent's
      own node; `critic-verdict` is never one;
    - a review (`reviewer.kind` agent) follows `_review_issues`.
    """
    out: list[str] = []
    if file and Path(file).name != f"{v['node']}.{v['gate']}.json":
        out.append(f"{Path(file).name} holds a verdict for {v['node']}.{v['gate']}")
    if v["changeId"] != a.change_id:
        out.append(f"recorded for {v['changeId']}")
    if not node or v["gate"] not in (node.get("gates") or []):
        return [*out, "the plan has no such node gate"]
    r = v["reviewer"]
    if node.get("kind") == "human-gate":
        if r["kind"] != "human":
            return [*out, f"{v['gate']} needs a person's approval"]
        if gov is None:
            raise ValueError(f"governance is required to check {node['id']}")  # every caller reads it for a gate
        return [*out, *_human_issues(a, gov, node, v, catalogue)]
    if r["kind"] == "human":
        return [*out, f"a person's verdict on agent node {node['id']}; people approve human-gate nodes"]
    # an attestation gate is the node agent's own: never a review, by it or by another agent producing the same gate
    if is_attestation_gate(node, v["gate"], catalogue) and r["kind"] != "tool":
        if r["id"] == node["agent"]:
            return [*out, f"{r['id']}'s own {v['gate']} on its own node is an attestation (reviewer.kind tool)"]
        return [
            *out,
            f"{v['gate']} on {node['id']} is {node['agent']}'s attestation (reviewer.kind tool, recorded by "
            f"{node['agent']}); a review by {r['id']} does not count",
        ]
    if r["kind"] == "tool":
        if v["gate"] == "critic-verdict":
            out.append("critic-verdict is always a review (reviewer.kind agent, with authors)")
        elif r["id"] != node.get("agent"):
            owner = node.get("agent")
            out.append(f"an attestation is recorded on the agent's own node ({node['id']} belongs to {owner})")
        elif v["gate"] not in _produces(catalogue, r["id"]):
            out.append(f"{r['id']} may not record {v['gate']}: it is not in its gates.produces")
        return out
    return [*out, *_review_issues(a, v, catalogue)]
