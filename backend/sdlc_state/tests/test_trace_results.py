"""trace build `results`: each runner's JUnit report read as the runner writes it (Surefire, Vitest, Playwright,
gotestsum, pytest), a template title (`it.each`, `$key`, `${x}`) matched as a pattern, never a guess, and the traced
tests left without a result counted in a warning (carried REQ-AGT-005, REQ-GOV-009, SDD 02 §5, §13; DEV-213, DEV-214,
DEV-230).

Ported from sdlc-harness `21adf8c` `packages/cli/test/trace-results-runners.test.ts` 47, 81, 117, 169, 197, 224, 266,
297, 321, 333, 367, 386, 432, 457, 474, 497, 591, 624, 645, 696 and 714; `trace-templates.test.ts` 60, 94, 128, 159,
194, 229, 249, 267, 300, 331, 356, 365, 405, 417, 436, 468, 491, 510, 538 and 572 (638, 713, 747 and 775 are
`test_trace_counts.py`'s); `trace.test.ts` 138 and 162 (its unreadable report half; the missing requirements half is
`test_trace_build.py`'s); `trace-review.test.ts` 171 and 195; `trace-rereview.test.ts` 153 and 167.

Upstream's `harness trace build --out --results <r>` is `trace_build(root, None, out=True, results=[r])` and its
`--json` output the returned dict: trace build is the validator's `trace_build` typed tool (M06), not an `sdlc` command
(D-51). Its exit code 2 is a UsageError. Upstream prints each warning as `warning: <w>`; a case that reads `warning: X`
from the printed output reads a warning that starts with X here, and `unmatched(out)` (the printed lines naming
"matched no traced test") the warnings that name it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import put, read
from sdlc_state.errors import UsageError
from sdlc_state.trace_build import trace_build
from test_trace_build import CHG, REREVIEW, REVIEW, commit, crit, specced, statements

REQS = "## REQ-STM-001 List\n- AC-1: lists\n- AC-2: empty\n\n## REQ-STM-002 Page\n- AC-1: capped\n"
SEP = "\u203a"  # Playwright joins describe titles with it


def suite(*cases: str) -> str:
    body = "\n".join(cases)
    return f'<?xml version="1.0"?>\n<testsuites>\n<testsuite>\n{body}\n</testsuite>\n</testsuites>\n'


def vitest(file: str, *cases: str, host: str = "host.local") -> str:
    """A Vitest JUnit report of one file's cases (trace-templates' `VITEST`; trace-results-runners' names its host)."""
    body = "\n".join(cases)
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        f'<testsuites name="vitest tests" tests="{len(cases)}">\n'
        f'<testsuite name="{file}" hostname="{host}">\n{body}\n</testsuite>\n</testsuites>\n'
    )


def traced(repo: Path, *reports: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Upstream's `trace`: `trace build --out --results …`, the traceability.json it wrote and what it returned."""
    built = trace_build(repo, None, out=True, results=list(reports))
    t: dict[str, Any] = json.loads(read(repo, f"{CHG}/traceability.json"))
    return t, built


def results(t: dict[str, Any], req: str, criterion: str) -> Any:
    return crit(t, req, criterion)["results"]


def no_results(t: dict[str, Any], req: str, criterion: str) -> bool:
    """Upstream's `results(…)` is undefined: the criterion carries no `results` key."""
    return "results" not in crit(t, req, criterion)


def declared(t: dict[str, Any], req: str, criterion: str) -> Any:
    return crit(t, req, criterion)["tests"]


def warned(built: dict[str, Any], pattern: str) -> bool:
    """The printed `warning: <pattern>`: a warning that starts with the pattern."""
    return any(re.match(pattern, w) for w in built["warnings"])


def warned_text(built: dict[str, Any], text: str) -> bool:
    """The printed output contains `warning: <text>`: a warning that starts with the text."""
    return any(w.startswith(text) for w in built["warnings"])


def mentions(built: dict[str, Any], pattern: str) -> bool:
    return any(re.search(pattern, w) for w in built["warnings"])


def unmatched(built: dict[str, Any]) -> list[str]:
    return [w for w in built["warnings"] if "matched no traced test" in w]


# trace-results-runners.test.ts:47
def test_surefire_a_displayname_test_is_reported_by_its_method_name_and_dotted_class(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "api/src/test/java/app/todo/ListTest.java",
        "\n".join(
            [
                "class ListTest {",
                "    @Test",
                '    @DisplayName("REQ-STM-001 AC-1 lists my to-dos")',
                "    void REQ_STM_001_AC1_lists_my_todos() {}",
                "",
                "    @Test",
                '    @DisplayName("REQ-STM-001 AC-1 lists only mine")',
                "    void REQ_STM_001_AC1_lists_only_mine() {}",
                "}",
                "",
            ]
        ),
    )
    commit(repo, "test: java")
    put(
        repo,
        "TEST-app.todo.ListTest.xml",
        suite(
            '<testcase name="REQ_STM_001_AC1_lists_my_todos" classname="app.todo.ListTest" time="0.1"/>',
            '<testcase name="REQ_STM_001_AC1_lists_only_mine" classname="app.todo.ListTest" time="0.1">'
            '<failure message="x"/></testcase>',
        ),
    )
    t, _ = traced(repo, "TEST-app.todo.ListTest.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "api/src/test/java/app/todo/ListTest.java::REQ-STM-001 AC-1 lists my to-dos": "pass",
        "api/src/test/java/app/todo/ListTest.java::REQ-STM-001 AC-1 lists only mine": "fail",
    }


# trace-results-runners.test.ts:81
def test_surefire_a_parameterized_displayname_test_is_reported_as_method_type_index_each_invocation_a_case(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "api/src/test/java/app/todo/NameTest.java",
        "\n".join(
            [
                "class NameTest {",
                '    @ParameterizedTest(name = "[{index}] {0}")',
                '    @ValueSource(strings = {"a b", "a!b"})',
                '    @DisplayName("REQ-STM-001 AC-2 a bad name is refused")',
                "    void REQ_STM_001_AC2_bad_name_is_refused(String name) {}",
                "",
                "    @Test",
                '    @DisplayName("REQ-STM-001 AC-2 an empty name is refused")',
                "    void REQ_STM_001_AC2_empty_name_is_refused() {}",
                "}",
                "",
            ]
        ),
    )
    commit(repo, "test: parameterized")
    put(
        repo,
        "TEST-app.todo.NameTest.xml",
        suite(
            '<testcase name="REQ_STM_001_AC2_bad_name_is_refused(String)[1]" classname="app.todo.NameTest"/>',
            '<testcase name="REQ_STM_001_AC2_bad_name_is_refused(String)[2]" classname="app.todo.NameTest">'
            "<failure/></testcase>",
            '<testcase name="REQ_STM_001_AC2_empty_name_is_refused" classname="app.todo.NameTest"/>',
        ),
    )
    t, _ = traced(repo, "TEST-app.todo.NameTest.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {
        "api/src/test/java/app/todo/NameTest.java::REQ-STM-001 AC-2 a bad name is refused": "fail",
        "api/src/test/java/app/todo/NameTest.java::REQ-STM-001 AC-2 an empty name is refused": "pass",
    }


# trace-results-runners.test.ts:117
def test_playwright_describe_titles_joined_the_class_name_without_its_directory_one_case_per_project(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/e2e/list.spec.ts",
        "\n".join(
            [
                "test.describe('REQ-STM-001 lists', () => {",
                "  test('REQ-STM-001 AC-1 shows the list', async () => {});",
                "});",
                "test('REQ-STM-001 AC-2 shows an empty state', async () => {});",
                "test('REQ-STM-002 AC-1 caps the page', async () => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: e2e")
    listed = f'<testcase name="REQ-STM-001 lists {SEP} REQ-STM-001 AC-1 shows the list" classname="list.spec.ts"'
    put(
        repo,
        "e2e-junit.xml",
        "\n".join(
            [
                "<testsuites>",
                '<testsuite name="list.spec.ts" hostname="chromium">',
                f'{listed} time="0.2"></testcase>',
                '<testcase name="REQ-STM-001 AC-2 shows an empty state" classname="list.spec.ts" time="0.2">'
                "</testcase>",
                '<testcase name="REQ-STM-002 AC-1 caps the page" classname="list.spec.ts" time="0.2"></testcase>',
                "</testsuite>",
                '<testsuite name="list.spec.ts" hostname="firefox">',
                f'{listed} time="0.2"></testcase>',
                '<testcase name="REQ-STM-001 AC-2 shows an empty state" classname="list.spec.ts" time="0">',
                "<system-out>\n<![CDATA[[[ATTACHMENT|trace.zip]]]]>\n</system-out>",
                '<error message="browserType.launch: Failed to launch the browser process." type="Error">'
                "<![CDATA[boom]]></error>",
                "</testcase>",
                '<testcase name="REQ-STM-002 AC-1 caps the page" classname="list.spec.ts" time="0"><skipped/>'
                "</testcase>",
                "</testsuite>",
                "</testsuites>",
                "",
            ]
        ),
    )
    t, _ = traced(repo, "e2e-junit.xml")
    f = "web/e2e/list.spec.ts::"
    # the same outcome in every project is that outcome; a failure in any project is a failure
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {f"{f}REQ-STM-001 AC-1 shows the list": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {f"{f}REQ-STM-001 AC-2 shows an empty state": "fail"}
    # passed in one project, skipped in another: it passed
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {f"{f}REQ-STM-002 AC-1 caps the page": "pass"}


# trace-results-runners.test.ts:169
def test_gotestsum_the_class_name_is_the_go_package_the_test_named_in_the_stacks_spelling(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "svc/internal/list/list_test.go",
        "\n".join(["package list", "", "// REQ-STM-001 AC-1", "func Test_REQ_STM_001_AC_1_Lists(t *testing.T) {}", ""]),
    )
    put(repo, "svc/go.mod", "module example.com/svc\n\ngo 1.23\n")
    commit(repo, "test: go")
    put(
        repo,
        "go.xml",
        suite(
            '<testcase classname="example.com/svc/internal/list" name="Test_REQ_STM_001_AC_1_Lists" time="0.01">'
            "</testcase>"
        ),
    )
    t, _ = traced(repo, "go.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "svc/internal/list/list_test.go::Test_REQ_STM_001_AC_1_Lists": "pass"
    }


# trace-results-runners.test.ts:197
def test_pytest_the_class_name_is_the_dotted_module_and_its_test_class(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "svc/tests/test_list.py",
        "\n".join(
            [
                "class TestList:",
                "    # REQ-STM-001 AC-1",
                "    def test_REQ_STM_001_AC_1_lists(self):",
                "        pass",
                "",
            ]
        ),
    )
    commit(repo, "test: py")
    put(
        repo,
        "py.xml",
        suite(
            '<testcase classname="tests.test_list.TestList" name="test_REQ_STM_001_AC_1_lists" time="0.01">'
            '<failure message="x"/></testcase>'
        ),
    )
    t, _ = traced(repo, "py.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "svc/tests/test_list.py::test_REQ_STM_001_AC_1_lists": "fail"
    }


# trace-results-runners.test.ts:224
def test_by_ids_a_case_whose_name_differs_maps_by_its_ids_only_when_one_test_in_its_file_names_them(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                # a computed name: the report holds the value, the source the template
                "it.each([1, 2])(`REQ-STM-001 AC-1 lists page %i`, () => {});",
                "it(`REQ-STM-001 AC-2 shows ${empty}`, () => {});",
                "",
            ]
        ),
    )
    put(
        repo,
        "web/b.test.ts",
        "\n".join(
            ["it('REQ-STM-002 AC-1 caps at 50', () => {});", "it('REQ-STM-002 AC-1 caps at 100', () => {});", ""]
        ),
    )
    commit(repo, "test: computed names")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ_STM_001_AC2 shows nothing"/>',
            # two tests of b name REQ-STM-002 AC-1: a case matching neither by name is not given to either
            '<testcase classname="web/b.test.ts" name="REQ-STM-002 AC-1 caps at 75"><failure/></testcase>',
        ),
    )
    t, built = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {"web/a.test.ts::REQ-STM-001 AC-2 shows ${empty}": "pass"}
    assert no_results(t, "REQ-STM-002", "REQ-STM-002/AC-1")
    # it.each is read as a test since DEV-230 (its template matches no case here); it and b's two have no result
    assert warned(built, r"3 of 4 traced tests have no result in the test report")


# trace-results-runners.test.ts:266
def test_merges_the_reports_and_warns_about_the_traced_tests_none_of_them_reports(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\nit('REQ-STM-001 AC-2 empty', () => {});\n")
    put(repo, "web/b.test.ts", "it('REQ-STM-002 AC-1 caps', () => {});\n")
    commit(repo, "test: two files")
    put(repo, "unit.xml", suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"/>'))
    put(
        repo, "e2e.xml", suite('<testcase classname="web/b.test.ts" name="REQ-STM-002 AC-1 caps"><failure/></testcase>')
    )
    t, built = traced(repo, "unit.xml", "e2e.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 lists": "pass"}
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"web/b.test.ts::REQ-STM-002 AC-1 caps": "fail"}
    assert warned(built, r"1 of 3 traced tests have no result in the test reports")


# trace-results-runners.test.ts:297 (exit code 2 is the UsageError; "says nothing" is no warning)
def test_refuses_a_missing_report_among_several_and_says_nothing_when_every_traced_test_has_a_result(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    commit(repo, "test: a")
    put(repo, "unit.xml", suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"/>'))
    with pytest.raises(UsageError, match=r"test report nope\.xml not found"):
        trace_build(repo, None, results=["unit.xml", "nope.xml"])
    _, built = traced(repo, "unit.xml")
    assert built["warnings"] == []


# trace-results-runners.test.ts:321
def test_warns_loudly_when_no_traced_test_has_a_result_at_all(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    commit(repo, "test: a")
    put(repo, "other.xml", suite('<testcase classname="web/z.test.ts" name="something else"/>'))
    _, built = traced(repo, "other.xml")
    assert warned(built, r"1 of 1 traced tests have no result in the test report")
    assert mentions(built, r"no traced test matched")


# trace-results-runners.test.ts:333
def test_go_the_package_is_the_module_path_from_go_mod_plus_the_directory_the_root_package_too(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "api/go.mod", "module github.com/acme/todo-api\n\ngo 1.23\n")
    put(
        repo,
        "api/internal/list/list_test.go",
        "package list\n\n// REQ-STM-001 AC-1\nfunc Test_REQ_STM_001_AC_1_Lists(t *testing.T) {}\n",
    )
    put(repo, "tool/go.mod", "module example.com/tool\n")
    put(
        repo,
        "tool/tool_test.go",
        "package tool\n\n// REQ-STM-002 AC-1\nfunc Test_REQ_STM_002_AC_1_Caps(t *testing.T) {}\n",
    )
    commit(repo, "test: go modules")
    put(
        repo,
        "go.xml",
        suite(
            '<testcase classname="github.com/acme/todo-api/internal/list" name="Test_REQ_STM_001_AC_1_Lists"/>',
            '<testcase classname="example.com/tool" name="Test_REQ_STM_002_AC_1_Caps"><failure/></testcase>',
            # another module's package that ends in the same directory is not this one
            '<testcase classname="example.com/other/internal/list" name="Test_REQ_STM_001_AC_1_Lists"><failure/>'
            "</testcase>",
        ),
    )
    t, _ = traced(repo, "go.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "api/internal/list/list_test.go::Test_REQ_STM_001_AC_1_Lists": "pass"
    }
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"tool/tool_test.go::Test_REQ_STM_002_AC_1_Caps": "fail"}


# trace-results-runners.test.ts:367
def test_a_case_that_would_place_in_two_traced_files_goes_to_neither_and_the_warning_counts_it(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    for m in ("api", "worker"):
        put(repo, f"{m}/tests/test_list.py", "# REQ-STM-001 AC-1\ndef test_REQ_STM_001_AC_1_lists():\n    pass\n")
    commit(repo, "test: two modules")
    put(repo, "py.xml", suite('<testcase classname="tests.test_list" name="test_REQ_STM_001_AC_1_lists"/>'))
    t, built = traced(repo, "py.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1")
    assert mentions(built, r"1 case of the test report names more than one traced file")


# trace-results-runners.test.ts:386
def test_a_file_attribute_places_a_case_by_itself_a_pytest_module_at_the_rootdir_a_nested_surefire_class(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    put(repo, "web/b.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    put(repo, "svc/test_page.py", "class TestPage:\n    # REQ-STM-002 AC-1\n    def test_caps(self):\n        pass\n")
    put(
        repo,
        "api/src/test/java/app/EmptyTest.java",
        "\n".join(
            [
                "class EmptyTest {",
                "  class Nested {",
                "    @Test",
                '    @DisplayName("REQ-STM-001 AC-2 shows an empty state")',
                "    void empty() {}",
                "  }",
                "}",
                "",
            ]
        ),
    )
    commit(repo, "test: placements")
    put(
        repo,
        "r.xml",
        suite(
            # the file attribute names a.test.ts; the classname (b's) is not read
            '<testcase file="web/a.test.ts" classname="web/b.test.ts" name="REQ-STM-001 AC-1 lists"><failure/>'
            "</testcase>",
            '<testcase classname="test_page.TestPage" name="test_caps"/>',
            '<testcase classname="app.EmptyTest$Nested" name="empty"/>',
        ),
    )
    t, _ = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 lists": "fail"}
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"svc/test_page.py::test_caps": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {
        "api/src/test/java/app/EmptyTest.java::REQ-STM-001 AC-2 shows an empty state": "pass"
    }


# trace-results-runners.test.ts:432
def test_only_one_tests_cases_count_a_title_two_declarations_of_the_file_carry_gets_no_result(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "// REQ-STM-001 AC-1",
                "it.skip('lists', () => {});",
                "describe('legacy', () => { it('lists', () => {}); });",
                "",
            ]
        ),
    )
    commit(repo, "test: a skipped test and a legacy namesake")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="lists"><skipped/></testcase>',
            '<testcase classname="web/a.test.ts" name="legacy &gt; lists"/>',
        ),
    )
    t, _ = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1")


# trace-results-runners.test.ts:457
def test_a_name_that_holds_a_separator_still_matches_captured_output_is_not_read_for_an_outcome(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/e2e/a.spec.ts", "test('REQ-STM-001 AC-1 shows A > B', async () => {});\n")
    commit(repo, "test: a > in a name")
    put(
        repo,
        "r.xml",
        suite(
            f'<testcase classname="a.spec.ts" name="lists {SEP} REQ-STM-001 AC-1 shows A &gt; B">'
            "<system-out>log line: <error at 3</system-out></testcase>"
        ),
    )
    t, _ = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/e2e/a.spec.ts::REQ-STM-001 AC-1 shows A > B": "pass"}


# trace-results-runners.test.ts:474
def test_by_ids_an_untraced_test_whose_own_name_carries_the_same_ids_makes_them_ambiguous(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(["it(`REQ-STM-001 AC-1 lists ${n}`, () => {});", "it('REQ_STM_001_AC1 legacy', () => {});", ""]),
    )
    commit(repo, "test: a template and a stack-spelled namesake")
    put(
        repo,
        "r.xml",
        suite('<testcase classname="web/a.test.ts" name="REQ_STM_001_AC1 legacy"><failure/></testcase>'),
    )
    t, _ = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1")


# trace-results-runners.test.ts:497 (`--json`'s traceability and warnings are the returned dict's)
def test_results_takes_a_directory_its_xml_files_not_below_it_and_the_warnings_are_returned(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it('REQ-STM-001 AC-1 lists', () => {});\n")
    put(repo, "web/b.test.ts", "it('REQ-STM-002 AC-1 caps', () => {});\n")
    put(repo, "web/c.test.ts", "it('REQ-STM-001 AC-2 empty', () => {});\n")
    commit(repo, "test: three")
    put(repo, "reports/TEST-a.xml", suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"/>'))
    put(
        repo,
        "reports/TEST-b.xml",
        suite('<testcase classname="web/b.test.ts" name="REQ-STM-002 AC-1 caps"><failure/></testcase>'),
    )
    put(repo, "reports/notes.txt", "not a report\n")
    put(repo, "reports/old/TEST-c.xml", suite('<testcase classname="web/c.test.ts" name="REQ-STM-001 AC-2 empty"/>'))
    built = trace_build(repo, None, results=["reports"])
    t = built["traceability"]
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 lists": "pass"}
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"web/b.test.ts::REQ-STM-002 AC-1 caps": "fail"}
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-2")
    warnings = built["warnings"]
    assert len(warnings) == 1
    assert re.match(r"1 of 3 traced tests have no result in the test report", warnings[0])


# The integrator's direction of 2026-11-09 (testharness2 items 8, 9): each runner's case is normalised to
# <repo-relative file>::<title>. Fixtures shaped like CHG-0001's reports.
def surefire(*cases: str) -> str:
    body = "\n".join(cases)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<testsuite xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:noNamespaceSchemaLocation='
        '"https://maven.apache.org/surefire/maven-surefire-plugin/xsd/surefire-test-report.xsd" version="3.0.2" '
        f'name="app.todo.auth.SignUpApiTest" tests="{len(cases)}">\n'
        '  <properties><property name="java.version" value="21"/></properties>\n'
        f"{body}\n</testsuite>\n"
    )


def auth_vitest(*cases: str) -> str:
    return vitest("tests/component/auth.test.tsx", *cases, host="Aloks-MacBook-Pro.local")


def playwright(suites: dict[str, list[str]]) -> str:
    body = "\n".join(
        f'<testsuite name="auth.spec.ts" hostname="{project}">\n' + "\n".join(cases) + "\n</testsuite>"
        for project, cases in suites.items()
    )
    return f'<testsuites id="" name="" tests="3">\n{body}\n</testsuites>\n'


JAVA = "\n".join(
    [
        "class SignUpApiTest {",
        "    @Test",
        '    @DisplayName("REQ-STM-001 AC-1 the new account can log in")',
        "    void REQ_STM_001_AC1_new_account_can_log_in() {}",
        "",
        "    @Test",
        '    @DisplayName("REQ-STM-001 AC-2 a duplicate is refused")',
        "    void REQ_STM_001_AC2_duplicate_is_refused() {}",
        "}",
        "",
    ]
)
E2E_TITLE = "REQ-STM-002 AC-1 a fresh browser opens /signup directly, signs up, then logs in"


def full_stack(repo: Path) -> None:
    put(repo, "api/pom.xml", "<project/>\n")
    put(repo, "api/src/test/java/app/todo/auth/SignUpApiTest.java", JAVA)
    # the same class under a directory that is no module (no build file): never a Surefire file
    put(repo, "tools/src/test/java/app/todo/auth/SignUpApiTest.java", JAVA)
    put(repo, "web/package.json", "{}\n")
    put(repo, "web/vitest.config.ts", "export default {};\n")
    put(repo, "web/playwright.config.ts", "export default { testDir: './e2e' };\n")
    put(
        repo,
        "web/tests/component/auth.test.tsx",
        "describe('Sign up screen S1', () => {\n"
        "  it('REQ-STM-001 AC-1 a signed-out visitor sees the form', () => {});\n"
        "  it('REQ-STM-001 AC-2 caps a > b', () => {});\n});\n",
    )
    put(
        repo,
        "web/e2e/auth.spec.ts",
        "test.describe('sign up, log in, log out', () => {\n  test('" + E2E_TITLE + "', async () => {});\n});\n",
    )
    commit(repo, "test: api, component and e2e")


def key_java(title: str) -> str:
    return f"api/src/test/java/app/todo/auth/SignUpApiTest.java::{title}"


# trace-results-runners.test.ts:591
def test_surefire_a_method_name_resolves_through_the_displayname_of_the_modules_test_source_and_the_phrased_form(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    full_stack(repo)
    put(
        repo,
        "TEST-default.xml",
        surefire(
            '<testcase name="REQ_STM_001_AC1_new_account_can_log_in" classname="app.todo.auth.SignUpApiTest" '
            'time="0.1"/>'
        ),
    )
    # usePhrasedTestCaseMethodName=true: the display name is the case's name
    put(
        repo,
        "TEST-phrased.xml",
        surefire(
            '<testcase name="REQ-STM-001 AC-2 a duplicate is refused" classname="app.todo.auth.SignUpApiTest" '
            'time="0.1"><failure message="x"/></testcase>'
        ),
    )
    t, _ = traced(repo, "TEST-default.xml", "TEST-phrased.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        key_java("REQ-STM-001 AC-1 the new account can log in"): "pass"
    }
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {
        key_java("REQ-STM-001 AC-2 a duplicate is refused"): "fail"
    }


# trace-results-runners.test.ts:624 (upstream's toMatchObject: the named key, other keys allowed)
def test_vitest_the_class_name_is_relative_to_the_vitest_root_and_the_title_follows_the_separator(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    full_stack(repo)
    put(
        repo,
        "component-junit.xml",
        auth_vitest(
            '<testcase classname="tests/component/auth.test.tsx" '
            'name="Sign up screen S1 &gt; REQ-STM-001 AC-1 a signed-out visitor sees the form" time="0.01"/>',
            '<testcase classname="tests/component/auth.test.tsx" '
            'name="Sign up screen S1 &gt; REQ-STM-001 AC-2 caps a &gt; b" time="0.01"/>',
        ),
    )
    t, _ = traced(repo, "component-junit.xml")
    ac1 = results(t, "REQ-STM-001", "REQ-STM-001/AC-1")
    assert ac1["web/tests/component/auth.test.tsx::REQ-STM-001 AC-1 a signed-out visitor sees the form"] == "pass"
    ac2 = results(t, "REQ-STM-001", "REQ-STM-001/AC-2")
    assert ac2["web/tests/component/auth.test.tsx::REQ-STM-001 AC-2 caps a > b"] == "pass"


# trace-results-runners.test.ts:645
def test_three_reports_merge_playwrights_file_is_under_its_testdir_and_a_failure_in_one_project_fails_the_test(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    full_stack(repo)
    put(
        repo,
        "TEST-api.xml",
        surefire('<testcase name="REQ_STM_001_AC1_new_account_can_log_in" classname="app.todo.auth.SignUpApiTest"/>'),
    )
    put(
        repo,
        "component-junit.xml",
        auth_vitest(
            '<testcase classname="tests/component/auth.test.tsx" '
            'name="Sign up screen S1 &gt; REQ-STM-001 AC-1 a signed-out visitor sees the form"/>'
        ),
    )
    e2e = f'<testcase classname="auth.spec.ts" name="sign up, log in, log out {SEP} {E2E_TITLE}" time="1"></testcase>'
    put(
        repo,
        "e2e-junit.xml",
        playwright(
            {
                "chromium": [e2e],
                "webkit": [e2e],
                "firefox": [
                    f'<testcase classname="auth.spec.ts" name="sign up, log in, log out {SEP} {E2E_TITLE}" time="0">'
                    '<error message="browserType.launch: Failed to launch the browser process."/></testcase>'
                ],
            }
        ),
    )
    t, built = traced(repo, "TEST-api.xml", "component-junit.xml", "e2e-junit.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        key_java("REQ-STM-001 AC-1 the new account can log in"): "pass",
        "web/tests/component/auth.test.tsx::REQ-STM-001 AC-1 a signed-out visitor sees the form": "pass",
    }
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {f"web/e2e/auth.spec.ts::{E2E_TITLE}": "fail"}
    assert warned_text(
        built,
        f"results differ between runs: web/e2e/auth.spec.ts::{E2E_TITLE}: fail (firefox), pass (chromium, webkit); "
        "counted as fail",
    )


# trace-results-runners.test.ts:696
def test_a_runner_before_the_path_names_the_runner_and_an_unmatched_case_is_listed_with_the_closest_known_key(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    full_stack(repo)
    # a Playwright report without its usual root element
    other = "REQ-STM-002 AC-1 a fresh browser opens /signup, signs up and logs in"
    put(
        repo,
        "e2e.xml",
        '<testsuite name="auth.spec.ts" hostname="chromium">\n'
        f'<testcase classname="auth.spec.ts" name="sign up, log in, log out {SEP} {E2E_TITLE}"/>\n'
        f'<testcase classname="auth.spec.ts" name="sign up, log in, log out {SEP} {other}"/>\n'
        "</testsuite>\n",
    )
    t, built = traced(repo, "playwright:e2e.xml")
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {f"web/e2e/auth.spec.ts::{E2E_TITLE}": "pass"}
    assert warned_text(
        built,
        f'test case matched no traced test: web/e2e/auth.spec.ts {SEP} "sign up, log in, log out {SEP} {other}" '
        f"(closest: web/e2e/auth.spec.ts::{E2E_TITLE})",
    )


# trace-results-runners.test.ts:714
def test_go_two_test_files_of_one_package_each_take_their_cases_and_an_empty_report_directory_is_refused(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "svc/go.mod", 'module "example.com/svc"\n')
    put(repo, "svc/a_test.go", "package svc\n\n// REQ-STM-001 AC-1\nfunc Test_REQ_STM_001_AC_1_A(t *testing.T) {}\n")
    put(repo, "svc/b_test.go", "package svc\n\n// REQ-STM-001 AC-2\nfunc Test_REQ_STM_001_AC_2_B(t *testing.T) {}\n")
    commit(repo, "test: one package, two files")
    put(
        repo,
        "go.xml",
        suite(
            '<testcase classname="example.com/svc" name="Test_REQ_STM_001_AC_1_A"/>',
            '<testcase classname="example.com/svc" name="Test_REQ_STM_001_AC_2_B/subtest"><failure/></testcase>',
        ),
    )
    t, _ = traced(repo, "go.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"svc/a_test.go::Test_REQ_STM_001_AC_1_A": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {"svc/b_test.go::Test_REQ_STM_001_AC_2_B": "fail"}
    put(repo, "empty/notes.txt", "x\n")
    with pytest.raises(UsageError, match=r"test report directory empty holds no \.xml file"):
        trace_build(repo, None, results=["empty"])


# trace-templates.test.ts:60
def test_it_each_with_a_multi_line_table_the_title_after_the_table_is_declared_and_its_cases_match_it(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/package.json", "{}\n")
    put(
        repo,
        "web/tests/list.test.ts",
        "\n".join(
            [
                "describe('List', () => {",
                "  it.each([",
                "    ['a', 1],",
                "    ['b', 2],",
                "  ])('REQ-STM-001 AC-1 lists %s with %i rows', (name, n) => {});",
                "});",
                "",
            ]
        ),
    )
    commit(repo, "test: each")
    put(
        repo,
        "vitest.xml",
        vitest(
            "tests/list.test.ts",
            '<testcase classname="tests/list.test.ts" name="List &gt; REQ-STM-001 AC-1 lists a with 1 rows"/>',
            '<testcase classname="tests/list.test.ts" name="List &gt; REQ-STM-001 AC-1 lists b with 2 rows">'
            "<failure/></testcase>",
        ),
    )
    t, built = traced(repo, "vitest.xml")
    key = "web/tests/list.test.ts::REQ-STM-001 AC-1 lists %s with %i rows"
    assert declared(t, "REQ-STM-001", "REQ-STM-001/AC-1") == [key]
    # one of its cases failed: the test fails
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {key: "fail"}
    assert unmatched(built) == []


# trace-templates.test.ts:94
def test_the_title_on_the_line_after_it_each_test_each_name_keys_percent_j_and_a_literal_percent(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "it.each(ROWS.map((r) => [r, f(r)]))(",
                "  'REQ-STM-001 AC-2 shows %j as empty',",
                "  async (row) => {},",
                ");",
                "test.each([{ max: 50 }])('REQ-STM-002 AC-1 caps at $max rows, 100%% of them', ({ max }) => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: each")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 shows {&quot;a&quot;:[1,2]} as empty"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 shows &quot;x&quot; as empty"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-002 AC-1 caps at 50 rows, 100% of them"/>',
        ),
    )
    t, built = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {
        "web/a.test.ts::REQ-STM-001 AC-2 shows %j as empty": "pass"
    }
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {
        "web/a.test.ts::REQ-STM-002 AC-1 caps at $max rows, 100%% of them": "pass"
    }
    assert unmatched(built) == []


# trace-templates.test.ts:128
def test_playwright_a_template_literal_in_a_loop_run_per_project_after_the_separator(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(repo, "web/playwright.config.ts", "export default { testDir: './e2e' };\n")
    put(
        repo,
        "web/e2e/nav.spec.ts",
        "\n".join(
            [
                "test.describe('nav', () => {",
                "  for (const address of ['/nope', '/a/b']) {",
                "    test(`REQ-STM-001 AC-1 opening ${address} lands on ${home()}`, async ({ page }) => {});",
                "  }",
                "});",
                "",
            ]
        ),
    )
    commit(repo, "test: e2e")

    def c(n: str, body: str = "") -> str:
        return (
            f'<testcase classname="nav.spec.ts" name="nav {SEP} REQ-STM-001 AC-1 opening {n} lands on /todos">'
            f"{body}</testcase>"
        )

    put(
        repo,
        "e2e.xml",
        f'<testsuites id="" name="" tests="4">\n<testsuite name="nav.spec.ts" hostname="chromium">\n{c("/nope")}\n'
        f'{c("/a/b")}\n</testsuite>\n<testsuite name="nav.spec.ts" hostname="webkit">\n{c("/nope")}\n'
        f"{c('/a/b', '<failure/>')}\n</testsuite>\n</testsuites>\n",
    )
    t, built = traced(repo, "e2e.xml")
    key = "web/e2e/nav.spec.ts::REQ-STM-001 AC-1 opening ${address} lands on ${home()}"
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {key: "fail"}
    ac = t["requirements"][0]["acceptanceCriteria"][0]
    assert ac["projects"] == {key: {"chromium": "pass", "webkit": "fail"}}
    assert unmatched(built) == []


# trace-templates.test.ts:159
def test_a_literal_title_wins_over_a_template_a_case_two_templates_match_is_given_to_none_and_reported(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "it('REQ-STM-001 AC-1 lists x', () => {});",
                "it.each(['y'])('REQ-STM-001 AC-1 lists %s', (v) => {});",
                "it.each(['p'])('REQ-STM-002 AC-1 caps %s', (v) => {});",
                "it.each(['q'])('REQ-STM-002 AC-1 %s page', (v) => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: each")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists x"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists y"><failure/></testcase>',
            # both "caps %s" and "%s page" match this one: no guess
            '<testcase classname="web/a.test.ts" name="REQ-STM-002 AC-1 caps the page"/>',
        ),
    )
    t, built = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "web/a.test.ts::REQ-STM-001 AC-1 lists x": "pass",
        "web/a.test.ts::REQ-STM-001 AC-1 lists %s": "fail",
    }
    assert no_results(t, "REQ-STM-002", "REQ-STM-002/AC-1")
    found = unmatched(built)
    assert len(found) == 1
    assert '"REQ-STM-002 AC-1 caps the page" (matches 2 template titles:' in found[0]


# trace-templates.test.ts:194
def test_no_guesses_a_title_of_placeholders_alone_and_percent_s_or_dollar_x_outside_each_stay_literal(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "// REQ-STM-001 AC-1",
                "it.each(['REQ-STM-001 AC-1 lists'])('%s', (v) => {});",
                "it('REQ-STM-001 AC-2 costs $5 for 100%s', () => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: each")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 costs $5 for 100%s"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 costs $9 for 100 tries"/>',
        ),
    )
    t, built = traced(repo, "r.xml")
    # "%s" alone would match any case of the file: not a pattern (the ID fallback still applies, as before)
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::%s": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {
        "web/a.test.ts::REQ-STM-001 AC-2 costs $5 for 100%s": "pass"
    }
    found = unmatched(built)
    assert len(found) == 1
    assert '"REQ-STM-001 AC-2 costs $9 for 100 tries"' in found[0]


# trace-templates.test.ts:229
def test_a_template_over_the_size_budget_is_not_a_pattern_and_says_so_with_how_to_fix_it(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    long = "REQ-STM-001 AC-1 " + "word " * 220 + "%s"
    put(repo, "web/a.test.ts", "it.each(['x'])('" + long + "', (v) => {});\n")
    commit(repo, "test: each")
    put(repo, "r.xml", suite('<testcase classname="web/a.test.ts" name="' + long.replace("%s", "x", 1) + '"/>'))
    t, built = traced(repo, "r.xml")
    # its own IDs still trace it, and the ID fallback still gives its result
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {f"web/a.test.ts::{long}": "pass"}
    assert warned(
        built,
        r"web/a\.test\.ts:L1: the template title is too long to match its results by pattern "
        r"\(over 1000 characters or 20 placeholders\): shorten it",
    )


# trace-templates.test.ts:249
def test_an_it_each_whose_title_cannot_be_read_is_reported_never_guessed(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(["it.each(ROWS)(TITLE, (v) => {});", "it('REQ-STM-001 AC-1 lists', () => {});", ""]),
    )
    commit(repo, "test: each")
    _, built = traced(repo)
    assert warned(
        built,
        r"web/a\.test\.ts:L1: an \.each test whose title is not a string literal within 8192 characters of it is not "
        r"read: write its title as a string",
    )


# trace-templates.test.ts:267
def test_a_placeholder_never_spans_the_runners_separator_a_nested_case_is_not_a_templates(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "it(`REQ-STM-001 AC-1 opens ${p}`, () => {});",
                "describe('Outer', () => {",
                "  it.each(['a'])('REQ-STM-001 AC-2 shows %s', (v) => {});",
                "});",
                "",
            ]
        ),
    )
    commit(repo, "test: sep")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 opens 1 &gt; dyn"><failure/></testcase>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 opens /x"/>',
            '<testcase classname="web/a.test.ts" name="Outer &gt; REQ-STM-001 AC-2 shows a"/>',
        ),
    )
    t, built = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 opens ${p}": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {"web/a.test.ts::REQ-STM-001 AC-2 shows %s": "pass"}
    found = unmatched(built)
    assert len(found) == 1
    assert '"REQ-STM-001 AC-1 opens 1 > dyn"' in found[0]


# trace-templates.test.ts:300 (`--json`'s traceability and counts are the returned dict's; toMatchObject: named keys)
def test_a_title_on_the_line_after_it_is_read_so_its_case_is_never_a_templates(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "// REQ-STM-001 AC-1",
                "it.each(['a'])('%s is valid', (v) => {});",
                "it(",
                "  'email is valid',",
                "  () => {},",
                ");",
                "",
            ]
        ),
    )
    commit(repo, "test: next line")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="a is valid"/>',
            '<testcase classname="web/a.test.ts" name="email is valid"><failure/></testcase>',
        ),
    )
    j = trace_build(repo, None, results=["r.xml"])
    assert results(j["traceability"], "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::%s is valid": "pass"}
    counted = j["counts"]["results"]
    assert {k: counted[k] for k in ("traced", "untraced", "unmatched")} == {"traced": 1, "untraced": 1, "unmatched": 0}


# trace-templates.test.ts:331
def test_a_file_with_a_test_whose_title_is_not_a_string_matches_no_template_and_says_so(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "it.each(['a'])('REQ-STM-001 AC-1 lists %s', (v) => {});",
                "it.each(['b'])('REQ-STM-001 AC-1 shows %s', (v) => {});",
                "for (const name of NAMES) it(name, () => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: computed")
    put(repo, "r.xml", suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists a"/>'))
    t, built = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1")
    assert warned(
        built,
        r"web/a\.test\.ts:L3: a test whose title is not a string literal is not read, so the template titles of its "
        r"file match no case: write its title as a string",
    )


# trace-templates.test.ts:356
def test_an_each_title_that_is_an_expression_not_a_string_is_reported_and_not_read(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it.each(rows)('REQ-STM-001 AC-1 ' + label, (v) => {});\n")
    commit(repo, "test: expr")
    t, built = traced(repo)
    assert declared(t, "REQ-STM-001", "REQ-STM-001/AC-1") == []
    assert warned(built, r"web/a\.test\.ts:L1: an \.each test whose title")


# trace-templates.test.ts:365
def test_modifiers_type_arguments_skipif_runif_and_test_for_are_read_like_each(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "it.each<[string, Array<number>]>([['a', [1]]])('REQ-STM-002 AC-1 caps %s', (v) => {});",
                "test.skipIf(process.env.CI).each([1])('REQ-STM-001 AC-2 empty %i', (v) => {});",
                "test.for([1])('REQ-STM-001 AC-1 lists %i', ([v]) => {});",
                "it.only.each([1])('REQ-STM-001 AC-1 only %i', (v) => {});",
                "test.concurrent.each([1])('REQ-STM-001 AC-1 concurrent %i', (v) => {});",
                "it.skip.each([1])('REQ-STM-001 AC-1 skip %i', (v) => {});",
                "test.sequential.each([1])('REQ-STM-001 AC-1 sequential %i', (v) => {});",
                "test.fails.each([1])('REQ-STM-001 AC-1 fails %i', (v) => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: forms")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-002 AC-1 caps a"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 empty 1"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists 1"/>',
        ),
    )
    t, _ = traced(repo, "r.xml")
    assert len(declared(t, "REQ-STM-001", "REQ-STM-001/AC-1")) == 6
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 lists %i": "pass"}
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {"web/a.test.ts::REQ-STM-001 AC-2 empty %i": "pass"}
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"web/a.test.ts::REQ-STM-002 AC-1 caps %s": "pass"}


# trace-templates.test.ts:405
def test_an_each_form_the_reader_does_not_know_is_reported_never_dropped_silently(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "test.skipIf(a(b())).each([1])('REQ-STM-001 AC-1 x %i', () => {});\n")
    commit(repo, "test: unknown")
    _, built = traced(repo)
    assert warned(built, r"web/a\.test\.ts:L1: an \.each test whose title")


# trace-templates.test.ts:417
def test_rows_of_one_each_test_that_differ_are_not_runs_that_disagree(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "it.each([1, 2])('REQ-STM-001 AC-1 lists %i', (v) => {});\n")
    commit(repo, "test: rows")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists 1"/>',
            '<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 lists 2"><failure/></testcase>',
        ),
    )
    t, built = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::REQ-STM-001 AC-1 lists %i": "fail"}
    assert not mentions(built, r"results differ between runs")


# trace-templates.test.ts:436 (the printed count line is `count_lines`'s; no command prints it, D-51)
def test_a_case_naming_two_files_keeps_the_one_whose_literal_title_it_is_one_naming_two_literal_titles_is_unmatched(
    change: Callable[..., Path],
) -> None:
    from sdlc_state.trace_build import count_lines

    repo = specced(change, REQS)
    put(repo, "a/web/x.test.ts", "it('REQ-STM-001 AC-1 lists q', () => {});\nit('plain', () => {});\n")
    put(repo, "b/web/x.test.ts", "it.each(['q'])('REQ-STM-001 AC-1 lists %s', (v) => {});\nit('plain', () => {});\n")
    commit(repo, "test: two files")
    put(
        repo,
        "r.xml",
        suite(
            '<testcase classname="web/x.test.ts" name="REQ-STM-001 AC-1 lists q"/>',
            '<testcase classname="web/x.test.ts" name="plain"/>',
        ),
    )
    j = trace_build(repo, None, results=["r.xml"])
    assert results(j["traceability"], "REQ-STM-001", "REQ-STM-001/AC-1") == {
        "a/web/x.test.ts::REQ-STM-001 AC-1 lists q": "pass"
    }
    counted = j["counts"]["results"]
    assert {k: counted[k] for k in ("traced", "unmatched", "outside", "ambiguous")} == {
        "traced": 1,
        "unmatched": 1,
        "outside": 0,
        "ambiguous": 1,
    }
    _, built = traced(repo, "r.xml")
    assert "of those that matched no test, 1 named several files or templates" in count_lines(built["counts"])


# trace-templates.test.ts:468
def test_a_case_name_over_4096_characters_is_never_tried_against_a_template(change: Callable[..., Path]) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "it.each(['x'])('REQ-STM-001 AC-1 lists %s', (v) => {});\nit('REQ-STM-001 AC-1 other', () => {});\n",
    )
    commit(repo, "test: long")
    long = "REQ-STM-001 AC-1 lists " + "x" * 4100
    put(repo, "r.xml", suite('<testcase classname="web/a.test.ts" name="' + long + '"/>'))
    j = trace_build(repo, None, results=["r.xml"])
    assert no_results(j["traceability"], "REQ-STM-001", "REQ-STM-001/AC-1")
    assert j["counts"]["results"]["unmatched"] == 1


A1 = "// REQ-STM-001 AC-1"
B1 = "// REQ-STM-002 AC-1"
CASES = [
    '<testcase classname="web/a.test.ts" name="total a ok"/>',
    '<testcase classname="web/a.test.ts" name="total b ok"><failure/></testcase>',
]


# trace-templates.test.ts:491 (upstream's loop: one scratch repository per form)
@pytest.mark.parametrize(
    "other",
    [
        "it('total ' + label + ' ok', () => {});",
        "it.each(rows)(TITLE, () => {});",
        "it('x', () => {}); it(name, () => {});",
    ],
)
def test_a_file_with_a_test_it_cannot_read_matches_no_template(change: Callable[..., Path], other: str) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "\n".join([B1, other, A1, "it(`total ${x} ok`, () => {});", ""]))
    commit(repo, "test: unread")
    put(repo, "r.xml", suite(*CASES))
    t, built = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1"), other
    assert no_results(t, "REQ-STM-002", "REQ-STM-002/AC-1"), other
    assert warned(
        built,
        r"web/a\.test\.ts:L2: a test whose title is not a string literal is not read, so the template titles of its "
        r"file match no case",
    ), other


# trace-templates.test.ts:510
def test_a_template_literal_title_over_two_lines_is_declared_a_case_both_templates_match_goes_to_neither(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join([B1, "it(`total ${y}", "  ok`, () => {});", A1, "it(`total ${x} ok`, () => {});", ""]),
    )
    commit(repo, "test: two lines")
    put(
        repo,
        "r.xml",
        suite(CASES[0], '<testcase classname="web/a.test.ts" name="total b&#10;  ok"><failure/></testcase>'),
    )
    t, _ = traced(repo, "r.xml")
    assert declared(t, "REQ-STM-002", "REQ-STM-002/AC-1") == ["web/a.test.ts::total ${y}\n  ok"]
    assert no_results(t, "REQ-STM-002", "REQ-STM-002/AC-1")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::total ${x} ok": "pass"}


# trace-templates.test.ts:538
def test_skipif_with_a_call_in_it_is_read_and_it_in_a_comment_does_not_turn_templates_off(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        "\n".join(
            [
                "// call it(foo) later",
                B1,
                "it.skipIf(isWin()).each([1])('REQ-STM-002 AC-1 caps %i', (v) => {});",
                A1,
                "it(`total ${x} ok`, () => {});",
                "",
            ]
        ),
    )
    commit(repo, "test: skipIf")
    put(
        repo,
        "r.xml",
        suite(CASES[0], '<testcase classname="web/a.test.ts" name="REQ-STM-002 AC-1 caps 1"/>'),
    )
    t, _ = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-1") == {"web/a.test.ts::total ${x} ok": "pass"}
    assert results(t, "REQ-STM-002", "REQ-STM-002/AC-1") == {"web/a.test.ts::REQ-STM-002 AC-1 caps %i": "pass"}


# trace-templates.test.ts:572 (its first loop, one scratch repository per form)
@pytest.mark.parametrize(
    "form",
    [
        "it<Ctx>('REQ-STM-001 AC-2 a works', ({ foo }) => {});",
        "test.fail('REQ-STM-001 AC-2 a works', () => {});",
        "test.fixme('REQ-STM-001 AC-2 a works', () => {});",
        "it.failing('REQ-STM-001 AC-2 a works', () => {});",
        "xit('REQ-STM-001 AC-2 a works', () => {});",
        "fit('REQ-STM-001 AC-2 a works', () => {});",
        "xtest('REQ-STM-001 AC-2 a works', () => {});",
        "it<Array<string>>('REQ-STM-001 AC-2 a works', () => {});",
        "it<(x: number) => void>('REQ-STM-001 AC-2 a works', () => {});",
        "/* a */ /* b */ it('REQ-STM-001 AC-2 a works', () => {});",
    ],
)
def test_typed_xit_fit_xtest_and_fail_fixme_failing_tests_are_read(change: Callable[..., Path], form: str) -> None:
    repo = specced(change, REQS)
    put(repo, "web/a.test.ts", "\n".join([form, "it(`REQ-STM-001 AC-1 ${b} works`, () => {});", ""]))
    commit(repo, "test: forms")
    put(
        repo,
        "r.xml",
        suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-2 a works"><failure/></testcase>'),
    )
    t, _ = traced(repo, "r.xml")
    assert results(t, "REQ-STM-001", "REQ-STM-001/AC-2") == {"web/a.test.ts::REQ-STM-001 AC-2 a works": "fail"}, form
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1"), form


# trace-templates.test.ts:572 (its second loop, one scratch repository per form)
@pytest.mark.parametrize(
    "form",
    [
        "it<Ctx>(name, () => {});",
        "test.fail(name, () => {});",
        "/* x */ it(name, () => {});",
        "it<Array<string>>(name, () => {});",
        "/* a */ /* b */ it(name, () => {});",
    ],
)
def test_typed_tests_titled_by_a_name_turn_templates_off(change: Callable[..., Path], form: str) -> None:
    repo = specced(change, REQS)
    put(
        repo,
        "web/a.test.ts",
        # a second test of AC-1 keeps the ID fallback from giving the case to the template test
        "\n".join(
            [form, "it(`REQ-STM-001 AC-1 ${b} works`, () => {});", "it('REQ-STM-001 AC-1 other', () => {});", ""]
        ),
    )
    commit(repo, "test: forms")
    put(repo, "r.xml", suite('<testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 x works"/>'))
    t, built = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1"), form
    assert mentions(built, r"L1: a test whose title is not a string literal is not read"), form


# trace.test.ts:138
def test_results_records_each_tests_result_from_a_junit_report(change: Callable[..., Path]) -> None:
    repo = statements(change)
    put(
        repo,
        "report.xml",
        "\n".join(
            [
                '<testsuites><testsuite name="StatementsTest" tests="3" failures="1">',
                '  <testcase classname="acme.StatementsTest" name="listsLastTwelve"/>',
                '  <testcase classname="acme.StatementsTest" name="REQ-STM-001 AC-2 empty list">'
                '<failure message="x"/></testcase>',
                '  <testcase classname="statements.test.ts" name="REQ-STM-002 AC-1 caps the page size at 100">'
                "<skipped/></testcase>",
                "</testsuite></testsuites>",
            ]
        ),
    )
    t, _ = traced(repo, "report.xml")
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["results"] == {
        "service/src/test/java/acme/StatementsTest.java::listsLastTwelve": "pass"
    }
    assert crit(t, "REQ-STM-001", "REQ-STM-001/AC-2")["results"] == {
        "service/src/test/java/acme/StatementsTest.java::REQ-STM-001 AC-2 empty list": "fail"
    }
    assert list(crit(t, "REQ-STM-002", "REQ-STM-002/AC-1")["results"].values()) == ["skipped"]


# trace.test.ts:162 (the unreadable report half: upstream asserts exit code 2 alone)
def test_refuses_an_unreadable_report(change: Callable[..., Path]) -> None:
    repo = statements(change)
    with pytest.raises(UsageError, match=r"test report missing\.xml not found"):
        trace_build(repo, None, results=["missing.xml"])


# trace-review.test.ts:171
def test_matches_junit_results_by_file_and_name_decodes_entities_uses_the_last_describe_segment_never_guesses(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    put(repo, "web/a/x.test.ts", 'describe("statements", () => { it("REQ-STM-001 AC-1 returns 400", () => {}); });\n')
    put(repo, "web/b/y.test.ts", 'it("REQ-STM-002 AC-1 returns 400", () => {});\n')
    commit(repo, "test: two files")
    put(
        repo,
        "out/junit.xml",
        "\n".join(
            [
                "<testsuites>",
                '<testsuite name="web/a/x.test.ts"><testcase classname="web/a/x.test.ts" '
                'name="statements &gt; REQ-STM-001 AC-1 returns 400"><failure/></testcase></testsuite>',
                '<testsuite name="web/b/y.test.ts"><testcase classname="web/b/y.test.ts" '
                'name="REQ-STM-002 AC-1 returns 400"/></testsuite>',
                "</testsuites>",
            ]
        ),
    )
    t, _ = traced(repo, "out/junit.xml")
    assert list(crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["results"].values()) == ["fail"]
    assert list(crit(t, "REQ-STM-002", "REQ-STM-002/AC-1")["results"].values()) == ["pass"]


# trace-review.test.ts:195 (upstream runs the command in web/, then from the root with an absolute path: exit code 0)
def test_resolves_the_report_path_from_the_working_directory_and_accepts_absolute_paths(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REVIEW)
    put(repo, "web/a.test.ts", 'it("REQ-STM-001 AC-1 x", () => {});\n')
    commit(repo, "test: a")
    put(repo, "web/r.xml", '<testsuite><testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 x"/></testsuite>\n')
    trace_build(repo, None, results=["r.xml"], cwd=repo / "web")
    trace_build(repo, None, results=[str(repo / "web/r.xml")])


# trace-rereview.test.ts:153
def test_a_case_without_a_file_is_not_applied_when_the_name_exists_in_two_traced_files(
    change: Callable[..., Path],
) -> None:
    repo = specced(change, REREVIEW)
    put(repo, "web/a.test.ts", 'it("REQ-STM-001 AC-1 returns 400", () => {});\n')
    put(repo, "web/b.test.ts", 'it("REQ-STM-001 AC-1 returns 400", () => {});\n')
    commit(repo, "test: twins")
    put(repo, "r.xml", '<testsuite><testcase name="REQ-STM-001 AC-1 returns 400"><failure/></testcase></testsuite>\n')
    t, _ = traced(repo, "r.xml")
    assert no_results(t, "REQ-STM-001", "REQ-STM-001/AC-1")


# trace-rereview.test.ts:167
def test_reads_attributes_containing_a_greater_than_sign_and_numeric_entities(change: Callable[..., Path]) -> None:
    repo = specced(change, REREVIEW)
    put(repo, "web/a.test.ts", 'it("REQ-STM-001 AC-1 a > b isn\'t", () => {});\n')
    commit(repo, "test: odd name")
    put(
        repo,
        "r.xml",
        '<testsuite><testcase classname="web/a.test.ts" name="REQ-STM-001 AC-1 a > b isn&#39;t"><failure/></testcase>'
        "</testsuite>\n",
    )
    t, _ = traced(repo, "r.xml")
    assert list(crit(t, "REQ-STM-001", "REQ-STM-001/AC-1")["results"].values()) == ["fail"]


# Beyond the upstream cases: the critic's findings on PR 5c, and the refusals the port ledger lists as departures.


# critic F-2: a reference too long to be a code point is decoded as upstream decodes it, never a traceback
def test_a_long_decimal_reference_decodes_as_upstream_does() -> None:
    from sdlc_state.trace_results import decode

    assert decode("&#" + "0" * 5000 + "65;") == "A"
    assert decode("&#" + "9" * 5000 + ";") == "&#" + "9" * 5000 + ";"


# critic F-3: JavaScript's case-insensitive match never folds a non-ASCII letter into an ASCII one
def test_ids_in_any_spelling_never_fold_a_non_ascii_letter() -> None:
    from sdlc_state.trace_results import spec_ids

    long_s = chr(0x17F)  # LATIN SMALL LETTER LONG S, whose upper case is S
    assert spec_ids(f"REQ_{long_s}tm_001") == f"REQ_{long_s}tm_001"
    assert spec_ids("REQ_stm_001") == " REQ-STM-001 "


# critic F-4: JavaScript's `\s` is Unicode, so a line led by a byte order mark is still an annotation line
def test_an_annotation_led_by_a_byte_order_mark_encloses_the_hunk() -> None:
    from sdlc_state.trace_build import _enclosing_annotations

    bom = chr(0xFEFF)
    lines = [f'{bom}@Traces("REQ-STM-001")', "class S {", "  int x;", "}"]
    # the hunk's line, then its enclosing class with the annotation above it (the BOM as Python sees it: no annotation)
    assert _enclosing_annotations(lines, 3, 3) == ["  int x;", f'{bom}@Traces("REQ-STM-001")\nclass S {{']


# critic nit: upstream's `^([a-z]+):(.+)$` names a runner only when the rest is one line; else the whole is the path
def test_a_runner_prefix_names_a_runner_only_before_a_one_line_path(change: Callable[..., Path]) -> None:
    repo = statements(change)
    put(repo, "vitest:a\nb.xml", suite())
    assert trace_build(repo, None, results=["vitest:a\nb.xml"])["counts"]["results"]["reports"] == 1


# departure: a report is read up to 16 MiB (upstream reads any size)
def test_refuses_a_report_larger_than_16_mib(change: Callable[..., Path]) -> None:
    repo = statements(change)
    (repo / "big.xml").write_bytes(b" " * (16 * 1024 * 1024 + 1))
    with pytest.raises(UsageError, match="larger than 16 MiB"):
        trace_build(repo, None, results=["big.xml"])


# departure: a report that is neither a file nor a directory (a FIFO) is refused, never opened
def test_refuses_a_report_that_is_not_a_file_or_a_directory(change: Callable[..., Path]) -> None:
    import os

    repo = statements(change)
    os.mkfifo(repo / "pipe.xml")
    with pytest.raises(UsageError, match="is not a file or a directory"):
        trace_build(repo, None, results=["pipe.xml"])


# departure: a report directory holding a broken link is refused, naming it
def test_refuses_a_report_directory_holding_a_broken_link(change: Callable[..., Path]) -> None:
    repo = statements(change)
    (repo / "reports").mkdir()
    (repo / "reports" / "gone.xml").symlink_to(repo / "nowhere.xml")
    with pytest.raises(UsageError, match=r"gone\.xml cannot be read \(a broken link\?\)"):
        trace_build(repo, None, results=["reports"])
