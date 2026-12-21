"""gate verify: spec integrity, every recorded verdict re-checked, complete nodes' verdicts (carried SDD 02 §5, §7).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` `gateVerify`. `gate verify` is the `gate_verify` library
function here; the `sdlc gate verify` command (its ok line, `--json` and exit codes) comes with the `sdlc` command in PR
8, so a case asserts the failures the function returns. The cases:

- `gates.test.ts` 478, 498, 620, 1230, 1258, 1308;
- `gates-review.test.ts` 164, 181, 212, 229 (the verdict rules through gate verify; `test_verdicts.py` has the rules),
  379, 400, 422, 443 and `gates-rereview.test.ts` 106 (the clarified re-check through gate
  verify; `test_clarifications.py` has the reader's halves);
- `gates-edges.test.ts` 149, 216, 268, 290;
- `gate-integrity.test.ts` 186 (the failure; its ✗ line is the command's);
- `regulated.test.ts` 563 (the enforcement check);
- `chain.test.ts` 210 and 238 through gate verify (`test_chain.py` has the rest on `stale_upstreams`).

Beyond upstream: the checks that come in a later PR or milestone fail where upstream's check would run (D-52, owner
2026-12-16), each naming where it comes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import github_origin
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.gate_verify import gate_verify
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from test_freeze import CHG, SPEC, approve, commit, frz, head, review, through_spec
from test_plan_claim import CATALOGUE, edit, plan
from test_plan_complete import AUTHOR, put_verdict
from test_readiness import verdict

PLAN = f"{CHG}/plan.json"
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
SQS = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")


def verify(repo: Path, github: FakeGitHub | None = None, **options: Any) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=github or FakeGitHub(), **options)


def drafted(change: Callable[..., Path]) -> Path:
    """A change whose spec is written and committed (upstream's `change()` with its spec and clarifications)."""
    repo = change()
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n\nREQ-X-001\n")
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    put(repo, f"{SPEC}/contracts/api.yaml", "openapi: 3.1.0\n")
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\n## Q1. Scope?\n\n**Answer:** As written.\n")
    commit(repo, "docs(spec): draft")
    return repo


def frozen(change: Callable[..., Path]) -> Path:
    """Phases 0-2 done, the spec reviewed, approved and frozen (upstream's `throughSpec` and `approveAndFreeze`)."""
    repo = drafted(change)
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    frz(repo)
    return repo


def regulated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, requester: str = "dev", enforcement: str | None = "github"
) -> Path:
    """A regulated change requested by `requester`; with `enforcement`, the base branch records it (`sdlc init`
    writes `github.enforcement` from branch protection, D-49)."""
    from scratch import onboarded

    repo, _ = onboarded(tmp_path, remote=False, profile="regulated")
    if enforcement:
        config = repo / ".harness/config.yaml"
        config.write_text(f"{config.read_text()}github:\n  owner: o\n  enforcement: {enforcement}\n")
        commit(repo, "chore: branch protection (fixture)")
    monkeypatch.setenv("GITHUB_ACTOR", requester)
    plan_create(repo, PlanCreateOptions(title="X"), catalogue=CATALOGUE)
    return repo


# gates.test.ts:1258
def test_a_complete_node_needs_its_passing_verdicts_and_verify_passes_when_everything_holds(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    assert verify(repo) == []
    edit(repo, lambda p: p["nodes"][0].update(status="complete"))
    assert "N01-clarify is complete but clarified has no verdict" in verify(repo)


# gates.test.ts:478
def test_an_edit_to_a_frozen_file_fails_spec_integrity(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    assert verify(repo, gate="spec-integrity") == []
    put(repo, f"{SPEC}/sdd.md", "# SDD\nchanged after the freeze\n")
    assert verify(repo, gate="spec-integrity") == [
        f"spec-integrity: {SPEC}/sdd.md changed since the freeze: restore it and write the new version as a draft in "
        "docs/proposals/CHG-0001/supersede-1/sdd.md, which a re-freeze applies once it is reviewed and approved"
    ]
    put(repo, f"{SPEC}/new.md", "unfrozen\n")
    git(repo, "checkout", "--", f"{SPEC}/sdd.md")
    assert verify(repo, gate="spec-integrity") == [f"spec-integrity: {SPEC}/new.md is not in the freeze"]
    put(repo, f"{SPEC}/adr/ADR-0002-b.md", "# ADR 2\n")
    assert (
        f"spec-integrity: {SPEC}/adr/ADR-0002-b.md is not in the freeze: move it into the draft "
        "docs/proposals/CHG-0001/supersede-1/adr/ADR-0002-b.md"
    ) in verify(repo, gate="spec-integrity")


# gates.test.ts:498
def test_a_merged_changes_freeze_binds_nothing(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    branch = plan(repo)["branch"]
    git(repo, "switch", "-q", "develop")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge CHG-0001", branch)
    put(repo, f"{SPEC}/sdd.md", "edited after merge\n")
    commit(repo, "docs: later edit")
    plan_create(repo, PlanCreateOptions(title="Next", requested_by="@dev"), catalogue=CATALOGUE)
    assert verify(repo, gate="spec-integrity") == []


# gates-review.test.ts:379
def test_reports_a_cleared_spec_freeze_and_a_missing_or_malformed_record(change: Callable[..., Path]) -> None:
    repo = frozen(change)

    def cleared(p: Any) -> None:
        p["specFreeze"] = None
        next(n for n in p["nodes"] if n["id"] == "N04-spec-freeze")["status"] = "complete"

    edit(repo, cleared)
    assert "spec-integrity: N04-spec-freeze is complete but the plan has no spec freeze" in verify(repo)
    git(repo, *IDENTITY, "revert", "--no-edit", "HEAD")
    put(repo, f"{CHG}/spec-freeze.json", "{ broken")
    assert f"spec-integrity: {CHG}/spec-freeze.json is not a valid freeze record" in verify(repo)


# gates-edges.test.ts:290 (and refreeze-draft.test.ts:726's verify half)
def test_a_frozen_file_that_disappears_is_reported(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    git(repo, "rm", "-q", f"{SPEC}/sdd.md")
    assert verify(repo, gate="spec-integrity") == [
        f"spec-integrity: {SPEC}/sdd.md is frozen but missing: restore it (a re-freeze never removes a frozen file)"
    ]


def human(who: str, reference: str | None = REF, **extra: Any) -> dict[str, Any]:
    return {"reviewer": {"kind": "human", "id": who, **({"reference": reference} if reference else {})}, **extra}


# gates.test.ts:1230
def test_checks_human_verdicts_a_listed_approver_and_a_reference(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", **human("@eve", reviewedCommit=head(repo)))
    eve = [f for f in verify(repo) if "N04-spec-freeze" in f]
    assert len(eve) == 1 and eve[0].startswith(
        "N04-spec-freeze.spec-freeze-approval: @eve is not an approver of N04-spec-freeze"
    ), eve
    bare = {**json.loads(read(repo, f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json")), **human("@po", None)}
    put(repo, f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json", json.dumps(bare))
    assert "N04-spec-freeze.spec-freeze-approval.json: not a valid verdict" in verify(repo)


# gates.test.ts:1308
def test_rejects_a_committed_human_verdict_whose_approver_exists_only_on_the_change_branch(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    squad = repo / ".harness/squads/default.yaml"
    squad.write_text(squad.read_text().replace("productOwners: [", "productOwners: ['@eve', "))
    assert "productOwners: ['@eve', " in squad.read_text()
    commit(repo, "chore: eve approves (on this branch only)")
    edit(repo, lambda p: [n["approvers"].append("@eve") for n in p["nodes"] if n["id"] == "N04-spec-freeze"])
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", **human("@eve", reviewedCommit=head(repo)))
    commit(repo, "chore: a forged approval")
    assert any("@eve is not an approver of N04-spec-freeze" in f for f in verify(repo)), verify(repo)


# gates-edges.test.ts:149
def test_reports_unreadable_verdicts_and_verdicts_for_unknown_node_gates_and_other_changes(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    put(repo, f"{CHG}/verdicts/broken.json", "{")
    put_verdict(repo, "N01-clarify", "clarified", changeId="CHG-0002")
    put_verdict(repo, "N02-requirements", "security", reviewer={"kind": "tool", "id": "security-reviewer"})
    failures = verify(repo)
    assert "broken.json: not a valid verdict" in failures
    assert "N01-clarify.clarified: recorded for CHG-0002" in failures
    assert "N02-requirements.security: the plan has no such node gate" in failures


# gates-edges.test.ts:216
def test_a_red_first_attestation_without_a_red_commit_and_a_complete_node_with_a_failing_verdict(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)

    def tests_node(p: Any) -> None:
        p["nodes"].append(
            {
                "id": "N06-tests",
                "kind": "agent",
                "agent": "backend-qa",
                "phase": "4",
                "inputs": [],
                "outputs": [],
                "dependsOn": ["N04-spec-freeze"],
                "gates": ["tests-red-first", "critic-verdict"],
                "status": "pending",
            }
        )
        p["nodes"][1]["status"] = "complete"

    edit(repo, tests_node)
    put_verdict(repo, "N06-tests", "tests-red-first", reviewer={"kind": "tool", "id": "backend-qa"})
    session = {"squadSessionId": SQS, "changeId": "CHG-0001"}
    put_verdict(
        repo,
        "N02-requirements",
        "critic-verdict",
        "changes-required",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**session, "agent": "critic", "agentRunId": "c1"},
        },
        authors=[{**session, "agent": "requirements-analyst", "agentRunId": "a1"}],
    )
    failures = verify(repo)
    assert "N06-tests.tests-red-first: no red commit (reviewedCommit)" in failures
    assert "N02-requirements is complete but critic-verdict is changes-required" in failures


# gate-integrity.test.ts:186
def test_a_recorded_verdict_that_is_not_pass_fails_its_gate_while_the_node_runs(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    session = {"squadSessionId": SQS, "changeId": "CHG-0001"}
    put_verdict(
        repo,
        "N02-requirements",
        "critic-verdict",
        "changes-required",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**session, "agent": "critic", "agentRunId": "c1"},
        },
        authors=[{**session, "agent": "requirements-analyst", "agentRunId": "a1"}],
        findings=[{"id": "F1", "severity": "major", "message": "AC-2 is untestable"}],
    )
    expected = (
        "N02-requirements.critic-verdict: the verdict is changes-required (1 finding, recorded 2026-10-24T12:00:00Z): "
        "fix the findings and record critic-verdict on N02-requirements again"
    )
    assert expected in verify(repo)
    assert expected in verify(repo, gate="critic-verdict")


# gates-edges.test.ts:268
def test_clarifications_without_questions_and_a_regulated_requesters_own_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = regulated(tmp_path, monkeypatch, requester="po")
    put_verdict(repo, "N01-clarify", "clarified")
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\nNone yet.\n")
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", **human("@po", reviewedCommit=head(repo)))
    failures = verify(repo)
    assert "N01-clarify.clarified: clarifications.md has no questions (## Q1. …)" in failures
    assert "N04-spec-freeze.spec-freeze-approval: the requester @po cannot approve in the regulated profile" in failures


# gates.test.ts:620
def test_re_checks_clarified_every_question_answered_or_waived(change: Callable[..., Path]) -> None:
    repo = change()
    put_verdict(repo, "N01-clarify", "clarified")
    assert verify(repo, gate="clarified") == ["N01-clarify.clarified: clarifications.md is missing"]
    text = (
        "# Clarifications\n\n## Q1. Which teams?\n**Answer:** all of them\n\n## Q2. Which period?\n\n"
        "## Q3. Export?\n**Waived:** @po — later change\n"
    )
    put(repo, f"{CHG}/clarifications.md", text)
    assert verify(repo, gate="clarified") == [
        "N01-clarify.clarified: clarifications.md: Q2 is neither answered nor waived"
    ]
    text = text.replace("## Q2. Which period?\n", "## Q2. Which period?\n**Answer:** 90 days\n")
    put(repo, f"{CHG}/clarifications.md", text)
    assert verify(repo, gate="clarified") == []
    # carried DEV-168: a later phase's question left open fails the re-check, and so the whole gate verify
    later = f"{text}\n## Q4. Should completed items stay visible?\n\nAsked in phase 3 (N06-design-ux).\n\n**Answer:**\n"
    put(repo, f"{CHG}/clarifications.md", later)
    q4 = "N01-clarify.clarified: clarifications.md: Q4 is neither answered nor waived"
    assert verify(repo, gate="clarified") == [q4]
    assert q4 in verify(repo)


# gates-review.test.ts:400, 422, 443
def test_clarified_reads_only_q_sections_reports_malformed_headings_and_skips_fenced_code(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put_verdict(repo, "N01-clarify", "clarified")
    put(repo, f"{CHG}/clarifications.md", "# C\n## Open questions\nnone\n")
    assert verify(repo, gate="clarified") == ["N01-clarify.clarified: clarifications.md has no questions (## Q1. …)"]
    put(
        repo,
        f"{CHG}/clarifications.md",
        "## Q1. Scope?\n**Answer:**\nsomething later\n\n## Q2: Period?\n**Answer:** 90 days\n",
    )
    found = verify(repo, gate="clarified")
    assert any("Q1 is neither answered nor waived" in f for f in found), found
    assert any('"## Q2: Period?" is not in the ## Q<n>. format' in f for f in found), found
    put(
        repo,
        f"{CHG}/clarifications.md",
        '# Clarifications\n\n## Questions\n\n### Q1 — Definition of "team"\nWhere does the mapping come from?\n\n'
        "**Answer:** GitHub Teams\n",
    )
    found = verify(repo, gate="clarified")
    assert any(
        '"### Q1 — Definition of "team"" is not in the ## Q<n>. format: write "## Q1. <question>" then '
        '"**Answer:** …" or "**Waived:** <who> — <why>" (skill clarify-requirements)' in f
        for f in found
    ), found
    assert not any("has no questions" in f for f in found), found
    fenced = "\n".join(
        [
            "## Q1. Where does the team mapping come from?",
            "",
            "### Context",
            "The seats API has no team field.",
            "",
            "**Answer:** GitHub Teams",
            "",
            "## Q2. How should a bad heading look?",
            "",
            "```markdown",
            "### Q3 — like this",
            "## Q4. or a fenced question",
            "```",
            "",
            "**Waived:** @po — not needed",
            "",
        ]
    )
    put(repo, f"{CHG}/clarifications.md", fenced)
    assert verify(repo, gate="clarified") == []


# gates-rereview.test.ts:106 (gate verify's half; gate record's refusal is test_verdicts.py's rule)
def test_verify_re_checks_a_hand_written_clarified_recorded_as_a_review(change: Callable[..., Path]) -> None:
    repo = change()
    author = {"agent": "orchestrator", "agentRunId": "o0", "squadSessionId": SQS, "changeId": "CHG-0001"}
    put_verdict(
        repo,
        "N01-clarify",
        "clarified",
        reviewer={
            "kind": "agent",
            "id": "orchestrator",
            "modelAlias": "harness/orchestrator",
            "session": {**author, "agentRunId": "o1"},
        },
        authors=[author],
    )
    found = verify(repo, gate="clarified")
    assert any("is an attestation" in f for f in found), found
    assert "N01-clarify.clarified: clarifications.md is missing" in found


# gates-review.test.ts:164
def test_verify_rejects_a_hand_written_tool_verdict_that_is_really_a_review(change: Callable[..., Path]) -> None:
    repo = change()
    put_verdict(repo, "N02-requirements", "critic-verdict", reviewer={"kind": "tool", "id": "critic"})
    found = verify(repo)
    assert any(f.startswith("N02-requirements.critic-verdict: critic-verdict is always a review") for f in found), found


# gates-review.test.ts:181 (gate verify's half)
def test_verify_rejects_an_agent_verdict_on_the_freeze_node(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    through_spec(repo)
    session = {**AUTHOR, "agent": "critic", "agentRunId": "x"}
    put_verdict(
        repo,
        "N04-spec-freeze",
        "spec-freeze-approval",
        reviewer={"kind": "agent", "id": "critic", "session": session, "modelAlias": "harness/critic"},
        authors=[AUTHOR],
    )
    found = verify(repo)
    assert any(re.match(r"N04-spec-freeze\.spec-freeze-approval: .*needs a person's approval", f) for f in found), found


# gates-review.test.ts:212
def test_verify_trusts_no_session_a_reviewer_wrote(change: Callable[..., Path]) -> None:
    repo = change()
    session = {**AUTHOR, "agent": "nobody", "changeId": "CHG-0009", "agentRunId": "z"}
    put_verdict(
        repo,
        "N02-requirements",
        "critic-verdict",
        reviewer={"kind": "agent", "id": "critic", "modelAlias": "harness/critic", "session": session},
        authors=[AUTHOR],
    )
    found = " | ".join(verify(repo))
    assert "session belongs to nobody, not critic" in found
    assert "session is from CHG-0009" in found


# gates-review.test.ts:229
def test_verify_does_not_count_a_verdict_copied_to_another_nodes_file(change: Callable[..., Path]) -> None:
    repo = change()
    review(repo, "N02-requirements", "requirements-analyst")
    put(
        repo,
        f"{CHG}/verdicts/N03-spec.critic-verdict.json",
        read(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json"),
    )
    found = " | ".join(verify(repo))
    assert "N03-spec.critic-verdict.json holds a verdict for N02-requirements.critic-verdict" in found


# regulated.test.ts:563
def test_the_regulated_profile_fails_until_the_base_branch_records_enforcement_github(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    expected = (
        "enforcement: profile regulated requires enforcement: github (REQ-GOV-008), not harness-fallback; protect the "
        "integration branch, then run sdlc init (D-49)"
    )
    assert expected in verify(regulated(tmp_path / "a", monkeypatch, enforcement=None), gate="spec-integrity")
    assert verify(regulated(tmp_path / "b", monkeypatch), gate="spec-integrity") == []


# chain.test.ts:210 and 238, through gate verify (`--gate chain` selects the check alone)
def test_the_chain_check_runs_in_gate_verify(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    put(repo, f"{SPEC}/plan.md", "---\nstage: plan\nupstream:\n  - path: x.md\n---\n\n# Plan\n")
    commit(repo, "docs: broken chain metadata")
    expected = f"chain: {SPEC}/plan.md has an invalid upstream list: each entry is {{path, sha256}}"
    assert verify(repo, gate="chain") == [expected]
    assert expected in verify(repo)
    assert expected not in verify(repo, skip=["chain"])


def test_gate_selects_one_gates_checks_and_skip_leaves_them_out(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    put_verdict(repo, "N01-clarify", "clarified")
    review(repo, "N02-requirements", "requirements-analyst")
    assert verify(repo) == []
    put(repo, f"{SPEC}/sdd.md", "changed\n")
    assert verify(repo, gate="chain") == []
    assert verify(repo, skip=["spec-integrity"]) == []
    assert len(verify(repo)) == 1


# --- D-52: a later PR's or milestone's check fails where upstream's would run (owner, 2026-12-16) ----------------


# PR 7c replaced this case's D-52 stub with the check itself (test_gate_levels.py): a spec committed straight onto a
# three-level change's branch fails it
def test_a_three_level_plan_is_verified_by_the_branching_check(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    edit(repo, lambda p: p.update(branching="three-level"))
    assert "branching: this repository's origin is not on GitHub, so its PRs and reviews cannot be read" in verify(repo)
    github_origin(repo, "https://github.com/acme/shop.git")
    assert any(f.startswith("branching: ") and "the change branch takes only merges" in f for f in verify(repo))


# PR 8c replaced this case's D-52 stub with the check itself (test_post_merge.py): a plan merely renamed to a post-merge
# branch has no merge to stand on, so it fails on its anchor alone (carried D-56, fail closed)
def test_a_post_merge_plan_without_a_recorded_merge_fails_on_its_anchor(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    edit(repo, lambda p: p.update(branch="docs/CHG-0001-statements"))
    git(repo, "switch", "-q", "-c", "docs/CHG-0001-statements")
    assert verify(repo) == [
        "merged: cannot prove CHG-0001's merge: its index entry on harness-state records no merged change PR "
        "(merge_request records the change PR it merges)",
    ]


def test_a_plan_with_an_intent_fails_intent_accepted_until_intents_come(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    edit(repo, lambda p: p.update(intent={"path": "intents/INT-0001.md", "sha256": "0" * 64, "acceptanceRef": REF}))
    assert "intent-accepted: intents come in M13 (D-52)" in verify(repo)
    assert "intent-accepted: intents come in M13 (D-52)" not in verify(repo, gate="spec-integrity")


# regulated.test.ts:1603, its skip half: --skip-gate evidence-complete leaves only that gate out
def test_the_regulated_profile_fails_evidence_complete_without_an_evidence_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = regulated(tmp_path, monkeypatch)
    pack = f"{CHG}/evidence/evidence.json"
    assert verify(repo) == [f"evidence-complete: no evidence pack ({pack}): build it for the PR and commit it"]
    assert verify(repo, skip=["evidence-complete"]) == []


@pytest.mark.parametrize(
    ("gate", "agent", "where"),
    [
        ("characterisation-green", "characterisation-tester", "M11"),
        ("equivalence", "characterisation-tester", "M11"),
        ("delivery-valid", "delivery-engineer", "M10"),
    ],
)
def test_a_passing_attestation_whose_re_check_comes_later_fails(
    change: Callable[..., Path], gate: str, agent: str, where: str
) -> None:
    repo = drafted(change)

    def node(p: Any) -> None:
        p["nodes"].append(
            {
                "id": "N09-later",
                "kind": "agent",
                "agent": agent,
                "phase": "7",
                "inputs": [],
                "outputs": [],
                "dependsOn": ["N04-spec-freeze"],
                "gates": [gate],
                "status": "pending",
            }
        )

    edit(repo, node)
    put_verdict(repo, "N09-later", gate, reviewer={"kind": "tool", "id": agent}, reviewedCommit=head(repo))
    assert f"N09-later.{gate}: its re-check comes in {where} (D-52)" in verify(repo)


def test_verify_reads_the_plan_and_verdicts_it_is_given_not_another_changes(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    put(repo, ".harness/changes/CHG-0002/verdicts/broken.json", "{")
    assert verify(repo) == []
    assert json.loads(read(repo, PLAN))["changeId"] == "CHG-0001"


def add(repo: Path, node_id: str, agent: str | None, phase: str, gates: list[str], **extra: Any) -> None:
    """A node appended to the plan, after the freeze node; a human-gate node when `agent` is None."""
    kind = {"kind": "agent", "agent": agent} if agent else {"kind": "human-gate", "approvers": ["@sme"]}
    node = {"id": node_id, **kind, "phase": phase, "inputs": [], "outputs": [], "dependsOn": ["N04-spec-freeze"]}
    edit(repo, lambda p: p["nodes"].append({**node, "gates": gates, "status": "pending", **extra}))


def tool(agent: str) -> dict[str, Any]:
    return {"reviewer": {"kind": "tool", "id": agent}}


# gates-edges.test.ts:171
def test_security_and_validator_attestations_need_their_attached_reports(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N05-security", "security-reviewer", "6", ["security"])
    add(repo, "N06-validate", "validator", "6", ["validator"])
    put_verdict(repo, "N05-security", "security", **tool("security-reviewer"))
    put_verdict(repo, "N06-validate", "validator", **tool("validator"))
    failures = verify(repo)
    assert "N05-security.security: no scan report attached" in failures
    assert "N06-validate.validator: traceability.json is not attached" in failures
    # beyond upstream (critic review, PR 5a): a link is not an attached file
    (repo / CHG / "traceability.json").symlink_to(repo / f"{SPEC}/sdd.md")
    assert "N06-validate.validator: traceability.json is not attached" in verify(repo)
    (repo / CHG / "traceability.json").unlink()
    put(repo, f"{CHG}/evidence/scan-report/semgrep.json", "{}")
    put(repo, f"{CHG}/traceability.json", "{}\n")
    assert verify(repo) == []


# gates.test.ts:835 and 899, their gate verify halves (gate record's and plan complete's: test_gate_record.py)
def test_a_red_first_attestation_names_a_red_commit_of_this_change(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N06-tests", "backend-qa", "4", ["tests-red-first"])

    def red_first(commit: str) -> list[str]:
        put_verdict(repo, "N06-tests", "tests-red-first", **tool("backend-qa"), reviewedCommit=commit)
        return verify(repo, gate="tests-red-first")

    assert red_first("0" * 40) == ["N06-tests.tests-red-first: red commit 0000000 is not in this branch"]
    base = git(repo, "rev-parse", "develop")
    assert red_first(base) == [f"N06-tests.tests-red-first: red commit {base[:7]} is from develop, not this change"]
    put(repo, "api/src/test/StatementsTest.java", "class StatementsTest {}\n")
    commit(repo, "test(api): statements — red")
    red = head(repo)
    assert red_first(red) == ["N06-tests.tests-red-first: no test report attached"]
    passing = '<testsuite tests="2" failures="0"/>\n'
    put(repo, f"{CHG}/evidence/test-report/N06-tests.xml", passing)
    assert red_first(red) == ["N06-tests.tests-red-first: the attached report shows no failing test"]
    # any of the failure marks upstream reads (a TRX's outcome: stacks.test.ts:619); another node's report is not
    # this node's
    for failing in ('failures="2"', 'errors="1"', "<failure/>", "<failure>", 'outcome="Failed"'):
        put(repo, f"{CHG}/evidence/test-report/N06-tests.xml", f"<testsuite {failing}/>\n")
        assert red_first(red) == [], failing
    put(repo, f"{CHG}/evidence/test-report/N06-tests.xml", passing)
    put(repo, f"{CHG}/evidence/test-report/N06-testsuite.xml", '<testsuite failures="1"/>\n')
    assert red_first(red) == ["N06-tests.tests-red-first: the attached report shows no failing test"]


def test_a_docs_valid_attestation_fails_until_its_check_is_placed(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N08-docs", "okf-documenter", "8", ["docs-valid"])
    put_verdict(repo, "N08-docs", "docs-valid", **tool("okf-documenter"))
    assert verify(repo, gate="docs-valid") == [
        "N08-docs.docs-valid: its re-check, docs validate, is not placed in the build plan yet (D-52)"
    ]


def test_an_upgrade_build_node_fails_recipe_where_its_recipe_is_checked(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N07-upgrade", "upgrade-engineer", "5", ["critic-verdict"], status="complete")
    assert verify(repo, gate="recipe") == []  # no recipe run, not a Maven project
    expected = ["recipe: N07-upgrade's recipe re-check comes in M11 (D-52)"]
    put(repo, f"{CHG}/evidence/recipe/N07-upgrade/run.log", "ran\n")
    assert verify(repo, gate="recipe") == expected
    (repo / f"{CHG}/evidence/recipe/N07-upgrade/run.log").unlink()
    branch = plan(repo)["branch"]
    git(repo, "switch", "-q", "develop")
    put(repo, "pom.xml", "<project/>\n")
    commit(repo, "build: maven")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", "develop")
    assert verify(repo, gate="recipe") == expected


def test_the_dependency_scan_and_the_rules_register_fail_until_m11(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N02-deps", "dependency-analyst", "B2", [])
    put(repo, ".harness/re/rules/register.json", '{"rules": []}\n')
    failures = verify(repo)
    assert "dependencies: the dependency scan's freshness is checked from M11 (D-52)" in failures
    assert "rules: sme-confirmed rules are checked from M11 (D-52)" in failures
    assert verify(repo, skip=["citations", "sme-rule-confirmation"]) == []


@pytest.mark.parametrize(
    ("node_id", "agent", "gate", "what"),
    [
        ("N07-parallel-run", None, "parallel-run-approval", "the parallel-run approval"),
        ("N02-sme-plan", None, "sme-plan-approval", "the SME plan approval"),
        ("N06-citations", "validator", "citations", "the citation sample"),
    ],
)
def test_a_passing_verdict_whose_later_check_comes_in_m11_fails(
    change: Callable[..., Path], node_id: str, agent: str | None, gate: str, what: str
) -> None:
    repo = drafted(change)
    add(repo, node_id, agent, "7" if agent is None else "6", [gate])
    put_verdict(repo, node_id, gate, **(tool(agent) if agent else human("@sme", reviewedCommit=head(repo))))
    assert f"{node_id}.{gate}: {what} is checked from M11 (D-52)" in verify(repo, gate=gate)


# fail closed: governance that cannot be read is a failure, and the approvals that need it are not checked
def test_governance_that_cannot_be_read_fails_and_leaves_the_approvals_unchecked(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", **human("@eve", reviewedCommit=head(repo)))
    config = repo / ".harness/config.yaml"
    profile = next(line for line in config.read_text().splitlines() if line.startswith("profile: "))
    other = "profile: regulated" if "lite" in profile else "profile: lite"
    config.write_text(config.read_text().replace(profile, other))
    commit(repo, "chore: another profile on the change branch")
    failures = verify(repo)
    assert [f for f in failures if f.startswith("governance: ")], failures
    assert not [f for f in failures if f.startswith("N04-spec-freeze.")], failures


def test_a_symbolic_link_in_the_spec_folder_fails_spec_integrity(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    (repo / SPEC / "notes.md").symlink_to("requirements.md")
    assert verify(repo, gate="spec-integrity") == [
        f"spec-integrity: {SPEC}/notes.md is a symbolic link: the spec folder holds only regular files and folders"
    ]


def test_a_migrations_complete_cutover_fails_its_parallel_run_check_until_m11(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    add(repo, "N09-cutover", "characterisation-tester", "7", ["equivalence"], status="complete")
    put_verdict(repo, "N09-cutover", "equivalence", **tool("characterisation-tester"), reviewedCommit=head(repo))
    expected = "N09-cutover.equivalence: the parallel-run approval is checked from M11 (D-52)"
    assert expected not in verify(repo, gate="equivalence")  # not a migration
    edit(repo, lambda p: p.update(mode="migration"))
    assert expected in verify(repo, gate="equivalence")


ARCH = f"{SPEC}/design/architecture"


def designed(change: Callable[..., Path], source: str, manifest: dict[str, Any]) -> Path:
    """A complete phase 3 drawio-architect node whose diagram and exports were committed by an older harness, reviewed
    (gate-integrity's set-up: the node is marked complete by hand, as the older harness's plan complete did)."""
    repo = frozen(change)
    add(repo, "N05-design", "drawio-architect", "3", ["critic-verdict"], outputs=[f"{ARCH}/"])
    put(repo, f"{ARCH}/c.drawio", source)
    put(repo, f"{ARCH}/png/c.png", "png")
    put(repo, f"{ARCH}/pdf/c.pdf", "pdf")
    put(repo, f"{ARCH}/diagram-exports.json", json.dumps(manifest))
    commit(repo, "docs(design): exports by an older harness\n\nHarness-Node: N05-design")
    verdict(repo, "N05-design", "c-d", "drawio-architect")
    edit(repo, lambda p: next(n for n in p["nodes"] if n["id"] == "N05-design").update(status="complete"))
    return repo


def sha256_of(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# gate-integrity.test.ts:571
def test_a_complete_nodes_exports_without_recorded_settings_fail_under_its_gate(change: Callable[..., Path]) -> None:
    source = "<mxfile>c</mxfile>\n"
    repo = designed(change, source, {"exports": {"c.drawio": sha256_of(source)}})
    for failures in (verify(repo), verify(repo, gate="critic-verdict")):
        stale = [f for f in failures if f.startswith("N05-design: stale diagram exports")]
        assert len(stale) == 1 and f"{ARCH}/c.drawio: exported without recorded settings" in stale[0], failures
    assert not [f for f in verify(repo, gate="validator") if "stale diagram exports" in f]


# gate-integrity.test.ts:620
def test_a_complete_nodes_diagram_that_is_not_well_formed_names_the_node_the_file_the_line_and_the_way_back(
    change: Callable[..., Path],
) -> None:
    source = (
        '<mxfile><diagram><mxGraphModel><root><mxCell id="0"/>\n<mxCell id="1"parent="0"/></root></mxGraphModel>'
        "</diagram></mxfile>\n"
    )
    settings = {"border": 20, "scale": 2, "pdf": "crop"}
    repo = designed(
        change,
        source,
        {"settings": settings, "exports": {"c.drawio": sha256_of(source)}, "exportedWith": {"c.drawio": settings}},
    )
    stale = [f for f in verify(repo, gate="critic-verdict") if f.startswith("N05-design: stale diagram exports")]
    assert len(stale) == 1, stale
    assert re.search(
        rf"{re.escape(ARCH)}/c\.drawio: not well-formed XML at line 2, column \d+: attributes id and parent are not "
        r"separated by whitespace: correct it there \(or save it again in draw\.io and check the diagram is whole\), "
        r"export it again, and when its node is complete record its review again",
        stale[0],
    ), stale[0]


# gate-integrity.test.ts:473 (the function's half; the command's exit code 2 is PR 8's)
def test_a_gate_name_that_is_no_gate_and_no_check_is_refused_listing_them(change: Callable[..., Path]) -> None:
    from sdlc_state.errors import UsageError
    from sdlc_state.gate_verify import pending_gate_notes

    repo = frozen(change)
    for g in ("validator-verdict", "critic", "evidence"):
        refused = f"^gate {g} is no gate: one of "
        with pytest.raises(UsageError, match=refused) as err:
            verify(repo, gate=g)
        for name in ("critic-verdict", "validator", "spec-integrity", "chain", "recipe"):
            assert name in str(err.value)
        with pytest.raises(UsageError, match=refused):
            pending_gate_notes(repo, None, g, catalogue=CATALOGUE)
    assert verify(repo, gate="chain") == []
