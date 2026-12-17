"""evidence-complete: a regulated change's committed evidence pack is valid for this change, profile and enforcement,
attached to its PR, with its tddCommits, approvals and verdicts proven from the repository (carried REQ-GOV-003, SDD 10
§1-2, SDD 01 §4).

Ported from sdlc-harness `21adf8c` `packages/cli/test/regulated.test.ts` 505, 546 and 879, through gate verify
(`--gate evidence-complete`). Regulated evidence build ships the audit log first (M13), so the pack here is built in the
lite profile and given its regulated fields, as upstream's builds it.

Departures (D-52): each auditRef is proven to be the change's last shipped record, against the shipped audit log and
the audit store, which come in M13, so a pack whose refs are well formed fails naming M13 (upstream's "auditRef
unknown" case, a ref the local log does not hold, waits with them). The hints name no command (D-51).
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import git, put, read
from test_evidence_build import EVIDENCE, built
from test_gate_verify import verify
from test_plan_complete import put_verdict
from test_plan_extend import frozen  # noqa: F401 (a fixture)
from test_tdd_commits import CHG, JAVA, QA, attach, commit_all, junit, red_first
from test_tdd_commits import extended as extended

REF = "https://github.com/o/repo/pull/7#pullrequestreview-101"
AUDIT_REF = f"sqs/run-java-1.jsonl#3:{'a' * 64}"
AUDIT_LATER = (
    "auditRefs: each ref is proven against the shipped audit log and the audit store, which come in M13 (D-52)"
)


def profile(repo: Path, name: str) -> None:
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", re.sub(r"(?m)^profile: \S+$", f"profile: {name}", text))


@pytest.fixture
def built_change(extended: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> Path:
    """Upstream's `builtChange`: a regulated change with a red run under the QA node, the green run under the build
    node and a human approval of the freeze; then its evidence pack for PR 7, committed."""
    monkeypatch.setenv("GITHUB_ACTOR", "dev")  # the regulated profile takes the requester from GITHUB_ACTOR only
    repo = extended(profile="regulated")
    put(repo, "service/NicknameTest.java", "// red\n")
    red = commit_all(repo, f"test(api): red\n\nHarness-Node: {QA}")
    put(repo, "r/red.xml", junit([("REQ_ACC_010_AC1_a", False)]))
    attach(repo, QA, "r/red.xml")
    red_first(repo, QA, red)
    put(repo, "service/Nickname.java", "class Nickname {}\n")
    commit_all(repo, f"feat(api): nickname\n\nHarness-Node: {JAVA}")
    put(repo, "r/green.xml", junit([("REQ_ACC_010_AC1_a", True)]))
    attach(repo, JAVA, "r/green.xml")
    human = {"kind": "human", "id": "@tl", "reference": REF}
    put_verdict(repo, "N04-spec-freeze", "spec-freeze-approval", reviewer=human)
    commit_all(repo, "chore: reports and the approval")
    # the regulated build waits for the audit store (M13): built in lite (uncommitted), then given what the regulated
    # build adds
    profile(repo, "lite")
    built(repo, pr=7)
    git(repo, "checkout", "-q", "--", ".harness/config.yaml")
    e = json.loads(read(repo, EVIDENCE))
    put(repo, EVIDENCE, f"{json.dumps({**e, 'profile': 'regulated', 'auditRefs': [AUDIT_REF]}, indent=2)}\n")
    commit_all(repo, "chore(harness): evidence")
    return repo


def failures(repo: Path) -> list[str]:
    return [f for f in verify(repo, gate="evidence-complete") if f.startswith("evidence-complete")]


# regulated.test.ts:505 (and 472's last line: a good pack fails only on what comes later)
def test_fails_evidence_complete_for_each_missing_or_inconsistent_section_naming_it(built_change: Path) -> None:
    repo = built_change
    assert failures(repo) == [f"evidence-complete: {AUDIT_LATER}"]
    good = json.loads(read(repo, EVIDENCE))
    assert len(good["tddCommits"]) == 1
    cases: list[tuple[str, Callable[[Any], object], str]] = [
        ("auditRefs", lambda e: e.pop("auditRefs"), r"no auditRefs"),
        ("auditRefs empty", lambda e: e.update(auditRefs=[]), r"no auditRefs"),
        ("auditRef malformed", lambda e: e.update(auditRefs=["../x.jsonl#1:00"]), r"auditRefs: .* is not <chain>"),
        ("tddCommits", lambda e: e.pop("tddCommits"), r"no tddCommits"),
        ("tddCommits empty", lambda e: e.update(tddCommits=[]), r"no tddCommits"),
        ("red passes", lambda e: e["tddCommits"][0]["red"].update(failed=0), r"red commit .* has no failing test"),
        ("green fails", lambda e: e["tddCommits"][0]["green"].update(failed=1), r"green commit .* does not pass"),
        ("approvals", lambda e: e.update(approvals=[]), r"approval"),
        ("approval unbacked", lambda e: e["approvals"][0].update(by="@po"), r"no recorded human verdict"),
        (
            "verdict missing",
            lambda e: e["verdicts"].append(f"{CHG}/verdicts/N99.critic-verdict.json"),
            r"N99\.critic-verdict\.json",
        ),
        ("profile", lambda e: e.update(profile="lite"), r"profile"),
        ("change", lambda e: e.update(changeId="CHG-0002"), r"CHG-0002"),
        ("pr", lambda e: e["pr"].pop("number"), r"PR number"),
    ]
    for label, change, message in cases:
        e = copy.deepcopy(good)
        change(e)
        put(repo, EVIDENCE, f"{json.dumps(e, indent=2)}\n")
        found = failures(repo)
        assert any(re.search(message, f) for f in found), (label, found)
    put(repo, EVIDENCE, "not json")
    assert any(re.search(r"not valid JSON|not a valid evidence pack", f) for f in failures(repo))
    git(repo, "rm", "-q", "-f", EVIDENCE)
    assert failures(repo) == [f"evidence-complete: no evidence pack ({EVIDENCE}): build it for the PR and commit it"]


# regulated.test.ts:879, its tddCommits half (the audit record's hash waits for the shipped log, M13)
def test_recomputes_tdd_commits_from_the_attached_reports(built_change: Path) -> None:
    repo = built_change
    e = json.loads(read(repo, EVIDENCE))
    e["tddCommits"][0]["red"]["failed"] = 5
    put(repo, EVIDENCE, f"{json.dumps(e, indent=2)}\n")
    assert (
        "evidence-complete: tddCommits do not match the attached test reports and verdicts: rebuild the evidence"
    ) in failures(repo)


# regulated.test.ts:549
def test_is_part_of_every_gate_verify_in_the_regulated_profile_and_not_required_in_lite(
    extended: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert failures(extended()) == []
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    repo = extended(profile="regulated")
    assert f"evidence-complete: no evidence pack ({EVIDENCE}): build it for the PR and commit it" in verify(repo)
