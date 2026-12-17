"""Scan counting from SARIF and the profile's blocking floor (REQ-GOV-001, REQ-GOV-003; carried SDD 10 §1).

Ported from sdlc-harness `21adf8c` `packages/cli/test/evidence-sarif.test.ts` 17, 63 and 81 (`sarifScans`,
`securityBlockOn`) and `m13-edges.test.ts` 334 (linear time). The floor is each profile's `securityBlockOn` from
`definitions/profiles`, read into the catalogue.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from sdlc_state.evidence import sarif_scans, security_block_on
from test_plan_claim import CATALOGUE


def sarif(tmp_path: Path, runs: list[object]) -> tuple[Path, str]:
    (tmp_path / "scan.sarif").write_text(json.dumps({"version": "2.1.0", "runs": runs}))
    return tmp_path, "scan.sarif"


# evidence-sarif.test.ts:17
def test_buckets_a_security_severity_score_else_the_level_and_skips_what_does_not_count(tmp_path: Path) -> None:
    rules = [
        {"id": "r-crit", "properties": {"security-severity": "9.8"}},
        {"id": "r-note", "defaultConfiguration": {"level": "note"}},
        None,
        {"id": "r-crit", "properties": {"security-severity": "1.0"}},  # a later duplicate never wins
    ]
    results = [
        {"ruleId": "r-crit"},  # 9.8: critical
        {"ruleId": "x", "properties": {"security-severity": "7.5"}},  # high
        {"ruleId": "x", "properties": {"security-severity": "4"}},  # medium
        {"ruleId": "x", "properties": {"security-severity": "0.5"}},  # low
        {"ruleId": "x", "level": "error"},  # no score: error is high
        {"ruleIndex": 1},  # the rule's note level: low
        {"rule": {"id": "r-note"}},  # by rule.id: low
        {"ruleId": "x"},  # no level: warning is medium
        {"ruleId": "x", "properties": {"security-severity": ""}},  # an empty score: the level (warning)
        {"ruleId": "x", "level": "none"},  # not a finding
        {"ruleId": "x", "kind": "pass", "level": "error"},  # not a failure
        {"ruleId": "x", "level": "error", "baselineState": "absent"},  # gone since the baseline
        {"ruleId": "x", "level": "error", "suppressions": [{"status": "accepted"}, {}]},  # suppressed
        {"ruleId": "x", "level": "error", "suppressions": [{"status": "underReview"}]},  # not suppressed: high
        "not a result",
    ]
    root, path = sarif(tmp_path, [{"tool": {"driver": {"name": "CodeQL", "rules": rules}}, "results": results}])
    assert sarif_scans(root, path, ["critical", "high"]) == [
        {
            "tool": "CodeQL",
            "kind": "sast",
            "blocking": 4,
            "critical": 1,
            "high": 3,
            "medium": 3,
            "low": 3,
            "report": path,
        }
    ]


# evidence-sarif.test.ts:63
def test_names_the_kind_from_the_tool_and_an_unnamed_tool_unknown(tmp_path: Path) -> None:
    root, path = sarif(
        tmp_path,
        [
            {"tool": {"driver": {"name": "gitleaks"}}, "results": [{"level": "error"}]},
            {"tool": {"driver": {"name": "Trivy"}}, "results": []},
            {"tool": {"driver": {}}, "results": []},
            "not a run",
        ],
    )
    assert [(r["tool"], r["kind"], r["blocking"]) for r in sarif_scans(root, path, ["unknown-severity"])] == [
        ("gitleaks", "secrets", 0),
        ("Trivy", "sca", 0),
        ("unknown", "sast", 0),
    ]


# evidence-sarif.test.ts:81
def test_takes_the_regulated_floor_for_an_unknown_or_missing_profile_and_adds_what_the_config_names() -> None:
    regulated = security_block_on(CATALOGUE, "regulated")
    assert regulated == ["critical", "high", "medium"]
    assert security_block_on(CATALOGUE, "no-such-profile") == regulated
    assert security_block_on(CATALOGUE, None) == regulated
    assert security_block_on(CATALOGUE, "lite") == ["critical", "high"]
    assert security_block_on(CATALOGUE, "lite", ["low"]) == ["critical", "high", "low"]


def test_a_report_that_cannot_be_read_counts_nothing_here(tmp_path: Path) -> None:  # coverage
    (tmp_path / "scan.sarif").write_text("not json")
    assert sarif_scans(tmp_path, "scan.sarif", ["critical"]) == []


def test_a_rule_index_out_of_range_and_a_score_that_is_no_finite_number_fall_back_to_the_level(
    tmp_path: Path,
) -> None:
    # beyond upstream (Python reads differently from JavaScript): SARIF's default ruleIndex -1, an index past the rules
    # and a bool find no rule; a score of "nan", "inf", "1_0" or a bool is no score, so the level counts
    rules = [{"id": "r-crit", "properties": {"security-severity": "9.8"}}]
    results = [
        {"ruleIndex": -1},
        {"ruleIndex": 5},
        {"ruleIndex": True},
        *({"level": "note", "properties": {"security-severity": s}} for s in ("nan", "inf", "1_0", True)),
    ]
    root, path = sarif(tmp_path, [{"tool": {"driver": {"name": "x", "rules": rules}}, "results": results}])
    [run] = sarif_scans(root, path, ["critical"])
    assert (run["critical"], run["high"], run["medium"], run["low"]) == (0, 0, 3, 4)


def test_a_report_nested_too_deep_to_read_counts_nothing(tmp_path: Path) -> None:  # regulated.test.ts:1104's input
    (tmp_path / "scan.sarif").write_text("[" * 200_000)
    assert sarif_scans(tmp_path, "scan.sarif", ["critical"]) == []


def test_sarif_scans_reads_many_results_against_many_rules_in_linear_time(tmp_path: Path) -> None:  # m13-edges 334
    def at(n: int) -> float:
        rules = [{"id": f"r{i}", "defaultConfiguration": {"level": "error"}} for i in range(n)]
        results = [{"ruleId": f"r{n - 1 - i}"} for i in range(n)]
        report = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "x", "rules": rules}}, "results": results}]}
        (tmp_path / "big.sarif").write_text(json.dumps(report))
        t = time.perf_counter()
        [scan] = sarif_scans(tmp_path, "big.sarif", ["high"])
        assert scan["blocking"] == n
        return (time.perf_counter() - t) * 1000

    at(2000)
    t1, t2 = at(60_000), at(120_000)
    assert t2 < 1000 or t2 / t1 < 3, f"{t1} ms, then {t2} ms"
