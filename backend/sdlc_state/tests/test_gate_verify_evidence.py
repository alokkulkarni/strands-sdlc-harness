"""The attestations read their attached evidence: tests-red-first a failing test report, security its scan reports
(carried SDD 02 §5, SDD 10 §1 "stricter security thresholds"; REQ-AGT-007, REQ-GOV-001; carried DEV-195, DEV-207).

Ported from sdlc-harness `21adf8c`: `packages/cli/test/evidence-replaces.test.ts` 262, 374 and 428 (their gate halves,
on `attestationProblems`, here `attestation_problems`) and `regulated.test.ts` 581 and 1130 (through gate verify; the
verdict is written to its file, as gate record writes it, since a tool verdict's record adds nothing verify reads).
gates.test.ts 835 and 899 and gate-integrity.test.ts 211 are `test_gate_record.py`'s; gates-edges.test.ts 170 is
`test_gate_verify.py`'s.

Not here: an image's Trivy JSON report and the delivery report's images (D-57 (14), M10). Until then a plan with a
delivery node fails security where upstream matches its images to scans, naming M10 (D-52).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import git, put
from sdlc_state.attestation import attestation_problems
from sdlc_state.plan_dag import active_plan
from test_evidence_attach import CHG, GREEN, NODE, RED, attach, commit, index, report
from test_gate_verify import add, regulated, tool, verify
from test_plan_claim import CATALOGUE, edit
from test_plan_complete import put_verdict

pytestmark = pytest.mark.usefixtures("no_actor")


def problems(repo: Path, v: dict[str, Any], profile: str | None = None) -> list[str]:
    return attestation_problems(active_plan(repo, None), v, catalogue=CATALOGUE, profile=profile)


def red_commit(repo: Path) -> str:
    put(repo, "src/a.test.ts", "test\n")
    commit(repo, "test: red")
    return git(repo, "rev-parse", "HEAD")


# evidence-replaces.test.ts:262
def test_tests_red_first_judges_the_replacing_report_not_the_replaced_one(change: Callable[..., Path]) -> None:
    repo = change()
    red = red_commit(repo)
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    v = {"node": NODE, "gate": "tests-red-first", "reviewedCommit": red}
    assert problems(repo, v) == []
    put(repo, "r2.xml", GREEN)
    report(repo, "r2.xml", replaces=f"{NODE}.report.xml")
    assert problems(repo, v) == [f"{NODE}.tests-red-first: the attached report shows no failing test"]


# evidence-replaces.test.ts:374
def test_the_security_gate_reads_the_scan_reports_through_the_index_refusing_one_it_cannot_read(
    change: Callable[..., Path],
) -> None:
    repo = change()
    sarif = json.dumps({"version": "2.1.0", "runs": []})
    put(repo, "scan.sarif", sarif)
    put(repo, "scan2.sarif", sarif.replace("[]", '[{"results":[]}]'))
    attach(repo, "scan.sarif", kind="scan-report", node=NODE)
    v = {"node": NODE, "gate": "security", "verdict": "pass"}
    assert problems(repo, v) == []
    attach(repo, "scan2.sarif", kind="scan-report", node=NODE, replaces=f"{NODE}.scan.sarif")
    assert problems(repo, v) == []
    put(repo, f"{CHG}/evidence/attachments.json", "not json")
    assert problems(repo, v)[0].startswith(f"{NODE}.security: ")
    assert "not a valid attachment list" in problems(repo, v)[0]


# evidence-replaces.test.ts:428, its gate half (the attach half is test_evidence_attach.py's)
def test_a_report_under_the_same_name_replaces_the_earlier_one_and_the_gate_reads_the_newest(
    change: Callable[..., Path],
) -> None:
    repo = change()
    red = red_commit(repo)
    put(repo, "report.xml", RED)
    report(repo, "report.xml")
    put(repo, "report.xml", GREEN)
    report(repo, "report.xml", replaces=f"{NODE}.report.xml")
    assert [e["path"] for e in index(repo)][-1] == f"{CHG}/evidence/test-report/{NODE}.report.xml"
    v = {"node": NODE, "gate": "tests-red-first", "reviewedCommit": red}
    assert problems(repo, v) == [f"{NODE}.tests-red-first: the attached report shows no failing test"]


def sarif_with(level: str) -> str:
    rules = [{"id": "r1"}]
    run = {"tool": {"driver": {"name": "semgrep", "rules": rules}}, "results": [{"ruleId": "r1", "level": level}]}
    return json.dumps({"version": "2.1.0", "runs": [run]})


def security_node(repo: Path) -> None:
    add(repo, "N05-security", "security-reviewer", "6", ["security"])
    put_verdict(repo, "N05-security", "security", **tool("security-reviewer"))


# regulated.test.ts:581
def test_a_passing_security_verdict_fails_when_an_attached_scan_has_a_finding_the_profile_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = regulated(tmp_path, monkeypatch)
    security_node(repo)
    put(repo, "scan/semgrep.sarif", sarif_with("warning"))  # warning is medium
    attach(repo, "scan/semgrep.sarif", kind="scan-report")
    commit(repo, "chore: scan")
    assert verify(repo, gate="security") == [
        "N05-security.security: 1 blocking finding(s) at critical, high, medium in the attached scans (semgrep 1): "
        "the regulated profile blocks them"
    ]
    # a lower severity than the profile blocks passes; the repository's security.blockOn adds to the floor
    put(repo, f"{CHG}/evidence/scan-report/semgrep.sarif", sarif_with("note"))  # note is low
    assert verify(repo, gate="security") == []
    config = repo / ".harness/config.yaml"
    config.write_text(config.read_text().replace("    - medium\n", "    - medium\n    - low\n", 1))
    assert verify(repo, gate="security") == [
        "N05-security.security: 1 blocking finding(s) at critical, high, medium, low in the attached scans "
        "(semgrep 1): the regulated profile blocks them"
    ]


# regulated.test.ts:1130
def test_an_unreadable_or_unparsable_scan_report_fails_a_regulated_security_verdict_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = regulated(tmp_path, monkeypatch)
    security_node(repo)
    put(repo, "scan/ok.sarif", json.dumps({"version": "2.1.0", "runs": []}))
    attach(repo, "scan/ok.sarif", kind="scan-report")
    commit(repo, "chore: scan")
    assert verify(repo, gate="security") == []
    copy = f"{CHG}/evidence/scan-report/ok.sarif"
    for broken in ("not json {", json.dumps({"version": 2, "runs": {}}), "[" * 200_000):
        put(repo, copy, broken)
        assert verify(repo, gate="security") == [
            f"N05-security.security: {copy} is not a readable SARIF report: its findings cannot be counted (attach it "
            "again)"
        ], broken[:20]


# gates-edges.test.ts:170's lite half, beyond it: a failing verdict is not counted in any profile
def test_lite_and_a_failing_verdict_leave_the_findings_to_the_reviewer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = regulated(tmp_path, monkeypatch)
    security_node(repo)
    put(repo, "scan/semgrep.sarif", sarif_with("error"))
    attach(repo, "scan/semgrep.sarif", kind="scan-report")
    v = {"node": "N05-security", "gate": "security", "verdict": "fail"}
    assert problems(repo, v, "regulated") == []
    assert problems(repo, {**v, "verdict": "pass"}, "lite") == []
    # upstream's default: no profile given is the regulated floor (fails closed)
    assert problems(repo, {**v, "verdict": "pass"})[0].startswith("N05-security.security: 1 blocking finding(s)")


# New (D-52): a plan with a delivery node matches its images to Trivy JSON scans (D-57 (14)), which come with M10
def test_a_plan_with_a_delivery_node_fails_security_naming_m10(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "scan.sarif", json.dumps({"version": "2.1.0", "runs": []}))
    attach(repo, "scan.sarif", kind="scan-report", node=NODE)
    v = {"node": NODE, "gate": "security", "verdict": "pass"}
    assert problems(repo, v, "lite") == []
    delivery = {"id": "N09-deliver", "kind": "agent", "agent": "release-manager", "phase": "5", "inputs": []}
    delivery.update(outputs=[], dependsOn=[], gates=[], status="pending")
    edit(repo, lambda p: p["nodes"].append(delivery))
    assert problems(repo, v, "lite") == [
        f"{NODE}.security: N09-deliver's delivery report images are matched to Trivy JSON scans from M10 (D-52)"
    ]
