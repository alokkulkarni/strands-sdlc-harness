"""The acceptance criteria a test proves, read from its name, and a test report's results per criterion (REQ-AGT-007;
carried M09 test 6, DEV-266), as the evidence pack's `tddCommits` reads a node's attached reports.

Ported from sdlc-harness `21adf8c` `packages/cli/src/tdd.ts`: `acsOf`, `acOf`, `reportScan` and `reportResults`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# A requirement (`REQ-ACC-010`, `REQ_ACC_010`, `NFR-001`, `NFR_001`) or a criterion (`AC-2`, `AC2`, `AC_2`) in any of
# the stacks' spellings, neither inside a longer word (`ac3f9e`, `230V` and `PREQ-…` name nothing). An NFR number has
# three or more digits, as the spec writes it.
_ID = re.compile(
    r"(?<![A-Za-z0-9])(?:(REQ)[-_ ]([A-Za-z][A-Za-z0-9]*)[-_ ](\d+)|(NFR)[-_ ]?(\d{3,})|AC[-_ ]?(\d+))(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# what must follow a requirement written in lower or mixed case (`req-stm-3/ac-12`): a criterion, directly
_AC_NEXT = re.compile(r"[-_ /]+AC[-_ ]?\d", re.IGNORECASE)
# reading stops after this many test cases (a problem): a real report has far fewer
MAX_TESTCASES = 100_000


def acs_of(name: str) -> list[str]:
    """Every criterion a test name names, in order, each once (carried DEV-266, as traceability reads a name): each
    `AC-<n>` pairs with the requirement before it (`REQ-LIST-003 AC-1 AC-2`, `REQ_ACC_010_AC2_…`, `NFR-001 AC-1`); an
    `AC-<n>` with no requirement before it names nothing. A requirement named with no criterion after it is itself (a
    requirement with no AC lines is its own criterion). A requirement written other than in capitals counts only when a
    criterion follows it directly, so prose such as `req with 2` is not one. One pass over the name."""
    out: dict[str, None] = {}
    req: str | None = None
    bare = False  # the current requirement has no criterion after it yet
    for m in _ID.finditer(name):
        word = m[1] or m[4]
        if word is not None:
            if word != word.upper() and not _AC_NEXT.match(name, m.end()):
                continue
            if req and bare:
                out[req] = None
            req = f"REQ-{m[2].upper()}-{m[3]}" if m[2] is not None else f"NFR-{m[5]}"
            bare = True
        elif req:
            out[f"{req}/AC-{m[6]}"] = None
            bare = False
    if req and bare:
        out[req] = None
    return list(out)


def ac_of(name: str) -> str | None:
    """The first criterion a test name names (`acs_of`)."""
    return next(iter(acs_of(name)), None)


def _attr(attrs: str, key: str) -> str:
    m = re.search(rf"(?:^|\s){key}\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", attrs)
    return (m[1] if m[1] is not None else m[2]) if m else ""


def _name_char(c: str) -> bool:
    return c.isascii() and (c.isalnum() or c in "-._:")


@dataclass
class Scan:
    results: dict[str, dict[str, int]] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


def report_scan(text: str) -> Scan:
    """Per-criterion results of one report, read in a single forward pass (each search starts where the last ended, so
    the time is linear in the report's size): JUnit XML (`<testcase>`, failed with a `<failure>` or `<error>` child,
    skipped ones not counted) or TRX (`<UnitTestResult outcome="Passed|Failed">`). Comments, CDATA sections and captured
    output (`<system-out>`, `<system-err>`) are skipped, so a `<failure` a test printed is not a failure; a `>` inside a
    quoted attribute does not end a tag. An unterminated quote, comment, CDATA section or captured output ends the
    reading there (a problem: the report is malformed), as does a 100,001st test case. A case counts for each criterion
    its name names (`acs_of`); tests whose names carry none are not counted."""
    scan = Scan()

    def add(name: str, failed: bool) -> None:
        for ac in acs_of(name):
            r = scan.results.setdefault(ac, {"failed": 0, "passed": 0})
            r["failed" if failed else "passed"] += 1

    opened: dict[str, object] | None = None

    def close() -> None:
        nonlocal opened
        if opened and not opened["skipped"]:
            attrs = str(opened["attrs"])
            add(f"{_attr(attrs, 'classname')} {_attr(attrs, 'name')}", bool(opened["failed"]))
        opened = None

    cases = 0
    i = 0
    n = len(text)
    while i < n:
        lt = text.find("<", i)
        if lt < 0:
            break
        skipped = False
        for opener, closer, what in (("<!--", "-->", "comment"), ("<![CDATA[", "]]>", "CDATA")):
            if text.startswith(opener, lt):
                end = text.find(closer, lt + len(opener))
                if end < 0:
                    scan.problems.append(f"unterminated {what} at offset {lt}; the rest is not read")
                    close()
                    return scan
                i = end + len(closer)
                skipped = True
                break
        if skipped:
            continue
        closing = text.startswith("/", lt + 1)
        j = lt + (2 if closing else 1)
        start = j
        while j < n and _name_char(text[j]):
            j += 1
        name = text[start:j]
        # the tag's end: the first > outside quotes; each quote jumps to its partner
        gt = -1
        while j < n:
            c = text[j]
            if c == ">":
                gt = j
                break
            if c in "\"'":
                q = text.find(c, j + 1)
                if q < 0:
                    scan.problems.append(f"unterminated quote in <{name}> at offset {lt}; the rest is not read")
                    close()
                    return scan
                j = q + 1
            else:
                j += 1
        if gt < 0:
            scan.problems.append(f"unterminated <{name}> at offset {lt}; the rest is not read")
            break
        i = gt + 1
        if not name:
            continue
        attrs = text[start + len(name) : gt]
        self_closing = attrs.rstrip().endswith("/")
        if closing:
            if name == "testcase":
                close()
            continue
        if name in ("system-out", "system-err") and not self_closing:
            end = text.find(f"</{name}>", i)
            if end < 0:
                scan.problems.append(f"unterminated <{name}> at offset {lt}; the rest is not read")
                break
            i = end + len(name) + 3
        elif name == "testcase":
            close()
            cases += 1
            if cases > MAX_TESTCASES:
                scan.problems.append(f"more than {MAX_TESTCASES} test cases; the rest is not read")
                break
            opened = {"attrs": attrs, "failed": False, "skipped": False}
            if self_closing:
                close()
        elif name in ("failure", "error") and opened:
            opened["failed"] = True
        elif name == "skipped" and opened:
            opened["skipped"] = True
        elif name == "UnitTestResult":
            outcome = _attr(attrs, "outcome")
            if outcome in ("Passed", "Failed"):
                add(_attr(attrs, "testName"), outcome == "Failed")
    close()
    return scan


def report_results(text: str) -> dict[str, dict[str, int]]:
    """The per-criterion results of `report_scan`."""
    return report_scan(text).results
