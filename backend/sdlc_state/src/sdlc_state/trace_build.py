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

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_core.schemas import validate_schema

from sdlc_state.errors import UsageError
from sdlc_state.evidence import _write_json
from sdlc_state.git import GitError, git, ref_exists, safe_git_bytes
from sdlc_state.plan_dag import CHANGES, active_plan
from sdlc_state.repo_files import MAX_FILE_BYTES, read_text
from sdlc_state.trace import parse_requirements
from sdlc_state.trace_titles import COMMENT, tests_in

# upstream git()'s maxBuffer: a diff or file larger is refused (GitError), never read in part
MAX_GIT_READ = 64 * 1024 * 1024

_W = "A-Za-z0-9_"
TOKEN = re.compile(f"(REQ-[A-Z0-9]+-[0-9]{{3,}}|NFR-[0-9]{{3,}})(?![0-9])|(?<![{_W}])AC-([0-9]+)(?![{_W}])")
_HAS_TOKEN = TOKEN
# Test files by name, not by a directory segment anywhere in the path.
TEST_FILE = re.compile(
    r"\.(test|spec)\.[cm]?[jt]sx?\Z|Tests?\.(java|kt|swift|cs)\Z|_test\.(go|py|dart)\Z|(^|/)test_[^/]+\.py\Z"
    r"|(^|/)__tests__/"
)
_TEST_SUPPORT = re.compile(f"(^|/)(tests?|__tests__|spec)/(helpers?|fixtures?|support|setup|mocks?)(\\.[{_W}.]+\\Z|/)")
_GENERATED = re.compile(f"[^{_W}]*(?:@generated(?![{_W}])|GENERATED(?![{_W}])[^\n]*[Dd]o not edit)")
_SAFE_DIFF = ("--no-ext-diff", "--no-textconv", "--no-relative", "--src-prefix=a/", "--dst-prefix=b/")
_HUNK = re.compile(r"@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")
_BINARY = re.compile(r"Binary files (.+) and (.+) differ")
_CLOSING = re.compile(r"\s*[}\])]")
_DECORATOR = re.compile(f"\\s*@[{_W}]+")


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
        return line_at(i).strip() != "" and not COMMENT.match(line_at(i))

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
        own = len(line) - len(line.lstrip())
        i -= 1
        if line.strip() == "" or COMMENT.match(line) or own >= indent:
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


def trace_build(root: Path | str, change: str | None, *, out: bool = False) -> dict[str, Any]:
    """The change's traceability (schemaVersion 2): `{traceability}`; with `out`, written to the change's
    `traceability.json`. Refuses without the change's `requirements.md` or any requirement in it."""
    a = active_plan(root, change)
    root = a.root
    req_path = f"docs/specs/{a.change_id}/requirements.md"
    if not (root / req_path).exists():
        raise UsageError(f"{req_path} not found")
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

    # test declarations of every changed test file first
    test_files = {
        fc.file: tests_in(at_head(fc.file) or "")
        for fc in changed
        if fc.status == "changed" and TEST_FILE.search(fc.file)
    }
    named_by_file = {f: [criteria_in(t["refs"], requirements) for t in tests] for f, tests in test_files.items()}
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
            criteria = named_by_file.get(f, [])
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
                for c in named:
                    if test_id not in c["tests"]:
                        c["tests"].append(test_id)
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
                    if _HAS_TOKEN.search(annotation):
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
    for r in requirements:
        for c in r["acceptanceCriteria"]:
            c["status"] = "missing-test" if not c["tests"] else "missing-code" if not c["code"] else "covered"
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
    return {"traceability": trace}
