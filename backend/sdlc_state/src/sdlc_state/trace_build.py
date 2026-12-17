"""trace build: requirements to acceptance criteria to tests to code for `merge-base(base, HEAD)..HEAD`, read from HEAD
(carried REQ-AGT-005, SDD 02 §5, §13). Tests map by the REQ/AC IDs in their names or the comments just above;
code by the IDs in a hunk's added lines or the annotation of the declaration that encloses it. Every other change is
listed as unmapped: creep, generated, test support (tests that name nothing, edits inside test bodies), deletions,
deleted, binary, mode-only and empty files.

Ported from sdlc-harness `21adf8c` `packages/cli/src/trace.ts`: `criteriaIn`, `headerPath`, `gitLinePath`, `changes`,
`enclosingAnnotations` and `traceBuild` (D-51: a library function; the typed tool `trace_build` is M06's). The diff and
the files at HEAD are read as git prints them (64 MiB at most, as upstream's buffer, else refused) and split on `\\n`
only, never trimmed, so every line number is the file's own.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_core.schemas import validate_schema

from sdlc_state.errors import UsageError
from sdlc_state.evidence import _write_json
from sdlc_state.git import GitError, git, ref_exists, safe_git_bytes
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import CHANGES, active_plan
from sdlc_state.repo_files import MAX_FILE_BYTES, read_text
from sdlc_state.trace import TOKEN, criteria_in, parse_requirements
from sdlc_state.trace_results import (
    LISTED,
    RUNNERS,
    JUnitCase,
    Resolved,
    detect_runner,
    junit_cases,
    layout_at,
    resolve_results,
    spec_ids,
)
from sdlc_state.trace_titles import (
    _DOT,
    _S,
    _SPACES,
    COMMENT,
    EACH_SCAN,
    HOLES_MAX,
    OVER_BUDGET,
    TEMPLATE_MAX,
    Steps,
    tests_in,
)

# upstream git()'s maxBuffer: a diff or file larger is refused (GitError), never read in part
MAX_GIT_READ = 64 * 1024 * 1024

_W = "A-Za-z0-9_"
# Test files by name, not by a directory segment anywhere in the path.
TEST_FILE = re.compile(
    r"\.(test|spec)\.[cm]?[jt]sx?\Z|Tests?\.(java|kt|swift|cs)\Z|_test\.(go|py|dart)\Z|(^|/)test_[^/]+\.py\Z"
    r"|(^|/)__tests__/"
)
_TEST_SUPPORT = re.compile(f"(^|/)(tests?|__tests__|spec)/(helpers?|fixtures?|support|setup|mocks?)(\\.[{_W}.]+\\Z|/)")
_GENERATED = re.compile(f"[^{_W}]*(?:@generated(?![{_W}])|GENERATED(?![{_W}])[^\n]*[Dd]o not edit)")
_SAFE_DIFF = ("--no-ext-diff", "--no-textconv", "--no-relative", "--src-prefix=a/", "--dst-prefix=b/")
_JS_SPACE = "".join(sorted(_SPACES))  # what JavaScript's trim() and `\s` take as space (Python's differ)
_NAMED = re.compile(f"([a-z]+):({_DOT}+)")  # upstream's `^([a-z]+):(.+)$`: the path is one line
_HUNK = re.compile(r"@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")
_BINARY = re.compile(f"Binary files ({_DOT}+) and ({_DOT}+) differ")
_CLOSING = re.compile(f"[{_S}]*[}}\\])]")
_DECORATOR = re.compile(f"[{_S}]*@[{_W}]+")


@dataclass
class _Hunk:
    start: int
    end: int
    added: list[str] = field(default_factory=list)


@dataclass
class _FileChange:
    file: str
    status: str  # changed, deleted, binary, empty or mode
    hunks: list[_Hunk] = field(default_factory=list)
    deletions: list[tuple[int, int]] = field(default_factory=list)


def _header_path(p: str, prefix: str) -> str:
    """A path from a diff header: git's quoted form ("a\\tb") and the trailing tab it adds after spaces."""
    t = p.removesuffix("\t")
    if t.startswith('"'):
        t = re.sub(r'\\(["\\])', r"\1", t[1:-1].replace("\\t", "\t").replace("\\n", "\n"))
    return t[2:] if t.startswith(prefix) else t


def _git_line_path(git_line: str) -> str:
    """The path of a `diff --git a/<p> b/<p>` line with no ---/+++ lines (added or deleted empty files, mode-only
    changes), where both sides name the same path: quoted, or split by length."""
    s = git_line[len("diff --git ") :]
    if s.endswith('"'):
        return _header_path(s[s.rindex(' "') + 1 :], "b/")
    return s[2 : 2 + (len(s) - 5) // 2]


def _changes(root: Path, base: str, head: str) -> list[_FileChange]:
    """Changed files of `base..head`: new-side hunks, pure deletions (old-side ranges), deleted, binary, empty and
    mode-only files. Header lines are read only inside headers."""
    # upstream's diff, with the safe reads' own flags: no external diff or textconv, and the a/ and b/ prefixes the
    # headers are read with whatever the configuration says
    args = ["-c", "core.quotePath=false", "diff", "--unified=0", "--no-color", "--no-renames", *_SAFE_DIFF, base, head]
    diff = safe_git_bytes(root, args, limit=MAX_GIT_READ).decode("utf-8", "replace")
    files: list[_FileChange] = []
    current: _FileChange | None = None
    header: dict[str, Any] | None = None

    def close_header() -> None:
        nonlocal header
        if header:  # a header with no ---/+++ lines: an empty file (added or deleted) or a mode-only change
            status = "deleted" if header["deleted"] else "mode" if header["mode"] else "empty"
            files.append(_FileChange(_git_line_path(header["line"]), status))
        header = None

    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            close_header()
            header = {"line": line, "old": "", "deleted": False, "mode": False}
            current = None
            continue
        if header:
            if line.startswith("deleted file mode"):
                header["deleted"] = True
            elif line.startswith("old mode "):
                header["mode"] = True
            elif line.startswith("--- "):
                header["old"] = "" if line == "--- /dev/null" else _header_path(line[4:], "a/")
            elif line.startswith("+++ "):
                gone = line == "+++ /dev/null"
                current = _FileChange(
                    header["old"] if gone else _header_path(line[4:], "b/"), "deleted" if gone else "changed"
                )
                files.append(current)
                header = None
            elif line.startswith("Binary files "):
                m = _BINARY.fullmatch(line)
                path = _header_path(m[2], "b/") if m and m[2] != "/dev/null" else _header_path(m[1] if m else "", "a/")
                files.append(_FileChange(path, "binary"))
                header = None
            continue
        h = _HUNK.match(line)
        if h and current:
            start = int(h[3])
            count = 1 if h[4] is None else int(h[4])
            if count > 0:
                current.hunks.append(_Hunk(start, start + count - 1))
            else:
                old = int(h[1])
                current.deletions.append((old, old + (1 if h[2] is None else int(h[2])) - 1))
            continue
        if line.startswith("+") and current and current.hunks:
            current.hunks[-1].added.append(line[1:])
    close_header()
    return files


def _enclosing_annotations(lines: list[str], start: int, end: int) -> list[str]:
    """The annotations of the declarations that enclose a hunk, innermost first: walking up from its first code line
    (its start, for a comment-only hunk), every non-blank, non-comment line indented less than all before it is an
    enclosing declaration (the line itself, then its method, class, module), and its annotation is the comment and
    decorator lines directly above it. A closing bracket on the way ends the walk: the block it closes is a sibling,
    never an enclosing declaration."""

    def line_at(i: int) -> str:
        return lines[i] if 0 <= i < len(lines) else ""

    def code(i: int) -> bool:  # comments in the hunk belong to the hunk, never to an annotation above it
        return line_at(i).strip(_JS_SPACE) != "" and not COMMENT.match(line_at(i))

    first = start - 1
    while first < end - 1 and not code(first):
        first += 1
    if not code(first):
        first = start - 1
    out: list[str] = []
    indent = float("inf")
    i = first
    while i >= 0 and indent > 0:
        line = line_at(i)
        own = len(line) - len(line.lstrip(_JS_SPACE))
        i -= 1
        if line.strip(_JS_SPACE) == "" or COMMENT.match(line) or own >= indent:
            continue
        if _CLOSING.match(line):  # a block closing less indented than this scope ends above it: a sibling's
            break
        indent = own
        above = [line]
        j = i
        while j >= 0 and (COMMENT.match(line_at(j)) or _DECORATOR.match(line_at(j))):
            above.append(line_at(j))
            j -= 1
        out.append("\n".join(reversed(above)))
    return out


def _reports(given: Sequence[str], base: Path) -> list[tuple[Path, str | None]]:
    """The report files `results` names (DEV-214: repeatable; a directory gives its .xml files, as Surefire writes one
    per class), each with the runner `<runner>:<path>` names when its report does not say (DEV-213)."""
    reports: list[tuple[Path, str | None]] = []
    for arg in given:
        named = _NAMED.fullmatch(arg)
        runner = named[1] if named and named[1] in RUNNERS else None
        report = named[2] if runner and named else arg
        file = Path(report) if Path(report).is_absolute() else base / report
        if not file.exists():
            hint = f" (a runner before the colon is one of {', '.join(RUNNERS)})" if named and not runner else ""
            raise UsageError(f"test report {arg} not found{hint}")
        if file.is_dir():
            xml: list[str] = []
            for n in sorted(n for n in os.listdir(file) if n.lower().endswith(".xml")):
                try:
                    regular = stat.S_ISREG(os.stat(file / n).st_mode)
                except OSError:
                    raise UsageError(
                        f"test report {Path(report) / n} cannot be read (a broken link?): remove it, or give the "
                        "reports one by one"
                    ) from None
                if regular:
                    xml.append(n)
            if not xml:
                raise UsageError(
                    f"test report directory {report} holds no .xml file: give the directory the runner wrote its "
                    "reports to"
                )
            reports += [(file / n, runner) for n in xml]
        elif file.is_file():
            reports.append((file, runner))
        else:
            raise UsageError(f"test report {report} is not a file or a directory: give a JUnit XML file")
    return reports


def _read_report(file: Path) -> str:
    """A report's text: at most `MAX_FILE_BYTES` (the harness's read cap; upstream reads any size), never a FIFO."""
    with open(file, "rb") as fh:  # a regular file (`_reports`)
        data = fh.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise UsageError(f"test report {file} is larger than 16 MiB: give the reports of the change's test runs")
    return data.decode("utf-8", "replace")


def trace_build(
    root: Path | str,
    change: str | None,
    *,
    out: bool = False,
    results: Sequence[str] = (),
    cwd: Path | str | None = None,
) -> dict[str, Any]:
    """The change's traceability (schemaVersion 2): `{traceability, warnings, counts}`; with `out`, written to the
    change's `traceability.json`. `results` are JUnit XML reports (`--results`; relative to `cwd`, default the
    repository root) whose cases give the traced tests' results. Refuses without the change's `requirements.md` or any
    requirement in it, and with a report it cannot read."""
    a = active_plan(root, change)
    root = a.root
    req_path = f"docs/specs/{a.change_id}/requirements.md"
    if not (root / req_path).exists():
        raise UsageError(f"{req_path} not found")
    # every report's cases, read before anything else
    reports = _reports(results, Path(cwd) if cwd is not None else root)
    cases: list[JUnitCase] | None = None
    for file, runner in reports:
        cases = cases if cases is not None else []
        xml = _read_report(file)
        cases += junit_cases(xml, runner or detect_runner(xml), file.name)
    head = git(root, ["rev-parse", "HEAD"])

    def at_head(path: str) -> str | None:
        try:
            return safe_git_bytes(root, ["show", f"{head}:{path}"], limit=MAX_GIT_READ).decode("utf-8", "replace")
        except GitError:
            return None

    text = at_head(req_path)
    requirements = parse_requirements(text if text is not None else read_text(root, req_path, MAX_FILE_BYTES))
    if not requirements:
        raise UsageError(
            f'no requirements found in {req_path} (expected "## REQ-… " headings, table rows or "REQ-…:" lines)'
        )
    remote = f"refs/remotes/origin/{a.plan['baseBranch']}"
    base_ref = remote if ref_exists(root, remote) else f"refs/heads/{a.plan['baseBranch']}"
    base = git(root, ["merge-base", base_ref, head])
    changed = [fc for fc in _changes(root, base, head) if not fc.file.startswith((".harness/", "docs/"))]

    # test declarations of every changed test file first, so results never guess across files
    test_files: dict[str, list[dict[str, Any]]] = {}
    notes: list[str] = []  # test declarations not read, or not matched by pattern (DEV-230)
    computed_files: set[str] = set()
    for fc in changed:
        if fc.status != "changed" or not TEST_FILE.search(fc.file):
            continue
        unread: list[int] = []
        computed: list[int] = []
        tests = tests_in(at_head(fc.file) or "", unread, Steps(), computed)
        test_files[fc.file] = tests
        # a test it cannot read (review N1): its cases could be taken by a template, so the file's templates match none
        blind = sorted(computed + unread)
        if blind:
            computed_files.add(fc.file)
        if blind and any(t.get("template") for t in tests):
            notes.append(
                f"{fc.file}:L{blind[0]}: a test whose title is not a string literal is not read, so the template "
                "titles of its file match no case: write its title as a string"
            )
        notes += [
            f"{fc.file}:L{line}: an .each test whose title is not a string literal within {EACH_SCAN} characters of "
            "it is not read: write its title as a string"
            for line in unread
        ]
        notes += [
            f"{fc.file}:L{t['line']}: the template title is too long to match its results by pattern (over "
            f"{TEMPLATE_MAX} characters or {HOLES_MAX} placeholders): shorten it"
            for t in tests
            if t.get("template") == OVER_BUDGET
        ]
    # each test file's declarations with their criteria, as traced and in any spelling (for the ID fallback)
    file_tests: dict[str, dict[str, Any]] = {
        f: {
            "tests": tests,
            "named": [criteria_in(t["refs"], requirements) for t in tests],
            "spelled": [criteria_in(spec_ids(f"{t['refs']}\n{t.get('alias') or ''}"), requirements) for t in tests],
            "computed": f in computed_files,
        }
        for f, tests in test_files.items()
    }
    resolved = (
        resolve_results(
            cases,
            file_tests,
            layout_at(root, head, at_head, list(test_files), MAX_GIT_READ),
            requirements,
            (load_config(root).get("tests") or {}).get("requiredProjects"),
        )
        if cases is not None
        else None
    )
    traced: dict[str, None] = {}  # insertion-ordered, as upstream's Set
    with_result: set[str] = set()
    unmapped: list[dict[str, str]] = []
    statuses = {"deleted": "deleted", "binary": "binary file", "mode": "mode changed", "empty": "empty file"}
    for fc in changed:
        f = fc.file
        if fc.status in statuses:
            unmapped.append({"location": f"{f}:{fc.status}", "classification": "creep", "note": statuses[fc.status]})
            continue
        is_test = bool(TEST_FILE.search(f))
        for start, end in fc.deletions:
            unmapped.append(
                {
                    "location": f"{f}:deleted L{start}-L{end}",
                    "classification": "test-support" if is_test else "creep",
                    "note": "lines deleted",
                }
            )
        lines = (at_head(f) or "").split("\n")
        if is_test:
            tests = test_files.get(f, [])
            criteria = file_tests[f]["named"] if f in file_tests else []
            for t, named in zip(tests, criteria, strict=True):
                test_id = f"{f}::{t['name']}"
                if not named:
                    if any(h.start <= t["line"] <= h.end for h in fc.hunks):
                        unmapped.append(
                            {
                                "location": f"{f}:L{t['line']}-L{t['line']}",
                                "classification": "test-support",
                                "note": "test names no requirement",
                            }
                        )
                    continue
                r = resolved.results.get(test_id) if resolved else None
                traced[test_id] = None
                if r:
                    with_result.add(test_id)
                for c in named:
                    if test_id not in c["tests"]:
                        c["tests"].append(test_id)
                    if r:
                        c["results"] = {**c.get("results", {}), test_id: r}
                    each = resolved.projects.get(test_id) if resolved else None
                    if each:
                        c["projects"] = {**c.get("projects", {}), test_id: each}
            # edits inside test bodies or helpers stay visible (a weakened assertion is a change too)
            for h in fc.hunks:
                if any(h.start <= t["line"] <= h.end for t in tests):
                    continue
                enclosing = next((t for t in reversed(tests) if t["line"] < h.start), None)
                unmapped.append(
                    {
                        "location": f"{f}:L{h.start}-L{h.end}",
                        "classification": "test-support",
                        "note": f"edits test {enclosing['name']}" if enclosing else "edits test support",
                    }
                )
            continue
        for h in fc.hunks:
            location = f"{f}:L{h.start}-L{h.end}"
            named = criteria_in("\n".join(h.added), requirements, True)
            if not named:
                for annotation in _enclosing_annotations(lines, h.start, h.end):
                    if TOKEN.search(annotation):
                        named = criteria_in(annotation, requirements, True)
                    if named:
                        break
            if named:
                for c in named:
                    if location not in c["code"]:
                        c["code"].append(location)
            elif _TEST_SUPPORT.search(f):
                unmapped.append({"location": location, "classification": "test-support"})
            else:
                generated = _GENERATED.match(lines[0] if lines else "")
                unmapped.append({"location": location, "classification": "generated" if generated else "creep"})
    warnings = [*notes, *_report_warnings(resolved, traced, with_result, len(reports), cases is not None)]
    for req in requirements:
        for c in req["acceptanceCriteria"]:
            c["status"] = "missing-test" if not c["tests"] else "missing-code" if not c["code"] else "covered"
    counts = counts_of(requirements, unmapped, traced, resolved, (len(reports), cases) if cases is not None else None)
    trace = {
        "schemaVersion": 2,
        "changeId": a.change_id,
        "base": base,
        "head": head,
        "requirements": requirements,
        "unmappedHunks": unmapped,
    }
    check = validate_schema("traceability", trace)
    if not check.ok:
        paths = ", ".join(i.path for i in check.issues)
        raise UsageError(f"the traceability does not fit its schema ({paths}): a path containing ':'?")
    if out:
        _write_json(root, f"{CHANGES}/{a.change_id}/traceability.json", trace)
    return {"traceability": trace, "warnings": warnings, "counts": counts}


def _listed(lines: Sequence[str], head: str) -> list[str]:
    more = [f"{head}: and {len(lines) - LISTED} more"] if len(lines) > LISTED else []
    return [f"{head}: {line}" for line in lines[:LISTED]] + more


def _report_warnings(
    resolved: Resolved | None, traced: Mapping[str, None], with_result: set[str], reports: int, given: bool
) -> list[str]:
    """What the reports gave, never silent (DEV-213): disagreeing runs, cases given to no test, traced tests left
    without a result."""
    plural = "s" if reports > 1 else ""
    out = _listed(resolved.conflicts if resolved else [], "results differ between runs")
    ambiguous = resolved.ambiguous if resolved else 0
    if ambiguous > 0:
        one = ambiguous == 1
        out.append(
            f"{ambiguous} case{'' if one else 's'} of the test report{plural} name{'s' if one else ''} more than one "
            f"traced file declaring its test, so {'it is' if one else 'they are'} given to none (for example, two "
            "modules hold a test of the same name in files of the same relative path)"
        )
    out += _listed(resolved.unmatched if resolved else [], "test case matched no traced test")
    missing = len(traced) - len(with_result)
    if given and missing > 0:
        none = (
            " (no traced test matched: the reports' cases name other files or tests, or none of the REQ/AC IDs)"
            if not with_result
            else ""
        )
        out.append(
            f"{missing} of {len(traced)} traced tests have no result in the test report{plural}{none}; a test is "
            "matched by its file and name, or by the REQ/AC IDs in its name when no other test of its file names "
            "the same ones"
        )
    return out


def counts_of(
    requirements: list[dict[str, Any]],
    unmapped: list[dict[str, str]],
    traced: Mapping[str, None],
    resolved: Resolved | None,
    run: tuple[int, list[JUnitCase]] | None,
) -> dict[str, Any]:
    """The numbers a reviewer reports from trace build (DEV-231): upstream's `TraceCounts`."""
    criteria = [c for r in requirements for c in r["acceptanceCriteria"]]

    def outcome(c: dict[str, Any]) -> str:
        got = set((c.get("results") or {}).values())
        return next((o for o in ("fail", "pass", "skipped") if o in got), "none")

    without = [k for k in traced if not (resolved and k in resolved.results)]
    with_results = resolved.results if resolved else {}
    counts: dict[str, Any] = {
        "criteria": {
            "total": len(criteria),
            **{s: sum(c.get("status") == s for c in criteria) for s in ("covered", "missing-test", "missing-code")},
            "byResult": {o: sum(outcome(c) == o for c in criteria) for o in ("pass", "fail", "skipped", "none")},
        },
        "tests": {
            "traced": len(traced),
            "withResult": len(traced) - len(without),
            "withoutResult": len(without),
            **{o: sum(with_results.get(k) == o for k in traced) for o in ("pass", "fail", "skipped")},
            "without": without,
        },
        "unmapped": {"creep": 0, "test-support": 0, "refactor": 0, "generated": 0},
    }
    for u in unmapped:
        counts["unmapped"][u["classification"]] += 1
    if not run or not resolved:
        return counts
    bucket: dict[int, str] = {}
    for key, cs in resolved.claimed.items():
        for c in cs:
            bucket[id(c)] = "traced" if key in traced else "untraced"
    for c, _ in resolved.unmatched_cases:
        bucket[id(c)] = "unmatched"
    for c in resolved.outside:
        bucket[id(c)] = "outside"
    reports, cases = run
    results: dict[str, Any] = {
        "reports": reports,
        "cases": len(cases),
        "traced": 0,
        "untraced": 0,
        "unmatched": 0,
        "outside": 0,
        "ambiguous": resolved.ambiguous + resolved.many_templates,
        "byRunner": {},
        "unmatchedByFile": {},
    }
    for c in cases:
        b = bucket.get(id(c), "outside")
        results[b] += 1
        r = results["byRunner"].setdefault(
            c.runner, {"cases": 0, "traced": 0, "untraced": 0, "unmatched": 0, "outside": 0}
        )
        r["cases"] += 1
        r[b] += 1
    for _, file in resolved.unmatched_cases:
        results["unmatchedByFile"][file] = results["unmatchedByFile"].get(file, 0) + 1
    counts["results"] = results
    projects: dict[str, dict[str, int]] = {}
    for key, each in resolved.projects.items():
        if key not in traced:
            continue
        for p, o in each.items():
            projects.setdefault(p, {"pass": 0, "fail": 0, "skipped": 0})[o] += 1
    if projects:
        counts["projects"] = projects
    return counts


def count_lines(n: Mapping[str, Any]) -> list[str]:
    """trace build's counts as text (DEV-231): the lines a reviewer reports from, before the warnings."""
    c, t, u = n["criteria"], n["tests"], n["unmapped"]
    b = c["byResult"]
    out = [
        f"criteria {c['total']}: covered {c['covered']}, missing-test {c['missing-test']}, missing-code "
        f"{c['missing-code']}; with a passing test {b['pass']}, a failing test {b['fail']}, only skipped tests "
        f"{b['skipped']}, no result {b['none']}",
        f"traced tests {t['traced']}: with a result {t['withResult']} (pass {t['pass']}, fail {t['fail']}, skipped "
        f"{t['skipped']}), without {t['withoutResult']}",
    ]
    if t["without"]:
        more = f"; and {len(t['without']) - LISTED} more" if len(t["without"]) > LISTED else ""
        out.append(f"traced tests without a result: {'; '.join(t['without'][:LISTED])}{more}")
    r = n.get("results")
    if r:
        out.append(
            f"results: {r['reports']} report{'' if r['reports'] == 1 else 's'}, {r['cases']} "
            f"case{'' if r['cases'] == 1 else 's'}: {r['traced']} matched a traced test, {r['untraced']} matched a "
            f"test that names no requirement, {r['unmatched']} matched no test, {r['outside']} outside the change"
        )
        if r["ambiguous"]:
            out.append(f"of those that matched no test, {r['ambiguous']} named several files or templates")
        runners = [
            f"{k} {v['cases']} (traced {v['traced']}, untraced {v['untraced']}, unmatched {v['unmatched']}, "
            f"outside {v['outside']})"
            for k, v in r["byRunner"].items()
        ]
        if runners:
            out.append(f"results by runner: {'; '.join(runners)}")
        files = sorted(r["unmatchedByFile"].items(), key=lambda x: -x[1])
        if files:
            more = f"; and {len(files) - LISTED} more files" if len(files) > LISTED else ""
            out.append(f"unmatched by file: {'; '.join(f'{f} {k}' for f, k in files[:LISTED])}{more}")
    if n.get("projects"):
        listed = "; ".join(
            f"{p} pass {o['pass']}, fail {o['fail']}, skipped {o['skipped']}" for p, o in n["projects"].items()
        )
        out.append(f"projects: {listed}")
    out.append(
        f"unmapped hunks: creep {u['creep']}, test-support {u['test-support']}, refactor {u['refactor']}, generated "
        f"{u['generated']}"
    )
    return out
