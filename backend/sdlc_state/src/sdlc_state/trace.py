"""The requirements a change traces and a test's outcome across its projects (REQ-GOV-009; carried SDD 02 §13).

Ported from sdlc-harness `21adf8c` `packages/cli/src/trace.ts`: `parseRequirements`, `outcomeAcross` and
`criteriaIn`, which the conformance register and trace build read (trace build is `trace_build.py`, its results
`trace_results.py`). JavaScript's `\\d`, `\\w` and `\\b` are ASCII, so the patterns spell them out.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_REQ_ID = r"(REQ-[A-Z0-9]+-[0-9]{3,}|NFR-[0-9]{3,})(?![0-9])"
_REQ_START = re.compile(_REQ_ID)
_AC_LINE = re.compile(r"(?:(?:[-*+]|[0-9]+[.)])\s+)?(?:\[[ xX]\]\s+)?\**AC-([0-9]+)(?![A-Za-z0-9_])")
# JavaScript's `.` stops at every line terminator, and its `$` (no `m` flag) is the end of the line read here
_HEADING = re.compile(r"(#{1,6})\s+([^\n\r\u2028\u2029]*)")
_CELL = re.compile(r"\|\s*\**([^|*]+?)\**\s*\|")
_DEFINITION = re.compile(r"\**(REQ-[A-Z0-9]+-[0-9]{3,}|NFR-[0-9]{3,})\**\s*:")

_W = "A-Za-z0-9_"
TOKEN = re.compile(f"(REQ-[A-Z0-9]+-[0-9]{{3,}}|NFR-[0-9]{{3,}})(?![0-9])|(?<![{_W}])AC-([0-9]+)(?![{_W}])")


def criteria_in(text: str, reqs: list[dict[str, Any]], whole_requirement: bool = False) -> list[dict[str, Any]]:
    """The criteria a piece of text names: each `AC-<n>` pairs with the requirement ID before it; unknown IDs name
    nothing. A requirement named alone stands for its single criterion when it has no AC lines; for code
    (`whole_requirement`) it stands for all of its criteria (code implements a requirement), but a test must name the
    criterion it proves."""
    out: list[dict[str, Any]] = []

    def add(c: dict[str, Any]) -> None:
        if not any(x is c for x in out):
            out.append(c)

    def alone(r: dict[str, Any] | None) -> None:
        if r and whole_requirement:
            for c in r["acceptanceCriteria"]:
                add(c)
        elif r and len(r["acceptanceCriteria"]) == 1 and r["acceptanceCriteria"][0]["id"] == r["id"]:
            add(r["acceptanceCriteria"][0])

    req: dict[str, Any] | None = None
    pending: dict[str, Any] | None = None
    for m in TOKEN.finditer(text):
        if m[1]:
            alone(pending)
            req = next((r for r in reqs if r["id"] == m[1]), None)
            pending = req
        elif m[2] and req:
            pending = None
            c = next((x for x in req["acceptanceCriteria"] if x["id"] == f"{req['id']}/AC-{m[2]}"), None)
            if c:
                add(c)
    alone(pending)
    return out


def parse_requirements(text: str) -> list[dict[str, Any]]:
    """Requirements and their acceptance criteria from the frozen `requirements.md`. A requirement starts at a heading
    that begins with its ID (`## REQ-STM-001 …`), a table row whose first cell is the ID, or a line that defines it
    (`REQ-STM-001: …`, not a bullet); it ends at the next requirement or the next heading of the same or a higher level
    — for a definition line, the level of the section it sits in (at least 1), so its own subheadings stay inside it;
    any heading ends a table row. Its criteria are the lines that start with `AC-<n>` (bullets, numbers and checkboxes
    allowed), qualified as `REQ-…/AC-<n>`. A requirement without criteria is its own single criterion."""
    reqs: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    level = 0
    section = 0  # the level of the last heading seen
    for raw in text.split("\n"):
        line = raw.strip()
        h = _HEADING.fullmatch(line)
        cell = _CELL.match(line)
        definition = line.replace("*", "") if _DEFINITION.match(line) else ""
        start = _REQ_START.match((h[2] if h else "").replace("*", "") or (cell[1] if cell else "") or definition)
        if start:
            defined = start[1]
            current = next((r for r in reqs if r["id"] == defined), None)
            if current is None:
                current = {"id": defined, "inScope": True, "acceptanceCriteria": []}
                reqs.append(current)
            level = len(h[1]) if h else max(section, 1) if definition else 0
            if h:
                section = level
            continue
        if h:
            section = len(h[1])
        if h and current and (level == 0 or len(h[1]) <= level):
            current = None
            continue
        ac = _AC_LINE.match(line)
        if current and ac:
            criterion = f"{current['id']}/AC-{ac[1]}"
            if not any(c["id"] == criterion for c in current["acceptanceCriteria"]):
                current["acceptanceCriteria"].append({"id": criterion, "tests": [], "code": []})
    for r in reqs:
        if not r["acceptanceCriteria"]:
            r["acceptanceCriteria"].append({"id": r["id"], "tests": [], "code": []})
    return reqs


def outcome_across(
    projects: Mapping[str, str], required: Sequence[str] | None = None, waived: Sequence[str] = ()
) -> str | None:
    """A test's outcome across its projects (carried owner decision 133): the projects required (`tests.
    requiredProjects`, default every project it ran in) less those the change waived (a diverged register row's
    `projects`): a failure in any fails it; a required project it did not run in gives no outcome; else a pass in any
    passes it, else skipped."""
    need = [p for p in (list(projects) if required is None else required) if p not in waived]
    if not need:
        return None
    got = [projects.get(p) for p in need]
    if "fail" in got:
        return "fail"
    if None in got:
        return None
    return "pass" if "pass" in got else "skipped"
