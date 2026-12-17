"""The results of a change's traced tests, from the runners' JUnit XML reports (carried REQ-AGT-005, SDD 02 §5, §13;
DEV-213, DEV-214, DEV-230; owner decision 133 for Playwright's projects), never a guess.

Ported from sdlc-harness `21adf8c` `packages/cli/src/trace.ts`: `decode`, `RUNNERS`, `detectRunner`, `junitCases`,
`layoutAt`, `under`, `candidates`, `classMatches`, `SEPARATORS`, `methodOf`, `titleOf`, `specIds`, `worst`,
`resolveResults`, `templateHits` and `goPackages`. A character reference no code point has (past U+10FFFF, or a
surrogate) is kept as written: upstream's `String.fromCodePoint` throws past U+10FFFF and returns a lone surrogate,
which UTF-8 cannot write.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sdlc_state.git import safe_git_bytes
from sdlc_state.trace import criteria_in, outcome_across
from sdlc_state.trace_titles import _S, matches_case

# the test runners whose reports trace build normalises (DEV-213); `junit` is any other JUnit XML
RUNNERS = ("vitest", "surefire", "playwright", "junit")
# how many conflicts and unmatched cases a warning lists before it counts the rest
LISTED = 20

_W = "A-Za-z0-9_"
_DOT = "[^\n\r\u2028\u2029]"
_ATTRS = "((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)"
_ELEMENT = re.compile(f"<testsuite(?![{_W}]){_ATTRS}/?>|<testcase(?![{_W}]){_ATTRS}(/>|>([\\s\\S]*?)</testcase>)")
_CDATA = re.compile(r"<!\[CDATA\[[\s\S]*?\]\]>")
_OUTPUT = re.compile(f"<(system-out|system-err)(?![{_W}])[\\s\\S]*?</\\1>")
_FAILED = re.compile(f"<(failure|error)(?![{_W}])")
_SKIPPED = re.compile(f"<skipped(?![{_W}])")
_HEX_REF = re.compile(r"&#x([0-9a-fA-F]+);")
_DEC_REF = re.compile(r"&#([0-9]+);")
_VITEST_ROOT = re.compile(r"(vitest|vite)\.config\.[cm]?[jt]s\Z|package\.json\Z")
_PLAYWRIGHT_CONFIG = re.compile(f"playwright(\\.[{_W}.-]+)?\\.config\\.[cm]?[jt]s\\Z")
_TEST_DIR = re.compile(f"(?<![{_W}])testDir[{_S}]*:[{_S}]*(['\"`])([^'\"`$]+)\\1")
_ANY_TEST_DIR = re.compile(f"(?<![{_W}])testDir[{_S}]*:")
_GO_MODULE = re.compile(f'^module[{_S}]+"?([^"{_S}]+)"?', re.M)
_INNER = re.compile(f"\\${_DOT}*\\Z")
_EXTENSION = re.compile(r"\.[^/.]+\Z")
_METHOD = re.compile(f"([{_W}$]+)(?:\\([^()]*\\))?(?:\\[[0-9]+\\])?")
# a case's IDs in any stack's spelling (`REQ_ACC_010_AC2_…`, `test_req_acc_010_ac_2`, `NFR_001`)
_STACK_ID = re.compile(
    r"(?<![A-Za-z0-9])(?:REQ[-_ ]([A-Za-z][A-Za-z0-9]*)[-_ ]([0-9]{3,})|NFR[-_ ]?([0-9]{3,})|AC[-_ ]?([0-9]+))"
    r"(?![0-9])",
    re.I | re.A,  # JavaScript's `/i` never folds a non-ASCII letter into an ASCII one (long s is not s)
)
_MODULE_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
# the separators each runner joins describe titles with: the title follows the last one that leaves a known title
SEPARATORS: dict[str, tuple[str, ...]] = {
    "vitest": (" > ",),
    "playwright": (" \u203a ",),
    "surefire": (),
    "junit": (" > ", " \u203a "),
}


@dataclass(eq=False)
class JUnitCase:
    """One test case of a report; compared by identity, as upstream's objects are."""

    classname: str
    file: str  # the `file` attribute pytest and Playwright may write
    name: str
    result: str  # pass, fail or skipped
    runner: str
    project: str  # a Playwright case's project (its `<testsuite hostname>`), else ""
    run: str  # what tells this run apart from another run of the same test: its project, else the report's name


@dataclass
class Layout:
    """What the runners' roots are made of at HEAD: its paths, Playwright's configs, each Go test file's package."""

    paths: set[str]
    vitest_roots: set[str]  # directories holding a vitest or vite config, or a package.json
    playwright: list[tuple[str, str]]  # (the config's directory, its testDir)
    go_packages: dict[str, str]


@dataclass
class Resolved:
    results: dict[str, str] = field(default_factory=dict)
    projects: dict[str, dict[str, str]] = field(default_factory=dict)
    ambiguous: int = 0
    many_templates: int = 0
    conflicts: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    claimed: dict[str, list[JUnitCase]] = field(default_factory=dict)
    unmatched_cases: list[tuple[JUnitCase, str]] = field(default_factory=list)
    outside: list[JUnitCase] = field(default_factory=list)


def _code_point(m: re.Match[str], base: int) -> str:
    digits = m[1].lstrip("0") or "0"
    if len(digits) > 7:  # past U+10FFFF in either base (and past Python's int() digit limit)
        return m[0]
    n = int(digits, base)
    return chr(n) if n <= 0x10FFFF and not 0xD800 <= n <= 0xDFFF else m[0]


def decode(s: str) -> str:
    s = _HEX_REF.sub(lambda m: _code_point(m, 16), s)
    s = _DEC_REF.sub(lambda m: _code_point(m, 10), s)
    for entity, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        s = s.replace(entity, char)
    return s


def detect_runner(xml: str) -> str:
    """The runner that wrote a report, from what each one writes at its top (`junit` when none is recognised)."""
    top = xml[:4096]
    if re.search("maven-surefire-plugin|surefire-test-report", top):
        return "surefire"
    if re.search(f'<testsuites(?![{_W}])[^>]*(?<![{_W}])name="vitest tests"', top):
        return "vitest"
    if re.search(f'<testsuites[{_S}]+id=""[{_S}]+name=""', top):
        return "playwright"
    return "junit"


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(f'(?<![{_W}]){name}="([^"]*)"', attrs)
    return m[1] if m else None


def junit_cases(xml: str, runner: str, report: str) -> list[JUnitCase]:
    """A report's cases in one forward pass; each Playwright case carries its project (its `<testsuite hostname>`).
    Attributes may hold ">" inside their quotes; outcomes are read outside CDATA and captured output."""
    out: list[JUnitCase] = []
    project = ""
    for m in _ELEMENT.finditer(xml):
        if m[1] is not None:
            project = decode(_attr(m[1], "hostname") or "")
            continue
        attrs = m[2] or ""
        name = _attr(attrs, "name")
        if name is None:
            continue
        body = _OUTPUT.sub("", _CDATA.sub("", m[4] or ""))
        out.append(
            JUnitCase(
                classname=decode(_attr(attrs, "classname") or ""),
                file=decode(_attr(attrs, "file") or ""),
                name=decode(name),
                result="fail" if _FAILED.search(body) else "skipped" if _SKIPPED.search(body) else "pass",
                runner=runner,
                project=project if runner == "playwright" else "",
                run=project if runner == "playwright" and project else report,
            )
        )
    return out


def _dir_of(p: str) -> str:
    return p[: p.rindex("/")] if "/" in p else ""


def _at(directory: str, name: str) -> str:
    return f"{directory}/{name}" if directory else name


def layout_at(
    root: Path, head: str, at_head: Callable[[str], str | None], test_files: Sequence[str], limit: int
) -> Layout:
    """The layout at HEAD: one `git ls-tree`, Playwright's configs, and the Go test files' packages."""
    listing = safe_git_bytes(
        root, ["-c", "core.quotePath=false", "ls-tree", "-r", "-z", "--name-only", head], limit=limit
    )
    paths = {p for p in listing.decode("utf-8", "replace").split("\0") if p}
    vitest_roots: set[str] = set()
    playwright: list[tuple[str, str]] = []
    for p in sorted(paths):
        name = p[p.rfind("/") + 1 :]
        if _VITEST_ROOT.match(name):
            vitest_roots.add(_dir_of(p))
        if _PLAYWRIGHT_CONFIG.match(name):
            # testDir as the config writes it, else Playwright's default (the config's directory); a computed one is
            # not read: that config places nothing (its cases are reported unmatched)
            text = at_head(p) or ""
            literal = _TEST_DIR.search(text)
            if literal:
                playwright.append((_dir_of(p), literal[2]))
            elif not _ANY_TEST_DIR.search(text):
                playwright.append((_dir_of(p), "."))
    return Layout(paths, vitest_roots, playwright, go_packages(test_files, at_head))


def go_packages(files: Sequence[str], at_head: Callable[[str], str | None]) -> dict[str, str]:
    """The import path of each Go test file's package: the nearest go.mod's module path at HEAD plus the directory
    below."""
    out: dict[str, str] = {}
    modules: dict[str, str | None] = {}
    for f in files:
        if not f.endswith(".go"):
            continue
        directory = _dir_of(f)
        d: str | None = directory
        while d is not None:
            if d not in modules:
                mod = at_head(_at(d, "go.mod"))
                found = _GO_MODULE.search(mod) if mod is not None else None
                modules[d] = None if mod is None else found[1] if found else ""
            module = modules[d]
            if module is not None:
                if module:
                    out[f] = module if directory == d else f"{module}/{directory[len(d) + 1 if d else 0 :]}"
                break
            d = None if d == "" else _dir_of(d)
    return out


def _under(files: Sequence[str], rel: str, is_root: Callable[[str], bool]) -> list[str]:
    """`rel` under some directory that `is_root` accepts: the files among `files` it names."""
    return [
        f for f in files if (f == rel or f.endswith(f"/{rel}")) and is_root(f[: len(f) - len(rel)].removesuffix("/"))
    ]


def _normalize(*parts: str) -> str:
    """Node's `posix.normalize(posix.join(…))`: the parts joined (an absolute one does not restart the path)."""
    return posixpath.normpath("/".join(p for p in parts if p))


def candidates(c: JUnitCase, files: Sequence[str], layout: Layout) -> list[str]:
    """The changed test files a case names (DEV-213), normalised per runner as the runner writes it: Vitest's classname
    under its root (a directory with a vitest or vite config, or a package.json); Surefire's class as a path under a
    module's test sources (`<module>/src/test/{java,kotlin}/`, the module holding a pom.xml or a Gradle build);
    Playwright's classname under a config's directory and its `testDir`; any other report by its `file` attribute
    alone when it has one, else its classname as a path or its tail, a dotted class (a nested `…$Inner` too) or a
    dotted module and class (pytest), and for a Go file exactly its package's import path (`go_packages`)."""
    rel = (c.file or c.classname).removeprefix("./")
    if not rel:
        return []
    if c.runner == "vitest":
        return _under(files, rel, lambda r: r in layout.vitest_roots)
    if c.runner == "playwright":
        want = {_normalize(d or ".", test_dir, rel) for d, test_dir in layout.playwright}
        return [f for f in files if f in want]
    if c.runner == "surefire":
        path = _INNER.sub("", c.classname).replace(".", "/")
        found: dict[str, None] = {}
        for lang in ("java", "kotlin"):
            for ext in (".java", ".kt"):
                for f in _under(
                    files,
                    f"src/test/{lang}/{path}{ext}",
                    lambda mod: any(_at(mod, m) in layout.paths for m in _MODULE_FILES),
                ):
                    found[f] = None
        return list(found)
    return [f for f in files if _class_matches(f, c, layout.go_packages.get(f))]


def _class_matches(file: str, c: JUnitCase, go_package: str | None) -> bool:
    """Any other report's placement (see `candidates`)."""
    no_ext = _EXTENSION.sub("", file)

    def tail(p: str) -> bool:
        return file == p or file.endswith(f"/{p}") or no_ext == p or no_ext.endswith(f"/{p}") or p.endswith(f"/{file}")

    if c.file:
        return tail(c.file)
    classname = _INNER.sub("", c.classname)
    if not classname:
        return False
    if file.endswith(".go"):
        return go_package is not None and classname == go_package
    if tail(classname) or tail(classname.replace(".", "/")):
        return True
    # a dotted module and class (pytest): the module is the classname without its last segment; a one-segment module
    # (pytest's rootdir) only when the classname is that module and one class
    dotted = classname.split(".")
    lowest = 1 if len(dotted) == 2 else 2
    return any(tail("/".join(dotted[:k])) for k in range(len(dotted) - 1, lowest - 1, -1))


def _method_of(name: str) -> str:
    """A JUnit 5 invocation as Surefire names it, `method(Type)[2]` or `method[2]`: the method's name."""
    m = _METHOD.fullmatch(name)
    return m[1] if m else name


def title_of(c: JUnitCase, known: Mapping[str, list[int]], go: bool) -> str | None:
    """The known title a case's name gives, never by blind splitting: the name itself; else the longest known title
    the name ends with after its runner's separator; else, for Surefire and other JUnit, a method's invocation
    (`method(Type)[i]`); for a Go file, a subtest's parent (`TestX/sub`)."""
    name = c.name
    if name in known:
        return name
    best: str | None = None
    for sep in SEPARATORS[c.runner]:
        i = name.find(sep)
        while i >= 0:
            rest = name[i + len(sep) :]
            if rest in known:
                if best is None or len(rest) > len(best):
                    best = rest
                break
            i = name.find(sep, i + 1)
    if best is not None:
        return best
    if c.runner in ("surefire", "junit"):
        m = _method_of(name)
        if m != name and m in known:
            return m
    if go and "/" in name:
        parent = name[: name.index("/")]
        if parent in known:
            return parent
    return None


def spec_ids(text: str) -> str:
    """A text's IDs in any stack's spelling written as the spec writes them (`REQ-ACC-010 AC-2`), for `criteria_in`;
    hyphenated IDs are kept as they are."""

    def spelled(m: re.Match[str]) -> str:
        if m[1] is not None:
            return f" REQ-{m[1].upper()}-{m[2]} "
        return f" NFR-{m[3]} " if m[3] is not None else f" AC-{m[4]} "

    return _STACK_ID.sub(spelled, text)


def worst(cs: Sequence[JUnitCase]) -> str | None:
    """Several runs of one test (a case per project, or the same test in two reports): a failure in any fails it."""
    if not cs:
        return None
    if any(c.result == "fail" for c in cs):
        return "fail"
    return "pass" if any(c.result == "pass" for c in cs) else "skipped"


def _same_set(a: Sequence[Any], b: Sequence[Any]) -> bool:
    return len(a) == len(b) and all(any(x is y for y in b) for x in a)


def _template_hits(c: JUnitCase, templates: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The template titles of a file a case's name matches (`matches_case`, its runner's separators)."""
    return [t for t in templates if matches_case(c.name, SEPARATORS[c.runner], t["parts"])]


def resolve_results(
    cases: Sequence[JUnitCase],
    files: Mapping[str, dict[str, Any]],
    layout: Layout,
    reqs: list[dict[str, Any]],
    required: Sequence[str] | None = None,
) -> Resolved:
    """The reports' results for the traced tests (DEV-213, DEV-214), never a guess. Each case is placed in the changed
    test file it names (`candidates`); when it names several, only those declaring its title remain, and a case still
    naming several is given to none (counted). In its file it belongs to the one declaration its title names
    (`title_of`); a title two declarations carry gives nothing. Failing a title, it belongs to the one template title of
    its file it matches (DEV-230); two or more give it to none (reported). A case naming no file goes to the one traced
    file that declares its name, when every case of that name names no file. A test no case names by title takes, by
    IDs, the cases of its file that no title claimed whose IDs (in any spelling, classname before name) are exactly
    its criteria, when no other declaration of the file names that set. A test's Playwright runs are judged per
    project (`outcome_across`); its other runs that disagree count as a failure; every disagreement is reported with
    the outcome counted. Every case placed in a changed test file, or carrying IDs, that gives no result is reported
    with the closest traced key (or the templates it matched); the rest are outside the change (counted).

    `files` maps each changed test file to `{tests, named, spelled, computed}`: its declarations, each one's criteria
    as traced and in any spelling, and whether a test of it is titled by a name or an expression."""
    listed = list(files)
    known: dict[str, dict[str, list[int]]] = {}
    templates: dict[str, list[dict[str, Any]]] = {}
    for f, ft in files.items():
        m: dict[str, list[int]] = {}
        by_title: dict[str, dict[str, Any]] = {}
        for i, t in enumerate(ft["tests"]):
            for n in dict.fromkeys([t["name"], *([t["alias"]] if t.get("alias") else [])]):
                m.setdefault(n, []).append(i)
            if not t.get("template"):
                continue
            if t["name"] in by_title:
                by_title[t["name"]]["ix"].append(i)
            else:
                by_title[t["name"]] = {"title": t["name"], "parts": t["template"], "ix": [i]}
        known[f] = m
        templates[f] = [] if ft.get("computed") else list(by_title.values())

    def pick(c: JUnitCase, f: str) -> dict[str, Any] | None:
        """The declarations a case names in file `f`: by its title, else by the one template it matches."""
        k = known.get(f, {})
        title = title_of(c, k, f.endswith(".go"))
        if title is not None:
            return {"ix": k.get(title, [])}
        hits = _template_hits(c, templates.get(f, []))
        if len(hits) > 1:
            return {"many": [h["title"] for h in hits]}
        return {"ix": hits[0]["ix"]} if hits else None

    out = Resolved()
    loose: dict[str, list[JUnitCase]] = {}  # a file: its placed cases no title claimed
    leftover: list[dict[str, Any]] = []
    named: dict[str, int] = {}
    nameless: dict[str, int] = {}
    for c in cases:
        named[c.name] = named.get(c.name, 0) + 1
        if not c.classname and not c.file:
            nameless[c.name] = nameless.get(c.name, 0) + 1

    def claim(key: str, c: JUnitCase) -> None:
        out.claimed.setdefault(key, []).append(c)

    for c in cases:
        if not c.classname and not c.file:
            owners = [f for f in listed if c.name in known.get(f, {})]
            if len(owners) == 1 and named.get(c.name) == nameless.get(c.name):
                ix = known[owners[0]][c.name]
                if len(ix) == 1:
                    claim(f"{owners[0]}::{files[owners[0]]['tests'][ix[0]]['name']}", c)
                    continue
            leftover.append({"c": c, "where": ""})
            continue
        place = candidates(c, listed, layout)
        if len(place) > 1:
            # a literal title decides first; template titles only when no file declares it literally (review C5)
            literal = [f for f in place if title_of(c, known.get(f, {}), f.endswith(".go")) is not None]
            declaring = literal or [f for f in place if pick(c, f) is not None]
            if len(declaring) > 1:
                out.ambiguous += 1
                note = f"names {len(declaring)} changed test files declaring its test"
                leftover.append({"c": c, "where": "", "several": True, "note": note})
                continue
            place = declaring
        if not place:
            leftover.append({"c": c, "where": ""})
            continue
        f = place[0]
        got = pick(c, f)
        if got and "many" in got:
            out.many_templates += 1
            note = f"matches {len(got['many'])} template titles: {'; '.join(got['many'])}"
            leftover.append({"c": c, "where": f, "note": note})
            continue
        ix = got["ix"] if got else []
        if len(ix) == 1:
            claim(f"{f}::{files[f]['tests'][ix[0]]['name']}", c)
        elif not ix:
            loose.setdefault(f, []).append(c)
        else:
            leftover.append({"c": c, "where": f})
    # by IDs, for a traced test no title claimed: the unclaimed cases of its file whose IDs are its criteria
    used: set[int] = set()  # the cases the IDs gave, by identity
    for f, ft in files.items():
        pool = loose.get(f, [])
        if not pool:
            continue
        ids = [criteria_in(spec_ids(f"{c.classname}\n{c.name}"), reqs) for c in pool]
        for i, t in enumerate(ft["tests"]):
            mine = ft["named"][i]
            key = f"{f}::{t['name']}"
            if not mine or key in out.claimed:
                continue
            if any(j != i and _same_set(s, mine) for j, s in enumerate(ft["spelled"])):
                continue
            for k, c in enumerate(pool):
                if _same_set(ids[k], mine):
                    claim(key, c)
                    used.add(id(c))
        leftover += [{"c": c, "where": f} for c in pool if id(c) not in used]
    for key, cs in out.claimed.items():
        # a test run in projects (Playwright): each project's outcome, then the outcome across the required ones; its
        # runs outside projects (no project named) still fail it
        in_projects = [c for c in cs if c.project]
        r = worst(cs)
        missing: list[str] = []
        if in_projects:
            each = {
                p: worst([c for c in in_projects if c.project == p]) or "skipped"
                for p in dict.fromkeys(c.project for c in in_projects)
            }
            out.projects[key] = each
            rest = worst([c for c in cs if not c.project])
            r = "fail" if rest == "fail" else outcome_across(each, required)
            missing = [p for p in (required or []) if p not in each]
        if r:
            out.results[key] = r
        # runs that disagree, each run's cases (an .each test's rows) taken together first (review C9)
        per_run: dict[str, list[JUnitCase]] = {}
        for c in cs:
            per_run.setdefault(c.run, []).append(c)
        runs = [(run, worst(xs)) for run, xs in per_run.items()]
        outcomes = [o for o in ("fail", "pass", "skipped") if any(x == o for _, x in runs)]
        if len(outcomes) > 1 or missing:
            seen = ", ".join(f"{o} ({', '.join(run for run, x in runs if x == o)})" for o in outcomes)
            why = f"counted as {r}" if r else f"no result: not run in the required {', '.join(missing)}"
            out.conflicts.append(f"{key}: {seen}; {why}")
    # the cases that gave no result, when they belong to the change: placed in a changed test file, or carrying IDs
    keys = [(f, f"{f}::{t['name']}", t["name"]) for f, ft in files.items() for t in ft["tests"]]

    def words(s: str) -> set[str]:
        return {w for w in re.split("[^a-z0-9]+", s.lower()) if w}

    unmatched: list[str] = []
    for left in leftover:
        c, where, reason, several = left["c"], left["where"], left.get("note"), left.get("several", False)
        if not where and not several and not criteria_in(spec_ids(f"{c.classname}\n{c.name}"), reqs):
            out.outside.append(c)
            continue
        file = where or c.file or c.classname or "(no file)"
        # by file: a changed test file, else what the report names, labelled (review C8)
        label = where or f"{file} (in {'several changed files' if several else 'no changed file'})"
        out.unmatched_cases.append((c, label))
        if reason:
            unmatched.append(f'{file} \u203a "{c.name}" ({reason})')
            continue
        w = words(c.name)
        best: tuple[str, float] | None = None
        for kf, key, title in keys:
            kw = words(title)
            shared = len(w & kw)
            score = shared / ((len(w) + len(kw) - shared) or 1) + (1 if kf == where else 0)
            if best is None or score > best[1]:
                best = (key, score)
        unmatched.append(f'{file} \u203a "{c.name}"' + (f" (closest: {best[0]})" if best else ""))
    # one line per case name and place: the same case in several reports or projects is listed once
    out.unmatched = list(dict.fromkeys(unmatched))
    return out
