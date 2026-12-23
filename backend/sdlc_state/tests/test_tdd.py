"""The criterion a test proves comes from its name, in each stack's spelling; a report's results count per criterion
(REQ-AGT-007; carried M09 test 6, DEV-266).

Ported from sdlc-harness `21adf8c` `packages/cli/test/tdd.test.ts` (all 11 cases, on `acOf`, `reportResults` and
`reportScan`, here `ac_of`, `report_results` and `report_scan`). `tddCommits` itself is read through the evidence pack:
its cases are `test_tdd_commits.py`'s (stacks.test.ts) and `test_evidence_complete.py`'s (regulated.test.ts).
"""

from __future__ import annotations

import time

from sdlc_state.tdd import ac_of, report_results, report_scan

FAIL = {"failed": 1, "passed": 0}
PASS = {"failed": 0, "passed": 1}


# tdd.test.ts:7
def test_reads_the_criterion_from_each_stacks_test_name_spelling() -> None:
    assert ac_of("REQ-ACC-011 AC-3 shows the error") == "REQ-ACC-011/AC-3"
    assert ac_of("REQ_ACC_010_AC2_rejects_blank") == "REQ-ACC-010/AC-2"
    assert ac_of("test_REQ_ACC_001_AC1_formats_two_decimals") == "REQ-ACC-001/AC-1"
    assert ac_of("req-stm-3/ac-12 lower case") == "REQ-STM-3/AC-12"
    assert ac_of("PREQ-ACC-001 AC-1 is not a requirement") is None
    assert ac_of("renders the page") is None


# tdd.test.ts:18 (\u203a is Playwright's title separator)
def test_counts_a_case_for_every_criterion_its_name_names_nfr_ones_too_once_per_case() -> None:
    r = report_results("""<testsuite>
      <testcase classname="acceptance.spec.ts" name="lists \u203a REQ-LIST-003 AC-1 AC-2 AC-3 AC-5 paging">
        <failure/></testcase>
      <testcase classname="restart.spec.ts" name="REQ-ACC-001 AC-3 REQ-DATA-001 AC-1 after a restart"/>
      <testcase classname="a11y.spec.ts" name="NFR-001 AC-1 axe \u203a REQ-NAV-001 AC-7 NFR-001 AC-1 not found"/>
      <testcase classname="REQ_ISO_001_AC1" name="test_REQ_ISO_001_AC1_AC2_isolation"/>
      <testcase classname="t" name="NFR_004_AC2_refused"/>
      <testcase classname="t" name="AC-9 with no requirement before it"/>
    </testsuite>""")
    assert r == {
        "REQ-LIST-003/AC-1": FAIL,
        "REQ-LIST-003/AC-2": FAIL,
        "REQ-LIST-003/AC-3": FAIL,
        "REQ-LIST-003/AC-5": FAIL,
        "REQ-ACC-001/AC-3": PASS,
        "REQ-DATA-001/AC-1": PASS,
        "NFR-001/AC-1": PASS,
        "REQ-NAV-001/AC-7": PASS,
        "REQ-ISO-001/AC-1": PASS,
        "REQ-ISO-001/AC-2": PASS,
        "NFR-004/AC-2": PASS,
    }


# tdd.test.ts:46
def test_names_nothing_from_a_word_prose_a_short_nfr_number_or_a_package_and_a_requirement_alone_is_itself() -> None:
    r = report_results("""<testsuite>
      <testcase classname="t" name="REQ-ACC-010 AC-1 rejects token ac3f9e"/>
      <testcase classname="t" name="REQ-ACC-010 AC-2 sends req with 2 retries AC-3"/>
      <testcase classname="t" name="REQ-ACC-011 AC-1 holds at AC 230V"/>
      <testcase classname="com.ac1.web" name="REQ-ACC-012 AC-2 renders"/>
      <testcase classname="t" name="within the NFR 2 budget AC 3"/>
      <testcase classname="t" name="NFR-003 responds within a second"/>
    </testsuite>""")
    assert r == {
        "REQ-ACC-010/AC-1": PASS,
        "REQ-ACC-010/AC-2": PASS,
        "REQ-ACC-010/AC-3": PASS,
        "REQ-ACC-011/AC-1": PASS,
        "REQ-ACC-012/AC-2": PASS,
        "NFR-003": PASS,
    }


def _fastest(text: str) -> float:
    best = float("inf")
    for _ in range(3):
        t0 = time.perf_counter()
        report_scan(text)
        best = min(best, time.perf_counter() - t0)
    return best


# tdd.test.ts:66
def test_reads_a_names_criteria_in_linear_time() -> None:
    def name(n: int) -> str:
        return f"REQ-A-001 {'AC-1 x NFR-002 AC-2 ' * n}"

    def fastest(n: int) -> float:
        return _fastest(f'<testsuite><testcase classname="t" name="{name(n)}"/></testsuite>')

    fastest(2_000)  # warm up
    small = fastest(20_000)
    large = fastest(80_000)
    assert large < max(small, 0.001) * 8
    assert report_results(f'<testcase name="{name(3)}"/>') == {
        "REQ-A-001/AC-1": PASS,
        "NFR-002/AC-2": PASS,
        # after the first NFR-002, an AC-1 is NFR-002's: each criterion pairs with the requirement before it
        "NFR-002/AC-1": PASS,
    }


# tdd.test.ts:90
def test_counts_junit_cases_per_criterion_failure_and_error_fail_skipped_and_unnamed_ones_are_left_out() -> None:
    r = report_results("""<testsuites><testsuite>
      <testcase name="REQ-A-1 AC-1 a"/>
      <testcase name="REQ-A-1 AC-1 b"><failure/></testcase>
      <testcase classname="REQ_A_1_AC2" name="c"><error message="boom"></error></testcase>
      <testcase name="REQ-A-1 AC-3 d"><skipped/></testcase>
      <testcase name="no criterion"><failure/></testcase>
    </testsuite></testsuites>""")
    assert r == {"REQ-A-1/AC-1": {"failed": 1, "passed": 1}, "REQ-A-1/AC-2": FAIL}


# tdd.test.ts:104
def test_counts_trx_results_leaving_out_tests_that_did_not_run() -> None:
    r = report_results("""<TestRun><Results>
      <UnitTestResult testName="REQ_ACC_020_AC1_trims" outcome="Passed" />
      <UnitTestResult testName="REQ_ACC_020_AC2_blank" outcome="Failed"></UnitTestResult>
      <UnitTestResult testName="REQ_ACC_020_AC3_long" outcome="NotExecuted" />
    </Results></TestRun>""")
    assert r == {"REQ-ACC-020/AC-1": PASS, "REQ-ACC-020/AC-2": FAIL}


# tdd.test.ts:116
def test_keeps_a_testcase_whose_quoted_attribute_holds_a_gt_and_reads_single_quoted_attributes() -> None:
    r = report_results(
        '<testsuite><testcase name="REQ-A-1 AC-1 a > b" classname="t"><failure/></testcase>'
        "<testcase name='REQ-A-1 AC-2 single' classname='t'/></testsuite>"
    )
    assert r == {"REQ-A-1/AC-1": FAIL, "REQ-A-1/AC-2": PASS}


# tdd.test.ts:127
def test_does_not_read_a_failure_inside_cdata_or_captured_output_as_a_failure() -> None:
    r = report_results(
        '<testsuite><testcase name="REQ-A-1 AC-1 logs"><system-out><![CDATA[expected <failure/> here]]></system-out>'
        '<system-err>&lt;failure&gt; <failure message="x"/></system-err></testcase></testsuite>'
    )
    assert r == {"REQ-A-1/AC-1": PASS}


# tdd.test.ts:135 (inputs from the M09 critic: with 32,000 repeats the earlier regexes took 0.5 to 33 s). The budget is
# 2 s, not upstream's 0.5 s: a CI runner under coverage took 0.71 s (owner, 2026-12-23); 2 s still catches a backtrack.
def test_parses_hostile_reports_in_one_forward_pass() -> None:
    n = 32_000
    inputs = {
        "stray quote": f"<testsuite>{'<testcase name="REQ-A-1 AC-1 x" "' * n}",
        "testcase never closed": f"<testsuite>{'<testcase name="REQ-A-1 AC-1 x">' * n}",
        "system-out never closed": f'<testsuite><testcase name="REQ-A-1 AC-1 x">{"<system-out>" * n}',
        "CDATA never closed": f'<testsuite><testcase name="REQ-A-1 AC-1 x">{"<![CDATA[" * n}',
    }
    for label, text in inputs.items():
        t0 = time.perf_counter()
        report_scan(text)
        assert time.perf_counter() - t0 < 2.0, label


# tdd.test.ts:151
def test_marks_a_report_malformed_when_a_quote_cdata_or_captured_output_never_ends_and_drops_the_rest() -> None:
    quote = report_scan(
        '<testsuite><testcase name="REQ-A-1 AC-1 ok"/><testcase name="REQ-A-1 AC-2 x" "><failure/></testcase>'
    )
    assert quote.results == {"REQ-A-1/AC-1": PASS}
    assert len(quote.problems) == 1
    assert "unterminated quote" in quote.problems[0]
    for opened, what in (
        ("<![CDATA[ <failure/>", "unterminated CDATA"),
        ("<system-out> <failure/>", "unterminated <system-out>"),
        ("<system-err>", "unterminated <system-err>"),
    ):
        r = report_scan(f'<testsuite><testcase name="REQ-A-1 AC-1 x">{opened}<failure/></testcase></testsuite>')
        assert r.results == {"REQ-A-1/AC-1": PASS}
        assert len(r.problems) == 1
        assert what in r.problems[0]


# tdd.test.ts:170
def test_stops_at_100_000_test_cases_with_a_problem() -> None:
    r = report_scan(f"<testsuite>{'<testcase name="REQ-A-1 AC-1 x"/>' * 100_001}</testsuite>")
    assert r.results.get("REQ-A-1/AC-1") == {"failed": 0, "passed": 100_000}
    assert len(r.problems) == 1
    assert "more than 100000 test cases" in r.problems[0]
