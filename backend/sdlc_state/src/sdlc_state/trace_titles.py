"""The test declarations trace build reads from a test file, and the titles built when a test runs (carried REQ-AGT-005,
SDD 02 §5; DEV-213, DEV-230; reviewer rules (a) and C1 to C7, N1, N2).

Ported from sdlc-harness `21adf8c` `packages/cli/src/trace.ts`: `skipString`, `skipGroup`, `eachTitle`, `titleAt`,
`templateOf`, `matchesTemplate`, `spansOf`, `matchesCase` and `testsIn`. Every scan counts its steps, so a budget holds
whatever the file holds. JavaScript's `\\w`, `\\d` and `\\b` are ASCII, its `\\s` is Unicode whitespace and its `.`
stops at every line terminator, so the patterns spell them out; Python has no variable-width lookbehind, so a call after
`function ` is skipped by a check before it. Lengths and budgets count characters (code points), where upstream's count
UTF-16 units.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

# JavaScript's \s (Unicode whitespace and line terminators), and its . (anything but a line terminator)
_S = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_SPACES = frozenset("\t\n\v\f\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff") | {
    chr(c) for c in range(0x2000, 0x200B)
}
_DOT = "[^\n\r\u2028\u2029]"
_W = "[A-Za-z0-9_]"

# How far past `.each` its table may run before the title (DEV-230): further, the test is not read, and is reported.
EACH_SCAN = 8192
# A template title longer than this, or with more placeholders, is not matched by pattern (DEV-230), and is reported.
TEMPLATE_MAX = 1000
HOLES_MAX = 20
# A case's name longer than this is never tried against a template title (the size budget, reviewer rule a).
NAME_MAX = 4096
# How deep `${…}` may nest inside template literals before the scan gives up.
NESTING_MAX = 32
# upstream's `null` template: a title built when it runs, but over the size budget, so matched by no case
OVER_BUDGET: tuple[str, ...] = ()

COMMENT = re.compile(f"[{_S}]*(//|#|\\*|/\\*|--)")
_LED_BY_COMMENTS = re.compile(f"(?:[{_S}]*/\\*{_DOT}{{0,200}}?\\*/){{1,20}}")
_KEY = re.compile(f"\\$(?:[A-Za-z_]{_W}*|[0-9]+)(?:\\.{_W}+)*")
METHOD = re.compile(f"(?<!{_W})(?:void|fun)[{_S}]+`?([A-Za-z0-9_ ]+?)`?[{_S}]*\\(")
# An `.each` or `.for` test: modifiers, `skipIf(…)` / `runIf(…)` and type arguments before its table (review C6). Every
# quantifier that can run along a line is bounded, so a long line (a minified file) costs linear time (review N2).
_EACH = re.compile(
    f"(?<![.{_W[1:-1]}$])(?:it|test)(?:\\.(?:only|skip|concurrent|sequential|fails)"
    f"|\\.(?:skipIf|runIf)\\((?:[^()]|\\([^()]{{0,200}}\\)){{0,200}}\\))*\\.(?:each|for)[{_S}]*"
    f"(?:<[^(`]{{0,200}}?>[{_S}]*)?([(`])"
)
# Any other `.each` or `.for` form: not read, and reported.
_EACH_ANY = re.compile(f"(?<![.{_W[1:-1]}$])(?:it|test)\\.[^'\"`]{{0,200}}?\\.(?:each|for)(?!{_W})")
# An `it(` or `test(` call: its title is the string literal that is its whole first argument (`_title_at`). Upstream's
# `(?<!function\s{1,20})` is `_AFTER_FUNCTION`, checked before each call.
_CALL = re.compile(
    f"(?<![.{_W[1:-1]}$])(?:it|test|xit|fit|xtest)"
    f"(?:\\.(?:only|skip|todo|concurrent|sequential|fails|failing|fail|fixme))*(?:<[^\n]{{0,200}}?>[{_S}]{{0,20}})?\\("
)
_AFTER_FUNCTION = re.compile(f"function[{_S}]{{1,20}}\\Z")
_DISPLAY = re.compile(f'@DisplayName\\([{_S}]*"((?:\\\\{_DOT}|[^"\\\\])*)"')
_TEST_METHOD = re.compile(f"@Test(?!{_W}){_DOT}*?(?<!{_W})(?:void|fun)[{_S}]+`?([A-Za-z0-9_ ]+?)`?[{_S}]*\\(")
_TEST_LINE = re.compile(f"[{_S}]*@Test(?!{_W})")
_PYTEST = re.compile(f"[{_S}]*def[{_S}]+(test_{_W}+)")
_GO = re.compile(f"[{_S}]*func[{_S}]+(Test{_W}+|test{_W}+)")
_ANNOTATION_LINE = re.compile(f"[{_S}]*@{_W}+(\\([^)]*\\))?[{_S}]*")
_ANNOTATION_START = re.compile(f"[{_S}]*@{_W}")
_UNESCAPE = re.compile(r"""\\(["'`\\])""")


@dataclass
class Steps:
    """The work a scan did, counted so a test can hold it to its budget."""

    steps: int = 0


def _skip_string(text: str, i: int, end: int, count: Steps, depth: int) -> int:
    """From the quote at `i`: the index after its closing quote (a template literal's `${…}` skipped), else -1."""
    q = text[i]
    j = i + 1
    while j < end:
        count.steps += 1
        c = text[j]
        if c == "\\":
            j += 2
        elif c == q:
            return j + 1
        elif q == "`" and c == "$" and text[j + 1 : j + 2] == "{":
            if depth >= NESTING_MAX:
                return -1
            j = _skip_group(text, j + 1, end, count, depth + 1)
            if j < 0:
                return -1
        elif c == "\n" and q != "`":
            return -1
        else:
            j += 1
    return -1


def _skip_group(text: str, i: int, end: int, count: Steps, depth: int) -> int:
    """From the bracket at `i`: the index after the bracket that closes it (strings and comments skipped), else -1."""
    d = 0
    j = i
    while j < end:
        count.steps += 1
        c = text[j]
        if c in "'\"`":
            j = _skip_string(text, j, end, count, depth)
            if j < 0:
                return -1
            continue
        if c == "/" and text[j + 1 : j + 2] in ("/", "*"):
            # searched within the budget only (review C2): never past `end`
            close = "\n" if text[j + 1] == "/" else "*/"
            n = text.find(close, j + 2, end)
            n = n - (j + 2) if n >= 0 else -1
            count.steps += end - j if n < 0 else n + 2
            if n < 0:
                return -1
            j += 2 + n + len(close)
            continue
        if c in "([{":
            d += 1
        elif c in ")]}":
            d -= 1
            if d == 0:
                return j + 1
        j += 1
    return -1


def _space(text: str, k: int, end: int, count: Steps) -> int:
    while k < end and text[k] in _SPACES:
        count.steps += 1
        k += 1
    return k


def each_title(text: str, at: int, count: Steps | None = None) -> tuple[str, str] | None:
    """The title of an `.each` test and its quote (DEV-230): from its table's opening bracket or backtick at `at`, past
    the table, then `(` and a string literal; one forward scan of at most `EACH_SCAN` characters, else None."""
    count = count if count is not None else Steps()
    end = min(len(text), at + EACH_SCAN)
    first = text[at : at + 1]
    i = (
        _skip_string(text, at, end, count, 0)
        if first == "`"
        else _skip_group(text, at, end, count, 0)
        if first == "("
        else -1
    )
    if i < 0:
        return None
    i = _space(text, i, end, count)
    if text[i : i + 1] != "(":
        return None
    return _title_at(text, i + 1, end, count)


def _title_at(text: str, i: int, end: int, count: Steps) -> tuple[str, str] | None:
    """The string literal that is a call's whole first argument, from `i` (after its `(`): spaces, the literal, then
    `,` or `)`; anything else (an expression, a name) gives None (review C7)."""
    i = _space(text, i, end, count)
    quote = text[i : i + 1]
    if quote not in ("'", '"', "`"):
        return None
    close = _skip_string(text, i, end, count, 0)
    if close < 0:
        return None
    k = _space(text, close, end, count)
    return (text[i + 1 : close - 1], quote) if text[k : k + 1] in (",", ")") else None


def template_of(title: str, kind: Literal["each", "literal", "plain"]) -> tuple[str, ...] | None:
    """A title built when the test runs, as literal segments between its placeholders (DEV-230): in an `.each` title the
    printf forms (`%s %d %i %f %j %o %O %p %# %$`; `%%` is a `%`), `$key`, `$0`, `$a.b`, and in any template literal
    `${…}`. No placeholder, or placeholders alone (they would match any case), gives None; over the size budget gives
    `OVER_BUDGET`."""
    if kind == "plain":
        return None
    parts = [""]
    i = 0
    while i < len(title):
        c = title[i]
        if c == "$" and title[i + 1 : i + 2] == "{":
            j = _skip_group(title, i + 1, len(title), Steps(), 0)
            if j < 0:
                return None
            parts.append("")
            i = j
            continue
        if kind == "each" and c == "%":
            n = title[i + 1 : i + 2]
            if n == "%":
                parts[-1] += "%"
                i += 2
                continue
            if n and n in "sdifjoOp#$":
                parts.append("")
                i += 2
                continue
        if kind == "each" and c == "$":
            key = _KEY.match(title[i : i + 256])
            if key:
                parts.append("")
                i += len(key[0])
                continue
        parts[-1] += c
        i += 1
    holes = len(parts) - 1
    if holes == 0 or not re.search("[A-Za-z0-9]", "".join(parts)):
        return None
    return OVER_BUDGET if len(title) > TEMPLATE_MAX or holes > HOLES_MAX else tuple(parts)


def matches_template(s: str, parts: Sequence[str], count: Steps | None = None) -> bool:
    """A name a template's segments match, anchored at both ends: prefix, each segment's first place after the last,
    suffix."""
    return _spans_of(s, parts, count if count is not None else Steps()) is not None


def _spans_of(s: str, parts: Sequence[str], count: Steps) -> list[int] | None:
    """Where each literal segment of a template lies in `s` when it matches (`[start, end)` pairs), else None."""
    first = parts[0] if parts else ""
    if len(parts) < 2:
        return [0, len(s)] if s == first else None
    last = parts[-1]
    count.steps += len(first) + len(last)
    if len(s) < len(first) + len(last) or not s.startswith(first) or not s.endswith(last):
        return None
    end = len(s) - len(last)
    spans = [0, len(first)]
    pos = len(first)
    for p in parts[1:-1]:
        j = s.find(p, pos)
        count.steps += (len(s) - pos if j < 0 else j - pos) + len(p)
        if j < 0 or j + len(p) > end:
            return None
        spans += [j, j + len(p)]
        pos = j + len(p)
    return [*spans, end, len(s)]


def matches_case(name: str, separators: Sequence[str], parts: Sequence[str], count: Steps | None = None) -> bool:
    """A case's name a template matches (DEV-230, review C1, C3): a placeholder never holds one of the runner's
    separators, so the template matches what follows the separator that leaves as many separators as its literal
    segments hold (one start, tried once), and every separator there lies in a literal segment. Work linear in the
    name; a name over `NAME_MAX` matches none."""
    count = count if count is not None else Steps()
    if len(name) > NAME_MAX:
        return False

    def occurrences(text: str) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for sep in separators:
            count.steps += len(text)
            i = text.find(sep)
            while i >= 0:
                out.append((i, len(sep)))
                i = text.find(sep, i + len(sep))
        return sorted(out)

    seps = occurrences(name)
    own = sum(len(occurrences(p)) for p in parts)
    if len(seps) < own:
        return False
    k = len(seps) - own - 1
    start = seps[k][0] + seps[k][1] if k >= 0 else 0
    spans = _spans_of(name[start:], parts, count)
    if spans is None:
        return False
    k = 0
    for at, size in seps:
        if at < start:
            continue
        at -= start
        while k < len(spans) and spans[k + 1] < at + size:
            k += 2
        if k >= len(spans) or spans[k] > at:
            return False
    return True


def _unescape(s: str) -> str:
    return _UNESCAPE.sub(r"\1", s)


def tests_in(
    text: str, unread: list[int] | None = None, count: Steps | None = None, computed: list[int] | None = None
) -> list[dict[str, Any]]:
    """Test declarations with their 1-based line, name and the text that may name requirements (`refs`), the method a
    `@DisplayName` names (`alias`) and a title built when it runs (`template`). An `.each` test whose title is not read
    (not a string literal within `EACH_SCAN` characters) has its line added to `unread`, and an `it(` or `test(` titled
    by a name or an expression to `computed`."""
    unread = unread if unread is not None else []
    count = count if count is not None else Steps()
    computed = computed if computed is not None else []
    lines = text.split("\n")
    out: list[dict[str, Any]] = []
    offset = 0
    for i, line in enumerate(lines):
        start = offset
        offset += len(line) + 1
        count.steps += 1
        each = _EACH.search(line)
        each_name: str | None = None
        if each:
            title = each_title(text, start + each.end() - 1, count)
            if title is None:
                unread.append(i + 1)
                continue
            each_name = title[0]
        elif _EACH_ANY.search(line):
            unread.append(i + 1)
            continue
        # it( and test( calls (review C1, N1): the first one's title is the string literal that is its whole first
        # argument, on its line or after it (a template literal may run over lines); a call titled by a name or an
        # expression, the first or a later one on the line, is not read and noted in `computed`; comment lines hold none
        js_title: str | None = None
        js_quote: str | None = None
        # a line led by closed block comments (up to 20) holds code after them (review R3-1 and its independent review)
        led = _LED_BY_COMMENTS.match(line)
        if not each and not COMMENT.match(line[led.end() :] if led else line):
            for call in _CALL.finditer(line):
                if _AFTER_FUNCTION.search(line, max(0, call.start() - 30), call.start()):
                    continue
                at = start + call.end()
                t = _title_at(text, at, min(len(text), at + EACH_SCAN), count)
                if t is None:
                    computed.append(i + 1)
                elif js_title is None:
                    js_title, js_quote = t
        display = _DISPLAY.search(line)
        name = display[1] if display else each_name if each_name is not None else js_title
        if name is None:
            m = _TEST_METHOD.search(line)
            if m:
                name = m[1]
            elif i > 0 and _TEST_LINE.match(lines[i - 1]) and (m := METHOD.search(line)):
                name = m[1]
            elif m := _PYTEST.match(line) or _GO.match(line):
                name = m[1]
        if name is None:
            continue
        above: list[str] = []
        for j in range(i - 1, max(i - 4, -1), -1):
            if COMMENT.match(lines[j]):
                above.append(lines[j])
            elif not _ANNOTATION_LINE.fullmatch(lines[j]):
                break  # only pure annotation lines sit between
        clean = _unescape(name).strip()
        # the method a @DisplayName names: on its line, or below it past annotation lines
        alias: str | None = None
        if display:
            for j in range(i, min(len(lines), i + 4)):
                m = METHOD.search(lines[j])
                alias = m[1].strip() if m else None
                if alias is not None or (j > i and not _ANNOTATION_START.match(lines[j])):
                    break
        # a title built when it runs: an .each title, or a template literal's (DEV-230)
        template = (
            None
            if display
            else template_of(clean, "each" if each_name is not None else "literal" if js_quote == "`" else "plain")
        )
        # Comments read top-down, then the name: "// REQ-…" above "// AC-1" pairs as written.
        out.append(
            {
                "line": i + 1,
                "name": clean,
                "refs": "\n".join([*reversed(above), clean]),
                **({"alias": alias} if alias and alias != clean else {}),
                **({"template": template} if template is not None else {}),
            }
        )
    return out
