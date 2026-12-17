"""trace build's counts for the reviewer (DEV-231; carried REQ-AGT-005, REQ-GOV-009, SDD 02 §13): criteria by status
and result, traced tests by outcome, the reports' cases by runner and file, and unmapped hunks, so no one counts results
by hand; `count_lines` is the text a reviewer reports from.

Ported from sdlc-harness `21adf8c` `packages/cli/test/trace-templates.test.ts` 638, 713 (its library half: the lines
`count_lines` returns, in their order; upstream's command prints them before its warnings, but trace build is the
validator's `trace_build` typed tool (M06), not an `sdlc` command, D-51), 747 and 775; `trace-templates-unit.test.ts`
167. Upstream's `--json` `counts` is `trace_build(...)["counts"]`, and its printed
count lines are `count_lines(counts)`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from scratch import put
from sdlc_state.trace_build import trace_build
from test_trace_build import commit, specced
from test_trace_results import REQS, suite, traced, vitest


# trace-templates.test.ts:638
def test_counts_criteria_by_status_and_result_traced_tests_by_outcome_cases_by_runner_and_file_unmapped(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/package.json", "{}\n")
    put(repo, "web/playwright.config.ts", "export default { testDir: './e2e' };\n")
    put(
        repo,
        "web/tests/list.test.ts",
        "\n".join(
            [
                "it.each(['a', 'b'])('REQ-STM-001 AC-1 lists %s', (v) => {});",
                "it('REQ-STM-001 AC-2 empty', () => {});",
                "it('helper check', () => {});",
                "",
            ]
        ),
    )
    put(repo, "web/e2e/page.spec.ts", "test('REQ-STM-002 AC-1 caps', async () => {});\n")
    put(repo, "src/list.ts", "// REQ-STM-001\nexport const list = 1;\n")
    put(repo, "src/extra.ts", "export const extra = 1;\n")
    commit(repo, "feat: list")
    put(
        repo,
        "vitest.xml",
        vitest(
            "tests/list.test.ts",
            '<testcase classname="tests/list.test.ts" name="REQ-STM-001 AC-1 lists a"/>',
            '<testcase classname="tests/list.test.ts" name="REQ-STM-001 AC-1 lists b"/>',
            '<testcase classname="tests/list.test.ts" name="helper check"/>',
            '<testcase classname="tests/list.test.ts" name="gone"/>',
            '<testcase classname="tests/other.test.ts" name="unrelated"/>',
        ),
    )
    put(
        repo,
        "e2e.xml",
        '<testsuites id="" name="" tests="2">\n<testsuite name="page.spec.ts" hostname="chromium">\n'
        '<testcase classname="page.spec.ts" name="REQ-STM-002 AC-1 caps"><failure/></testcase>\n</testsuite>\n'
        '<testsuite name="page.spec.ts" hostname="webkit">\n'
        '<testcase classname="page.spec.ts" name="REQ-STM-002 AC-1 caps"/>\n</testsuite>\n</testsuites>\n',
    )
    j = trace_build(repo, None, results=["vitest.xml", "e2e.xml"])
    assert j["counts"] == {
        "criteria": {
            "total": 3,
            "covered": 2,
            "missing-test": 0,
            "missing-code": 1,
            "byResult": {"pass": 1, "fail": 1, "skipped": 0, "none": 1},
        },
        "tests": {
            "traced": 3,
            "withResult": 2,
            "withoutResult": 1,
            "pass": 1,
            "fail": 1,
            "skipped": 0,
            "without": ["web/tests/list.test.ts::REQ-STM-001 AC-2 empty"],
        },
        "unmapped": {"creep": 3, "test-support": 1, "refactor": 0, "generated": 0},
        "results": {
            "reports": 2,
            "cases": 7,
            "traced": 4,
            "untraced": 1,
            "unmatched": 1,
            "outside": 1,
            "ambiguous": 0,
            "byRunner": {
                "vitest": {"cases": 5, "traced": 2, "untraced": 1, "unmatched": 1, "outside": 1},
                "playwright": {"cases": 2, "traced": 2, "untraced": 0, "unmatched": 0, "outside": 0},
            },
            "unmatchedByFile": {"web/tests/list.test.ts": 1},
        },
        "projects": {
            "chromium": {"pass": 0, "fail": 1, "skipped": 0},
            "webkit": {"pass": 1, "fail": 0, "skipped": 0},
        },
    }


# trace-templates.test.ts:713 (the library half: `count_lines` gives these lines in this order; no command prints them
# before the warnings (D-51), but upstream's last assertion needs a warning to print, so one is asserted here)
def test_the_count_lines_carry_the_same_counts_in_order(change: Callable[..., Path]) -> None:
    from sdlc_state.trace_build import count_lines

    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it.each(['a'])('REQ-STM-001 AC-1 lists %s', (v) => {});\n")
    put(repo, "src/list.ts", "// REQ-STM-001\nexport const list = 1;\n")
    commit(repo, "feat: list")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists a"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 gone"/>',
        ),
    )
    _, built = traced(repo, "r.xml")
    lines = count_lines(built["counts"])
    expected = [
        "criteria 3: covered 1, missing-test 2, missing-code 0; with a passing test 1, a failing test 0, "
        "only skipped tests 0, no result 2",
        "traced tests 1: with a result 1 (pass 1, fail 0, skipped 0), without 0",
        "results: 1 report, 2 cases: 1 matched a traced test, 0 matched a test that names no requirement, "
        "1 matched no test, 0 outside the change",
        "results by runner: junit 2 (traced 1, untraced 0, unmatched 1, outside 0)",
        "unmatched by file: web/a.test.ts 1",
        "unmapped hunks: creep 0, test-support 0, refactor 0, generated 0",
    ]
    for line in expected:
        assert line in lines
    at = [lines.index(line) for line in expected]
    assert at == sorted(at)
    assert not any(line.startswith("traced tests without a result") for line in lines)
    assert built["warnings"] != []


# trace-templates.test.ts:747 (the printed lines are `count_lines`'s)
def test_lists_the_traced_tests_without_a_result_a_criterion_with_only_skipped_tests_and_a_case_placed_in_no_file(
    change: Callable[..., Path],
) -> None:
    from sdlc_state.trace_build import count_lines

    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\nit('REQ-STM-001 AC-2 empty', () => {});\n")
    commit(repo, "test: a")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"><skipped/></testcase>',
            '<testcase classname="com.x.GoneTest" name="REQ-STM-002 AC-1 caps"/>',
        ),
    )
    _, built = traced(repo, "r.xml")
    lines = count_lines(built["counts"])
    assert (
        "criteria 3: covered 0, missing-test 1, missing-code 2; with a passing test 0, a failing test 0, "
        "only skipped tests 1, no result 2"
    ) in lines
    assert "traced tests without a result: web/a.test.ts::REQ-STM-001 AC-2 empty" in lines
    assert "unmatched by file: com.x.GoneTest (in no changed file) 1" in lines
    assert (
        "results: 1 report, 2 cases: 1 matched a traced test, 0 matched a test that names no requirement, "
        "1 matched no test, 0 outside the change"
    ) in lines


# trace-templates.test.ts:775 (toMatchObject: the named keys)
def test_without_results_criteria_traced_tests_and_unmapped_counts_only(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    commit(repo, "test: a")
    j = trace_build(repo, None)
    assert sorted(j["counts"]) == ["criteria", "tests", "unmapped"]
    counted = j["counts"]["tests"]
    assert {k: counted[k] for k in ("traced", "withResult", "withoutResult")} == {
        "traced": 1,
        "withResult": 0,
        "withoutResult": 1,
    }


# trace-templates-unit.test.ts:167
def test_count_lines_lists_20_files_with_unmatched_cases_then_counts_the_rest() -> None:
    from sdlc_state.trace_build import count_lines

    unmatched_by_file = {f"f{i:02d}.test.ts": 1 for i in range(25)}
    lines = count_lines(
        {
            "criteria": {
                "total": 0,
                "covered": 0,
                "missing-test": 0,
                "missing-code": 0,
                "byResult": {"pass": 0, "fail": 0, "skipped": 0, "none": 0},
            },
            "tests": {
                "traced": 0,
                "withResult": 0,
                "withoutResult": 0,
                "pass": 0,
                "fail": 0,
                "skipped": 0,
                "without": [],
            },
            "unmapped": {"creep": 0, "test-support": 0, "refactor": 0, "generated": 0},
            "results": {
                "reports": 1,
                "cases": 25,
                "traced": 0,
                "untraced": 0,
                "unmatched": 25,
                "outside": 0,
                "ambiguous": 0,
                "byRunner": {},
                "unmatchedByFile": unmatched_by_file,
            },
        }
    )
    line = next((x for x in lines if x.startswith("unmatched by file:")), "")
    assert len(line.split("; ")) == 21
    assert re.search(r"; and 5 more files\Z", line)


# critic F-1 (upstream's `Set` keeps insertion order): the traced tests without a result, in the order they are traced
def test_the_traced_tests_without_a_result_keep_the_order_they_are_traced_in(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    names = [f"REQ-STM-001 AC-1 case {n}" for n in ("h", "c", "f", "a", "g", "b", "e", "d")]
    put(repo, "web/a.test.ts", "".join(f"it('{n}', () => {{}});\n" for n in names))
    commit(repo, "test: eight cases")
    built = trace_build(repo, None)
    assert built["counts"]["tests"]["without"] == [f"web/a.test.ts::{n}" for n in names]
