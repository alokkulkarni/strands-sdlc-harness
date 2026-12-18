"""plan extend (REQ-ORC-003, REQ-ORC-004, REQ-ORC-015; carried SDD 02 §1, §3, §13): after the freeze, the later nodes.

Ported from sdlc-harness `21adf8c` as a library function (its command comes later): `packages/cli/src/plan-dag.ts`
(`extend`, `replan`, `laterNodes`, `moduleRoots`, `hasBuild`, `usedNode`, `usedNow`, `alreadyExtended`,
`noTestsOrBuild`, `RootsMissing` and the stack tables), `root-files.ts` (the layout-line reader, the `root:` line,
`committedText`, `frozenRootFiles`, `rootFileConflicts`; carried owner decision 122), `delivery-plan.ts` and core's
`delivery.ts` (the delivery node, carried D-57: the `delivery:` line, the delivery finder, the Compose builds,
`planDelivery`), `platform.ts`'s `covers` and `diff-hash.ts`'s `baseRefOf`. Upstream spreads these over five modules;
they sit here together until a later PR needs them elsewhere.

Not carried: platform mode (a platform's per-(repository, stack) nodes, `repos`, `ownedRepos`; M13): this package is
single-team only, so that path is left out. In a three-level plan the writer nodes made get `worktree` isolation
(carried D-48). `gitignoreProblems` and `INIT_GITIGNORE` are plan complete's. Departures: a hint that ran a command
other than D-51's (`harness plan extend`, `harness plan release`, `harness detect`, `harness delivery verify`,
`harness upgrade recipe`, `harness characterise diff`) keeps its text without the command: "extend with <options>"
names the options a person passes; `harness init` is `sdlc init`. Compose files are read with ruamel's safe loader
(merge keys, duplicate keys refused), not the yaml library.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

from ruamel.yaml import YAML
from sdlc_core.plan import AgentGates, is_writer_node, node_required_gates

from sdlc_state.branching import is_three_level
from sdlc_state.catalogue import Catalogue
from sdlc_state.detect import CODERS, detect
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import SAFE_GIT, GitError, safe_env, safe_git
from sdlc_state.node_trailer import messages_of, nodes_named
from sdlc_state.plan_complete import register_paths
from sdlc_state.plan_create import load_config, load_squad
from sdlc_state.plan_dag import ActivePlan
from sdlc_state.plan_write import Change, write_plan
from sdlc_state.platform import checkout_profile, checkout_reader, load_platform, mapping
from sdlc_state.solution_arch import base_ref_of
from sdlc_state.templates import LATER_PHASES, GateOwners, init_fix

Node = dict[str, Any]
_GIT = shutil.which("git") or "git"
_LATER = re.compile(r"[3-8]")
_MID = re.compile(r"[45]")

# --- the stacks (carried SDD 01 §1, carried DEV-196) --------------------------------------------------------------

# The stacks an upgrade plan gives to the upgrade engineer (carried SDD 06 §4).
UPGRADE_STACKS = frozenset({"java", "dotnet"})
TESTERS: dict[str, str] = {
    "java": "backend-qa",
    "dotnet": "backend-qa",
    "react": "web-qa",
    "swift": "mobile-qa",
    "kotlin": "mobile-qa",
    "react-native": "mobile-qa",
    "flutter": "mobile-qa",
}


def tester_of_coder(coder: str | None) -> str | None:
    """The QA agent whose red tests a build node's coder turns green (carried DEV-118): a build node depends on every
    phase 4 node, so its red side is chosen by stack, not by `dependsOn`. The upgrade engineer builds Java and .NET."""
    if coder == "upgrade-engineer":
        return TESTERS["java"]
    stack = next((k for k, v in CODERS.items() if v == coder), None)
    return TESTERS.get(stack) if stack else None


TESTER_KEY: dict[str, str] = {"backend-qa": "backend", "web-qa": "web", "mobile-qa": "mobile"}
UI_STACKS = frozenset({"react", "swift", "kotlin", "react-native", "flutter"})
# Where a stack's tests live inside its module (Maven and Gradle); other stacks keep tests beside the code.
TEST_DIR: dict[str, str] = {"java": "src/test/", "kotlin": "src/test/"}
# A module at the repository root: the stack's usual code and test directories (never the repo itself).
ROOT_LAYOUT: dict[str, tuple[str, tuple[str, ...]]] = {
    "java": ("src/main/", ("src/test/",)),
    "kotlin": ("src/main/", ("src/test/",)),
    "dotnet": ("src/", ("tests/",)),
    "react": ("src/", ("src/", "e2e/")),
    "react-native": ("src/", ("src/",)),
    "swift": ("Sources/", ("Tests/",)),
    "flutter": ("lib/", ("test/",)),
}
# The files at a module's root its stack's build tool reads (`files`: `dir/` a directory, `*` any run of characters
# within one name), and the names whose presence there means the module has a build already (`markers`).
BUILD_FILES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "java": (
        (
            "pom.xml",
            "mvnw",
            "mvnw.cmd",
            ".mvn/",
            "build.gradle",
            "build.gradle.kts",
            "settings.gradle",
            "settings.gradle.kts",
            "gradlew",
            "gradlew.bat",
            "gradle/",
            "gradle.properties",
        ),
        ("pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"),
    ),
    "kotlin": (
        (
            "build.gradle",
            "build.gradle.kts",
            "settings.gradle",
            "settings.gradle.kts",
            "gradlew",
            "gradlew.bat",
            "gradle/",
            "gradle.properties",
        ),
        ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"),
    ),
    "dotnet": (
        (
            "*.csproj",
            "*.sln",
            "*.slnx",
            "Directory.Build.props",
            "Directory.Build.targets",
            "Directory.Packages.props",
            "global.json",
            "nuget.config",
            "NuGet.Config",
        ),
        ("*.csproj", "*.sln", "*.slnx"),
    ),
    "react": (
        (
            "package.json",
            "pnpm-lock.yaml",
            "package-lock.json",
            "yarn.lock",
            "tsconfig*.json",
            "vite.config.*",
            "vitest.config.*",
            "next.config.*",
            "postcss.config.*",
            "tailwind.config.*",
            "playwright.config.*",
            "eslint.config.*",
            "index.html",
        ),
        ("package.json",),
    ),
    "react-native": (
        (
            "package.json",
            "pnpm-lock.yaml",
            "package-lock.json",
            "yarn.lock",
            "tsconfig*.json",
            "babel.config.*",
            "metro.config.*",
            "jest.config.*",
            "react-native.config.js",
            "app.json",
            "index.js",
        ),
        ("package.json",),
    ),
    "swift": (("Package.swift", "Package.resolved"), ("Package.swift", "*.xcodeproj/", "*.xcworkspace/")),
    "flutter": (("pubspec.yaml", "pubspec.lock", "analysis_options.yaml"), ("pubspec.yaml",)),
}
# Stacks that ship a container image (carried SDD 02 §3): the backend service stacks and React; mobile apps never.
DEPLOYABLE = frozenset({"java", "dotnet", "go", "python", "ruby", "react"})


def _unique(xs: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(xs))


def _q(s: str) -> str:
    """A name quoted as upstream's JSON.stringify quotes it."""
    return json.dumps(s, ensure_ascii=False)


def _listed(xs: Sequence[str]) -> str:
    return (xs[0] if xs else "") if len(xs) <= 1 else f"{', '.join(xs[:-1])} and {xs[-1]}"


def _name_is(pattern: str, name: str) -> bool:
    """Whether a file name matches a build-file name, `*` any run of characters (the table's own patterns only)."""
    head, star, tail = pattern.partition("*")
    if not star:
        return pattern == name
    return len(name) >= len(head) + len(tail) and name.startswith(head) and name.endswith(tail)


def has_build(root: Path | str, stack: str, folder: str) -> bool:
    """Whether the module at `folder` (relative to `root`, `.` the root) has a build already: a regular file (a
    directory for a marker ending in `/`) at its root by one of its stack's markers' names. Links are not followed; a
    directory not there yet has none. A stack with no row has no build files to give."""
    row = BUILD_FILES.get(stack)
    if row is None:
        return True
    try:
        entries = list(os.scandir(Path(root) / folder))
    except OSError:
        return False
    return any(
        (e.is_dir(follow_symlinks=False) and _name_is(m[:-1], e.name))
        if m.endswith("/")
        else (e.is_file(follow_symlinks=False) and _name_is(m, e.name))
        for e in entries
        for m in row[1]
    )


def _build_files(stack: str, root: str) -> list[str]:
    return [f if root == "." else f"{root}/{f}" for f in (BUILD_FILES[stack][0] if stack in BUILD_FILES else ())]


def _code_dirs(stack: str, root: str) -> list[str]:
    """A build node's outputs: its module's directory, or at the root the code directory and the build files."""
    if root != ".":
        return [f"{root}/"]
    return [ROOT_LAYOUT[stack][0] if stack in ROOT_LAYOUT else "src/", *_build_files(stack, ".")]


def _code_dir(stack: str, root: str) -> list[str]:
    if stack not in ROOT_LAYOUT:
        return []
    code = ROOT_LAYOUT[stack][0]
    return [code if root == "." else f"{root}/{code}"]


def _test_dirs(stack: str, root: str, built: bool) -> list[str]:
    """A tests node's outputs: its module's test directories and, while the module has no build, the code directory
    (for failing stubs) and the build files, each where those directories do not already hold it."""
    if root == ".":
        dirs = list(ROOT_LAYOUT[stack][1]) if stack in ROOT_LAYOUT else ["src/"]
    else:
        dirs = [f"{root}/{TEST_DIR.get(stack, '')}"]
    if built:
        return dirs

    def inside(f: str) -> bool:
        return any(d.endswith("/") and f.startswith(d) for d in dirs)

    return [*dirs, *(f for f in [*_code_dir(stack, root), *_build_files(stack, root)] if not inside(f))]


def root_output(output: str) -> bool:
    """An output that names the repository itself (`./`, `.`, `/`): never a node's output."""
    n = posixpath.normpath(output or ".")
    return n in (".", "./", "/", "//")


# --- covers: one glob over another (upstream platform.ts) -----------------------------------------------------------


def covers(a: str, b: str) -> bool:
    """Whether pattern `a` covers pattern `b`: `**` any run of segments, `*` any run of characters in a segment, `?`
    one character. A memoised programme over the two patterns' segments (and per segment, characters): the work is the
    product of their lengths, nothing exponential. Sound, not complete."""
    pa = [s for s in a.split("/") if s]
    pb = [s for s in b.split("/") if s]

    @cache
    def seg(i: int, j: int) -> bool:
        if i == len(pa):
            return j == len(pb)
        if pa[i] == "**":
            return seg(i + 1, j) or (j < len(pb) and seg(i, j + 1))
        if j == len(pb) or pb[j] == "**":
            return False
        return _segment_covers(pa[i], pb[j]) and seg(i + 1, j + 1)

    return seg(0, 0)


def _segment_covers(p: str, q: str) -> bool:
    """One segment pattern covers another: `*` any run (including the other's `*` and `?`), `?` one character."""
    nxt = [False] * (len(q) + 1)
    nxt[len(q)] = True
    for x in range(len(p) - 1, -1, -1):
        row = [False] * (len(q) + 1)
        for y in range(len(q), -1, -1):
            c = p[x]
            if c == "*":
                row[y] = nxt[y] or (y < len(q) and row[y + 1])
            elif y == len(q) or q[y] == "*":
                row[y] = False
            elif c == "?":
                row[y] = nxt[y + 1]
            else:
                row[y] = q[y] != "?" and c == q[y] and nxt[y + 1]
        nxt = row
    return nxt[0]


# --- the layout lines of a frozen sdd.md (upstream root-files.ts) -----------------------------------------------------

# The largest frozen sdd.md the layout lines are read from (a spec is kilobytes).
MAX_SDD_BYTES = 4 * 1024 * 1024
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_MARKERS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r">[ \t]?"), "in a quote"),
    (re.compile(r"(?:[-*+]|\d{1,9}[.)])(?:[ \t]+|\Z)"), "in a list item"),
    (re.compile(r"#{1,6}(?:[ \t]+|\Z)"), "in a heading"),
    (re.compile(r"\|[ \t]*"), "in a table"),
)


def _key_at(lower: str, key: str, i: int) -> bool:
    """Whether `<key>`, then spaces or tabs, then `:` starts at `i` of the lowercased line."""
    if not lower.startswith(key, i):
        return False
    j = i + len(key)
    while j < len(lower) and lower[j] in " \t":
        j += 1
    return j < len(lower) and lower[j] == ":"


def _mis_written(line: str, key: str) -> str | None:
    """How a line that is not the exact form writes `<key>:` (None: it does not). Linear in the line's length."""
    lower = line.lower()
    i = 0
    while i < len(line) and line[i] in " \t":
        i += 1
    how: str | None = None
    moved = True
    while moved:
        moved = False
        for pattern, what in _MARKERS:
            m = pattern.match(line, i)
            if m:
                how = how or what
                i = m.end()
                moved = True
                break
    ticks = False
    while i < len(line) and line[i] in "`*_":
        ticks = ticks or line[i] == "`"
        i += 1
    if _key_at(lower, key, i):
        return how or ("in backticks" if ticks else None) or "not the exact form"
    if f"`{key}:" in lower:
        return "in backticks"
    return None


def form_of(key: str, example: str) -> str:
    """The expected form of a layout line, for every refusal."""
    return (
        f"the {key}: line is one line of the module layout, at the start of a line and outside code blocks: {key}: "
        f"then {example}; nothing was written"
    )


ROOT_FORM = form_of(
    "root",
    "plain file names separated by a comma and a space (for example root: .env.example, README.md, .gitignore)",
)


def _scan_line(text: str, key: str) -> tuple[str | None, list[str]]:
    """One pass over a frozen spec for its `<key>: ` line: the value of the one exact line (at the very start of a
    line, outside fenced code blocks), or None, and every problem with how it is written."""
    exact: list[int] = []
    problems: list[str] = []
    value: str | None = None
    fence: tuple[str, int] | None = None
    for n, raw in enumerate(text.split("\n")):
        line = raw.removesuffix("\r")
        f = _FENCE.fullmatch(line)
        run = f[1] if f else ""
        # a backtick run whose info string holds a backtick is inline code, not a fence (CommonMark)
        if f and not (run[0] == "`" and "`" in f[2]):
            if fence is None:
                fence = (run[0], len(run))
                continue
            if run[0] == fence[0] and len(run) >= fence[1] and f[2].strip() == "":
                fence = None
                continue
        if fence is not None:
            if line.startswith(f"{key}: ") or _mis_written(line, key):
                problems.append(f"line {n + 1} writes {key}: inside a fenced code block")
            continue
        if line.startswith(f"{key}: "):
            exact.append(n + 1)
            value = line[len(key) + 2 :].rstrip()
            continue
        how = _mis_written(line, key)
        if how == "not the exact form":
            problems.append(f"line {n + 1} is not the exact form ({key}: at the very start of the line, then a space)")
        elif how:
            problems.append(f"line {n + 1} writes {key}: {how}")
    if len(exact) > 1:
        problems.insert(0, f"more than one {key}: line (lines {', '.join(map(str, exact))})")
    return value, problems


def layout_line(text: str, key: str, file: str, form: str | None = None) -> str | None:
    """The value of the one exact `<key>: ` line of a frozen spec's module layout, or None when there is none. Two such
    lines, or `<key>:` written in a list item, a quote, a heading, a table, backticks, a fenced block or any other form,
    are refused, every problem at once, with the expected form."""
    value, problems = _scan_line(text, key)
    if problems:
        shown = form or form_of(key, "its entries separated by a comma and a space")
        raise RefusedError(f"{file}: {'; '.join(problems)}; {shown}")
    return value


_PLAIN = re.compile(r"[A-Za-z0-9._@+][A-Za-z0-9._@+-]*")
_INIT_OWNS = frozenset({"claude.md", "agents.md", ".mcp.json"})
# Directories sdlc init writes into (workflows, Copilot agents and hooks, Claude Code settings).
_INIT_DIRS = frozenset({".github", ".claude"})


def _root_line(text: str) -> tuple[list[str], list[str]]:
    """The `root:` line's names and every problem with the line or a name (form and names together)."""
    value, problems = _scan_line(text, "root")
    if value is None:
        return [], problems
    if value == "":
        problems.append(
            "the root: line lists no file (leave the line out when the change writes no file at the repository root)"
        )
        return [], problems
    # a trailing separator (its space trimmed with the line's trailing whitespace) leaves an empty last name
    names = (f"{value} " if value.endswith(",") else value).split(", ")
    seen: set[str] = set()
    for name in names:
        lower = name.lower()
        q = _q(name)
        if name == "":
            problems.append("an empty name")
        elif "/" in name or "\\" in name:
            problems.append(f"{q} is not a file at the repository root (no / or \\)")
        elif name in (".", ".."):
            problems.append(f'"{name}" is not a file name')
        elif lower == ".harness":
            problems.append(f"{q} is the harness's own directory")
        elif lower == ".git":
            problems.append(f"{q} is git's own directory")
        elif lower in _INIT_DIRS:
            problems.append(f"{q} is a directory sdlc init writes into, not a file")
        elif lower in _INIT_OWNS:
            problems.append(f"{q} is sdlc init's own file")
        elif lower == ".gitignore" and name != ".gitignore":
            problems.append(f"{q} is .gitignore written in another case: write .gitignore")
        elif not _PLAIN.fullmatch(name):
            problems.append(f"{q} is not a plain file name (letters, digits and . _ - @ +, not starting with -)")
        elif lower in seen:
            problems.append(f"{q} is listed twice")
        seen.add(lower)
    return names, problems


def root_files(text: str, file: str) -> list[str]:
    """The repository-root files a frozen `sdd.md` lists on its `root:` line (carried owner decision 122), or none
    without the line. Every problem with the line and its names is named at once, with the expected form."""
    names, problems = _root_line(text)
    if problems:
        raise RefusedError(f"{file}: {'; '.join(problems)}; {ROOT_FORM}")
    return names


def _raw_git(root: Path | str, args: Sequence[str]) -> bytes:
    """git with SAFE_GIT and its environment, stdout as bytes (line numbers and indentation kept)."""
    done = subprocess.run(  # noqa: S603 - an argument list, never a shell
        [_GIT, *SAFE_GIT, *args], cwd=root, env=safe_env(), capture_output=True, check=False
    )
    if done.returncode != 0:
        raise GitError(args, done.stderr.decode("utf-8", "replace"))
    return done.stdout


def committed_text(root: Path | str, rev: str, path: str, max_bytes: int) -> str | None:
    """A committed file's text at `rev`: None when the path is not there, refused when git cannot say (fail closed) or
    the path is not a regular file or is larger than `max_bytes`."""
    try:
        entry = _raw_git(root, ["ls-tree", "-z", rev, "--", path]).decode("utf-8", "replace")
    except GitError:
        raise RefusedError(f"cannot read {path} as committed at {rev}; nothing was written") from None
    meta = entry.split("\t")[0]
    if not entry or not meta:
        return None
    parts = meta.split(" ")
    if len(parts) != 3 or parts[1] != "blob" or parts[0] == "120000" or not parts[2]:
        raise RefusedError(f"{path} as committed at {rev} is not a regular file")
    try:
        size = int(_raw_git(root, ["cat-file", "-s", parts[2]]))
        if size > max_bytes:
            raise RefusedError(
                f"cannot read {path} as committed at {rev} (larger than {max_bytes / 1024 / 1024:g} MiB)"
            )
        return _raw_git(root, ["cat-file", "blob", parts[2]]).decode("utf-8", "replace")
    except (GitError, ValueError):
        raise RefusedError(f"cannot read {path} as committed at {rev}; nothing was written") from None


def _written(err: RefusedError) -> RefusedError:
    why = str(err)
    return err if why.endswith("nothing was written") else RefusedError(f"{why}; nothing was written")


def frozen_root_files(root: Path | str, change_id: str) -> list[str]:
    """The `root:` files of a change's frozen `sdd.md` as committed at HEAD (never an uncommitted edit); none when the
    file is not committed. A listed name that is a directory at HEAD is refused with the other problems."""
    path = f"docs/specs/{change_id}/sdd.md"
    try:
        text = committed_text(root, "HEAD", path, MAX_SDD_BYTES)
    except RefusedError as err:
        raise _written(err) from None
    if text is None:
        return []
    names, problems = _root_line(text)
    for name in (x for x in names if _PLAIN.fullmatch(x)):
        try:
            entry = _raw_git(root, ["ls-tree", "-z", "HEAD", "--", name]).decode("utf-8", "replace")
        except GitError:
            raise RefusedError(f"cannot read {name} as committed at HEAD; nothing was written") from None
        if re.match(r"\d+ (tree|commit) ", entry):
            problems.append(f"{_q(name)} is a directory at the repository root, not a file")
    if problems:
        raise RefusedError(f"{path}: {'; '.join(problems)}; {ROOT_FORM}")
    return names


def _owns(output: str, name: str) -> bool:
    """Whether a node's output takes in `name` at the repository root: the file, a directory of that name or under it,
    or a pattern that covers it, compared without case."""
    o = output.lower()
    n = name.lower()
    return o == n or o.startswith(f"{n}/") or covers(o.rstrip("/"), n)


def root_file_conflicts(change_id: str, names: Sequence[str], nodes: Sequence[Mapping[str, Any]]) -> list[str]:
    """The refusals of root files against the plan's other nodes of this repository: a name another node owns at the
    root (by the output's own pattern and without case), or a name under which another node owns paths."""
    out: list[str] = []
    for name in names:
        for x in nodes:
            owned = next((o for o in x.get("outputs") or [] if _owns(o, name)), None) if "repo" not in x else None
            if owned is not None:
                out.append(
                    f"{change_id}'s root: line lists {name}, which {x['id']} owns (its output {owned}): a file or "
                    "directory another node owns stays its; take it off the root: line in a re-freeze"
                )
                break
    return out


# --- the delivery finder (upstream core delivery.ts) -----------------------------------------------------------------

DeliveryKind = Literal["dockerfile", "dockerignore", "compose", "workflow", "harness-workflow", "other-ci"]


@dataclass(frozen=True)
class DeliveryFile:
    path: str
    kind: DeliveryKind


@dataclass(frozen=True)
class ComposeBuild:
    """A Compose service's build: its context and Dockerfile, relative to the repository root (`.` the root)."""

    service: str
    context: str
    dockerfile: str


_COMPOSE = re.compile(r"(?:docker-)?compose(?:\.[^/]+)?\.ya?ml")
_ROOT_COMPOSE = re.compile(r"(?:docker-)?compose\.ya?ml")
_WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
_HARNESS_WORKFLOW = re.compile(r"\.github/workflows/(?:harness-[^/]*|copilot-setup-steps)\.yml")
_OTHER_CI = frozenset({".gitlab-ci.yml", "Jenkinsfile", ".circleci/config.yml", "azure-pipelines.yml"})
_FINDER_SKIP = frozenset({"node_modules", "vendor", ".harness", ".git"})
_REMOTE = re.compile(r"(?:[A-Za-z][A-Za-z0-9+.-]*://|git@|github\.com/)")


def delivery_kind(path: str) -> DeliveryKind | None:
    """The delivery kind of a repository-relative path, or None when it is none."""
    name = path[path.rfind("/") + 1 :]
    if name == ".dockerignore" or name.endswith(".dockerignore"):
        return "dockerignore"
    if name in ("Dockerfile", "Containerfile") or name.startswith("Dockerfile.") or name.endswith(".Dockerfile"):
        return "dockerfile"
    if _HARNESS_WORKFLOW.fullmatch(path):
        return "harness-workflow"
    if _WORKFLOW.fullmatch(path):
        return "workflow"
    if path in _OTHER_CI:
        return "other-ci"
    if _COMPOSE.fullmatch(name):
        return "compose"
    return None


def is_root_compose(path: str) -> bool:
    """A Compose file at the repository root that is no overlay (`compose.yaml` and its three other names)."""
    return bool(_ROOT_COMPOSE.fullmatch(path))


def find_delivery(paths: Iterable[str]) -> list[DeliveryFile]:
    """The delivery files among `paths`, sorted by path and each once; paths under `node_modules/`, `vendor/`,
    `.harness/` or `.git/` are skipped."""
    found: dict[str, DeliveryKind] = {}
    for path in paths:
        if path in found or any(s in _FINDER_SKIP for s in path.split("/")):
            continue
        kind = delivery_kind(path)
        if kind:
            found[path] = kind
    return [DeliveryFile(p, found[p]) for p in sorted(found)]


def _inside(base: str, path: str) -> str | None:
    """A path joined and normalised inside the repository, or None when it leaves it or is absolute."""
    if path.startswith("/") or "\\" in path:
        return None
    p = posixpath.normpath(posixpath.join(base, path)).rstrip("/")
    if p == ".." or p.startswith("../"):
        return None
    return p or "."


def compose_builds(text: str, file: str) -> tuple[list[ComposeBuild], list[str]]:
    """The builds of one Compose file (`file` its repository-relative path): each service's build context and
    Dockerfile, resolved from the file's own directory. A remote context and an inline Dockerfile are left out; a file
    that is not valid YAML or has no services mapping, and a service whose build cannot be read or leaves the
    repository, is named in the problems, never guessed."""
    try:
        doc = YAML(typ="safe", pure=True).load(text)
    except Exception as err:  # any reader failure is a file that is not valid YAML
        first = str(err).strip().split("\n")[0]
        return [], [f"{file} is not valid YAML ({first})"]
    if not isinstance(doc, dict):
        return [], [f"{file} has no services mapping"]
    services = doc.get("services")
    if services is None:
        return [], []
    if not isinstance(services, dict):
        return [], [f"{file} has no services mapping"]
    folder = posixpath.dirname(file) or "."
    builds: list[ComposeBuild] = []
    problems: list[str] = []
    for key, spec in services.items():
        service = str(key)
        if not isinstance(spec, dict):
            problems.append(f"{file}: service {service} is not a mapping")
            continue
        if "build" not in spec:
            continue
        build = spec["build"]
        context: object = "."
        dockerfile: object = "Dockerfile"
        if isinstance(build, str):
            context = build
        elif isinstance(build, dict):
            if "dockerfile_inline" in build:
                continue
            context = "." if build.get("context") is None else build["context"]
            dockerfile = "Dockerfile" if build.get("dockerfile") is None else build["dockerfile"]
        else:
            problems.append(f"{file}: service {service}'s build is neither a path nor a mapping")
            continue
        if not isinstance(context, str) or not isinstance(dockerfile, str):
            problems.append(f"{file}: service {service}'s build context or Dockerfile is not a path")
            continue
        if _REMOTE.match(context):
            continue  # a remote context builds nothing found in this repository
        ctx = _inside(folder, context)
        if ctx is None:
            problems.append(f"{file}: service {service}'s context {context} is outside the repository")
            continue
        df = _inside(ctx, dockerfile)
        if df is None:
            problems.append(f"{file}: service {service}'s Dockerfile {dockerfile} is outside the repository")
            continue
        builds.append(ComposeBuild(service, ctx, df))
    return builds, problems


# --- the delivery: line and the delivery node (upstream delivery-plan.ts) -------------------------------------------


@dataclass(frozen=True)
class DeliveryEntry:
    """One entry of the line: a component directory (`dir`, ending in `/`, `./` the root) or a file."""

    path: str
    dir: bool
    repo: str | None = None


@dataclass(frozen=True)
class DeliveryLine:
    """The line as the frozen spec has it: none written (`absent`), `none (<reason>)`, or its entries."""

    kind: Literal["absent", "none", "entries"]
    reason: str = ""
    entries: tuple[DeliveryEntry, ...] = ()


@dataclass
class DeliveryInput:
    """What plan extend gives `later_nodes` for the delivery node: the line, the base's delivery files and Compose
    builds, whether release-manager is in the squad's roster or the platform's shared teams, and where the node's
    notes go when it is made."""

    line: DeliveryLine
    base: list[DeliveryFile]
    builds: list[ComposeBuild]
    release_manager: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    """A module of a deployable stack the plan builds: a candidate component (`dir` ending in `/`, `./` the root)."""

    stack: str
    dir: str
    build: Node


DELIVERY_FORM = form_of(
    "delivery",
    "none (<reason>) or the component directories that ship an image (each ending in /, ./ the repository root, "
    "<repo>:<dir>/ another repository's) and the delivery files the change creates or changes, separated by a comma "
    "and a space (for example delivery: api/, web/, compose.yaml, .github/workflows/ci.yml)",
)
_PATH = re.compile(r"(?:\./|[A-Za-z0-9._@+-]+(?:/[A-Za-z0-9._@+-]+)*/?)")
_REPO = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]{0,99}):(.*)", re.S)
_NONE = re.compile(r"none \(([^()]+)\)")
_NONE_EXAMPLE = "none (<reason>), for example none (a library published to the package registry)"


def _path_problem(path: str) -> str | None:
    """Why a line entry's path is not a delivery path, or None (its form only; the plan's checks come later)."""
    q = _q(path)
    lower = path.lower()
    if path == "":
        return "an empty entry"
    if path.startswith("/"):
        return f"{q} is absolute"
    if "\\" in path:
        return f"{q} holds a \\"
    if path != "./" and any(s in (".", "..") for s in path.split("/")):
        return f"{q} holds .. or ."
    first = lower.split("/")[0]
    if first == ".harness":
        return f"{q} lies under .harness/"
    if first == ".git":
        return f"{q} lies under .git/"
    if first == ".claude":
        return f"{q} is a harness file"
    if (
        lower in _INIT_OWNS
        or _HARNESS_WORKFLOW.fullmatch(lower)
        or re.match(r"\.github/(?:agents|hooks)(?:/|\Z)", lower)
    ):
        return f"{q} is a harness file"
    if not _PATH.fullmatch(path):
        return f"{q} is not a plain path (letters, digits and . _ - @ + separated by /)"
    return None


def _parse_delivery(value: str) -> tuple[DeliveryLine, list[str]]:
    """The line's entries or `none`, and every problem with its form."""
    absent = DeliveryLine("absent")
    if value == "":
        return absent, ["the delivery: line names nothing"]
    if value == "none" or value.startswith(("none ", "none(")):
        if re.fullmatch(r"none \(.*[()].*\)", value):
            return absent, [f"none's reason holds no parentheses: {_NONE_EXAMPLE}"]
        m = _NONE.fullmatch(value)
        reason = m[1].strip() if m else ""
        if not reason:
            return absent, [f"none needs its reason: {_NONE_EXAMPLE}"]
        return DeliveryLine("none", reason=reason), []
    problems: list[str] = []
    entries: list[DeliveryEntry] = []
    seen: set[str] = set()
    # a trailing separator (its space trimmed with the line's trailing whitespace) leaves an empty last entry
    for raw in (f"{value} " if value.endswith(",") else value).split(", "):
        m = _REPO.fullmatch(raw)
        repo = m[1] if m else None
        path = m[2] if m else raw
        problem = "an empty entry" if raw == "" else _path_problem(path)
        if problem:
            problems.append(problem.replace(_q(path), _q(raw), 1) if m and problem != "an empty entry" else problem)
            continue
        if raw.lower() in seen:
            problems.append(f"{_q(raw)} is listed twice")
            continue
        seen.add(raw.lower())
        entries.append(DeliveryEntry(path, path.endswith("/"), repo))
    # a repository's files with no component directory there ship no image: such a change says none (per repository)
    has_dir: dict[str, bool] = {}
    for e in entries:
        has_dir[e.repo or ""] = has_dir.get(e.repo or "", False) or e.dir
    for r, with_dir in has_dir.items():
        if with_dir:
            continue
        problems.append(
            "the delivery: line names files and no component directory: a change that ships no image says none "
            "(<reason>)"
            if r == ""
            else f"the delivery: line names files of {r} and no component directory there: a change that ships no "
            "image there leaves its entries out"
        )
    return DeliveryLine("entries", entries=tuple(entries)), problems


def delivery_line(text: str, file: str) -> DeliveryLine:
    """The frozen spec's `delivery:` line: absent when the spec has none, `none (<reason>)`, or its entries. The line's
    form and each entry's path are checked here, every problem at once, with the expected form."""
    value = layout_line(text, "delivery", file, DELIVERY_FORM)
    if value is None:
        return DeliveryLine("absent")
    line, problems = _parse_delivery(value)
    if problems:
        raise RefusedError(f"{file}: {'; '.join(problems)}; {DELIVERY_FORM}")
    return line


# The most paths read from a committed tree for its delivery files, Compose files read, and the largest one read.
MAX_TREE_PATHS = 2_000_000
MAX_COMPOSE_FILES = 500
MAX_COMPOSE_BYTES = 1024 * 1024


@dataclass(frozen=True)
class FrozenDelivery:
    line: DeliveryLine
    base: list[DeliveryFile]
    builds: list[ComposeBuild]
    notes: list[str]


def _tree_paths(root: Path | str, limit: int) -> tuple[list[str], bool]:
    """The paths committed at HEAD, at most `limit` (more: True when there are more)."""
    out = _raw_git(root, ["ls-tree", "-r", "-z", "--name-only", "HEAD"]).decode("utf-8", "replace")
    paths = [p for p in out.split("\0") if p]
    return paths[:limit], len(paths) > limit


def frozen_delivery(root: Path | str, change_id: str) -> FrozenDelivery:
    """What plan extend reads for the delivery node, as committed at HEAD (the change's branch before any phase 3-8
    work, so the base's files): the frozen `sdd.md`'s `delivery:` line, the delivery files of the tree, and each Compose
    file's builds. A Compose file that cannot be read is named in the notes (its Dockerfiles stay the delivery
    node's)."""
    path = f"docs/specs/{change_id}/sdd.md"
    # plan extend has read the same file for its root: line first, so a file git cannot read is refused there
    text = committed_text(root, "HEAD", path, MAX_SDD_BYTES)
    line = DeliveryLine("absent") if text is None else delivery_line(text, path)
    try:
        paths, more = _tree_paths(root, MAX_TREE_PATHS)
    except GitError:
        raise RefusedError(
            "cannot list the files committed at HEAD to find the delivery files; nothing was written"
        ) from None
    if more:
        raise RefusedError(
            f"HEAD has more than {MAX_TREE_PATHS} files: plan extend cannot read all of them for the delivery files; "
            "nothing was written"
        )
    base = find_delivery(paths)
    builds: list[ComposeBuild] = []
    notes: list[str] = []
    composes = [f for f in base if f.kind == "compose"]
    if len(composes) > MAX_COMPOSE_FILES:
        raise RefusedError(
            f"HEAD has {len(composes)} Compose files, more than the {MAX_COMPOSE_FILES} plan extend reads for their "
            "builds; nothing was written"
        )
    for f in composes:
        try:
            compose = committed_text(root, "HEAD", f.path, MAX_COMPOSE_BYTES)
        except RefusedError as err:
            why = str(err)
            # a link or a file too large is named; git failing to read is refused (fail closed)
            if not re.search(r"is not a regular file|larger than", why):
                raise _written(err) from None
            notes.append(f"{why}: the Dockerfiles it builds stay the delivery node's")
            continue
        found, problems = compose_builds(compose or "", f.path)
        builds.extend(found)
        # counted per file, the first ten named
        if len(problems) == 1:
            notes.append(f"{problems[0]}: plan extend leaves that build out")
        elif len(problems) > 1:
            more_text = f"; and {len(problems) - 10} more" if len(problems) > 10 else ""
            notes.append(
                f"{f.path}: plan extend leaves {len(problems)} builds out ({'; '.join(problems[:10])}{more_text})"
            )
    return FrozenDelivery(line, base, builds, notes)


class _Owners:
    """The tests and build nodes' outputs, indexed so a path's owner is found in the path's length: an output that is
    the path or a directory above it, one under it, or (the few glob outputs) a pattern over it; without case."""

    def __init__(self, nodes: Iterable[Node]) -> None:
        self.exact: dict[str, tuple[Node, str]] = {}
        self.under: dict[str, tuple[Node, str]] = {}
        self.globs: list[tuple[Node, str, str]] = []
        for n in nodes:
            for x in n.get("outputs") or []:
                self.add(n, x)

    def add(self, node: Node, output: str) -> None:
        key = output.lower().rstrip("/")
        if re.search(r"[*?]", key):
            self.globs.append((node, output, key))
            return
        self.exact.setdefault(key, (node, output))
        i = key.find("/")
        while i > 0:
            self.under.setdefault(key[:i], (node, output))
            i = key.find("/", i + 1)

    def find(self, path: str) -> tuple[Node, str] | None:
        p = path.lower().rstrip("/")
        if p in self.exact:
            return self.exact[p]
        i = p.find("/")
        while i > 0:
            if p[:i] in self.exact:
                return self.exact[p[:i]]
            i = p.find("/", i + 1)
        if p in self.under:
            return self.under[p]
        return next(((g[0], g[1]) for g in self.globs if covers(g[2], p)), None)


@dataclass(frozen=True)
class PlannedDelivery:
    outputs: list[str]
    description: str


def plan_delivery(
    *,
    change_id: str,
    delivery: DeliveryInput,
    candidates: Sequence[Candidate],
    owners: Sequence[Node],
    root_files: Sequence[str],
    enabled: bool,
) -> PlannedDelivery | None:
    """The delivery node's part of `later_nodes`, for a single team's plan: None when the plan gets none (`none
    (<reason>)`, no deployable module and no line), else its outputs and description, after the build nodes have taken
    their components' Dockerfiles. Refused, nothing written: a plan with a deployable module and no line; the line's
    entries against the plan; a component while release-manager is not enabled or in no roster."""
    spec = f"docs/specs/{change_id}/sdd.md"
    line = delivery.line
    if line.kind == "none":
        return None
    if line.kind == "absent":
        if not candidates:
            return None
        stacks = _unique(c.stack for c in candidates)
        shown = [f"{s} ({', '.join(c.dir for c in candidates if c.stack == s)})" for s in stacks]
        raise RefusedError(
            f"{change_id}'s frozen spec has no delivery: line, and this plan builds {_listed(shown)}, which ship a "
            "container image unless the spec says otherwise: add the line to the module layout of "
            f"{spec} in a re-freeze — delivery: then the component directories and the delivery files (for example "
            "delivery: api/, web/, compose.yaml, .github/workflows/ci.yml), or delivery: none (<reason>) for a change "
            "that ships no image (a library, a command-line tool); nothing was written"
        )
    problems: list[str] = []
    root_names = {r.lower() for r in root_files}
    by_dir: dict[str, list[Candidate]] = {}
    for c in candidates:
        by_dir.setdefault(c.dir, []).append(c)
    known = list(by_dir)
    index = _Owners(owners)
    components: list[Candidate] = []
    files: list[DeliveryEntry] = []
    for e in line.entries:
        shown_entry = _q(f"{e.repo}:{e.path}" if e.repo is not None else e.path)
        if e.repo is not None:
            problems.append(f"{shown_entry} names another repository, and this change has one")
        elif not e.dir:
            files.append(e)
        else:
            mine = by_dir.get(e.path, [])
            kinds = _unique(c.stack for c in mine)
            if not mine:
                here = f"here {', '.join(known)}" if known else "this plan builds none"
                problems.append(
                    f"{shown_entry} is not a component: a component is the directory of a module this plan builds "
                    f"with a deployable stack ({here})"
                )
            elif len(kinds) > 1:
                where = "at the repository root" if e.path == "./" else f"in {e.path}"
                problems.append(
                    f"two deployable modules {where} ({_listed(kinds)}): one image per directory; give one of them "
                    "its own directory"
                )
            else:
                components.extend(mine)
    # the components' Dockerfiles are their build nodes', taken before the line's files are checked: a root module's
    # own two files, and a Dockerfile the base has that a Compose service at the base builds with the component's
    # directory as its context
    base_dockerfiles = {f.path for f in delivery.base if f.kind == "dockerfile"}
    by_context: dict[str, list[ComposeBuild]] = {}
    for b in delivery.builds:
        by_context.setdefault(b.context, []).append(b)
    missing: list[str] = []
    for c in components:

        def add(path: str, c: Candidate = c) -> None:
            if index.find(path):
                return
            c.build["outputs"].append(path)
            index.add(c.build, path)

        if c.dir == "./":
            for f in ("Dockerfile", ".dockerignore"):
                add(f)
        for b in by_context.get("." if c.dir == "./" else c.dir.removesuffix("/"), []):
            if index.find(b.dockerfile):
                continue
            if b.dockerfile not in base_dockerfiles:
                missing.append(f"{b.service}: {b.dockerfile}")
            elif not _path_problem(b.dockerfile):
                add(b.dockerfile)
    for e in files:
        shown_file = _q(e.path)
        owner = index.find(e.path)
        if owner:
            why = (
                "a component directory ends in /"
                if f"{e.path}/" in by_dir
                else "a component's own files stay its build node's; take it off the delivery: line"
            )
            problems.append(f"{shown_file} is {owner[0]['id']}'s (its output {owner[1]}): {why}")
        elif e.path.lower() in root_names:
            problems.append(
                f"{shown_file} is on the root: line too: a delivery file is the delivery node's, never the docs "
                "node's; take it off one of the two lines"
            )
    if problems:
        raise RefusedError(f"{spec}: {'; '.join(problems)}; {DELIVERY_FORM}")
    dirs = ", ".join(e.path for e in line.entries if e.dir)
    fix = "or say delivery: none (<reason>) in a re-freeze; nothing was written"
    if not enabled:
        raise RefusedError(
            f"{change_id}: the frozen spec's delivery: line names {dirs}, and the release-manager who writes their "
            "delivery files is not enabled: enable the sdlc-release plugin (sdlc init) and merge that through a "
            f"reviewed PR, {fix}"
        )
    if not delivery.release_manager:
        raise RefusedError(
            f"{change_id}: the frozen spec's delivery: line names {dirs}, and release-manager is in neither the "
            "squad's roster nor the platform's shared teams: add it to the platform's shared teams "
            f"(sharedTeams.release.agents) or the squad's roster through a reviewed PR, {fix}"
        )
    outputs = _unique(
        [
            *(e.path for e in files),
            *(
                f.path
                for f in delivery.base
                if f.kind in ("dockerfile", "dockerignore", "compose", "workflow")
                and not _path_problem(f.path)
                and not index.find(f.path)
            ),
        ]
    )
    left = [
        problem
        for f in delivery.base
        if f.kind in ("dockerfile", "dockerignore", "compose", "workflow")
        for problem in [_path_problem(f.path)]
        if problem
    ]
    if not any(is_root_compose(p) for p in outputs):
        outputs.append("compose.yaml")
    if not any(delivery_kind(p) == "workflow" for p in outputs) and not any(
        f.kind == "other-ci" for f in delivery.base
    ):
        outputs.append(".github/workflows/ci.yml")

    # what the node leaves out is counted: Compose builds of a Dockerfile the base does not have, odd paths
    def shown_list(xs: list[str], sep: str) -> str:
        return f"{sep.join(xs[:10])}{sep}and {len(xs) - 10} more" if len(xs) > 10 else sep.join(xs)

    if missing:
        one = len(missing) == 1
        delivery.notes.append(
            f"{len(missing)} Compose build{' at the base names' if one else 's at the base name'} a path that is no "
            f"Dockerfile there ({shown_list(missing, ', ')}): no build node takes {'it' if one else 'them'}"
        )
    if left:
        one = len(left) == 1
        delivery.notes.append(
            f"{len(left)} delivery file{' at the base is' if one else 's at the base are'} left out of the delivery "
            f"node's outputs: {shown_list(left, '; ')}"
        )
    return PlannedDelivery(
        outputs,
        f"Write or amend the root Compose file and the product's CI workflow for {dirs}, keeping the delivery files "
        "already there working; check them and record delivery-valid.",
    )


# --- the later nodes (upstream laterNodes) --------------------------------------------------------------------------


def is_delivery_node(node: Mapping[str, Any]) -> bool:
    """The delivery node (carried SDD 02 §3): the release-manager's phase-5 node after the build nodes."""
    return bool(node["phase"] == "5" and node.get("agent") == "release-manager")


class RootsMissingError(RefusedError):
    """Single-team stacks that get a tests or build node but have no module directory (carried DEV-184)."""

    def __init__(self, change_id: str, stacks: list[str]) -> None:
        super().__init__(_roots_text(change_id, stacks, []))
        self.change_id = change_id
        self.stacks = stacks


def _roots_text(change_id: str, stacks: list[str], args: list[str]) -> str:
    one = len(stacks) == 1
    options = " ".join([*args, *(f"--root {s}=<dir>" for s in stacks)])
    return (
        f"{change_id}'s tests and build nodes need the directory of each stack's module, and {_listed(stacks)} "
        f"{'has' if one else 'have'} none here (the module finder finds a module by its build file, and this "
        f"repository has none for {'it' if one else 'them'} yet): extend with {options}, each <dir> the module's "
        "directory as the frozen spec's module layout states it (for example api for a Maven module api/pom.xml, web "
        "for a React app in web/); nothing was written"
    )


def later_nodes(
    plan: Mapping[str, Any],
    config: Mapping[str, Any],
    owners: GateOwners,
    *,
    catalogue: Catalogue,
    roots: Mapping[str, Sequence[str]] | None = None,
    built: Callable[[str, str], bool] | None = None,
    root_files: Sequence[str] = (),
    delivery: DeliveryInput | None = None,
) -> list[Node]:
    """The nodes plan extend adds after the freeze (carried SDD 02 §1, §3): design, test first, build in worktrees,
    docs, verify (security, validator and the critic's review of the PR delta), release (regulated: PR approval first),
    filtered by the template's later phases, the config's stacks and the enabled plugins. A stack's test and build
    outputs sit under its module roots (`roots`: the module finder's and the given ones); a stack that gets a tests or
    build node with no root is refused (`RootsMissingError`, never a guessed directory), after every other refusal.
    `built` says whether a stack's module has a build already (one without gets its build files in its tests node's
    outputs too). `root_files` are the frozen spec's `root:` line: the docs node owns them. `delivery` is the frozen
    spec's `delivery:` line with the base's delivery files (carried D-57): a plan that builds a deployable component
    gets the release-manager's phase-5 delivery node; without it the plan gets none."""
    module_roots = roots or {}
    has = built or (lambda _s, _r: True)
    phases = set(LATER_PHASES.get(plan.get("template") or plan["mode"], []))
    freeze = next((n for n in plan["nodes"] if "spec-freeze-approval" in n["gates"]), None)
    if freeze is None:
        raise RefusedError(f"{plan['changeId']} has no freeze node; nothing to extend")
    plugins = list(config.get("plugins") or [])

    def enabled(agent: str) -> bool:
        return catalogue.plugins.get(agent, "") in plugins

    stacks: list[str] = list(config.get("stacks") or [])
    change_id: str = plan["changeId"]
    spec = f"docs/specs/{change_id}"
    evidence = f".harness/changes/{change_id}"
    counter = max([0, *(int(m[1]) for x in plan["nodes"] if (m := re.match(r"N(\d+)-", x["id"])))])
    out: list[Node] = []
    by_id: dict[str, Node] = {}
    # single-team stacks that get a tests or build node but have no module root: refused at the end
    rootless: dict[str, None] = {}
    outputs_of: dict[str, list[str]] = {x["id"]: x["outputs"] for x in plan["nodes"]}

    def add(key: str, phase: str, body: dict[str, Any], deps: list[str], outputs: list[str]) -> str:
        nonlocal counter
        counter += 1
        node_id = f"N{counter:02d}-{key}"
        whole = next((o for o in outputs if root_output(o)), None)
        if whole is not None:
            raise RefusedError(f"{node_id}'s output {_q(whole)} is the whole repository")
        node: Node = {
            "id": node_id,
            "phase": phase,
            "inputs": _unique(o for d in deps for o in outputs_of.get(d, [])),
            "outputs": outputs,
            "dependsOn": deps,
            "status": "pending",
            **body,
        }
        out.append(node)
        by_id[node_id] = node
        outputs_of[node_id] = outputs
        return node_id

    def agent(key: str, phase: str, name: str, description: str, deps: list[str], outputs: list[str]) -> str:
        gates = catalogue.agents.get(name, AgentGates())
        body = {
            "kind": "agent",
            "agent": name,
            "description": description,
            "gates": node_required_gates(gates, phase),
            "executor": "any",
            "isolation": catalogue.isolation.get(name, "none"),
            "attempts": 0,
            "maxAttempts": 3,
        }
        return add(key, phase, body, deps, outputs)

    layer = [freeze["id"]]
    if "3" in phases and enabled("ux-designer") and any(s in UI_STACKS for s in stacks):
        # the architecture is designed in phase 2 (solution-arch): phase 3 is UX only
        layer = [
            agent("design-ux", "3", "ux-designer", "UX design spec and tokens for the frozen spec.", layer,
                  [f"{spec}/design/ux/"])
        ]  # fmt: skip
    if "4" in phases:
        tests: list[str] = []
        for tester in _unique(TESTERS[s] for s in stacks if s in TESTERS and enabled(TESTERS[s])):
            key = TESTER_KEY.get(tester, tester)
            mine = [s for s in stacks if TESTERS.get(s) == tester]
            for s in mine:
                if not module_roots.get(s):
                    rootless[s] = None
            found = [d for s in mine for r in module_roots.get(s, []) for d in _test_dirs(s, r, has(s, r))]
            tests.append(
                agent(f"tests-{key}", "4", tester, f"Failing {key} tests for the acceptance criteria, committed first.",
                      layer, _unique(found))
            )  # fmt: skip
        if tests:
            layer = tests
    # the delivery node, when the plan gets one: the docs nodes and the phase-6 nodes depend on it
    delivery_id: str | None = None
    if "5" in phases:
        builds: list[str] = []
        candidates: list[Candidate] = []
        upgrade = (plan.get("template") or plan["mode"]) == "upgrade"
        for stack in stacks:
            recipe_first = upgrade and stack in UPGRADE_STACKS
            if recipe_first and not enabled("upgrade-engineer"):
                raise UsageError(
                    f"an upgrade plan's {stack} build is the upgrade engineer's: enable the sdlc-modernise plugin; "
                    f"{init_fix('upgrade', None)}"
                )
            coder = "upgrade-engineer" if recipe_first else CODERS.get(stack)
            if not coder or not enabled(coder):
                continue
            if not module_roots.get(stack):
                rootless[stack] = None
            description = (
                f"Upgrade the {stack} build: the upgrade recipe first, then fix what it could not, every suite green, "
                "in an isolated worktree."
                if recipe_first
                else f"Make the {stack} tests pass in an isolated worktree."
            )
            # the whole phase 4 layer, not only this stack's QA node (carried DEV-118)
            build_id = agent(f"build-{stack}", "5", coder, description, layer,
                             [d for x in module_roots.get(stack, []) for d in _code_dirs(stack, x)])  # fmt: skip
            if stack in DEPLOYABLE:
                for folder in module_roots.get(stack, []):
                    candidates.append(Candidate(stack, "./" if folder == "." else f"{folder}/", by_id[build_id]))
            builds.append(build_id)
        if builds:
            layer = builds
        made = (
            plan_delivery(
                change_id=change_id,
                delivery=delivery,
                candidates=candidates,
                owners=[x for x in out if _MID.fullmatch(x["phase"]) and x["kind"] != "human-gate"],
                root_files=root_files,
                enabled=enabled("release-manager"),
            )
            if delivery is not None and not rootless
            else None
        )
        if made is not None:
            delivery_id = agent("delivery", "5", "release-manager", made.description, builds, made.outputs)
            # as the cutover node carries equivalence: delivery-valid and the critic's review are its extra gates
            node = by_id[delivery_id]
            node["gates"] = _unique([*node["gates"], "delivery-valid", "critic-verdict"])
            layer = [*builds, delivery_id]
    # phase 8 (docs): after the build and before verify, in every plan; the phase-6 nodes depend on the docs nodes
    build_layer = layer
    if "8" in phases:
        diagrams = (
            [agent("docs-diagrams", "8", "drawio-architect",
                   "Update the change's diagrams in docs/knowledge/diagrams/ for the built change.", layer,
                   ["docs/knowledge/diagrams/"])]
            if enabled("drawio-architect")
            else layer
        )  # fmt: skip
        last_docs = None if diagrams is layer else diagrams[0]
        # the repository-root files the frozen spec's root: line lists are the docs node's (carried decision 122)
        if enabled("okf-documenter"):
            description = (
                "Fold the change into the OKF bundle, and write the files at the repository root the frozen spec's "
                f"module layout lists on its root: line ({', '.join(root_files)})."
                if root_files
                else "Fold the change into the OKF bundle."
            )
            last_docs = agent("docs", "8", "okf-documenter", description, diagrams, ["docs/knowledge/", *root_files])
        if last_docs:
            layer = [last_docs, delivery_id] if delivery_id else [last_docs]
    if "6" in phases:
        docs_ran = layer is not build_layer
        layer = [
            agent("security", "6", "security-reviewer", "Security scans, SBOM and findings on the PR delta.", layer,
                  [f"{evidence}/evidence/scan-report/"]),
            agent("validate", "6", "validator",
                  "Map the PR delta to the frozen requirements (traceability) and build the conformance register.",
                  layer, [f"{evidence}/traceability.json", *register_paths(change_id)]),
            agent("pr-review", "6", "critic", "Review the PR delta against the frozen spec (critic-verdict).", layer,
                  [f"{evidence}/verdicts/"]),
        ]  # fmt: skip
        if docs_ran:
            # verify reads the build too (its inputs: a merge-in of code stales its review)
            read = [o for b in build_layer for o in (by_id[b]["outputs"] if b in by_id else [])]
            for verify in layer:
                by_id[verify]["inputs"] = _unique([*read, *by_id[verify]["inputs"]])
    # a migration's cutover: the parallel-run plan, the SMEs' approval of it, then the cutover node (equivalence)
    if plan["mode"] == "migration" and "6" in phases and "7" in phases:
        if not enabled("characterisation-tester"):
            raise UsageError(
                "a migration plan needs the sdlc-modernise plugin (its cutover is the characterisation tester's); "
                f"{init_fix('migration', None)}"
            )
        smes = list(owners.smes or ())
        if not smes:
            raise UsageError("no approvers for parallel-run-approval: add smes to the squad's gateOwners")
        prp = agent(
            "parallel-run-plan",
            "6",
            "characterisation-tester",
            "The parallel-run or shadow-traffic plan (scope, duration, comparison, exit criteria, rollback), attached "
            "as evidence for the SMEs.",
            layer,
            [f"{evidence}/evidence/parallel-run-plan/", "docs/migration/parallel-run-plan.md"],
        )
        pra = add(
            "parallel-run-approval",
            "6",
            {
                "kind": "human-gate",
                "approvers": smes,
                "gates": ["parallel-run-approval"],
                "description": "SMEs approve the parallel-run plan with a GitHub review of the change's PR (bound to "
                "the plan's bytes at the reviewed commit).",
            },
            [prp],
            [],
        )
        cut = agent(
            "cutover",
            "7",
            "characterisation-tester",
            "Equivalence: the suite on legacy and target at one commit and the characterisation diff within "
            "tolerances; then the cutover per the approved plan.",
            [pra],
            [f"{evidence}/evidence/equivalence/"],
        )
        by_id[cut]["gates"] = _unique([*by_id[cut]["gates"], "equivalence"])
        layer = [cut]
    if "7" in phases:
        if catalogue.is_regulated(plan.get("profile")):
            if not owners.tech_leads:
                raise UsageError("no approvers for pr-approval: add techLeads to the squad's gateOwners")
            body = {
                "kind": "human-gate",
                "approvers": list(owners.tech_leads),
                "gates": ["pr-approval"],
                "description": "A tech lead approves the change PR.",
            }
            layer = [add("pr-approval", "7", body, layer, [])]
        if enabled("release-manager"):
            layer = [
                agent("release", "7", "release-manager", "Watch the non-prod deploy of the merge and record it.",
                      layer, [f"{evidence}/evidence/deploy-record/"])
            ]  # fmt: skip
    if root_files:
        docs_node = next((x for x in out if x.get("agent") == "okf-documenter" and x["phase"] == "8"), None)
        if docs_node is None:
            template = plan.get("template") or plan["mode"]
            why = (
                f"the {template} template has no docs phase: re-freeze the spec without the root: line, or plan the "
                "change with a template that has one"
                if "8" not in phases
                else "the sdlc-docs plugin is not enabled: add it to .harness/config.yaml's plugins (sdlc init "
                "--plugins) and merge that through a reviewed PR, then extend again"
            )
            raise RefusedError(
                f"{change_id}'s frozen spec lists {_listed(root_files)} at the repository root on its root: line, and "
                f"this plan has no docs node to own them: {why}; nothing was written"
            )
        clash = root_file_conflicts(change_id, root_files, [x for x in out if x is not docs_node])
        if clash:
            raise RefusedError(f"{'; '.join(clash)}; {ROOT_FORM}")
    if rootless:
        raise RootsMissingError(change_id, list(rootless))
    if is_three_level(plan):
        # carried D-48: a writer node of a three-level plan works on its node branch (upstream plan-dag.ts:2280)
        for x in out:
            if is_writer_node(plan, x):
                x["isolation"] = "worktree"
    return out


# --- module roots and the used nodes ---------------------------------------------------------------------------------

# A module directory given as a root `<stack>=<dir>`: a plain relative path inside the repository.
_ROOT_DIR = re.compile(r"[A-Za-z0-9._@+-]+(/[A-Za-z0-9._@+-]+)*")


def module_roots(root: Path | str, config: Mapping[str, Any], args: Sequence[str]) -> dict[str, list[str]]:
    """The module roots plan extend uses: the module finder's, and for each stack given as `<stack>=<dir>` (repeatable)
    those given, which replace the finder's for that stack. A given stack is one this plan builds (the config's
    stacks); a directory is a plain relative path inside the repository (no `..`, no `.git` or `.harness`, no symbolic
    link on the way, not a file), `.` (the repository root) only for a stack with a usual root layout. A bad one is
    refused with the form to use; nothing is written."""
    top = Path(root)
    stacks: list[str] = list(config.get("stacks") or [])
    form = (
        "give it as <stack>=<dir>, the module's directory relative to the repository root as the frozen spec's module "
        f"layout states it, for example --root {stacks[0] if stacks else 'java'}=api"
    )
    given: dict[str, list[str]] = {}
    for arg in args:
        m = re.fullmatch(r"([a-z][a-z0-9-]{0,39})=(.*)", arg, re.S)
        if not m:
            raise UsageError(f"--root {_q(arg)}: {form}")
        stack = m[1]
        raw = re.sub(r"/+\Z", "", m[2])

        def bad(why: str, arg: str = arg) -> UsageError:
            return UsageError(f"--root {_q(arg)}: {why}; {form}")

        if stack not in stacks:
            listed = ", ".join(stacks) or "none"
            raise bad(f"{stack} is not a stack this plan builds (.harness/config.yaml's stacks: {listed})")
        if raw == ".":
            if stack not in ROOT_LAYOUT:
                raise bad(
                    f"a {stack} module at the repository root has no usual source and test directories here: name the "
                    "module's own directory"
                )
        else:
            if not _ROOT_DIR.fullmatch(raw):
                raise bad(
                    "a directory is a relative path of letters, digits and . _ - @ + separated by /, with no leading /"
                )
            parts = raw.split("/")
            if ".." in parts:
                raise bad("the directory must be inside the repository (no ..)")
            # compared without case: a case-insensitive file system (macOS, Windows) reads .GIT as .git
            if any(x.lower() in (".git", ".harness") for x in parts):
                raise bad("the directory cannot be or sit inside .git or .harness")
        folder = "." if raw == "." else posixpath.normpath(raw).rstrip("/")
        if root_output(folder) and raw != ".":
            raise bad("the directory is the repository itself: write . for a module at the root")
        at = top
        for part in [] if folder == "." else folder.split("/"):
            at = at / part
            try:
                mode = os.lstat(at).st_mode
            except OSError:
                break  # not there yet (a greenfield module): the coder creates it
            shown = at.relative_to(top).as_posix()
            if stat.S_ISLNK(mode):
                raise bad(f"{shown} is a symbolic link")
            if not stat.S_ISDIR(mode):
                raise bad(f"{shown} is a file, not a directory")
        if folder not in given.get(stack, []):
            given.setdefault(stack, []).append(folder)
    roots: dict[str, list[str]] = {}
    for module in detect(top).modules:
        # the finder's modules are held to a given root's form (fails closed): none under .git, .harness or the
        # directories sdlc init writes into
        parts = module.path.lower().split("/")
        if module.path != "." and (
            not _ROOT_DIR.fullmatch(module.path) or {".git", ".harness", *_INIT_DIRS} & {*parts}
        ):
            continue
        if module.stack not in given and module.path not in roots.get(module.stack, []):
            roots.setdefault(module.stack, []).append(module.path)
    return {**roots, **given}


def _root_stacks(config: Mapping[str, Any], catalogue: Catalogue) -> list[str]:
    """The stacks of the config with an enabled tester or coder, for the roots a refusal names."""
    plugins = list(config.get("plugins") or [])

    def on(agent: str | None) -> bool:
        return agent is not None and catalogue.plugins.get(agent, "") in plugins

    return [s for s in config.get("stacks") or [] if on(TESTERS.get(s)) or on(CODERS.get(s))]


def _root_args(stacks: Sequence[str], given: Sequence[str]) -> list[str]:
    """A root option for each stack: the one given for it, else a `<dir>` to fill in."""
    out: list[str] = []
    for s in stacks:
        mine = [f"--root {g}" for g in given if g.startswith(f"{s}=")]
        out += mine or [f"--root {s}=<dir>"]
    return out


def _key_of(node_id: str) -> str:
    return re.sub(r"^N\d+-", "", node_id)


def _without_later(plan: Mapping[str, Any]) -> dict[str, Any]:
    """The plan with its phase 3-8 nodes left out: what a first extend starts from."""
    return {**plan, "nodes": [x for x in plan["nodes"] if not _LATER.fullmatch(x["phase"])]}


@dataclass(frozen=True)
class _Used:
    id: str
    why: str


def _used_now(root: Path, a: ActivePlan, nodes: Sequence[Node], running: bool = False) -> _Used | None:
    """What the plan and its verdicts show of a node's use: not pending, a claim or dispatch, an attempt, a hold, or a
    verdict (also an archived one). `running` lets a running node's status and claim through."""
    verdicts = f".harness/changes/{a.change_id}/verdicts"
    files = [f for d in (verdicts, f"{verdicts}/history") if (root / d).is_dir() for f in os.listdir(root / d)]
    for n in nodes:
        live = running and n["status"] == "running"
        if n["status"] != "pending" and not live:
            return _Used(n["id"], f"{n['id']} is {n['status']}")
        if (n.get("claim") and not live) or n.get("dispatch"):
            return _Used(n["id"], f"{n['id']} has a claim")
        attempts = n.get("attempts") or 0
        if attempts > 0:
            return _Used(n["id"], f"{n['id']} has run ({attempts} attempt{'' if attempts == 1 else 's'})")
        if n.get("blockedReason"):
            return _Used(n["id"], f"{n['id']} was held ({n['blockedReason']})")
        if any(f.startswith(f"{n['id']}.") for f in files):
            return _Used(n["id"], f"{n['id']} has a verdict under {verdicts}/")
    return None


def _used_node(root: Path, a: ActivePlan, nodes: Sequence[Node]) -> _Used | None:
    """Why a node has been used (claimed, run, held, given a verdict, or named by a commit of this change), or None
    (carried DEV-155). A claim released since leaves the node pending with no claim, so the change's own commits are
    read too: a claim or dispatch commit, or a `Harness-Node` line naming it, in a commit the base branch lacks."""
    now = _used_now(root, a, nodes)
    if now:
        return now
    name = a.plan.get("baseBranch") or ""
    own = a.plan["branch"]
    base = base_ref_of(root, name) if name and name != own else None
    if base is None:
        plain = name and name != own and re.fullmatch(r"[A-Za-z0-9._/-]{1,200}", name)
        shown = name if plain else "<base branch>"
        raise RefusedError(
            f"cannot read {shown}, the base branch, to tell this change's commits from others: fetch it (git fetch "
            f"origin {shown}), then extend again"
        )
    # git's own config left out: a log that prints signatures or runs a program would hide a claim
    log = safe_git(root, ["log", "-z", "--encoding=UTF-8", "--format=%H%n%B", "HEAD", "--not", base])
    messages = messages_of(log)
    entries = len([x for x in log.split("\0") if x.strip()])
    if entries != len(messages):
        raise RefusedError(
            f"cannot read this branch's commit messages ({entries - len(messages)} of {entries} unreadable): extend "
            "refuses rather than miss a claim"
        )
    for message in messages.values():
        subject = message.split("\n", 1)[0]
        named = nodes_named(message)
        for n in nodes:
            if (
                subject.startswith(f"chore(harness): claim {n['id']} (")
                or subject.startswith(f"chore(harness): dispatch {n['id']} to ")
                or n["id"] in named
            ):
                return _Used(n["id"], f"{n['id']} was claimed on this branch")
    return None


def _already_extended(
    root: Path, a: ActivePlan, later: Sequence[Node], config: Mapping[str, Any], given: Sequence[str], cat: Catalogue
) -> str:
    """The refusal of a second extend; while its tests and build nodes are unused it names the re-plan, with a root for
    each stack. A base branch that cannot be read only leaves the hint out."""
    mid = [x for x in later if _MID.fullmatch(x["phase"])]
    stacks = _root_stacks(config, cat)
    unused = False
    if mid and stacks:
        try:
            unused = _used_node(root, a, mid) is None
        except Exception:  # as upstream: whatever stops the read leaves the hint out
            unused = False
    if not unused:
        return f"{a.change_id} is already extended"
    args = _root_args(stacks, given)
    each = (
        ", each <dir> the module's directory as that layout states it"
        if any(x.endswith("=<dir>") for x in args)
        else ""
    )
    return (
        f"{a.change_id} is already extended. Its tests and build nodes ({', '.join(x['id'] for x in mid)}) have not "
        "been claimed: if their outputs do not match the frozen spec's module layout, extend with "
        f"{' '.join(['--replan', *args])}{each}"
    )


def _no_tests_or_build(a: ActivePlan, config: Mapping[str, Any], nodes: Sequence[Node]) -> RefusedError | None:
    """The refusal of a plan whose stacks give no tests or build node, for a template with phase 4 or 5: a first
    extend and a re-plan that rebuilds refuse alike (carried DEV-155)."""
    phases = set(LATER_PHASES.get(a.plan.get("template") or a.plan["mode"], []))
    if not ({"4", "5"} & phases) or any(_MID.fullmatch(x["phase"]) for x in nodes):
        return None
    stacks: list[str] = list(config.get("stacks") or [])
    integration = mapping(config.get("git")).get("integrationBranch") or "develop"
    # the plan's squad name, printed only as a squad file name can be (the plan is the change's own text)
    squad = a.plan.get("squad") or ""
    squad_id = squad if re.fullmatch(r"[a-z][a-z0-9-]{1,63}", squad) else "default"
    have = (
        f".harness/config.yaml's stacks ({', '.join(stacks)}) have no enabled tester or coder"
        if stacks
        else ".harness/config.yaml has no stacks"
    )
    return RefusedError(
        f"{a.change_id} would get no tests or build node: {have}. On a branch from {integration}, run sdlc init "
        "--stacks java,react with the stacks the frozen spec builds (it sets stacks in .harness/config.yaml and this "
        "repository's stacks in .harness/platform.yaml) or enable the stack's plugin in .harness/config.yaml, and add "
        f"the stacks' coders to squad {squad_id}'s roster (roster.developer in .harness/squads/{squad_id}.yaml); merge "
        f"it into {integration} through a reviewed PR, merge {integration} into {a.plan['branch']}, then extend again"
    )


@dataclass
class ExtendResult:
    """What plan extend did: nodes added, notes, nodes it replaced (carried DEV-155) and nodes it re-planned in place
    (carried DEV-185), each with its new outputs."""

    added: list[Node]
    skipped: list[str]
    replaced: list[str]
    replanned: list[dict[str, Any]]


def _same(x: Sequence[str] | None, y: Sequence[str] | None) -> bool:
    return list(x or []) == list(y or [])


def _replan(
    root: Path,
    a: ActivePlan,
    later: list[Node],
    fresh_nodes: Callable[[], list[Node]],
    config: Mapping[str, Any],
    unbuilt_nodes: Callable[[], list[Node]],
    strict_nodes: Callable[[], list[Node]] | None,
) -> Change[ExtendResult]:
    """`replan` on an extended plan (carried DEV-185). The tests and build nodes a first extend would give now are
    matched to the plan's by key (the id without its number). The same keys: each node whose outputs differ takes the
    new outputs in place, its id and dependencies kept, and every node that depends on one of them takes its inputs
    again from its parents' outputs; refused when any of those nodes has been used, and when nothing differs. Other
    keys (the stacks changed): phases 3-8 are rebuilt as a first extend would make them, only while none of them has
    been used. With `strict_nodes` the frozen spec has no delivery: line, so the plan's delivery layout stays as it
    is."""
    keep = strict_nodes is not None

    def mid(ns: Iterable[Node]) -> list[Node]:
        return [x for x in ns if _MID.fullmatch(x["phase"]) and not (keep and is_delivery_node(x))]

    have = mid(later)
    phases = set(LATER_PHASES.get(a.plan.get("template") or a.plan["mode"], []))
    if not have and not {"4", "5"} & phases:
        raise RefusedError(f"{a.change_id} has no tests or build nodes: nothing to re-plan")
    fresh = fresh_nodes()
    # a plan extended with no stacks (phases 6-8 only) whose stacks still give none: refused as a first extend is
    if not have and (none := _no_tests_or_build(a, config, fresh)):
        raise none
    want = {_key_of(x["id"]): x for x in mid(fresh)}

    def keys(ns: Iterable[str]) -> str:
        return ", ".join(sorted(ns))

    if keys(_key_of(x["id"]) for x in have) != keys(want):
        used = _used_node(root, a, later)

        def others(ks: Iterable[str]) -> str:
            return keys(k for k in ks if k != "delivery")

        if used and others(_key_of(x["id"]) for x in have) == others(want):
            raise RefusedError(
                f"{a.change_id}: the frozen spec's delivery: line {'adds' if 'delivery' in want else 'removes'} the "
                f"delivery node, and {used.why}: phases 3–8 are rebuilt only while none of their nodes has been used, "  # noqa: RUF001 - upstream text
                "so nothing was re-planned; ask a person how the change should go on"
            )
        if used:
            raise RefusedError(
                f"{a.change_id}'s tests and build nodes would change (now: "
                f"{keys(_key_of(x['id']) for x in have) or 'none'}; the stacks give: {keys(want) or 'none'}), and "
                f"{used.why}: phases 3–8 are rebuilt only while none of their nodes has been used, so nothing was "  # noqa: RUF001 - upstream text
                "re-planned; set the stacks back to those the plan was extended with, or ask a person how the change "
                "should go on"
            )
        # as a first extend: never a plan whose stacks give no tests or build node
        if none := _no_tests_or_build(a, config, fresh):
            raise none
        nodes = strict_nodes() if strict_nodes else fresh
        a.plan["nodes"][:] = [*_without_later(a.plan)["nodes"], *nodes]
        now = sorted({x["phase"] for x in nodes})
        return Change(
            f"chore(harness): extend {a.change_id} with phases {now[0]}–{now[-1]}",  # noqa: RUF001 - upstream text
            ExtendResult(nodes, [], [x["id"] for x in later], []),
        )
    # with no delivery: line the plan's delivery layout stays as it is, so a build node keeps the component Dockerfiles
    # the line gave it (a root module's Dockerfile and .dockerignore, a Compose-built Dockerfile)
    if keep:
        for x in have:
            nxt = want.get(_key_of(x["id"])) if x["phase"] == "5" else None
            if nxt is None:
                continue
            kept = [
                o
                for o in x.get("outputs") or []
                if delivery_kind(o) in ("dockerfile", "dockerignore") and o not in nxt["outputs"]
            ]
            nxt["outputs"] = [*nxt["outputs"], *kept]
    # a tests node whose module has a build now (usually the one it wrote) keeps the build files and code directory it
    # has: its outputs are unchanged while each is one it would have if its modules had no build yet (carried DEV-196)
    unbuilt = {_key_of(x["id"]): x["outputs"] for x in mid(unbuilt_nodes())}

    def only_loses_build(x: Node) -> bool:
        nxt = want[_key_of(x["id"])]["outputs"]
        whole = unbuilt.get(_key_of(x["id"]), [])
        old = x.get("outputs") or []
        return x["phase"] == "4" and all(o in old for o in nxt) and all(o in whole for o in old)

    changed = [
        x for x in have if not _same(x["outputs"], want[_key_of(x["id"])]["outputs"]) and not only_loses_build(x)
    ]
    # a re-freeze that changes the root: line re-derives the docs node's outputs (and its description) while it is
    # unused, as the tests and build nodes' are (carried owner decision 122)
    docs_have = next((x for x in later if x["phase"] == "8" and x.get("agent") == "okf-documenter"), None)
    docs_want = next((x for x in fresh if x["phase"] == "8" and x.get("agent") == "okf-documenter"), None)
    docs_changed = (
        docs_have is not None and docs_want is not None and not _same(docs_have["outputs"], docs_want["outputs"])
    )
    # the delivery layout kept as it is (no delivery: line) still owns its files, so the root: line may not name one
    # the kept build nodes or delivery node hold (a first extend refuses the same)
    if keep and docs_want is not None:
        names = [o for o in docs_want["outputs"] if o != "docs/knowledge/"]
        holders = [
            *(x for x in want.values() if _MID.fullmatch(x["phase"])),
            *(x for x in later if is_delivery_node(x)),
        ]
        clash = root_file_conflicts(a.change_id, names, holders)
        if clash:
            raise RefusedError(f"{'; '.join(clash)}; {ROOT_FORM}")
    if docs_changed and docs_have is not None and docs_want is not None:
        changed.append(docs_have)
        want[_key_of(docs_have["id"])] = docs_want
    if not changed:
        delivery_part = " and the frozen spec's delivery: line" if any(is_delivery_node(x) for x in have) else ""
        docs_part = f", and those of {docs_have['id']} the frozen spec's root: line" if docs_have else ""
        raise RefusedError(
            f"nothing to re-plan: the outputs of {', '.join(x['id'] for x in have)} already follow the module "
            f"directories{delivery_part}{docs_part}"
        )
    ids = {x["id"] for x in changed}
    dependants = [x for x in a.plan["nodes"] if x["id"] not in ids and any(d in ids for d in x.get("dependsOn") or [])]

    # a tests node whose outputs only grow keeps every path it had, so a claim given back does not hold it: only what
    # the plan and its verdicts show does. Everything else is checked first; then a running one's run gives it back.
    def grows(x: Node) -> bool:
        nxt = want[_key_of(x["id"])]["outputs"]
        return x["phase"] == "4" and all(o in nxt for o in x.get("outputs") or [])

    used = _used_node(root, a, [*(x for x in changed if not grows(x)), *dependants]) or _used_now(
        root, a, [x for x in changed if grows(x)], True
    )
    if used:
        raise RefusedError(
            f"{used.why}: a node that has been claimed keeps the outputs its work and reviews are judged against, so "
            "nothing was re-planned; re-plan only before any tests or build node is claimed (a claimed tests node "
            "whose outputs only grow can be re-planned once its run gives it back, while it has no verdict and has "
            "not run), and ask a person how a claimed node's outputs should change"
        )
    running = next((x for x in changed if x["status"] == "running" and grows(x)), None)
    if running:
        given = (running.get("claim") or {}).get("runId")
        run = given if isinstance(given, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", given) else "<run-id>"
        raise RefusedError(
            f"{running['id']} is running under {run}: give it back first (release {running['id']} from {run}), then "
            "re-plan and claim it again; nothing was re-planned"
        )
    for x in changed:
        nxt = want[_key_of(x["id"])]
        x["outputs"] = list(nxt["outputs"])
        # the docs and delivery nodes' descriptions name their lines' entries
        if (x is docs_have or is_delivery_node(x)) and nxt.get("description"):
            x["description"] = nxt["description"]
    outputs_of = {x["id"]: x["outputs"] for x in a.plan["nodes"]}
    # verify after the docs reads the build too, so a re-planned build reaches it
    builds = [x for x in a.plan["nodes"] if x["phase"] == "5"]
    build_ids = {b["id"] for b in builds if not is_delivery_node(b)}
    build_changed = any(b["id"] in ids for b in builds)

    def reads_build(x: Node) -> bool:
        # a phase-6 node after the docs (it depends on no build node; the delivery node it depends on is no build)
        return x["phase"] == "6" and not any(d in build_ids for d in x.get("dependsOn") or [])

    for x in a.plan["nodes"]:
        deps = x.get("dependsOn") or []
        if any(d in ids for d in deps) or (reads_build(x) and build_changed):
            x["inputs"] = _unique(
                [
                    *(o for b in builds for o in b["outputs"] if reads_build(x)),
                    *(o for d in deps for o in outputs_of.get(d, [])),
                ]
            )
    sources = [
        *(["the module directories"] if any(x is not docs_have and not is_delivery_node(x) for x in changed) else []),
        *(["the frozen spec's root: line"] if docs_changed else []),
        *(["the frozen spec's delivery: line"] if any(is_delivery_node(x) for x in changed) else []),
    ]
    return Change(
        f"chore(harness): re-plan {', '.join(x['id'] for x in changed)} of {a.change_id} from {' and '.join(sources)}",
        ExtendResult([], [], [], [{"id": x["id"], "outputs": x["outputs"]} for x in changed]),
    )


def _squad(root: Path, catalogue: Catalogue) -> tuple[GateOwners, bool]:
    """The checkout's squad's gate owners, and whether release-manager is in its roster or the shared teams."""
    owners = load_squad(root, catalogue).owners
    found = load_platform(checkout_reader(root), catalogue, profile=checkout_profile(root))
    data = mapping(found.squads[0].data if found.squads else None)
    roster = [x for slot in mapping(data.get("roster")).values() for x in mapping(slot).get("agents") or []]
    shared = mapping(mapping(mapping(found.platform).get("sharedTeams")).get("release")).get("agents") or []
    return owners, "release-manager" in [*roster, *shared]


def extend(
    root: Path | str,
    *,
    catalogue: Catalogue,
    change: str | None = None,
    roots: Sequence[str] = (),
    replan: bool = False,
) -> ExtendResult:
    """plan extend: after the freeze, adds the change's phase 3-8 nodes (`later_nodes`), committed through the plan
    write. `roots` (`<stack>=<dir>`, upstream's `--root`) override the module finder's roots per stack; `replan`
    re-plans an extended plan's unused tests, build, docs and delivery nodes in place (carried DEV-185). A plan extended
    with no tests or build node is rebuilt while none of its later nodes has been used (carried DEV-155)."""
    top = Path(root)
    config = load_config(top)
    given = list(roots)
    # checked as given before anything is read, and read again in the plan write
    module_roots(top, config, given)
    args = [f"--root {g}" for g in given]

    def mutate(a: ActivePlan) -> Change[ExtendResult]:
        notes: list[str] = []
        read_notes: list[str] = []
        state: dict[str, DeliveryInput | None] = {"delivery": None}

        def later(
            plan: Mapping[str, Any],
            owners: GateOwners,
            built: Callable[[str, str], bool] | None,
            delivery: DeliveryInput | None,
        ) -> list[Node]:
            try:
                return later_nodes(
                    plan,
                    config,
                    owners,
                    catalogue=catalogue,
                    roots=module_roots(top, config, given),
                    built=built or (lambda s, d: has_build(top, s, d)),
                    root_files=files,
                    delivery=delivery,
                )
            except RootsMissingError as err:
                raise RefusedError(
                    _roots_text(err.change_id, err.stacks, [*(["--replan"] if replan else []), *args])
                ) from None

        def with_notes(c: Change[ExtendResult]) -> Change[ExtendResult]:
            made = any(is_delivery_node(x) for x in a.plan["nodes"])
            d = state["delivery"]
            more = [*read_notes, *(d.notes if d else [])] if made else []
            c.result.skipped.extend(_unique([*notes, *more]))
            return c

        def read_delivery() -> None:
            # read only for a plan with a build phase, once the plan is known to be extended now (carried D-57)
            if "5" not in phases:
                return
            found = frozen_delivery(a.root, a.change_id)
            state["delivery"] = DeliveryInput(found.line, found.base, found.builds, _squad(top, catalogue)[1])
            read_notes.extend(found.notes)
            # none (<reason>) adds no delivery node, and says why
            if found.line.kind == "none":
                notes.append(f"no delivery node: the frozen spec's delivery: line says none ({found.line.reason})")

        if a.plan["specFreeze"] is None:
            raise RefusedError("plan extend runs after the freeze (specFreeze is null)")
        files = frozen_root_files(a.root, a.change_id)
        phases = set(LATER_PHASES.get(a.plan.get("template") or a.plan["mode"], []))
        existing = [x for x in a.plan["nodes"] if _LATER.fullmatch(x["phase"])]
        if replan:
            if not existing:
                first = f" with {' '.join(args)}" if args else ""
                raise RefusedError(
                    f"{a.change_id} is not extended yet, so there is nothing to re-plan: extend it{first}"
                )
            read_delivery()
            # a spec with no delivery: line leaves the plan's delivery layout as it is; a stack change still rebuilds
            # as a first extend would (and so is refused without the line)
            d = state["delivery"]
            keep = d is not None and d.line.kind == "absent"
            fresh_delivery = None if keep else d
            owners = _squad(top, catalogue)[0]
            base = _without_later(a.plan)
            return with_notes(
                _replan(
                    top,
                    a,
                    existing,
                    lambda: later(base, owners, None, fresh_delivery),
                    config,
                    lambda: later(base, owners, lambda _s, _d: False, fresh_delivery),
                    (lambda: later(base, owners, None, d)) if keep else None,
                )
            )
        # a plan extended with no stacks has phases 6-8 only: while none of those nodes has been used, extend rebuilds
        # them behind the phase 3-5 nodes the stacks now give, as a first extend would (carried DEV-155)
        replaced: list[str] = []
        if existing:
            early = any(re.fullmatch(r"[3-5]", x["phase"]) for x in existing)
            if early or not {"3", "4", "5"} & phases:
                raise RefusedError(_already_extended(top, a, existing, config, given, catalogue))
            used = _used_node(top, a, existing)
            if used:
                raise RefusedError(
                    f"{a.change_id} is already extended, and {used.why}: its phases 3–5 can be added only while no "  # noqa: RUF001 - upstream text
                    "phase 6–8 node has been claimed"  # noqa: RUF001 - upstream text
                )
            replaced = [x["id"] for x in existing]
            a.plan["nodes"][:] = [x for x in a.plan["nodes"] if not _LATER.fullmatch(x["phase"])]
        read_delivery()
        added = later(a.plan, _squad(top, catalogue)[0], None, state["delivery"])
        # a plan whose stacks give no tests or build node is refused, with how to set them
        if none := _no_tests_or_build(a, config, added):
            raise none
        if not added:
            raise RefusedError(
                f"the {a.plan.get('template') or a.plan['mode']} template has no phases after the freeze"
            )
        a.plan["nodes"].extend(added)
        now = sorted({x["phase"] for x in added})
        return with_notes(
            Change(
                f"chore(harness): extend {a.change_id} with phases {now[0]}–{now[-1]}",  # noqa: RUF001 - upstream text
                ExtendResult(added, [], replaced, []),
            )
        )

    return write_plan(top, change, mutate, catalogue=catalogue)
