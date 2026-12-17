"""The requirements a change traces, and a test's outcome across its projects (REQ-GOV-009; carried SDD 02 §13, owner
decision 133).

Ported from sdlc-harness `21adf8c`, the halves that are `parseRequirements` and `outcomeAcross` (upstream tests both
only through trace build, whose other halves are `test_trace_build.py`'s): `trace.test.ts` 87 (REQ-STM-003, a
requirement without criteria), `trace-rereview.test.ts` 66, 75 and 331 (subheadings, numbered and checkbox criteria,
definition lines, none found) and `conformance.test.ts` 1410 and 1421 (each project's outcome, with and without
`tests.requiredProjects`). The rest are coverage top-ups, each marked.
"""

from __future__ import annotations

from typing import Any

from sdlc_state.trace import outcome_across, parse_requirements


def shape(text: str) -> list[tuple[str, list[str]]]:
    return [(r["id"], [c["id"] for c in r["acceptanceCriteria"]]) for r in parse_requirements(text)]


# trace.test.ts 87 (the requirements half)
def test_reads_requirements_and_their_criteria_a_requirement_without_criteria_is_its_own() -> None:
    text = "\n".join(
        [
            "# Requirements",
            "",
            "## REQ-STM-001 List statements",
            "- AC-1: Given an account, when I list statements, then I see the last 12.",
            "- AC-2: Given no statements, then I see an empty list.",
            "",
            "## REQ-STM-002 Page size",
            "- AC-1: Page size is at most 100.",
            "",
            "## REQ-STM-003 Audit",
            "Every read is audited.",
            "",
        ]
    )
    reqs = parse_requirements(text)
    assert [r["id"] for r in reqs] == ["REQ-STM-001", "REQ-STM-002", "REQ-STM-003"]
    assert all(r["inScope"] for r in reqs)
    assert reqs[2]["acceptanceCriteria"] == [{"id": "REQ-STM-003", "tests": [], "code": []}]
    assert shape(text)[:2] == [
        ("REQ-STM-001", ["REQ-STM-001/AC-1", "REQ-STM-001/AC-2"]),
        ("REQ-STM-002", ["REQ-STM-002/AC-1"]),
    ]


# trace-rereview.test.ts 66
def test_keeps_criteria_under_a_deeper_subheading_and_in_numbered_or_checkbox_lines() -> None:
    reqs = (
        "## REQ-STM-001 List\n\n### Acceptance criteria\n\n1. AC-1: lists\n- [ ] AC-2: empty\n\n"
        "## REQ-STM-002 Page\n- AC-1: capped\n"
    )
    assert shape(reqs)[0] == ("REQ-STM-001", ["REQ-STM-001/AC-1", "REQ-STM-001/AC-2"])


# trace-rereview.test.ts 75 (trace build refuses what has none: "no requirements found")
def test_a_bullet_that_names_a_requirement_defines_none() -> None:
    assert parse_requirements("# Requirements\n\n- REQ-STM-001: lists\n") == []


# trace-rereview.test.ts 331
def test_each_definition_line_starts_its_own_requirement_a_deeper_subheading_stays_inside_it() -> None:
    assert shape("# Requirements\n\nREQ-STM-001: list\n- AC-1: a\n\nREQ-STM-002: page\n- AC-1: b\n- AC-2: c\n") == [
        ("REQ-STM-001", ["REQ-STM-001/AC-1"]),
        ("REQ-STM-002", ["REQ-STM-002/AC-1", "REQ-STM-002/AC-2"]),
    ]
    nested = (
        "## Requirements\n\nREQ-STM-001: list\n\n### Acceptance criteria\n\n- AC-1: a\n- AC-2: b\n\n"
        "## Notes\n- AC-9 x\n"
    )
    assert shape(nested) == [("REQ-STM-001", ["REQ-STM-001/AC-1", "REQ-STM-001/AC-2"])]


# coverage top-up (trace.ts `parseRequirements`): a table row starts a requirement and any heading ends it; a bold ID
# and a bold definition; an ID seen again continues its requirement; a criterion repeated is one; an NFR; a heading of
# the same level ends a requirement; text before any requirement and an AC-1x line are no criteria
def test_table_rows_bold_ids_repeats_and_headings() -> None:
    text = "\n".join(
        [
            "- AC-1: before any requirement",
            "| ID | Text |",
            "|---|---|",
            "| **REQ-TAB-001** | a table row |",
            "- AC-1: a",
            "#### any heading ends a table row",
            "- AC-2: not its",
            "## **REQ-BLD-001** Bold",
            "* AC-1 one",
            "- AC-1 again",
            "- AC-12x not a criterion",
            "## Other",
            "- AC-3: not its",
            "**REQ-DEF-001**: defined in bold",
            "+ AC-4: d",
            "## REQ-TAB-001 again",
            "- AC-2: b",
            "## NFR-001 Fast",
            "2) AC-1: under a second",
        ]
    )
    assert shape(text) == [
        ("REQ-TAB-001", ["REQ-TAB-001/AC-1", "REQ-TAB-001/AC-2"]),
        ("REQ-BLD-001", ["REQ-BLD-001/AC-1"]),
        ("REQ-DEF-001", ["REQ-DEF-001/AC-4"]),
        ("NFR-001", ["NFR-001/AC-1"]),
    ]
    # an ID needs three digits and no more after them
    assert shape("## REQ-STM-01 short\n## REQ-STM-0012x long\n") == [("REQ-STM-0012", ["REQ-STM-0012"])]


E2E: dict[str, Any] = {"chromium": "pass", "webkit": "pass", "firefox": "fail"}


# conformance.test.ts 1410 (the outcome half): with no requiredProjects every project counts, so firefox's failure
# fails it
def test_with_no_required_projects_every_project_counts() -> None:
    assert outcome_across(E2E) == "fail"


# conformance.test.ts 1421 (the outcome half)
def test_required_projects_chromium_and_webkit_pass_with_firefox_too_it_fails() -> None:
    assert outcome_across(E2E, ["chromium", "webkit"]) == "pass"
    assert outcome_across(E2E, ["chromium", "webkit", "firefox"]) == "fail"


# coverage top-up (trace.ts `outcomeAcross`): a waived project never fails it; a required project it did not run in
# gives no outcome; every project waived gives none; skipped alone is skipped
def test_waived_missing_and_skipped_projects() -> None:
    assert outcome_across(E2E, waived=["firefox"]) == "pass"
    assert outcome_across(E2E, ["chromium", "edge"]) is None
    assert outcome_across(E2E, ["firefox"], ["firefox"]) is None
    assert outcome_across({"chromium": "skipped"}) == "skipped"
