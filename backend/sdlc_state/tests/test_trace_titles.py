"""Test titles trace build reads (carried REQ-AGT-005, DEV-230; reviewer rule (a)): a template title becomes literal
segments between placeholders, matched as an anchored glob (prefix, successive find, suffix), never a backtracking
regex, and an `.each` test's title is read by one bounded forward scan.

Ported from sdlc-harness `21adf8c` `packages/cli/test/trace-templates-unit.test.ts` 15, 30, 39, 50, 60, 78, 100, 108,
123, 132, 145, 156 and 209 (167, `countLines`, is `test_trace_counts.py`'s). Upstream's `undefined` (no pattern) is
None here and its `null` (over the size budget) is `OVER_BUDGET`; `eachTitle`'s `{title, quote}` is a pair.
"""

from __future__ import annotations

import time

from sdlc_state.trace_titles import (
    OVER_BUDGET,
    Steps,
    each_title,
    matches_case,
    matches_template,
    template_of,
)
from sdlc_state.trace_titles import tests_in as declarations


# trace-templates-unit.test.ts:15
def test_splits_an_each_title_on_printf_placeholders_and_keys_a_double_percent_is_a_literal_percent() -> None:
    assert template_of("REQ-X-001 AC-1 %s with %i rows, 100%% done", "each") == (
        "REQ-X-001 AC-1 ",
        " with ",
        " rows, 100% done",
    )
    assert template_of("caps at $max.value and $0 for %#", "each") == ("caps at ", " and ", " for ", "")
    for p in ("%d", "%f", "%j", "%o", "%O", "%p", "%$"):
        assert template_of(f"x {p} y", "each") == ("x ", " y")


# trace-templates-unit.test.ts:30
def test_a_template_literal_placeholder_nests_braces_outside_each_percent_and_dollar_stay_literal() -> None:
    assert template_of("opening ${a} lands on ${f({ x: 1 })}", "literal") == ("opening ", " lands on ", "")
    assert template_of("costs $5 for 100%s", "plain") is None
    assert template_of("costs $5 for 100%s ${x}", "plain") is None


# trace-templates-unit.test.ts:39
def test_no_placeholder_placeholders_alone_or_an_unclosed_one_give_no_pattern_over_the_budget_is_marked() -> None:
    assert template_of("lists", "each") is None
    assert template_of("%s %i — %j", "each") is None
    assert template_of("open ${a", "literal") is None
    assert template_of(f"{'a' * 1001} %s", "each") is OVER_BUDGET
    assert template_of(f"a{' %s' * 21}", "each") is OVER_BUDGET
    parts = template_of(f"a{' %s' * 20}", "each")
    assert parts is not None and len(parts) == 21


# trace-templates-unit.test.ts:50
def test_a_template_is_anchored_at_both_ends_and_placeholders_match_any_text_also_none() -> None:
    p = ("REQ-X-001 AC-1 lists ", " with ", " rows")
    assert matches_template("REQ-X-001 AC-1 lists a with 1 rows", p)
    assert matches_template("REQ-X-001 AC-1 lists  with  rows", p)
    assert not matches_template("x REQ-X-001 AC-1 lists a with 1 rows", p)
    assert not matches_template("REQ-X-001 AC-1 lists a with 1 rows!", p)
    assert not matches_template("REQ-X-001 AC-1 lists rows", p)
    # prefix and suffix may not overlap
    assert not matches_template("ab", ("ab", "b"))


# trace-templates-unit.test.ts:60
def test_matching_a_template_does_work_linear_in_the_names_length_however_many_placeholders() -> None:
    def steps(n: int, parts: tuple[str, ...]) -> int:
        count = Steps()
        matches_template(f"{'a' * n}c", parts, count)
        return count.steps

    for parts in (
        ("", *["a"] * 19, "c"),
        ("", *["ab"] * 19, "c"),
        ("a", "aab", "c"),
        ("a", *["aaaaab"] * 19, "c"),
    ):
        assert steps(40_000, parts) / steps(20_000, parts) < 2.5


def _at(text: str) -> int:
    return text.index(".each") + len(".each")


# trace-templates-unit.test.ts:78
def test_each_title_skips_the_table_strings_template_literals_comments_and_brackets_then_reads_the_title() -> None:
    text = "\n".join(
        [
            "it.each([",
            "  [')', \"]\", `${'}'}(`], // ) a comment ]",
            "  /* ( */ ['b'],",
            "])(",
            "  'REQ-X-001 AC-1 %s works',",
            "  () => {},",
            ");",
        ]
    )
    assert each_title(text, _at(text)) == ("REQ-X-001 AC-1 %s works", "'")
    tagged = "it.each`\n a | b\n ${1} | ${2}\n`('adds $a and $b', () => {});"
    assert each_title(tagged, _at(tagged)) == ("adds $a and $b", "'")
    backtick = "test.each(ROWS)(`REQ-X-001 AC-1 ${n} and %s`, () => {});"
    assert each_title(backtick, _at(backtick)) == ("REQ-X-001 AC-1 ${n} and %s", "`")


# trace-templates-unit.test.ts:100
def test_each_title_gives_nothing_for_a_title_not_a_string_or_a_table_not_closed_within_its_budget() -> None:
    named = "it.each(ROWS)(TITLE, () => {});"
    assert each_title(named, _at(named)) is None
    opened = f"it.each([{"['x']," * 2000}"
    assert each_title(opened, _at(opened)) is None
    long = f"it.each([{"['x']," * 2000}])('t %s', () => {{}});"
    assert each_title(long, _at(long)) is None


# trace-templates-unit.test.ts:108
def test_each_title_does_work_bounded_by_its_budget_whatever_follows() -> None:
    def steps(n: int) -> int:
        count = Steps()
        text = f"it.each({'(' * n}"
        each_title(text, _at(text), count)
        return count.steps

    assert steps(100_000) == steps(50_000)
    assert steps(100_000) <= 8192 + 1


# trace-templates-unit.test.ts:123
def test_a_case_tries_the_one_start_that_leaves_as_many_separators_as_the_templates_literals_hold() -> None:
    assert matches_case("List > a works", (" > ",), ("", " works"))
    assert matches_case("List > a > b works", (" > ",), ("", " works"))
    assert matches_case("a > b works", (" > ",), ("a > ", " works"))
    # a placeholder spanning " > " is never a match
    assert not matches_case("opens 1 > dyn", (" > ",), ("opens ", ""))
    assert matches_case("x > opens 1 > dyn", (" > ",), ("opens ", " > ", ""))
    assert matches_case("opens", (), ("op", "s"))


# trace-templates-unit.test.ts:132
def test_matching_a_case_does_work_linear_in_the_names_length_separators_everywhere() -> None:
    def steps(n: int) -> int:
        count = Steps()
        matches_case(" > " * n, (" > ", " \u203a "), ("", " zz ", ""), count)
        return count.steps

    # within the name budget (4096 characters): 3 x 1300 at most
    assert steps(1300) / steps(650) < 2.5
    assert steps(650) > 0


# trace-templates-unit.test.ts:145
def test_reads_a_file_of_each_lines_with_unclosed_comments_in_work_linear_in_its_length() -> None:
    def steps(n: int) -> int:
        count = Steps()
        declarations("\n".join(["it.each(/*"] * n), [], count)
        return count.steps

    assert steps(4_000) / steps(2_000) < 2.5


# trace-templates-unit.test.ts:156
def test_a_template_literal_placeholder_nests_at_most_32_deep() -> None:
    def nest(d: int) -> str:
        s = "x"
        for _ in range(d):
            s = f"`${{{s}}}`"
        return s

    ok = f"it.each({nest(10)})('t %s', () => {{}});"
    assert each_title(ok, ok.index("(")) == ("t %s", "'")
    deep = f"it.each({nest(40)})('t %s', () => {{}});"
    assert each_title(deep, deep.index("(")) is None


# trace-templates-unit.test.ts:209 (review round 2, N2: the declaration regexes stay linear on one very long line)
def test_reading_one_long_line_takes_time_linear_in_its_length() -> None:
    def fastest(line: str) -> float:
        best = float("inf")
        for _ in range(5):
            t0 = time.perf_counter()
            declarations(line)
            best = min(best, time.perf_counter() - t0)
        return best

    for unit in ("it.a ", "it.each< ", "test.skipIf( "):
        small = fastest(unit * 20_000)
        large = fastest(unit * 80_000)
        # quadratic work would be 16x; linear 4x (10 leaves room for a loaded machine)
        assert large / max(small, 1e-3) < 10, unit
