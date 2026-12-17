"""The acceptance criteria a test proves, read from its name, and a test report's results per criterion (REQ-AGT-007;
carried M09 test 6, DEV-266), as the evidence pack's `tddCommits` reads a node's attached reports.

Ported from sdlc-harness `21adf8c` `packages/cli/src/tdd.ts`: `acsOf`, `acOf`, `reportScan`, `reportResults` and
`tddCommits`. Departure: a report over 16 MiB (`MAX_FILE_BYTES`, the harness's read cap) is not read, where upstream's
cap is 20 MB.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_state.git import GitError, git_ok, ref_exists, safe_git
from sdlc_state.node_trailer import messages_of, nodes_named
from sdlc_state.plan_dag import CHANGES, ActivePlan
from sdlc_state.plan_extend import tester_of_coder
from sdlc_state.repo_files import MAX_FILE_BYTES, NotRegularError, read_regular
from sdlc_state.trace import parse_requirements
from sdlc_state.verdicts import read_verdict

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


# --- tddCommits (carried REQ-AGT-007, SDD 10 §2) ------------------------------------------------------------------


def _reports_of(attachments: Sequence[Mapping[str, Any]], node: str) -> list[str]:
    """A node's attached test reports (`test-report/<node-id>.*`), as evidence attach names them."""
    return sorted(
        e["path"]
        for e in attachments
        if e.get("kind") == "test-report" and posixpath.basename(e["path"]).startswith(f"{node}.")
    )


def _results(
    root: Path, reports: Sequence[str], warn: Callable[[str], None], used: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """Per-criterion results summed over a node's reports; `report` is the first report that names the criterion.
    Each report read goes into `used` with its sha256 (of the bytes read)."""
    out: dict[str, dict[str, Any]] = {}
    for report in reports:
        try:
            data = read_regular(root / report, MAX_FILE_BYTES, root=root)
        except NotRegularError:
            warn(f"{report} is not a regular file; it is not read")
            continue
        except OSError:
            continue  # not there: nothing to read
        if data is None:
            warn(f"{report} is larger than 16 MiB; it is not read")
            continue
        used[report] = hashlib.sha256(data).hexdigest()
        scanned = report_scan(data.decode("utf-8", "replace"))
        for p in scanned.problems:
            warn(f"{report} is malformed: {p}")
        for ac, r in scanned.results.items():
            prev = out.get(ac)
            out[ac] = (
                {
                    "failed": prev["failed"] + r["failed"],
                    "passed": prev["passed"] + r["passed"],
                    "report": prev["report"],
                }
                if prev
                else {**r, "report": report}
            )
    return out


def _node_head(a: ActivePlan, node: str) -> str | None:
    """The newest commit of this change (not on the base branch) whose `Harness-Node:` lines name the node and that
    changes something outside `.harness/`: the code the green run tested, not the commit that only adds its report.
    The node's line counts from any line of the message; a commit naming several nodes counts for each (decision 52,
    D-32)."""
    base = a.plan["baseBranch"]
    refs = [r for r in (f"refs/remotes/origin/{base}", f"refs/heads/{base}") if ref_exists(a.root, r)]
    try:
        log = safe_git(
            a.root, ["log", "-z", "--no-merges", "--format=%H%n%B", "HEAD", *(["--not", *refs] if refs else [])]
        )
    except GitError:
        return None
    for sha, message in messages_of(log).items():
        if node not in nodes_named(message):
            continue
        try:
            files = safe_git(a.root, ["diff-tree", "--no-commit-id", "--name-only", "-r", sha])
        except GitError:
            continue
        if any(f and not f.startswith(".harness/") for f in files.split("\n")):
            return sha
    return None


def _change_criteria(a: ActivePlan) -> tuple[set[str], list[str]] | None:
    """The change's requirements and their acceptance criteria (`docs/specs/<id>/requirements.md`), if any."""
    try:
        data = read_regular(
            Path(a.root) / f"docs/specs/{a.change_id}/requirements.md", MAX_FILE_BYTES, root=Path(a.root)
        )
    except OSError:
        return None
    if data is None:
        return None
    reqs = parse_requirements(data.decode("utf-8", "replace"))
    return {r["id"] for r in reqs}, [c["id"] for r in reqs for c in r["acceptanceCriteria"]]


def _inspected_criteria(a: ActivePlan) -> set[str]:
    """The criteria the change's committed register (`conformance.json` at HEAD, the one reviewers saw) records as
    `inspected`: verified by reading code or config where no automated test is possible. None without a committed
    register, or one that cannot be read (each criterion then warns on its own)."""
    try:
        rows = json.loads(safe_git(a.root, ["show", f"HEAD:{CHANGES}/{a.change_id}/conformance.json"])).get("rows")
    except (GitError, ValueError, AttributeError):
        return set()
    return {
        r["requirement"]
        for r in (rows if isinstance(rows, list) else [])
        if isinstance(r, dict) and r.get("status") == "inspected" and isinstance(r.get("requirement"), str)
    }


def _numeric(text: str) -> list[Any]:
    """A sort key ordering the numbers in `text` by value (`AC-2` before `AC-10`), as upstream's numeric collation."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", text) if part]


def tdd_commits(
    a: ActivePlan, attachments: Sequence[Mapping[str, Any]], warnings: list[str], notes: list[str]
) -> list[dict[str, Any]]:
    """`tddCommits[]` (carried REQ-AGT-007, SDD 10 §2): for each build node with an attached test report, the red side
    comes from each test node it depends on that is its own stack's QA node (carried DEV-118) whose
    `tests-red-first` verdict passed (its red commit, `reviewedCommit`, and that node's attached reports) and the
    green side from the build node's own reports at its newest commit naming it (`Harness-Node`) that changes code.
    One entry per acceptance criterion of the change's requirements.md that both sides report, found from the test
    names, when the red commit is an ancestor of (and not) the green commit, a red test fails and the green tests
    pass. The reports are trusted as attached: nothing proves a green report came from the green commit. Each report
    read is named with its sha256 in `notes` (the evidence schema has no field for it). Nothing is made up: every
    case it cannot verify is a warning, and so is every criterion of the change left without an entry, those the
    register records as inspected in one warning (carried DEV-267). A criterion another build node's pair verified
    again keeps the first pair: one note with the count (carried DEV-266)."""
    root = Path(a.root)
    entries: dict[str, dict[str, Any]] = {}
    first_of: dict[tuple[str, str], str] = {}  # (build node, criterion) → the build node's first test node reporting it
    again: set[str] = set()
    vdir = f"{CHANGES}/{a.change_id}/verdicts"
    change = _change_criteria(a)
    warned: set[str] = set()

    def warn(m: str) -> None:
        if m not in warned:
            warnings.append(f"tddCommits: {m}")
        warned.add(m)

    used: dict[str, str] = {}
    nodes = a.plan["nodes"]
    for build in (n for n in nodes if n["phase"] == "5" and n["kind"] != "human-gate"):
        green_reports = _reports_of(attachments, build["id"])
        if not green_reports:
            continue
        if read_verdict(root, f"{vdir}/{build['id']}.tests-red-first.json"):
            warn(
                f"{build['id']} recorded its own tests-red-first verdict: its red and green reports cannot be told "
                "apart (attach the red run under the test node)"
            )
        head = _node_head(a, build["id"])
        if not head:
            warn(f"no commit names {build['id']} (Harness-Node trailer); its green result is skipped")
            continue
        green = _results(root, green_reports, warn, used)
        # carried DEV-118: a build node depends on every phase 4 node; its red side is its own stack's QA node (in a
        # platform, in its own repository). A coder the harness does not map keeps every node it depends on.
        tester = tester_of_coder(build.get("agent"))
        reds = [
            d
            for d in build.get("dependsOn") or []
            if not tester
            or any(t["id"] == d and t.get("agent") == tester and t.get("repo") == build.get("repo") for t in nodes)
        ]
        for test_node in reds:
            v = read_verdict(root, f"{vdir}/{test_node}.tests-red-first.json")
            if not v or v["verdict"] != "pass" or not v.get("reviewedCommit"):
                continue
            red_commit = v["reviewedCommit"]
            ordered = red_commit != head and git_ok(a.root, ["merge-base", "--is-ancestor", red_commit, head])
            for ac, red in _results(root, _reports_of(attachments, test_node), warn, used).items():
                # a requirement named alone is a criterion only when it has no AC lines; else a mention, not a claim
                if "/" not in ac and not (change and ac in change[1]):
                    continue
                req = ac.split("/")[0]
                if change and req not in change[0]:
                    warn(f"{req} is not a requirement of {a.change_id} (a test in {test_node}'s reports names it)")
                    continue
                if change and ac not in change[1]:
                    warn(f"{ac} is not an acceptance criterion of {a.change_id}'s requirements.md")
                    continue
                g = green.get(ac)
                if not g:
                    warn(f"{ac} has a red result but no green one in {build['id']}'s reports")
                elif red_commit == head:
                    warn(f"{ac}: the red and green results are the same commit ({red_commit[:7]})")
                elif not ordered:
                    warn(f"{ac}: the red commit {red_commit[:7]} is not an ancestor of the green commit {head[:7]}")
                elif red["failed"] == 0:
                    warn(f"{ac}: no test fails at the red commit ({test_node})")
                elif g["failed"] > 0 or g["passed"] == 0:
                    warn(f"{ac}: the green result has failing tests or none passing ({build['id']})")
                elif (build["id"], ac) in first_of:
                    # two of the build node's own test nodes: which red its green answers is unclear
                    warn(
                        f"{ac} is reported by more than one of {build['id']}'s test nodes "
                        f"({first_of[(build['id'], ac)]}, {test_node}); the first is kept"
                    )
                else:
                    first_of[(build["id"], ac)] = test_node
                    if ac in entries:
                        again.add(ac)
                        continue
                    entries[ac] = {
                        "ac": ac,
                        "red": {
                            "commit": red_commit,
                            "failed": red["failed"],
                            "passed": red["passed"],
                            "report": red["report"],
                        },
                        "green": {"commit": head, "failed": g["failed"], "passed": g["passed"], "report": g["report"]},
                    }
    # carried DEV-266: another stack's sound pair for a criterion already recorded is no problem: one note, counted
    if again:
        many = "criterion is" if len(again) == 1 else "criteria are"
        notes.append(
            f"tddCommits: {len(again)} {many} verified by more than one red/green pair (each from another build node); "
            "the first pair is kept"
        )
    # carried DEV-267: a criterion the register records as inspected has no red/green by design: one warning for all
    # of them; every other criterion without an entry warns on its own
    inspected = _inspected_criteria(a)
    by_design: list[str] = []
    for c in change[1] if change else []:
        if c in entries:
            continue
        if c in inspected:
            by_design.append(c)
        else:
            warn(f"{c} has no verified red/green entry")
    if by_design:
        what = (
            "criterion the register records as inspected (verified by reading code or config) has"
            if len(by_design) == 1
            else "criteria the register records as inspected (verified by reading code or config) have"
        )
        warn(f"{len(by_design)} {what} no red/green entry, as expected: {', '.join(by_design)}")
    notes += [f"tddCommits: {report} sha256 {sha}" for report, sha in sorted(used.items())]
    return sorted(entries.values(), key=lambda e: _numeric(e["ac"]))
