"""gate record: agent reviews and tool attestations (carried SDD 02 §5, D-27; REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/test/gates.test.ts`, `gates-review.test.ts`, `gate-integrity.test.ts`,
`gates-edges.test.ts`, `gates-diffhash.test.ts` and `re-review-3.test.ts`, each case citing its upstream line. The
hook's records are written by the tests (`gate_hooks`). Not here, each with where it goes:

- the halves that run `gate verify` (gates.test.ts:602, gates-diffhash.test.ts:103 and 138 to 200,
  gates-review.test.ts:164, 181, 212, 229, gate-integrity.test.ts:186, 338, 488, gates-edges.test.ts:149, 216): gate
  verify's modules (PR 5a; 602's here);
- a passing attestation's record-time re-check of characterisation-green and equivalence (M11) and delivery-valid
  (M10): here it is refused naming where it comes;
- the clarified re-check's gate verify halves (gates.test.ts:620; gates-edges.test.ts:268's first half):
  `test_gate_verify.py`;
- `--file` (`verdictFile`; gate-integrity.test.ts:275 and 506's second half): the `sdlc gate record` command (PR 8);
- the message naming `harness evidence attach` (gate-integrity.test.ts:211): evidence attach is a library function,
  not an `sdlc` command (D-51), so the unknown-key refusal does not name it;
- the ULID (gates-edges.test.ts:69): ported with the squad session (test_sessions.py);
- freeze, plan complete and plan extend halves (gates.test.ts:434 to 600, 664 to 835, 936's set-up): their own
  ports; here the nodes are added to the plan by hand.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import (
    AUTHOR,
    CATALOGUE,
    CHG,
    SQS_A,
    agent_node,
    drafted,
    plan,
    record,
    replan,
    review,
    tool,
    verdict,
)
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_record import RecordOptions, gate_record
from sdlc_state.gate_verify import gate_verify
from sdlc_state.plan_complete import complete
from sdlc_state.verdict_shape import verdict_shape

SQS = r"SQS-default-[0-9A-HJKMNP-TV-Z]{26}"
VALIDATE = agent_node("N06-validate", "validator", "6", ["validator"], dependsOn=["N04-spec-freeze"])
FAILING = {
    "verdict": "fail",
    "reviewer": {"kind": "tool", "id": "validator"},
    "findings": [{"id": "F-1", "severity": "major", "message": "REQ-X-001 AC-2 has no test"}],
}


@pytest.fixture(autouse=True)
def no_session(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)
    yield


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return drafted(tmp_path)


def spec_review(**over: object) -> dict[str, object]:
    return review(authors=[{**AUTHOR, "agent": "spec-author"}], **over)


# gates.test.ts:160
def test_refuses_a_summary_over_the_limit_with_its_length_and_points_the_detail_to_findings(repo: Path) -> None:
    with pytest.raises(UsageError, match=r"the summary is 1001 characters; the limit is 1000") as long:
        record(repo, "N03-spec", "critic-verdict", spec_review(summary="x" * 1001))
    assert "put the detail in findings" in str(long.value)
    assert not (repo / f"{CHG}/verdicts/N03-spec.critic-verdict.json").exists()
    record(repo, "N03-spec", "critic-verdict", spec_review(summary="x" * 1000))
    # the schema counts characters (code points), so 1000 of them outside the basic plane fit too
    record(repo, "N03-spec", "critic-verdict", spec_review(summary="😀" * 1000))
    assert verdict(repo, "N03-spec")["summary"] == "😀" * 1000


# gates.test.ts:191
def test_records_a_tool_attestation_with_a_minted_squad_session_it_reuses(repo: Path) -> None:
    r = record(repo, "N01-clarify", "clarified", tool("orchestrator"))
    v = verdict(repo, "N01-clarify", "clarified")
    assert r.path == f"{CHG}/verdicts/N01-clarify.clarified.json"
    assert r.verdict == v
    assert {k: v[k] for k in ("changeId", "node", "gate", "verdict")} == {
        "changeId": "CHG-0001",
        "node": "N01-clarify",
        "gate": "clarified",
        "verdict": "pass",
    }
    assert v["reviewer"]["modelAlias"] == "harness/orchestrator"
    assert v["reviewer"]["session"]["agentRunId"].startswith("attest-")
    sqs = v["reviewer"]["session"]["squadSessionId"]
    assert re.fullmatch(SQS, sqs)
    assert read(repo, ".harness/tmp/sessions/current").strip() == sqs
    record(repo, "N01-clarify", "clarified", tool("orchestrator"))
    assert verdict(repo, "N01-clarify", "clarified")["reviewer"]["session"]["squadSessionId"] == sqs
    assert read(repo, f"{CHG}/verdicts/N01-clarify.clarified.json").endswith("}\n")


# gates.test.ts:223 (M05g smoke)
def test_a_passing_clarified_needs_clarifications_md_to_pass_its_re_check_when_it_is_recorded(repo: Path) -> None:
    attest = tool("orchestrator")
    file = f"{CHG}/clarifications.md"
    (repo / file).unlink()
    with pytest.raises(RefusedError, match=r"clarifications\.md is missing"):
        record(repo, "N01-clarify", "clarified", attest)
    put(repo, file, "# Clarifications\n\nNo questions.\n")
    with pytest.raises(RefusedError, match="has no questions"):
        record(repo, "N01-clarify", "clarified", attest)
    put(repo, file, "# Clarifications\n\n## Q1. Where?\n\n**Answer:**\n")
    with pytest.raises(RefusedError, match="Q1 is neither answered nor waived"):
        record(repo, "N01-clarify", "clarified", attest)
    assert not (repo / f"{CHG}/verdicts/N01-clarify.clarified.json").exists()
    put(repo, file, "# Clarifications\n\n## Q1. Where?\n\n**Answer:** At the end.\n")
    record(repo, "N01-clarify", "clarified", attest)


# gates.test.ts:246
def test_uses_harness_squad_session_id_when_it_is_set(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", SQS_A)
    record(repo, "N02-requirements", "critic-verdict", review())
    assert verdict(repo, "N02-requirements")["reviewer"]["session"] == {
        "squadSessionId": SQS_A,
        "changeId": "CHG-0001",
        "agent": "critic",
        "agentRunId": "c1",
    }


# gates.test.ts:261
def test_refuses_a_gate_the_node_does_not_have_and_a_recorder_that_does_not_produce_it(repo: Path) -> None:
    with pytest.raises(RefusedError, match="N01-clarify has no gate critic-verdict"):
        record(repo, "N01-clarify", "critic-verdict", review())
    analyst = {"kind": "agent", "id": "requirements-analyst", "session": {"agentRunId": "x"}}
    with pytest.raises(RefusedError, match="requirements-analyst may not record critic-verdict"):
        record(repo, "N02-requirements", "critic-verdict", review(reviewer=analyst))


# gates.test.ts:282
def test_a_verdict_without_reviewer_id_is_told_to_name_it(repo: Path) -> None:
    with pytest.raises(UsageError, match=r"reviewer\.id is missing"):
        record(repo, "N01-clarify", "clarified", {"verdict": "pass", "reviewer": {"kind": "tool"}, "findings": []})
    with pytest.raises(UsageError, match=r"the verdict needs reviewer\.id: the recording agent's id"):
        record(repo, "N01-clarify", "clarified", tool(""))


# gates.test.ts:293
def test_a_review_needs_the_reviewers_agent_run_and_the_authors(repo: Path) -> None:
    with pytest.raises(UsageError, match="a review needs the authors' agent sessions"):
        record(repo, "N02-requirements", "critic-verdict", {k: v for k, v in review().items() if k != "authors"})
    with pytest.raises(UsageError, match="no record of the calling agent run"):
        record(repo, "N02-requirements", "critic-verdict", review(reviewer={"kind": "agent", "id": "critic"}))


# gates.test.ts:405, gate-integrity.test.ts:506 (the verdict's halves)
def test_rejects_unreadable_or_schema_invalid_input(repo: Path) -> None:
    with pytest.raises(UsageError, match="the verdict is not JSON"):
        record(repo, "N01-clarify", "clarified", "{ nope")
    with pytest.raises(UsageError, match=r"the verdict is not a JSON object:\n- Top level"):
        record(repo, "N01-clarify", "clarified", "[1]")
    with pytest.raises(UsageError, match=r'verdict "maybe" is not one of pass, changes-required, fail'):
        record(repo, "N01-clarify", "clarified", tool("orchestrator", verdict="maybe"))
    with pytest.raises(UsageError, match=r"\(1 problem\); .*\n  - reviewer Input should be a valid dictionary"):
        record(repo, "N01-clarify", "clarified", tool("orchestrator", reviewer="orchestrator"))
    with pytest.raises(UsageError, match=r'reviewer\.kind "bot" is not agent or tool'):
        record(repo, "N01-clarify", "clarified", tool("orchestrator", reviewer={"kind": "bot", "id": "orchestrator"}))


# gates.test.ts:602 (gate record's half, and gate verify's: the passing review verifies before and after the refusals)
@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({**AUTHOR, "agent": "critic", "agentRunId": "zz"}, "reviewer critic is also an author"),
        ({**AUTHOR, "agentRunId": "c1"}, "agent run c1 is also an author's"),
        ({**AUTHOR, "changeId": "CHG-0002"}, "author from CHG-0002"),
    ],
)
def test_a_review_whose_reviewer_is_an_author_or_from_another_change_is_refused(
    repo: Path, bad: dict[str, str], message: str
) -> None:
    record(repo, "N02-requirements", "critic-verdict", review())
    passed = read(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json")
    assert gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="critic-verdict") == []
    with pytest.raises(RefusedError, match=message):
        record(repo, "N02-requirements", "critic-verdict", review(authors=[bad]))
    # the refused review was never written: the passing one still stands
    assert read(repo, f"{CHG}/verdicts/N02-requirements.critic-verdict.json") == passed
    assert gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="critic-verdict") == []


# gates.test.ts:936 (gate record's half; the nodes are added by hand, as plan extend would)
def test_tests_red_first_is_the_node_agents_own_attestation_a_review_does_not_count(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(agent_node("N07-web-tests", "web-qa", "4", ["tests-red-first"])))
    backend = {"kind": "agent", "id": "backend-qa", "session": {"agentRunId": "b1"}}
    red = review(
        reviewer=backend,
        authors=[{**AUTHOR, "agent": "web-qa", "agentRunId": "w1"}],
        reviewedCommit=git(repo, "rev-parse", "HEAD"),
    )
    with pytest.raises(RefusedError, match="tests-red-first on N07-web-tests is web-qa's attestation"):
        record(repo, "N07-web-tests", "tests-red-first", red)


# gates-review.test.ts:131
def test_refuses_a_critic_verdict_or_any_gate_on_another_agents_node_recorded_as_kind_tool(repo: Path) -> None:
    with pytest.raises(RefusedError, match="critic-verdict is always a review"):
        record(repo, "N02-requirements", "critic-verdict", tool("critic"))

    def edit(p: dict[str, list[dict[str, object]]]) -> None:
        p["nodes"].append(VALIDATE)
        gates = p["nodes"][2]["gates"]
        assert isinstance(gates, list)
        gates.append("validator")

    replan(repo, edit)
    with pytest.raises(RefusedError, match="an attestation is recorded on the agent's own node"):
        record(repo, "N03-spec", "validator", tool("validator"))


# gates-review.test.ts:242
def test_only_the_second_of_two_authors_colliding_with_the_reviewer_is_still_caught(repo: Path) -> None:
    authors = [AUTHOR, {**AUTHOR, "agent": "spec-author", "agentRunId": "c1"}]
    with pytest.raises(RefusedError, match="agent run c1 is also an author's"):
        record(repo, "N02-requirements", "critic-verdict", review(authors=authors))


# gate-integrity.test.ts:211
def test_a_tool_verdict_records_head_and_an_unknown_key_is_refused_by_name(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(VALIDATE))
    record(repo, "N06-validate", "validator", FAILING)
    v = verdict(repo, "N06-validate", "validator")
    assert v["reviewedCommit"] == git(repo, "rev-parse", "HEAD")
    assert "authors" not in v  # an attestation has no authors (carried SDD 02 §5)
    attached = {**FAILING, "attachments": [f"{CHG}/traceability.json"]}
    with pytest.raises(UsageError, match="attachments is not a verdict field") as extra:
        record(repo, "N06-validate", "validator", attached)
    assert "allowed: verdict, reviewer, authors, reviewedCommit, summary, findings" in str(extra.value)


# gate-integrity.test.ts:249
def test_a_refused_verdict_names_every_problem_at_once_with_the_allowed_values(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(VALIDATE))
    bad = {
        "verdict": "passed",
        "reviewer": {"kind": "tool", "name": "validator"},
        "findings": [{"id": "F-1", "severity": "high", "message": "m", "file": "a.ts"}],
    }
    with pytest.raises(UsageError) as refused:
        record(repo, "N06-validate", "validator", bad)
    out = str(refused.value)
    assert "the verdict is not valid (5 problems); fix them all, then record it again:" in out
    for line in [
        "reviewer.id is missing",
        "reviewer.name is not allowed (allowed: kind, id, session, modelAlias, model, reference)",
        'verdict "passed" is not one of pass, changes-required, fail',
        'findings[0].severity "high" is not one of blocker, major, minor, info',
        "findings[0].file is not allowed (allowed: id, severity, message, requirement, location, suggestion)",
    ]:
        assert f"  - {line}\n" in out
    assert out.endswith(verdict_shape())
    assert not (repo / f"{CHG}/verdicts/N06-validate.validator.json").exists()


# gates-edges.test.ts:75
def test_a_persons_verdict_must_use_human_and_a_session_given_for_an_attestation_is_kept(repo: Path) -> None:
    with pytest.raises(UsageError, match=r'reviewer\.kind "human" is not agent or tool \(a person\'s approval'):
        record(repo, "N01-clarify", "clarified", tool("orchestrator", reviewer={"kind": "human", "id": "@po"}))
    given = {"kind": "tool", "id": "orchestrator", "session": {"squadSessionId": SQS_A, "agentRunId": "o1"}}
    record(repo, "N01-clarify", "clarified", tool("orchestrator", reviewer=given))
    assert verdict(repo, "N01-clarify", "clarified")["reviewer"]["session"] == {
        "squadSessionId": SQS_A,
        "changeId": "CHG-0001",
        "agent": "orchestrator",
        "agentRunId": "o1",
    }


# gates-edges.test.ts:105
def test_an_unknown_node_is_invalid_usage(repo: Path) -> None:
    with pytest.raises(UsageError, match="no node N99-x in CHG-0001"):
        record(repo, "N99-x", "clarified", tool("orchestrator"))


# gates-diffhash.test.ts:103 (gate record's half)
def test_records_a_sha256_for_a_review_never_the_one_given(repo: Path) -> None:
    record(repo, "N03-spec", "critic-verdict", spec_review(diffHash="0" * 64))
    v = verdict(repo, "N03-spec")
    assert len(v["diffHash"]) == 64
    assert v["diffHash"] != "0" * 64


# gates-diffhash.test.ts:111
def test_an_attestation_carries_no_diff_hash(repo: Path) -> None:
    record(repo, "N01-clarify", "clarified", tool("orchestrator"))
    assert "diffHash" not in verdict(repo, "N01-clarify", "clarified")


# gates-diffhash.test.ts:225
def test_refuses_a_review_it_cannot_hash_saying_how_to_fix_it(repo: Path) -> None:
    git(repo, "branch", "-q", "-D", "develop")
    with pytest.raises(
        RefusedError, match="cannot hash the reviewed diff: the base branch develop is not here; fetch it"
    ):
        record(repo, "N03-spec", "critic-verdict", spec_review())


# New (PR 4): a reviewed commit with no history in common with the base branch cannot be hashed.
def test_refuses_a_review_of_a_commit_with_no_common_history(repo: Path) -> None:
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    orphan = git(repo, *IDENTITY, "commit-tree", tree, "-m", "orphan")
    with pytest.raises(RefusedError, match=f"cannot hash the reviewed diff: {orphan[:12]} and develop have no common"):
        record(repo, "N03-spec", "critic-verdict", spec_review(reviewedCommit=orphan))


# re-review-3.test.ts:107
def test_refuses_a_citations_reviewed_commit_that_is_not_head_or_behind_it(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(agent_node("N06-rules", "rules-extractor", "B3", ["citations"])))
    validator = {"kind": "agent", "id": "validator", "session": {"agentRunId": "run-v"}}
    authors = [{**AUTHOR, "agent": "rules-extractor", "agentRunId": "run-r"}]
    off = "0123456789abcdef0123456789abcdef01234567"
    with pytest.raises(RefusedError) as refused:
        record(repo, "N06-rules", "citations", review(reviewer=validator, authors=authors, reviewedCommit=off))
    assert str(refused.value) == (
        "the citations verdict's reviewed commit 0123456 is not HEAD or behind it: the sample is drawn from it"
    )
    head = git(repo, "rev-parse", "HEAD")
    record(repo, "N06-rules", "citations", review(reviewer=validator, authors=authors, reviewedCommit=head))
    assert verdict(repo, "N06-rules", "citations")["reviewedCommit"] == head


# New (PR 4): a passing attestation whose record-time re-check is not ported yet is refused, naming where it comes
# (characterisation-green and equivalence: M11; delivery-valid: M10); a failing one is recorded. tests-red-first's
# re-check came with M04 PR 5b (gates.test.ts:835, below).
@pytest.mark.parametrize(
    ("agent", "gate", "where"),
    [
        ("characterisation-tester", "characterisation-green", "M11"),
        ("characterisation-tester", "equivalence", "M11"),
        ("release-manager", "delivery-valid", "M10"),
    ],
)
def test_a_passing_attestation_whose_re_check_is_not_ported_is_refused(
    repo: Path, agent: str, gate: str, where: str
) -> None:
    replan(repo, lambda p: p["nodes"].append(agent_node("N07-x", agent, "4", [gate])))
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RefusedError, match=f"a passing {gate} is re-checked before it is recorded, .* {where}"):
        record(repo, "N07-x", gate, tool(agent, reviewedCommit=head))
    assert not (repo / f"{CHG}/verdicts/N07-x.{gate}.json").exists()
    failing = {**tool(agent, reviewedCommit=head), "verdict": "fail"}
    record(repo, "N07-x", gate, failing)
    assert verdict(repo, "N07-x", gate)["verdict"] == "fail"


# gate-integrity.test.ts:211 (tests-red-first: an attestation names its red commit itself, never HEAD; a passing one
# without it is refused)
def test_tests_red_first_is_never_given_head(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(agent_node("N07-x", "backend-qa", "4", ["tests-red-first"])))
    with pytest.raises(RefusedError, match=r"no red commit \(reviewedCommit\)"):
        record(repo, "N07-x", "tests-red-first", tool("backend-qa"))
    record(repo, "N07-x", "tests-red-first", {**tool("backend-qa"), "verdict": "fail"})
    assert "reviewedCommit" not in verdict(repo, "N07-x", "tests-red-first")


RED = '<testsuite tests="2" failures="2"><testcase name="a"><failure/></testcase></testsuite>\n'
GREEN = '<testsuite tests="2" failures="0"/>\n'


def verify_gate(repo: Path, gate: str) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate=gate)


# gates.test.ts:835 (gate record re-checks a passing tests-red-first, as it does clarified: its red commit and a
# failing attached report; gate verify catches a report changed after the record; plan complete refuses a node whose
# attestation no longer holds). The node is added by hand and set running (its claim is plan claim's).
def test_re_checks_tests_red_first_at_record_verify_and_complete(repo: Path) -> None:
    replan(repo, lambda p: p["nodes"].append(agent_node("N07-x", "backend-qa", "4", ["tests-red-first"])))
    put(repo, "api/src/test/StatementsTest.java", "class StatementsTest {}\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "test(api): statements — red")
    red = git(repo, "rev-parse", "HEAD")
    attest = tool("backend-qa", reviewedCommit=red)
    with pytest.raises(RefusedError, match="no test report attached"):
        record(repo, "N07-x", "tests-red-first", attest)
    report = f"{CHG}/evidence/test-report/N07-x.xml"
    put(repo, report, GREEN)
    with pytest.raises(RefusedError, match="report shows no failing test"):
        record(repo, "N07-x", "tests-red-first", attest)
    put(repo, report, RED)
    with pytest.raises(RefusedError, match="no red commit"):
        record(repo, "N07-x", "tests-red-first", tool("backend-qa"))
    record(repo, "N07-x", "tests-red-first", attest)
    assert verify_gate(repo, "tests-red-first") == []
    with pytest.raises(RefusedError, match=r"red commit 0{7} is not in this branch"):
        record(repo, "N07-x", "tests-red-first", tool("backend-qa", reviewedCommit="0" * 40))
    # gate verify still catches a report changed after the record
    put(repo, report, GREEN)
    assert verify_gate(repo, "tests-red-first") == ["N07-x.tests-red-first: the attached report shows no failing test"]
    # ...and plan complete refuses a node whose attestation no longer holds
    put(repo, report, RED)
    record(repo, "N07-x", "tests-red-first", attest)
    replan(repo, lambda p: p["nodes"][-1].update(status="running"))
    (repo / report).unlink()
    with pytest.raises(RefusedError, match=r"^N07-x cannot complete: tests-red-first: no test report attached$"):
        complete(repo, "N07-x", catalogue=CATALOGUE)


# gates.test.ts:899 (gate verify re-checks a tests-red-first verdict written straight to its file; security is not
# re-checked at record: its profile thresholds are gate verify's)
def test_verify_re_checks_a_written_red_first_verdict_and_security_is_not_re_checked_at_record(repo: Path) -> None:
    def nodes(p: Any) -> None:
        p["nodes"].append(agent_node("N07-x", "backend-qa", "4", ["tests-red-first"]))
        p["nodes"].append(agent_node("N08-sec", "security-reviewer", "6", ["security"]))

    replan(repo, nodes)
    written = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": "N07-x",
        "gate": "tests-red-first",
        "verdict": "pass",
        "reviewer": {"kind": "tool", "id": "backend-qa"},
        "createdAt": "2026-10-24T12:00:00Z",
        "findings": [],
    }
    put(repo, f"{CHG}/verdicts/N07-x.tests-red-first.json", json.dumps(written))
    assert "N07-x.tests-red-first: no red commit (reviewedCommit)" in verify_gate(repo, "tests-red-first")
    record(repo, "N08-sec", "security", tool("security-reviewer"))
    assert "N08-sec.security: no scan report attached" in verify_gate(repo, "security")


# New (PR 4): a three-level plan's verdicts are recorded on node and phase PRs (D-48), which come with PR 7c.
def test_a_three_level_plan_is_refused_until_its_branching_is_ported(repo: Path) -> None:
    replan(repo, lambda p: p.update(branching="three-level"))
    with pytest.raises(RefusedError, match=r"three-level change: .* \(PR 7c\)"):
        record(repo, "N01-clarify", "clarified", tool("orchestrator"))


# New (PR 4; CLAUDE.md rules 19, 21): the verdict is never written through a committed link.
def test_a_verdict_is_never_written_through_a_link(repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, repo / f"{CHG}/verdicts")
    with pytest.raises(RefusedError, match=r"verdicts is a symbolic link; gate record writes only regular files"):
        record(repo, "N01-clarify", "clarified", tool("orchestrator"))
    assert list(outside.iterdir()) == []


# New (PR 4): the change can be named, as --change names it.
def test_records_for_the_change_named(repo: Path) -> None:
    git(repo, "switch", "-q", "develop")
    git(repo, "switch", "-q", "-c", "elsewhere")
    git(repo, "merge", "-q", "feature/CHG-0001-x")
    text = json.dumps(tool("orchestrator"))
    r = gate_record(
        repo, "CHG-0001", RecordOptions("N01-clarify", "clarified", text), catalogue=CATALOGUE, github=FakeGitHub()
    )
    assert r.verdict["node"] == "N01-clarify"
    assert plan(repo)["changeId"] == "CHG-0001"
