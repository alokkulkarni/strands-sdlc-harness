"""The verdict rules: what makes a recorded verdict not count (REQ-GOV-006, REQ-ORC-002; carried SDD 02 §5, D-27, D-35).

Ported from sdlc-harness `21adf8c` `packages/cli/src/verdicts.ts`'s cases: `regulated.test.ts` 335 (a unit case there
too) and the rule halves of `gates-review.test.ts` 131, 164, 181, 212, 229, 242, 324 and `gates.test.ts` 374, 936,
1230, 1281. Their command halves (`gate record`, `gate verify`, `freeze`) come with those commands in PRs 4 and 5;
`plan complete`'s halves are in `test_plan_complete.py`. `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from sdlc_state.catalogue import load_catalogue
from sdlc_state.governance import Governance
from sdlc_state.plan_dag import ActivePlan
from sdlc_state.templates import GateOwners
from sdlc_state.verdicts import (
    approval_ref,
    freeze_hash,
    is_attestation_gate,
    read_verdict,
    requester,
    stale_issue,
    verdict_issues,
)

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
AUTHOR = {
    "squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
    "changeId": "CHG-0001",
    "agent": "requirements-analyst",
    "agentRunId": "a1",
}
FREEZE = {
    "id": "N04-spec-freeze",
    "kind": "human-gate",
    "phase": "2",
    "gates": ["spec-freeze-approval"],
    "approvers": ["@po", "@tl"],
}
REQUIREMENTS: dict[str, Any] = {
    "id": "N02-requirements",
    "kind": "agent",
    "agent": "requirements-analyst",
    "phase": "1",
    "gates": ["critic-verdict"],
}


def gov(*, requester: str = "@dev", profile: str = "lite", owners: GateOwners | None = None) -> Governance:
    return Governance(
        squad="default",
        owners=owners or GateOwners(("@po",), ("@tl",)),
        base="develop",
        integration="develop",
        requester=requester,
        profile=profile,
        roster={},
        shared_agents=(),
    )


def ctx(root: Path, nodes: list[dict[str, Any]] | None = None, spec_freeze: str | None = None) -> ActivePlan:
    plan = {"changeId": "CHG-0001", "nodes": nodes or [], "specFreeze": spec_freeze}
    return ActivePlan(root, "CHG-0001", ".harness/changes/CHG-0001/plan.json", plan)


def verdict(node: str, gate: str, reviewer: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": node,
        "gate": gate,
        "verdict": "pass",
        "reviewer": reviewer,
        "createdAt": "2026-11-01T00:00:00Z",
        "findings": [],
        **extra,
    }


def review(run: str = "c1", **session: Any) -> dict[str, Any]:
    return {
        "kind": "agent",
        "id": "critic",
        "modelAlias": "harness/critic",
        "session": {**AUTHOR, "agent": "critic", "agentRunId": run, **session},
    }


def approval(who: str = "@po", ref: str = REF) -> dict[str, Any]:
    return verdict("N04-spec-freeze", "spec-freeze-approval", {"kind": "human", "id": who, "reference": ref})


def issues(tmp_path: Path, node: dict[str, Any] | None, v: dict[str, Any], **kw: Any) -> list[str]:
    g = kw.pop("governance", gov())
    return verdict_issues(ctx(tmp_path), g, node, v, catalogue=CATALOGUE, **kw)


# regulated.test.ts 335
def test_the_requester_rule_holds_for_any_profile_not_known_to_allow_it(tmp_path: Path) -> None:
    node = {**FREEZE, "id": "N04", "approvers": ["@tl"]}
    v = {**approval("@tl"), "node": "N04"}
    found = issues(tmp_path, node, v, governance=gov(requester="@tl", profile="audited"))
    assert any("requester @tl cannot approve" in i for i in found)
    # lite is known to allow it
    assert issues(tmp_path, node, v, governance=gov(requester="@tl", profile="lite")) == []


def test_the_requester_of_the_feature_record_is_refused_too(tmp_path: Path) -> None:
    feature = tmp_path / ".harness/changes/CHG-0001/feature.json"
    feature.parent.mkdir(parents=True)
    feature.write_text('{"requestedBy": "@PO"}', encoding="utf-8")
    assert requester(ctx(tmp_path)) == "@PO"
    found = issues(tmp_path, FREEZE, approval("@po"), governance=gov(profile="regulated"))
    assert found == ["the requester @po cannot approve in the regulated profile"]


def test_an_unreadable_feature_record_names_no_requester(tmp_path: Path) -> None:
    assert requester(ctx(tmp_path)) is None
    feature = tmp_path / ".harness/changes/CHG-0001/feature.json"
    feature.parent.mkdir(parents=True)
    for text in ("{ not json", "[]", '{"requestedBy": 7}'):
        feature.write_text(text, encoding="utf-8")
        assert requester(ctx(tmp_path)) is None


# gates-review.test.ts 131 (the rule half: gate record refuses it in PR 4)
def test_an_attestation_is_the_agents_own_gate_on_its_own_node(tmp_path: Path) -> None:
    as_tool = verdict("N02-requirements", "critic-verdict", {"kind": "tool", "id": "critic"})
    assert issues(tmp_path, REQUIREMENTS, as_tool) == [
        "critic-verdict is always a review (reviewer.kind agent, with authors)"
    ]
    spec = {"id": "N03-spec", "kind": "agent", "agent": "spec-author", "phase": "2", "gates": ["validator"]}
    foreign = verdict("N03-spec", "validator", {"kind": "tool", "id": "validator"})
    assert issues(tmp_path, spec, foreign) == [
        "an attestation is recorded on the agent's own node (N03-spec belongs to spec-author)"
    ]


def test_an_agent_attests_only_a_gate_it_produces(tmp_path: Path) -> None:
    node = {"id": "N02", "kind": "agent", "agent": "orchestrator", "phase": "0", "gates": ["security"]}
    v = verdict("N02", "security", {"kind": "tool", "id": "orchestrator"})
    assert issues(tmp_path, node, v) == ["orchestrator may not record security: it is not in its gates.produces"]


def test_the_nodes_own_attestation_passes(tmp_path: Path) -> None:
    node = {"id": "N01-clarify", "kind": "agent", "agent": "orchestrator", "phase": "0", "gates": ["clarified"]}
    v = verdict("N01-clarify", "clarified", {"kind": "tool", "id": "orchestrator"})
    assert is_attestation_gate(node, "clarified", CATALOGUE)
    assert issues(tmp_path, node, v, file=".harness/changes/CHG-0001/verdicts/N01-clarify.clarified.json") == []


# gates.test.ts 936 (the rule half: gate record refuses it in PR 4)
def test_tests_red_first_is_the_node_agents_own_attestation(tmp_path: Path) -> None:
    node = {"id": "N09-web-tests", "kind": "agent", "agent": "web-qa", "phase": "4", "gates": ["tests-red-first"]}
    by_another = verdict(
        "N09-web-tests",
        "tests-red-first",
        {**review("b1"), "id": "backend-qa", "session": {**AUTHOR, "agent": "backend-qa", "agentRunId": "b1"}},
        authors=[{**AUTHOR, "agent": "web-qa", "agentRunId": "w1"}],
    )
    assert issues(tmp_path, node, by_another) == [
        "tests-red-first on N09-web-tests is web-qa's attestation (reviewer.kind tool, recorded by web-qa); a review "
        "by backend-qa does not count"
    ]
    by_itself = {**by_another, "reviewer": {**by_another["reviewer"], "id": "web-qa"}}
    assert issues(tmp_path, node, by_itself) == [
        "web-qa's own tests-red-first on its own node is an attestation (reviewer.kind tool)"
    ]


def test_critic_verdict_is_never_an_attestation_and_a_human_gate_has_none() -> None:
    critic = {"id": "N02", "kind": "agent", "agent": "critic", "phase": "1", "gates": ["critic-verdict"]}
    assert not is_attestation_gate(critic, "critic-verdict", CATALOGUE)
    assert not is_attestation_gate(FREEZE, "spec-freeze-approval", CATALOGUE)
    assert not is_attestation_gate(None, "clarified", CATALOGUE)
    assert not is_attestation_gate({"id": "N0", "kind": "agent", "phase": "0"}, "clarified", CATALOGUE)


# gates-review.test.ts 181 (the rule half; plan complete's is in test_plan_complete.py)
def test_a_human_gate_takes_only_a_persons_approval(tmp_path: Path) -> None:
    by_agent = verdict("N04-spec-freeze", "spec-freeze-approval", review("x"), authors=[AUTHOR])
    assert issues(tmp_path, FREEZE, by_agent) == ["spec-freeze-approval needs a person's approval"]


def test_a_persons_verdict_on_an_agent_node_does_not_count(tmp_path: Path) -> None:
    v = verdict("N02-requirements", "critic-verdict", {"kind": "human", "id": "@po", "reference": REF})
    assert issues(tmp_path, REQUIREMENTS, v) == [
        "a person's verdict on agent node N02-requirements; people approve human-gate nodes"
    ]


# gates.test.ts 1230 and 1281 (D-35): a listed approver who owns the gate on the integration branch
def test_an_approver_is_listed_on_the_node_and_owns_the_gate_on_the_base(tmp_path: Path) -> None:
    assert issues(tmp_path, FREEZE, approval("@po")) == []
    assert issues(tmp_path, FREEZE, approval("@TL")) == []  # logins compare without case
    assert issues(tmp_path, FREEZE, approval("@mallory")) == [
        "@mallory is not an approver of N04-spec-freeze on develop"
    ]
    # listed by the change's own plan, but not an owner on the base: the change cannot add an approver
    added = {**FREEZE, "approvers": ["@po", "@friend"]}
    assert issues(tmp_path, added, approval("@friend")) == ["@friend is not an approver of N04-spec-freeze on develop"]
    # an owner on the base that the node does not list
    narrow = {**FREEZE, "approvers": ["@tl"]}
    assert issues(tmp_path, narrow, approval("@po")) == ["@po is not an approver of N04-spec-freeze on develop"]


# gates.test.ts 374: --ref must be a GitHub PR review or an Actions run
@pytest.mark.parametrize(
    "ref",
    [
        "https://github.com/o/r/pull/1",
        "https://github.com/o/r/pull/1#issuecomment-2",
        "https://github.com/o/r/commit/abc",
        "https://github.com/o/r/pull/1#pullrequestreview-1\n",
        "http://github.com/o/r/pull/1#pullrequestreview-1",
        "https://example.com/o/r/pull/1#pullrequestreview-1",
        "https://jira.example.com/browse/X-1?focusedTransitionId=5",
        "",
    ],
)
def test_an_approval_reference_is_a_review_or_an_actions_run(tmp_path: Path, ref: str) -> None:
    assert not approval_ref(ref)
    found = issues(tmp_path, FREEZE, approval("@po", ref))
    assert found == [
        "the approval's reference is not a review (…/pull/<n>#pullrequestreview-<id>) or an environment approval "
        "(…/actions/runs/<id>) on GitHub; a pull request, its merge or a comment is not an approval"
    ]


def test_a_review_and_an_actions_run_are_approval_references() -> None:
    assert approval_ref(REF)
    assert approval_ref("https://github.com/o/r/actions/runs/42")
    assert not approval_ref(None)


# gates-review.test.ts 229
def test_a_verdict_in_another_nodes_file_does_not_count(tmp_path: Path) -> None:
    v = verdict("N02-requirements", "critic-verdict", review(), authors=[AUTHOR])
    file = ".harness/changes/CHG-0001/verdicts/N03-spec.critic-verdict.json"
    found = issues(tmp_path, REQUIREMENTS, v, file=file)
    assert found == ["N03-spec.critic-verdict.json holds a verdict for N02-requirements.critic-verdict"]


def test_a_verdict_of_another_change_or_a_gate_the_node_lacks(tmp_path: Path) -> None:
    other = {**verdict("N02-requirements", "critic-verdict", review(), authors=[AUTHOR]), "changeId": "CHG-0002"}
    assert issues(tmp_path, REQUIREMENTS, other) == ["recorded for CHG-0002"]
    gate = verdict("N02-requirements", "security", review(), authors=[AUTHOR])
    assert issues(tmp_path, REQUIREMENTS, gate) == ["the plan has no such node gate"]
    assert issues(tmp_path, None, gate) == ["the plan has no such node gate"]


# gates-review.test.ts 212
def test_the_reviewers_session_is_the_reviewers_in_this_change(tmp_path: Path) -> None:
    forged = verdict(
        "N02-requirements", "critic-verdict", review("z", agent="nobody", changeId="CHG-0009"), authors=[AUTHOR]
    )
    assert issues(tmp_path, REQUIREMENTS, forged) == [
        "the session belongs to nobody, not critic",
        "the session is from CHG-0009",
    ]


# gates-review.test.ts 242
def test_only_the_second_of_two_authors_colliding_with_the_reviewer_is_still_caught(tmp_path: Path) -> None:
    v = verdict(
        "N02-requirements",
        "critic-verdict",
        review("c1"),
        authors=[AUTHOR, {**AUTHOR, "agent": "spec-author", "agentRunId": "c1"}],
    )
    assert issues(tmp_path, REQUIREMENTS, v) == ["agent run c1 is also an author's"]


def test_a_review_needs_a_reviewer_who_produces_the_gate_and_fresh_authors(tmp_path: Path) -> None:
    spec_author = {**review(), "id": "spec-author", "session": {**AUTHOR, "agent": "spec-author", "agentRunId": "s"}}
    v = verdict(
        "N02-requirements",
        "critic-verdict",
        spec_author,
        authors=[{**AUTHOR, "agent": "spec-author", "agentRunId": "x"}, {**AUTHOR, "changeId": "CHG-0002"}],
    )
    assert issues(tmp_path, REQUIREMENTS, v) == [
        "spec-author may not record critic-verdict: it is not in its gates.produces",
        "reviewer spec-author is also an author",
        "author from CHG-0002",
    ]
    # hand-written files the schema would refuse: still refused here
    no_session = verdict("N02-requirements", "critic-verdict", {"kind": "agent", "id": "critic"}, authors=[AUTHOR])
    assert issues(tmp_path, REQUIREMENTS, no_session) == ["a review needs the reviewer's session"]
    no_authors = verdict("N02-requirements", "critic-verdict", review())
    assert issues(tmp_path, REQUIREMENTS, no_authors) == ["a review needs its authors"]


# gates-review.test.ts 324 and gates.test.ts 970: a phase 3+ verdict is stale against a later freeze; 0-2 never
def test_a_phase_3_review_recorded_against_an_earlier_freeze_is_stale(tmp_path: Path) -> None:
    record = ".harness/changes/CHG-0001/spec-freeze.json"
    (tmp_path / record).parent.mkdir(parents=True)
    (tmp_path / record).write_bytes(b'{"v": 2}\n')
    a = ctx(tmp_path, spec_freeze=record)
    current = hashlib.sha256(b'{"v": 2}\n').hexdigest()
    assert freeze_hash(a) == current
    design = {"id": "N05-design", "kind": "agent", "agent": "drawio-architect", "phase": "3"}
    earlier = verdict("N05-design", "critic-verdict", review(), specFreezeHash="0" * 64)
    assert stale_issue(a, design, earlier) == "stale: recorded against an earlier freeze"
    assert stale_issue(a, design, verdict("N05-design", "critic-verdict", review())) == (
        "stale: recorded against no freeze"
    )
    assert stale_issue(a, design, {**earlier, "specFreezeHash": current}) is None
    assert stale_issue(a, {**design, "phase": "2"}, earlier) is None
    assert stale_issue(a, None, earlier) is None
    # no freeze yet, or a record the plan names but the checkout lacks: nothing to be stale against
    assert stale_issue(ctx(tmp_path), design, earlier) is None
    assert freeze_hash(ctx(tmp_path, spec_freeze=".harness/changes/CHG-0001/missing.json")) is None


# beyond upstream (CLAUDE.md rules 19, 21): the freeze record and the feature record are never read through a link
def test_a_linked_freeze_record_or_feature_record_is_not_read(tmp_path: Path) -> None:
    change = tmp_path / ".harness/changes/CHG-0001"
    change.mkdir(parents=True)
    (tmp_path / "elsewhere.json").write_bytes(b'{"requestedBy": "@dev"}\n')
    (change / "spec-freeze.json").symlink_to(tmp_path / "elsewhere.json")
    (change / "feature.json").symlink_to(tmp_path / "elsewhere.json")
    a = ctx(tmp_path, spec_freeze=".harness/changes/CHG-0001/spec-freeze.json")
    assert freeze_hash(a) is None
    assert requester(a) is None
    design = {"id": "N05-design", "kind": "agent", "agent": "drawio-architect", "phase": "3"}
    assert stale_issue(a, design, verdict("N05-design", "critic-verdict", review())) == (
        "stale: the freeze record .harness/changes/CHG-0001/spec-freeze.json cannot be read"
    )


def test_read_verdict_returns_only_a_schema_valid_verdict(tmp_path: Path) -> None:
    file = tmp_path / "v.json"
    v = verdict("N01-clarify", "clarified", {"kind": "tool", "id": "orchestrator"})
    file.write_text(__import__("json").dumps(v), encoding="utf-8")
    assert read_verdict(tmp_path, "v.json") == v
    for text in (b"{ not json", b'{"verdict": "pass"}', b"\xff\xfe", b"[]"):
        file.write_bytes(text)
        assert read_verdict(tmp_path, "v.json") is None
    assert read_verdict(tmp_path, "missing.json") is None


# security review (CLAUDE.md 19 and 21): a verdict that is a link, or in a linked folder, is never read
def test_read_verdict_never_reads_through_a_link(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "verdicts").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    v = verdict("N01-clarify", "clarified", {"kind": "tool", "id": "orchestrator"})
    (outside / "v.json").write_text(__import__("json").dumps(v), encoding="utf-8")
    (repo / "verdicts/v.json").symlink_to(outside / "v.json")
    (repo / "linked").symlink_to(outside)
    assert read_verdict(repo, "verdicts/v.json") is None
    assert read_verdict(repo, "linked/v.json") is None


def test_a_human_gate_is_never_checked_without_governance(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="governance is required to check N04-spec-freeze"):
        verdict_issues(ctx(tmp_path), None, FREEZE, approval("@po"), catalogue=CATALOGUE)


def test_a_freeze_record_that_cannot_be_read_makes_a_phase_3_verdict_stale(tmp_path: Path) -> None:
    """Fails closed (rule 21): stricter than upstream, which read a missing record as no freeze."""
    design = {"id": "N05-design", "kind": "agent", "agent": "drawio-architect", "phase": "3"}
    v = verdict("N05-design", "critic-verdict", review(), specFreezeHash="0" * 64)
    (tmp_path / "repo").mkdir()
    (tmp_path / "outside.json").write_text("{}\n", encoding="utf-8")
    for record in (".harness/changes/CHG-0001/missing.json", "../outside.json"):
        a = ctx(tmp_path / "repo", spec_freeze=record)
        assert freeze_hash(a) is None
        assert stale_issue(a, design, v) == f"stale: the freeze record {record} cannot be read"
