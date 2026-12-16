"""The conformance and divergence register (REQ-GOV-009, REQ-GOV-010; carried SDD 02 §13, DEV-211, owner decisions
133, 134 and 138).

Ported from sdlc-harness `21adf8c` `packages/cli/src/conformance.ts` (`conformanceBuild`, `conformanceVerify`,
`validatorNode`, `renderRegister`, `readRows`, `testcases` and what they need) and `plan-dag.ts` (`registerProblems`,
which plan complete asks of the phase 6 validator node once its gates pass). `conformance_build` is a library function
here, with no command: the validator's typed tool comes with the runtime (M06). Its author is the agent run that called
it, as the hooks' record of the call names it (`.harness/tmp/sessions/conformance-build/<change>/<run>.json` in the main
checkout); nothing in this repository writes that record yet, so until the runtime does, only `author` (a person, in
their own terminal) builds a register outside the tests.

Not ported here: `conformanceAccepted`, `conformanceAcceptance`, `currentApprovals`, `regulatedPair` and
`registerHash` (the `conformance-accepted` gate and the evidence pack's acceptance, with gate verify and evidence in
M04 PR 5). Upstream's "run harness conformance build", "run harness trace build" and "harness evidence attach" hints are
dropped (none is one of D-51's `sdlc` commands); the rest of each message stays.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence import current_traceability, replaced_attachments
from sdlc_state.git import GitError, safe_git
from sdlc_state.plan_create import load_config, load_squad
from sdlc_state.plan_dag import ActivePlan, active_plan, instant, iso
from sdlc_state.plan_md import _frontmatter, _with_front, assert_chain_metadata, hashes
from sdlc_state.sessions import sessions_root, squad_session
from sdlc_state.trace import outcome_across, parse_requirements
from sdlc_state.verdicts import read_verdict

type Row = dict[str, Any]
type Register = dict[str, Any]
type Author = dict[str, str]

STATUS = ("met", "inspected", "partial", "diverged", "deferred", "dropped")
# carried owner decision 138: a change-level divergence row — one that concerns the whole change, not one requirement
# (a toolchain pin, a browser project not run) — is `CHANGE/<slug>` in the row's `requirement`, diverged.
CHANGE_ROW = re.compile(r"CHANGE/[a-z0-9]+(?:-[a-z0-9]+)*")
# where a project the change does not count goes (carried owner decision 138): one how-to for every misplaced `projects`
PROJECTS_HOWTO = (
    "a project the change does not count goes on a change-level row (CHANGE/<slug>, diverged, with projects)"
)
# `<file>:L<a>-L<b>`: a relative path in the repository (no `..`, no option), then a line range
CITE = re.compile(r"(?!-)(?!/)((?:[^:\\/\0]+/)*[^:\\/\0]+):L([1-9][0-9]*)-L([1-9][0-9]*)")
# what the attached reports may hold in all for the closest-testcase hint: past it, files are counted, not read
REPORTS_MAX = 64 * 1024 * 1024
# how long the hooks' record of a build call stays the caller's (the call follows it at once)
CALL_SECONDS = 2 * 60
# the largest rows file `read_rows` reads (a register of hundreds of rows is well under it)
ROWS_FILE_MAX = 8 * 1024 * 1024

_TESTCASE = re.compile(r"<testcase(?![A-Za-z0-9_])([^<>]*)>")
_NAME = re.compile(r"\sname=\"([^\"]*)\"")
_CLASSNAME = re.compile(r"\sclassname=\"([^\"]*)\"")
_ENTITY = re.compile(r"&(?:(amp|lt|gt|quot|apos)|#([0-9]{1,7})|#x([0-9a-fA-F]{1,6}));")
_XML = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
_WORD_SPLIT = re.compile(r"[^a-z0-9]+")
_NEWLINE_IN_CELL = re.compile(r"\s*\n\s*")


@dataclass(frozen=True)
class Paths:
    json: str
    md: str
    requirements: str
    traceability: str


def paths(change_id: str) -> Paths:
    return Paths(
        json=f".harness/changes/{change_id}/conformance.json",
        md=f"docs/specs/{change_id}/conformance.md",
        requirements=f"docs/specs/{change_id}/requirements.md",
        traceability=f".harness/changes/{change_id}/traceability.json",
    )


def validator_node(a: ActivePlan) -> Mapping[str, Any] | None:
    """The plan's phase 6 validator node, the register's node; none in a docs-only plan (upstream's `validatorOf`)."""
    return next((n for n in a.plan["nodes"] if n.get("agent") == "validator" and n["phase"] == "6"), None)


def _is_inspection(e: object) -> bool:
    """An inspected row's evidence is an object (an inspection); any other row's is a list of test IDs."""
    return isinstance(e, dict)


def _tests(r: Row) -> list[str]:
    """A row's evidence as a list (an inspection is none of the test IDs)."""
    e = r.get("evidence")
    return e if isinstance(e, list) else []


def _is_change_row(r: Row) -> bool:
    return str(r["requirement"]).startswith("CHANGE/")


def _truthy(v: object) -> bool:
    """JavaScript's truthiness of a JSON value: an empty object or list is true."""
    return v not in (None, False, "", 0)


def _file_hash(root: Path, path: str) -> str | None:
    found = hashes(root, [path])
    return found[0]["sha256"] if found else None


def upstream_of(root: Path, change_id: str) -> list[dict[str, str]]:
    """The register's upstream (carried SDD 02 §13): requirements.md, intent.md when present, plan.md and every
    plan/<node-id>.md when present, traceability.json — hashed as they are now."""
    spec = f"docs/specs/{change_id}"
    plan_dir = root / spec / "plan"
    plan_files = sorted(f.name for f in plan_dir.iterdir() if f.name.endswith(".md")) if plan_dir.is_dir() else []
    candidates = [
        f"{spec}/requirements.md",
        f"{spec}/intent.md",
        f"{spec}/plan.md",
        *(f"{spec}/plan/{f}" for f in plan_files),
        paths(change_id).traceability,
    ]
    return hashes(root, candidates)


# --- the attached reports' testcases (carried DEV-211) ----------------------------------------------------------------


def _unxml(s: str) -> str:
    def entity(m: re.Match[str]) -> str:
        if m[1]:
            return _XML[m[1]]
        n = int(m[2]) if m[2] is not None else int(m[3], 16)
        return chr(n) if n <= 0x10FFFF else m[0]

    return _ENTITY.sub(entity, s)


def testcases(text: str) -> list[dict[str, str]]:
    """The `<testcase>` elements of a JUnit report, with `classname::name` as the key: read in one linear pass (an
    opening tag ends at the first `<` or `>`, so an unterminated tag is never scanned again)."""
    out: list[dict[str, str]] = []
    for m in _TESTCASE.finditer(text):
        attrs = m[1]
        name_m = _NAME.search(attrs)
        cls_m = _CLASSNAME.search(attrs)
        name = _unxml(name_m[1] if name_m else "")
        cls = _unxml(cls_m[1] if cls_m else "")
        if name:
            out.append({"key": f"{cls}::{name}" if cls else name, "name": name})
    return out


def _words(s: str) -> set[str]:
    return {w for w in _WORD_SPLIT.split(s.lower()) if w}


@dataclass(frozen=True)
class _Case:
    report: str
    key: str
    words: set[str]


@dataclass(frozen=True)
class _Cases:
    cases: list[_Case] = field(default_factory=list)
    problem: str | None = None
    skipped: list[str] = field(default_factory=list)


def _report_cases(root: Path, change_id: str) -> _Cases:
    """Every testcase of the change's attached test reports that no later attachment replaced (carried DEV-195), up
    to REPORTS_MAX in all (a file past it is counted as skipped, never read): where a met row's result is missing, the
    closest one is named (carried DEV-211)."""
    folder = f".harness/changes/{change_id}/evidence/test-report"
    try:
        replaced = replaced_attachments(root, change_id)
    except (UsageError, OSError) as err:
        return _Cases(problem=str(err))
    files: list[str] = []

    def walk(d: str) -> None:
        if not (root / d).exists():
            return
        with os.scandir(root / d) as found:
            entries = sorted(found, key=lambda e: e.name)
        for e in entries:
            p = f"{d}/{e.name}"
            if e.is_dir(follow_symlinks=False):
                walk(p)
            elif e.is_file(follow_symlinks=False) and p not in replaced:
                files.append(p)

    walk(folder)
    cases: list[_Case] = []
    skipped: list[str] = []
    budget = REPORTS_MAX
    for report in files:
        size = (root / report).stat().st_size
        if size > budget:
            skipped.append(report)
            continue
        budget -= size
        text = (root / report).read_text(encoding="utf-8", errors="replace")
        cases += [_Case(report, c["key"], _words(c["name"])) for c in testcases(text)]
    return _Cases(cases, None, skipped)


def _closest(c: _Cases, title: str) -> str:
    """The testcase whose name shares the most words with `title` (Jaccard), as a sentence."""
    if c.problem:
        return f"the attached test reports cannot be read: {c.problem}"
    unread = (
        f" ({len(c.skipped)} report{'' if len(c.skipped) == 1 else 's'} past {REPORTS_MAX // 1024 // 1024} MiB not "
        f"read: {', '.join(c.skipped[:3])}{' …' if len(c.skipped) > 3 else ''})"
        if c.skipped
        else ""
    )
    if not c.cases:
        return f"no test report is attached{unread}"
    want = _words(title)
    best: _Case | None = None
    score = -1.0
    for x in c.cases:
        shared = len(x.words & want)
        j = shared / ((len(want) + len(x.words) - shared) or 1)
        if j > score:
            score = j
            best = x
    if best is None or score <= 0:
        return f"no testcase in the attached reports shares a word with it{unread}"
    return f"closest testcase in {best.report}: {best.key}{unread}"


# --- the rows' checks -------------------------------------------------------------------------------------------------


def _inspection_problems(root: Path, rows: Sequence[Row], *, under_release: bool) -> list[str]:
    """Carried owner decision 134 (D-50 upstream): an inspected row's evidence is `{kind: "inspection", cite:
    "<file>:L<a>-L<b>", reviewer}`, and only an inspected row has one; the cited lines exist in the file at HEAD (read
    with safe git, never the working tree), except under a release, whose head has moved on."""
    out: list[str] = []
    for row in rows:
        e = row["evidence"]
        if row["status"] != "inspected":
            if _is_inspection(e):
                out.append(
                    f"{row['requirement']} is {row['status']}: only an inspected row has an inspection as its evidence"
                )
            continue
        if not isinstance(e, dict) or e.get("kind") != "inspection":
            out.append(
                f'{row["requirement"]} is inspected: an inspected row\'s evidence is {{kind: "inspection", cite: '
                '"<file>:L<a>-L<b>"} (the harness adds reviewer)'
            )
            continue
        cite = e.get("cite")
        m = CITE.fullmatch(cite) if isinstance(cite, str) else None
        if not m or any(x in (".", "..") for x in m[1].split("/")):
            got = json.dumps(cite, ensure_ascii=False) if "cite" in e else "undefined"
            out.append(
                f"{row['requirement']} is inspected: cite <file>:L<a>-L<b>, a file of the repository and its lines "
                f"(got {got})"
            )
            continue
        start, end = int(m[2]), int(m[3])
        if under_release:
            continue
        blob: str | None = None
        if end >= start:
            try:
                blob = safe_git(root, ["cat-file", "blob", f"HEAD:{m[1]}"])
            except (GitError, UnicodeDecodeError, OSError):
                blob = None
        # safe_git trims the output: a file's last line is counted whether or not it ends with a newline
        lines = 0 if not blob else len(blob.split("\n"))
        if blob is None or end > lines:
            why = (
                ("the range is backwards" if end < start else "no such file at HEAD")
                if blob is None
                else f"the file has {lines} lines"
            )
            out.append(
                f"{row['requirement']} is inspected but its citation {cite} does not resolve at HEAD ({why}): "
                "cite lines of a committed file"
            )
    return out


def _requirements_text(root: Path, p: Paths) -> str | None:
    try:
        return (root / p.requirements).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def row_problems(root: Path, a: ActivePlan, rows: Sequence[Row], *, under_release: bool = False) -> list[str]:
    """What is wrong with the rows against the frozen requirements and the current traceability: a row for every
    requirement and acceptance criterion and no other; a `met` row cites, for each criterion it covers, an evidence
    test that passes (and none that fails); every other row has divergence and debt."""
    p = paths(a.change_id)
    text = _requirements_text(root, p)
    if text is None:
        return [f"{p.requirements} cannot be read"]
    covers: dict[str, list[str]] = {}
    for r in parse_requirements(text):
        covers[r["id"]] = [c["id"] for c in r["acceptanceCriteria"]]
        for c in r["acceptanceCriteria"]:
            if c["id"] != r["id"]:
                covers[c["id"]] = [c["id"]]
    problems: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if row["requirement"] in seen:
            problems.append(f"duplicate row {row['requirement']}")
        seen.add(row["requirement"])
    missing = [i for i in covers if i not in seen]
    if missing:
        problems.append(f"missing rows: {', '.join(missing)}")
    unknown = [r["requirement"] for r in rows if not _is_change_row(r) and r["requirement"] not in covers]
    if unknown:
        problems.append(f"not in requirements.md: {', '.join(unknown)}")
    for row in rows:
        if not _is_change_row(row):
            continue
        if not CHANGE_ROW.fullmatch(row["requirement"]):
            problems.append(
                f"{row['requirement']}: a change-level row's id is CHANGE/<slug> (lower-case letters and digits, words "
                "joined by hyphens)"
            )
        if row["status"] != "diverged":
            problems.append(
                f"{row['requirement']} is {row['status']}: a change-level row is diverged, with its divergence and debt"
            )
    for row in rows:
        if row["status"] not in ("met", "inspected") and (
            not _truthy(row.get("divergence")) or not _truthy(row.get("debt"))
        ):
            problems.append(f"{row['requirement']} is {row['status']}: it needs divergence and debt")
    problems += _inspection_problems(root, rows, under_release=under_release)
    for row in rows:
        if "projects" in row and row["status"] != "diverged":
            problems.append(f"{row['requirement']} names projects: {PROJECTS_HOWTO}")
    # the projects the change accepted as a divergence never fail a row (carried owner decision 133)
    waived = list(
        dict.fromkeys(
            x for r in rows if r["status"] == "diverged" and isinstance(r.get("projects"), list) for x in r["projects"]
        )
    )

    met = [r for r in rows if r["status"] == "met" and r["requirement"] in covers]
    # an inspected row rests on the code at the traceability's head, as a met row does on its results
    if not met and not any(r["status"] == "inspected" for r in rows):
        return problems
    try:
        trace = current_traceability(root, f".harness/changes/{a.change_id}", under_release=under_release)
    except (RefusedError, GitError) as err:
        return [*problems, str(err)]
    if trace is None:
        return [*problems, f"{p.traceability} is missing"]
    criteria: dict[str, Mapping[str, Any]] = {
        c["id"]: c for r in trace["requirements"] for c in r["acceptanceCriteria"]
    }
    required = (load_config(root).get("tests") or {}).get("requiredProjects")

    def outcome(c: Mapping[str, Any] | None, t: str) -> str | None:
        """A test run in projects is judged again here, without the projects the register waives."""
        each = ((c or {}).get("projects") or {}).get(t)
        result: str | None = ((c or {}).get("results") or {}).get(t)
        if not each:
            return result
        # a failure trace build counted that no project explains (a run naming no project) is never waived
        if result == "fail" and outcome_across(each, required) != "fail":
            return "fail"
        return outcome_across(each, required, waived)

    cases: _Cases | None = None
    for row in met:
        for crit in covers.get(row["requirement"], []):
            c = criteria.get(crit)
            listed: list[str] = list(c["tests"]) if c else []
            cited = [t for t in _tests(row) if t in listed]
            for t in cited:
                if outcome(c, t) == "fail":
                    problems.append(f"{row['requirement']} is met but its evidence {t} fails")
            if any(outcome(c, t) == "pass" for t in cited):
                continue
            # carried DEV-211: the reason for each cited test, and the closest testcase in the attached reports
            if cases is None:
                cases = _report_cases(root, a.change_id)
            if cited:
                why = ", ".join(
                    f"{t} has {'no result' if outcome(c, t) is None else f'result {outcome(c, t)}'}"
                    for t in cited
                    if outcome(c, t) != "fail"
                )
            else:
                shown = (
                    ", ".join(listed[:3]) + (f" and {len(listed) - 3} more" if len(listed) > 3 else "")
                    if listed
                    else "none"
                )
                why = f"no test of it is cited (traceability.json lists {shown})"
            target = "::".join(cited[0].split("::")[1:]) if cited else crit.replace("/", " ", 1)
            of = "it" if crit == row["requirement"] else crit
            problems.append(
                f"{row['requirement']} is met but no evidence is a passing test of {of}{f': {why}' if why else ''}; "
                f"{_closest(cases, target)}"
            )
    return problems


# --- the rendering ----------------------------------------------------------------------------------------------------


def _cell(s: str) -> str:
    return _NEWLINE_IN_CELL.sub(" ", s.replace("|", "\\|"))


def _front_of(register: Register, authors: Sequence[Author]) -> dict[str, Any]:
    return {
        "stage": "conformance",
        "changeId": register["changeId"],
        "authors": list(authors),
        "upstream": register["upstream"],
    }


def _line(r: Row) -> str:
    e = r["evidence"]
    if _is_inspection(e):
        reviewer = e["reviewer"]
        by = reviewer if reviewer.startswith("@") else f"validator run {_cell(reviewer)}"
        evidence = f"inspection of `{_cell(e['cite'])}` by {by}"
    else:
        evidence = ", ".join(f"`{_cell(x)}`" for x in e) if e else "—"
    projects = r.get("projects")
    divergence = (
        _cell(f"{r['divergence']}{f' (projects not counted: {", ".join(projects)})' if projects else ''}")
        if r.get("divergence")
        else "—"
    )
    d = r.get("debt")
    debt = _cell(f"{d['type']} · {d['severity']} · {d['owner']} · due {d['due']}") if d else "—"
    return " | ".join([r["requirement"], r["status"], evidence, divergence, debt])


def render_register(register: Register, authors: Sequence[Author]) -> str:
    """conformance.md: chain metadata, then the register as a table — a pure function of both."""
    rows = [_line(r) for r in register["rows"] if not _is_change_row(r)]
    # carried owner decision 138: the change-level divergences in their own section, only when there are any
    change = [_line(r) for r in register["rows"] if _is_change_row(r)]
    body = [
        f"# Conformance register — {register['changeId']}",
        "",
        f"Built {register['generatedAt']} from the validator's rows. A row that",
        "is not `met` needs its divergence accepted on the change PR (`conformance-accepted`).",
        "",
        "| Requirement | Status | Evidence | Divergence | Debt |",
        "|---|---|---|---|---|",
        *(f"| {r} |" for r in rows),
        "",
    ]
    if change:
        body += [
            "## Change-level divergences",
            "",
            "Divergences that concern the whole change, not one requirement; accepted on the change PR like any other.",
            "",
            "| Row | Status | Evidence | Divergence | Debt |",
            "|---|---|---|---|---|",
            *(f"| {r} |" for r in change),
            "",
        ]
    return _with_front(_front_of(register, authors), "\n".join(body))


# --- build ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Caller:
    """The agent run that called the build, as the hooks recorded the call."""

    run: str
    agent: str
    file: Path


def calling_run(root: Path, change_id: str) -> Caller | None:
    """Carried DEV-211: the agent run that called the build, from the agent-session hook's records in the main checkout
    (`.harness/tmp/sessions/conformance-build/<change>/<run>.json`), fresh (within two minutes, none from the future);
    two runs at once refuse; none is None (a person's own call, or no hooks). Never from a run ID or the environment."""
    folder = sessions_root(root) / ".harness/tmp/sessions/conformance-build" / change_id
    if not folder.is_dir():
        return None
    now = datetime.now(UTC)
    calls: list[Caller] = []
    for name in (n.name for n in folder.iterdir() if n.name.endswith(".json")):
        try:
            r = parse_json((folder / name).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, DataError):
            continue  # a record it cannot read names no run
        at = instant(r.get("at")) if isinstance(r, dict) else None
        age = (now - at).total_seconds() if at else None
        if age is None or not -5 <= age <= CALL_SECONDS:
            continue
        if isinstance(r.get("agentRunId"), str) and isinstance(r.get("agent"), str):
            calls.append(Caller(r["agentRunId"], r["agent"], folder / name))
    if len(calls) > 1:
        shown = ", ".join(sorted(f"{c.agent} {c.run}" for c in calls))
        raise RefusedError(f"two runs ({shown}) called conformance build at once; build it again")
    return calls[0] if calls else None


def _person_only(what: str) -> None:
    """Refuses what is a person's own in an agent's run, CI or a Claude Code session (upstream's `personOnly`; its
    "run it in your own terminal: harness …" hint is dropped)."""
    env = os.environ
    where = (
        "an agent's run (HARNESS_RUN_AGENT is set)"
        if env.get("HARNESS_RUN_AGENT")
        else "CI"
        if "CI" in env or "GITHUB_ACTIONS" in env
        else "a Claude Code session (CLAUDECODE is set)"
        if env.get("CLAUDECODE")
        else None
    )
    if where:
        raise RefusedError(f"{what} is a person's, in their own terminal: not in {where}")


def read_rows(root: Path | str, cwd: Path | str, file: str) -> str:
    """Carried DEV-251: the rows from a file in the checkout (relative to `cwd`; outside the checkout as written or once
    links are followed is refused), a regular file of at most ROWS_FILE_MAX bytes."""
    given = os.path.abspath(os.path.join(cwd, file))
    top = os.path.realpath(root)

    def inside(p: str, d: str) -> bool:
        return p == d or p.startswith(d + os.sep)

    outside = UsageError(
        f"--rows {file} is outside the checkout: write the rows to a file in the checkout "
        "(e.g. .harness/tmp/rows.json), or pass them on stdin"
    )
    if not inside(given, os.path.abspath(root)) and not inside(given, top):
        raise outside
    if not os.path.exists(given):
        raise UsageError(f"--rows {file} not found")
    real = os.path.realpath(given)
    if not inside(real, top):
        raise outside
    st = os.stat(real)
    if not os.path.isfile(real):
        raise UsageError(f"--rows {file} is not a regular file")
    if st.st_size > ROWS_FILE_MAX:
        raise UsageError(f"--rows {file} is {st.st_size} bytes; a rows file is at most {ROWS_FILE_MAX} bytes")
    try:
        return Path(real).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise UsageError(f"--rows {file} is not UTF-8 text") from None


def _parse_rows(text: str) -> Any:
    try:
        return parse_json(text)
    except DataError as err:
        cause = err.__cause__
        # the parser's own message, with its position (the end of the input has one too)
        why = f"{cause.msg} at position {cause.pos}" if isinstance(cause, json.JSONDecodeError) else str(err)
        raise UsageError(
            f"the rows are not JSON: {why}; pass them on stdin with a quoted heredoc (<<'ROWS'), or in a file in the "
            "checkout with --rows <file>"
        ) from None


def _well_formed(r: object) -> bool:
    if not isinstance(r, dict) or not isinstance(r.get("requirement"), str) or r.get("status") not in STATUS:
        return False
    e = r.get("evidence")
    return (isinstance(e, list) and all(isinstance(x, str) for x in e)) or _is_inspection(e)


def _no_link(root: Path, rel: str) -> None:
    """Refuses a write through a symbolic link (as plan md's): the repository's content is data, so a link committed
    at the register's files or any folder above them never sends the build's writes outside the repository."""
    at = root
    for part in Path(rel).parts:
        at = at / part
        if at.is_symlink():
            link = at.relative_to(root).as_posix()
            raise RefusedError(
                f"{link} is a symbolic link; conformance build writes only regular files in the repository"
            )


@dataclass(frozen=True)
class Built:
    json: str
    md: str
    register: Register


def conformance_build(
    root: Path | str,
    change: str | None = None,
    *,
    rows: str,
    catalogue: Catalogue,
    agent: str | None = None,
    run_id: str | None = None,
    author: Sequence[str] = (),
) -> Built:
    """The validator's rows (JSON text) checked against the frozen requirements and the current traceability, written
    as `.harness/changes/<id>/conformance.json` and rendered as `docs/specs/<id>/conformance.md` with chain metadata
    (REQ-GOV-009, carried SDD 02 §13). Its author is the agent run that called it, as the hooks recorded the call
    (carried DEV-211): `agent` and `run_id`, when given, must name that run, and it must be the validator's; with no
    such record, `author` (a person's own register) and nothing else. An inspected row records that run as its
    reviewer (carried owner decision 134)."""
    root = Path(root)
    a = active_plan(root, change)
    if not validator_node(a):
        raise RefusedError("no conformance register: the plan has no phase 6 validator node (docs-only)")
    if not a.plan.get("specFreeze"):
        raise RefusedError("the spec is not frozen: the register follows the frozen requirements")
    # carried DEV-251: agent and run_id are each checked against the hooks' record of the calling run
    caller = calling_run(root, a.change_id)
    # a person's register is a person's own, in their own terminal, with or without a hook record
    if not caller and author:
        _person_only("building the register as a person")
    if caller and author:
        raise RefusedError(
            f"{caller.agent} run {caller.run} called it: --author is a person's, in their own terminal; an agent's "
            "register is its run's (leave out --author)"
        )
    if not caller and (run_id is not None or agent is not None):
        raise RefusedError(
            "no record of the calling agent run: --agent and --run-id are checked against the hooks' record of the "
            "run, never taken on their word"
        )
    if caller and run_id is not None and run_id != caller.run:
        raise RefusedError(
            f"--run-id {run_id} is not the run that called conformance build ({caller.run}): leave --run-id out, the "
            "hooks' record names your run"
        )
    if caller and agent is not None and agent != caller.agent:
        raise RefusedError(f"--agent {agent} is not the agent that called conformance build ({caller.agent})")
    authors: list[Author] = []
    if caller:
        squad = a.plan.get("squad") or load_squad(root, catalogue).squad
        authors.append(
            {
                "squadSessionId": squad_session(root, squad),
                "changeId": a.change_id,
                "agent": caller.agent,
                "agentRunId": caller.run,
            }
        )
    authors += [{"login": x if x.startswith("@") else f"@{x}"} for x in author]
    if not authors:
        raise UsageError(
            "conformance build needs its author: run it in the validator's run with the sdlc-core hooks (their record "
            "of the call names the run; --agent and --run-id are optional and checked against it), or as a person "
            "with --author @login"
        )
    parsed = _parse_rows(rows)
    listed = parsed if isinstance(parsed, list) else parsed.get("rows") if isinstance(parsed, dict) else None
    # well-formed rows first, so the content checks only ever see objects of the right shape
    malformed = [
        f"row {i + 1} needs requirement, a status ({', '.join(STATUS)}) and an evidence list (an inspected row: an "
        "inspection)"
        for i, r in enumerate(listed if isinstance(listed, list) else [None])
        if not _well_formed(r)
    ]
    if malformed:
        raise RefusedError(f"register refused: rows are not valid: {'; '.join(malformed)}", {"problems": malformed})
    given_rows: list[Row] = listed if isinstance(listed, list) else []
    # carried owner decision 134: an inspection's reviewer is the run that built the register (or the person)
    reviewer = caller.run if caller else authors[0]["login"]
    given = [
        f"{r['requirement']}: the inspection's reviewer {r['evidence']['reviewer']} is not the run that built the "
        f"register ({reviewer}); leave it out, the harness records it"
        for r in given_rows
        if _is_inspection(r["evidence"]) and "reviewer" in r["evidence"] and r["evidence"]["reviewer"] != reviewer
    ]
    filled = [
        {**r, "evidence": {**r["evidence"], "reviewer": reviewer}} if _is_inspection(r["evidence"]) else r
        for r in given_rows
    ]
    register: Register = {
        # 3 with a change-level row (carried owner decision 138), 2 when a row names the projects it does not count
        "schemaVersion": 3
        if any(_is_change_row(r) for r in filled)
        else 2
        if any("projects" in r for r in filled)
        else 1,
        "changeId": a.change_id,
        "generatedAt": iso(datetime.now(UTC)),
        "upstream": upstream_of(root, a.change_id),
        "rows": filled,
    }
    p = paths(a.change_id)
    if not (root / p.traceability).exists():
        raise RefusedError(f"register refused: {p.traceability} is missing")
    # carried owner decision 138: a project the change does not count is a change-level divergence, one way only; a
    # register built before it still verifies
    projects_on_requirement = [
        f"{r['requirement']} names projects: {PROJECTS_HOWTO}"
        for r in filled
        if "projects" in r and not _is_change_row(r) and r["status"] == "diverged"
    ]
    problems = [*given, *projects_on_requirement, *row_problems(root, a, filled)]
    shape = validate_schema("conformance-register", register)
    problems += [f"{i.path} {i.message}" for i in shape.issues]
    if problems:
        every = list(dict.fromkeys(problems))
        # carried DEV-211: every refused row on its own line, never cut short
        shown = "\n".join(f"  - {x}" for x in every)
        raise RefusedError(
            f"register refused ({len(every)} problem{'' if len(every) == 1 else 's'}):\n{shown}", {"problems": every}
        )
    assert_chain_metadata(p.md, _front_of(register, authors))
    if caller and caller.agent != "validator":
        raise RefusedError(
            f"the validator builds the register, not {caller.agent} (run {caller.run}): the validator node's run "
            "builds it"
        )
    for target in (p.json, p.md):
        _no_link(root, target)  # every check before the first write: a refused build writes nothing
    (root / p.json).write_text(f"{json.dumps(register, indent=2, ensure_ascii=False)}\n", encoding="utf-8")
    (root / p.md).write_text(render_register(register, authors), encoding="utf-8")
    if caller:
        caller.file.unlink(missing_ok=True)  # used once
    return Built(p.json, p.md, register)


# --- verify -----------------------------------------------------------------------------------------------------------


def _read_register(root: Path, change_id: str) -> Any:
    try:
        return parse_json((root / paths(change_id).json).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, DataError):
        return None


def conformance_verify(root: Path | str, change: str | None = None, *, under_release: bool = False) -> list[str]:
    """`conformance verify` (carried SDD 02 §13): the register's rows re-checked as at build, its upstream hashes
    current, and conformance.md exactly its rendering, built by the run of the validator node's latest validator
    verdict (carried DEV-211)."""
    root = Path(root)
    a = active_plan(root, change)
    p = paths(a.change_id)
    register = _read_register(root, a.change_id)
    if not register or not validate_schema("conformance-register", register).ok:
        return [f"{p.json} is missing or not a valid register"]
    failures = row_problems(root, a, register["rows"], under_release=under_release)
    for u in register["upstream"]:
        if _file_hash(root, u["path"]) != u["sha256"]:
            failures.append(f"upstream {u['path']} changed since the register was built")
    # the upstream list itself: every artifact the change has now, and no other (carried SDD 02 §13)
    listed = [u["path"] for u in register["upstream"]]
    now = [u["path"] for u in upstream_of(root, a.change_id)]
    failures += [f"upstream list differs: {x} is not in the register" for x in now if x not in listed]
    failures += [f"upstream list differs: {x} is no longer an upstream" for x in dict.fromkeys(listed) if x not in now]
    try:
        md = (root / p.md).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        md = ""
    front = _frontmatter(md)
    if not validate_schema("artifact-frontmatter", front).ok or front.get("stage") != "conformance":
        failures.append(f"{p.md} is not valid chain metadata")
    found = front.get("authors")
    authors: list[Author] = found if isinstance(found, list) else []
    if md != render_register(register, authors):
        failures.append(f"{p.md} is not the rendering of conformance.json")
    # carried DEV-211: an agent's register is the run's that recorded the validator node's latest validator verdict
    node = validator_node(a)
    verdict = (
        read_verdict(root, f".harness/changes/{a.change_id}/verdicts/{node['id']}.validator.json") if node else None
    )
    runs = [x["agentRunId"] for x in authors if isinstance(x, dict) and isinstance(x.get("agentRunId"), str)]
    latest = ((verdict or {}).get("reviewer", {}).get("session") or {}).get("agentRunId")
    if node and verdict and runs and latest not in runs:
        failures.append(
            f"{p.md} was built by validator run {', '.join(runs)}, but the latest validator verdict on {node['id']} is "
            f"run {latest or '(none named)'}'s: build it again in that run, or record the verdict from the run that "
            "built it"
        )
    return failures


def register_problems(root: Path | str, a: ActivePlan, node: Mapping[str, Any]) -> list[str]:
    """Carried DEV-211: the phase 6 validator node's register (carried SDD 02 §13): there is one, `conformance_verify`
    passes on it (rows, upstream hashes, rendering, its run), and the traceability it rests on is current (no code
    changed since trace build). Any other node, and a plan without the validator node (docs-only), has none to check.
    Plan complete prefixes each with `<node> cannot complete: `."""
    root = Path(root)
    v = validator_node(a)
    if not v or v["id"] != node["id"]:
        return []
    directory = f".harness/changes/{a.change_id}"
    if not (root / directory / "conformance.json").exists():
        return ["no conformance register"]
    out: list[str] = []
    try:
        if current_traceability(root, directory) is None:
            out.append(f"{directory}/traceability.json is missing")
    except (RefusedError, GitError) as err:
        out.append(str(err))
    for f in conformance_verify(root, a.change_id):
        if f not in out:
            out.append(f)
    return out
