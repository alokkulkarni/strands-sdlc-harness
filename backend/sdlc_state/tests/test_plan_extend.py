"""plan extend, ported from sdlc-harness `21adf8c`: packages/cli/test/greenfield-roots.test.ts,
greenfield-stacks.test.ts, root-files.test.ts, root-files-defs.test.ts, delivery-extend.test.ts, delivery-line.test.ts,
delivery-node.test.ts, delivery-defs.test.ts 173/194/211 (the spec author's and critic's delivery: line),
plan-extend-repos.test.ts (its `covers` case), the plan-dag.test.ts, plan-dag-edges.test.ts and plan-dag-review.test.ts
cases for extend, and the migration and upgrade later nodes (equivalence.test.ts 217/244, upgrade.test.ts 189/200,
init-plugins.test.ts 469, as pure later_nodes cases: upstream drives them through init and plan create). Upstream runs
the CLI
(`harness plan extend --root … --replan --json`); these call the library (`extend(roots=…, replan=…)`) and assert the
same outcome: the plan, the commit, the refusal's text and that a refusal writes nothing. Where upstream asserts a
"run harness plan extend …" hint, the kept text is asserted ("extend with …"), as plan_extend's docstring says.

Not ported, with the reason:
- plan-extend-repos.test.ts, all but 238 (`covers`): platform mode (one node per repository and stack, `feature
  start`, the platform's repos), which is M13 (owner, 2026-12-16); 451 and 464 (literalDir, outputPathspecs) are in
  `test_plan_claim.py`.
- greenfield-stacks.test.ts's `harness init --stacks` cases (init's own stacks option and its messages): init is the
  last M04 PR.
- greenfield-roots.test.ts's "a CLI built from an older commit" cases (doctor's build stamp): there is no built CLI;
  "plan claim of a complete node": plan claim's.
- root-files.test.ts's gitignore cases and its plan complete cases (outputProblems, the commits that pass, the
  outputPathspecs environment): plan complete's and init's.
- plan-dag.test.ts 367's `afterMerge` assertions: the post-merge rules come with merge_request (PR 8). The three-level
  extend cases are `test_branches.py`'s.
- delivery-node.test.ts 173's `isBuild` half (the build-time overlaps, plan_dag's) and 594 (gate verify of a
  delivery-valid attestation): delivery verify, M10.
- delivery-extend.test.ts 363 (the delivery-report evidence kind): evidence attach's, with delivery verify (M10).
- delivery-defs.test.ts's other cases (the release manager's, the stack skills' and the critic's delivery rubric, and
  upgrade-engineer's base image): definitions content, ported with the prompt rewrite (M06, D-73) in
  backend/sdlc_core/tests/test_prompts.py (the critic's) and test_prompts_delivery.py (the rest).
- equivalence.test.ts 256 onward and upgrade.test.ts 235 onward: plan next's lock, characterise and the recipe command.
- Pure CLI argument parsing (`--root` given twice in one word, `--json` printing) and dispatch, merge, Host mode and
  the run's execution (later milestones).
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_core.plan import AgentGates, validate_plan
from sdlc_state.branching import THREE_LEVEL, as_three_level, phase_branch_name
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import git as run_git
from sdlc_state.plan_claim import claim, release
from sdlc_state.plan_complete import PATHSPEC_ENV, complete, output_pathspecs
from sdlc_state.plan_create import PlanCreateOptions, load_config, plan_create
from sdlc_state.plan_dag import check_plan, is_build_node, plan_next
from sdlc_state.plan_extend import (
    DELIVERY_FORM,
    ROOT_FORM,
    ComposeBuild,
    DeliveryEntry,
    DeliveryInput,
    DeliveryLine,
    covers,
    delivery_line,
    extend,
    find_delivery,
    has_build,
    later_nodes,
    layout_line,
    module_roots,
    root_file_conflicts,
    root_files,
    root_output,
)
from sdlc_state.plan_md import plan_md
from sdlc_state.templates import GateOwners, front_nodes

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

CATALOGUE = load_catalogue(Path(__file__).resolve().parents[3] / "definitions")
PLAN = ".harness/changes/CHG-0001/plan.json"
SPEC = "docs/specs/CHG-0001"
FREEZE = ".harness/changes/CHG-0001/spec-freeze.json"
PLUGINS = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web,sdlc-design"
ROOTS = ("java=api", "react=web")
SDD = (
    "# SDD\n\n| Module | Directory | Build file |\n|---|---|---|\n| API | `api/` | `api/pom.xml` |\n"
    "| SPA | `web/` | `web/package.json` |\n\ndelivery: none (a test fixture that ships no image)\n"
)
# Spec IDs and milestone names stay out of what a person reads (upstream's SPEC_ID).
SPEC_ID = re.compile(r"\b(D-\d+|DEV-\d+|REQ-[A-Z]+|ADR-\d+|SDD\b|M\d{2}[a-z]?\b)")
# The files at a module's root each stack's build tool reads (upstream's BUILD).
BUILD: dict[str, list[str]] = {
    "java": [
        "pom.xml", "mvnw", "mvnw.cmd", ".mvn/", "build.gradle", "build.gradle.kts", "settings.gradle",
        "settings.gradle.kts", "gradlew", "gradlew.bat", "gradle/", "gradle.properties",
    ],
    "kotlin": [
        "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "gradlew", "gradlew.bat",
        "gradle/", "gradle.properties",
    ],
    "dotnet": [
        "*.csproj", "*.sln", "*.slnx", "Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props",
        "global.json", "nuget.config", "NuGet.Config",
    ],
    "react": [
        "package.json", "pnpm-lock.yaml", "package-lock.json", "yarn.lock", "tsconfig*.json", "vite.config.*",
        "vitest.config.*", "next.config.*", "postcss.config.*", "tailwind.config.*", "playwright.config.*",
        "eslint.config.*", "index.html",
    ],
    "react-native": [
        "package.json", "pnpm-lock.yaml", "package-lock.json", "yarn.lock", "tsconfig*.json", "babel.config.*",
        "metro.config.*", "jest.config.*", "react-native.config.js", "app.json", "index.js",
    ],
    "swift": ["Package.swift", "Package.resolved"],
    "flutter": ["pubspec.yaml", "pubspec.lock", "analysis_options.yaml"],
}  # fmt: skip


def at(folder: str, files: list[str]) -> list[str]:
    return [f"{folder}/{f}" for f in files]


JAVA_TESTS = ["api/src/test/", "api/src/main/", *at("api", BUILD["java"])]


def plan(repo: Path) -> Any:
    return json.loads(read(repo, PLAN))


def node(repo: Path, key: str) -> Any:
    return next(n for n in plan(repo)["nodes"] if re.sub(r"^N\d+-", "", n["id"]) == key)


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def save(repo: Path, p: Any) -> None:
    put(repo, PLAN, json.dumps(p, indent=2) + "\n")


def run(repo: Path, *roots: str, replan: bool = False) -> Any:
    return extend(repo, catalogue=CATALOGUE, roots=roots, replan=replan)


def refused(repo: Path, *roots: str, replan: bool = False, error: type[Exception] = RefusedError) -> str:
    """The refusal of an extend, checked to write nothing."""
    before, text = head(repo), read(repo, PLAN)
    with pytest.raises(error) as e:
        run(repo, *roots, replan=replan)
    assert head(repo) == before
    assert read(repo, PLAN) == text
    return str(e.value)


OWNERS = GateOwners(product_owners=("@po",), tech_leads=("@tl",))


def config_of(repo: Path, **change: Any) -> dict[str, Any]:
    return {**load_config(repo), **change}


def later(repo: Path, p: Any = None, *, config: Any = None, **kw: Any) -> list[dict[str, Any]]:
    return later_nodes(plan(repo) if p is None else p, config or config_of(repo), OWNERS, catalogue=CATALOGUE, **kw)


def extended_with_guesses(repo: Path) -> None:
    """Upstream's `extendedWithGuesses`: phases 3-8 with testharness2's guessed outputs, committed as extend committed
    them; its phase 3 node (design-ux) then ran and completed."""
    p = plan(repo)
    nodes = later(repo, p, roots={"java": ["x"], "react": ["y"]})
    guess = {
        "tests-backend": ["tests/backend/"],
        "tests-web": ["tests/web/"],
        "build-java": ["src/java/"],
        "build-react": ["src/react/"],
    }
    outputs = {n["id"]: n["outputs"] for n in p["nodes"]}
    for n in nodes:
        n["outputs"] = guess.get(re.sub(r"^N\d+-", "", n["id"]), n["outputs"])
        n["inputs"] = list(dict.fromkeys(o for d in n["dependsOn"] for o in outputs.get(d, [])))
        outputs[n["id"]] = n["outputs"]
    p["nodes"] += nodes
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 with phases 3\u20138")
    q = plan(repo)
    ux = next(n for n in q["nodes"] if n["id"].endswith("-design-ux"))
    ux.update(status="complete", attempts=1)
    save(repo, q)
    commit(repo, f"chore(harness): complete {ux['id']}")


def set_config(repo: Path, *, stacks: list[str], plugins: str) -> None:
    """`.harness/config.yaml`'s stacks and plugins, as `harness init --plugins … --stacks …` and `onlyPlugins` set
    them."""
    text = read(repo, ".harness/config.yaml")
    text = re.sub(r"plugins:\n(?:  - .*\n)+", "plugins:\n" + "".join(f"  - {p}\n" for p in plugins.split(",")), text)
    text = text.replace("stacks: []\n", "stacks: [" + ", ".join(stacks) + "]\n")
    put(repo, ".harness/config.yaml", text)


def add_developers(repo: Path) -> None:
    """The coders on squad default's roster, as the owner's squad/add-engineer-roles branch put them."""
    squad = read(repo, ".harness/squads/default.yaml")
    squad = squad.replace(
        "roster:\n", "roster:\n  developer:\n    agents: [java-engineer, react-engineer]\n    instances: 2\n"
    )
    put(repo, ".harness/squads/default.yaml", squad)


@pytest.fixture
def frozen(tmp_path: Path) -> Callable[..., Path]:
    """Upstream's `frozen`: a greenfield change of a repository with no build files, its stacks set by init and the
    squad's developers on the roster, landed on develop; then planned by @dev and frozen as `harness freeze` leaves
    it."""
    n = count()

    def make(
        stacks: str = "java,react",
        plugins: str = PLUGINS,
        sdd: str = SDD,
        *,
        remote: bool = True,
        roster: bool = True,
        base: dict[str, str] | None = None,
        template: str | None = None,
        profile: str = "lite",
    ) -> Path:
        repo, _ = onboarded(tmp_path / f"scratch-{next(n)}", remote=remote, profile=profile)
        set_config(repo, stacks=[s for s in stacks.split(",") if s], plugins=plugins)
        if roster:
            add_developers(repo)
        for path, text in (base or {}).items():
            put(repo, path, text)
        commit(repo, "chore: stacks and plugins (fixture)")
        if remote:
            git(repo, "push", "-q", "origin", "develop")
        # the regulated profile takes the requester from GITHUB_ACTOR only (the test sets it)
        requester = None if profile == "regulated" else "@dev"
        options = PlanCreateOptions(title="Statements", requested_by=requester, template=template)
        plan_create(repo, options, catalogue=CATALOGUE)
        put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n- AC-1: lists\n")
        put(repo, f"{SPEC}/sdd.md", sdd)
        p = plan(repo)
        for x in p["nodes"]:
            x["status"] = "complete"
        p["specFreeze"] = FREEZE
        save(repo, p)
        put(repo, FREEZE, json.dumps({"schemaVersion": 1, "changeId": "CHG-0001", "files": {}}) + "\n")
        commit(repo, "chore: freeze (fixture)")
        return repo

    return make


# --- greenfield-roots.test.ts: plan extend in a repository whose modules do not exist yet --------------------------


def test_refuses_to_guess_a_directory(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:201
    repo = frozen()
    out = refused(repo)
    assert "java and react have none here" in out
    assert "extend with --root java=<dir> --root react=<dir>" in out
    assert "module's directory as the frozen spec's module layout states it" in out
    assert "nothing was written" in out
    assert not re.search(r"tests/backend|src/java|tests/web|src/react", out)
    assert not SPEC_ID.search(out)


def test_with_a_root_for_each_stack_the_nodes_sit_in_the_specs_modules(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:217
    repo = frozen()
    run(repo, *ROOTS)
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS
    assert node(repo, "build-java")["outputs"] == ["api/"]
    assert node(repo, "tests-web")["outputs"] == ["web/"]
    assert node(repo, "build-react")["outputs"] == ["web/"]
    assert node(repo, "build-java")["inputs"] == [*JAVA_TESTS, "web/"]
    assert check_plan(plan(repo), CATALOGUE) == []


def test_names_the_stack_still_missing_repeating_the_root_given(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:233
    repo = frozen()
    out = refused(repo, "java=api")
    assert "react has none here" in out
    assert "extend with --root java=api --root react=<dir>" in out


def test_a_root_for_a_stack_replaces_what_the_finder_finds_for_it(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:243
    repo = frozen()
    put(repo, "backend/pom.xml", "<project/>\n")
    put(repo, "web/package.json", json.dumps({"dependencies": {"react": "19.0.0"}}) + "\n")
    commit(repo, "chore: modules (fixture)")
    run(repo, "java=api", "java=billing/")
    # neither api/ nor billing/ has a build file yet (backend/pom.xml is another module's)
    assert node(repo, "tests-backend")["outputs"] == [
        "api/src/test/", "api/src/main/", *at("api", BUILD["java"]),
        "billing/src/test/", "billing/src/main/", *at("billing", BUILD["java"]),
    ]  # fmt: skip
    assert node(repo, "build-java")["outputs"] == ["api/", "billing/"]
    assert node(repo, "build-react")["outputs"] == ["web/"]


def test_a_module_at_the_repository_root_gets_its_usual_directories(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:264
    repo = frozen("java", "sdlc-core,sdlc-quality,sdlc-backend")
    run(repo, "java=.")
    assert node(repo, "tests-backend")["outputs"] == ["src/test/", "src/main/", *BUILD["java"]]
    assert node(repo, "build-java")["outputs"] == ["src/main/", *BUILD["java"]]


BAD_ROOTS = [
    ("java", "give it as <stack>=<dir>"),
    ("=api", "give it as <stack>=<dir>"),
    ("go=api", "go is not a stack this plan builds (.harness/config.yaml's stacks: java, react)"),
    ("java=", "a directory is a relative path"),
    ("java=/abs/api", "a directory is a relative path"),
    ("java=api\\x", "a directory is a relative path"),
    ("java=my api", "a directory is a relative path"),
    ("java=api//x", "a directory is a relative path"),
    ("java=api/*", "a directory is a relative path"),
    ("java=../api", "inside the repository (no ..)"),
    ("java=api/../../x", "inside the repository (no ..)"),
    ("java=.git", "cannot be or sit inside .git or .harness"),
    ("java=.harness/x", "cannot be or sit inside .git or .harness"),
    ("java=api/.git", "cannot be or sit inside .git or .harness"),
    ("java=./.", "the directory is the repository itself"),
    # a case-insensitive file system (macOS, Windows) reads these as .git and .harness
    ("java=.HARNESS/x", "cannot be or sit inside .git or .harness"),
    ("java=.Git", "cannot be or sit inside .git or .harness"),
    ("java=api/.GIT", "cannot be or sit inside .git or .harness"),
]


def test_refuses_a_bad_root_with_the_form_to_use(frozen: Callable[..., Path], tmp_path: Path) -> None:
    # greenfield-roots.test.ts:301
    repo = frozen()
    for arg, why in BAD_ROOTS:
        out = refused(repo, arg, error=UsageError)
        assert why in out, arg
        assert "as the frozen spec's module layout states it, for example --root java=api" in out, arg
        assert not SPEC_ID.search(out), arg
    # a link or a file on the way is not a module directory
    outside = tmp_path / "roots-outside"
    outside.mkdir()
    (repo / "linked").symlink_to(outside)
    put(repo, "notes", "x\n")
    for arg, why in [
        ("java=linked", "linked is a symbolic link"),
        ("java=linked/api", "linked is a symbolic link"),
        ("java=notes", "notes is a file, not a directory"),
    ]:
        assert why in refused(repo, arg, error=UsageError), arg


def test_a_module_at_the_root_only_for_a_stack_with_usual_root_directories(tmp_path: Path) -> None:
    # greenfield-roots.test.ts:329
    config = {"stacks": ["java", "other"]}
    assert module_roots(tmp_path, config, ["java=."]) == {"java": ["."]}
    with pytest.raises(UsageError, match="a other module at the repository root has no usual source and test"):
        module_roots(tmp_path, config, ["other=."])
    # ./api and api/ are api; the same root twice is one
    assert module_roots(tmp_path, config, ["java=./api", "java=api/"]) == {"java": ["api"]}


# Beyond upstream's cases (fails closed): the finder's modules are held to a given root's form: none under .git,
# .harness or the directories sdlc init writes into, none with a path a given root could not name
def test_the_finders_modules_are_held_to_a_given_roots_form(tmp_path: Path) -> None:
    for folder in (".claude/tool", ".github/tool", ".harness/tool", "odd dir", "api"):
        put(tmp_path, f"{folder}/pom.xml", "<project/>\n")
    assert module_roots(tmp_path, {"stacks": ["java"]}, []) == {"java": ["api"]}


# --- greenfield-roots.test.ts: plan extend --replan ----------------------------------------------------------------


def test_replan_re_plans_the_guessed_outputs_in_place(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:342
    repo = frozen()
    extended_with_guesses(repo)
    before = plan(repo)
    ux = next(n for n in before["nodes"] if n["id"].endswith("-design-ux"))
    r = run(repo, *ROOTS, replan=True)
    after = plan(repo)
    assert [(n["id"], n["dependsOn"]) for n in after["nodes"]] == [(n["id"], n["dependsOn"]) for n in before["nodes"]]
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS
    assert node(repo, "tests-web")["outputs"] == ["web/"]
    assert node(repo, "build-java")["outputs"] == ["api/"]
    assert node(repo, "build-react")["outputs"] == ["web/"]
    # the nodes after them read the new outputs
    assert node(repo, "build-java")["inputs"] == [*JAVA_TESTS, "web/"]
    # verify follows the docs and still reads the build
    assert node(repo, "security")["inputs"] == ["api/", "web/", "docs/knowledge/"]
    # a complete node is never touched, nor any node outside phases 4-5 but for its inputs
    assert next(n for n in after["nodes"] if n["id"] == ux["id"]) == ux
    for i, n in enumerate(before["nodes"]):
        if n["phase"] not in ("4", "5"):
            assert {**after["nodes"][i], "inputs": []} == {**n, "inputs": []}, n["id"]
    keys = ["tests-backend", "tests-web", "build-java", "build-react"]
    assert [x["id"] for x in r.replanned] == [node(repo, k)["id"] for k in keys]
    assert re.fullmatch(
        r"chore\(harness\): re-plan N\d+-tests-backend, .* of CHG-0001 from the module directories",
        git(repo, "log", "-1", "--format=%s"),
    )
    assert check_plan(after, CATALOGUE) == []
    assert node(repo, "tests-backend")["id"] in plan_next(repo).nodes
    # nothing left to re-plan: refused, nothing written
    out = refused(repo, *ROOTS, replan=True)
    assert re.search(r"nothing to re-plan: the outputs of .* already follow the module directories", out)


def test_a_second_extend_says_how_to_re_plan_the_unclaimed_nodes(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:387
    repo = frozen()
    extended_with_guesses(repo)
    out = refused(repo, *ROOTS)
    assert re.search(r"CHG-0001 is already extended\. Its tests and build nodes \(N\d+-tests-backend", out)
    # the roots given are repeated
    assert out.endswith(
        "if their outputs do not match the frozen spec's module layout, extend with --replan --root java=api "
        "--root react=web"
    )
    assert not SPEC_ID.search(out)


def test_replan_refuses_once_a_tests_node_has_been_claimed(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:402
    repo = frozen()
    extended_with_guesses(repo)
    tests = node(repo, "tests-backend")["id"]
    claim(repo, tests, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    release(repo, tests, "r1", catalogue=CATALOGUE)
    out = refused(repo, *ROOTS, replan=True)
    assert f"{tests} was claimed on this branch" in out
    assert "keeps the outputs its work and reviews are judged against, so nothing was re-planned" in out
    assert not SPEC_ID.search(out)
    # and the second extend no longer offers --replan
    plain = refused(repo, *ROOTS)
    assert "CHG-0001 is already extended" in plain
    assert "--replan" not in plain


def test_replan_re_plans_only_the_nodes_whose_outputs_differ(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:427
    repo = frozen()
    extended_with_guesses(repo)
    run(repo, *ROOTS, replan=True)
    r = run(repo, "java=api", "react=client", replan=True)
    assert [x["id"] for x in r.replanned] == [node(repo, "tests-web")["id"], node(repo, "build-react")["id"]]
    assert node(repo, "build-java")["outputs"] == ["api/"]
    assert node(repo, "build-react")["outputs"] == ["client/"]
    assert node(repo, "build-java")["inputs"] == [*JAVA_TESTS, "client/"]


def test_replan_refuses_when_a_node_depending_on_a_re_planned_one_has_been_used(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:452
    repo = frozen()
    extended_with_guesses(repo)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"].endswith("-build-react"))["attempts"] = 1
    save(repo, p)
    commit(repo, "test: build-react ran (fixture)")
    assert re.search(r"N\d+-build-react has run \(1 attempt\)", refused(repo, *ROOTS, replan=True))


def test_the_second_extends_hint_repeats_the_root_given(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:469
    repo = frozen()
    extended_with_guesses(repo)
    assert "extend with --replan --root java=api --root react=<dir>" in refused(repo, "java=api")


def without_stacks(repo: Path) -> None:
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", re.sub(r"stacks: \[.*\]\n", "stacks: []\n", text))


def test_replan_never_rebuilds_into_a_plan_with_no_tests_or_build_node(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:477
    repo = frozen("java", "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web")
    run(repo, "java=api")
    without_stacks(repo)
    commit(repo, "chore: no stacks (fixture)")
    assert "would get no tests or build node" in refused(repo, replan=True)


def test_a_plan_extended_before_its_stacks_were_set_still_without_stacks(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:493
    repo = frozen("java", "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web")
    without_stacks(repo)
    p = plan(repo)
    p["nodes"] += later(repo, p)
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 with phases 6–8")  # noqa: RUF001 - upstream text
    out = refused(repo, replan=True)
    assert "would get no tests or build node" in out
    assert "the outputs of  " not in out


def test_a_plan_with_no_tests_or_build_node_has_nothing_to_re_plan(tmp_path: Path) -> None:
    # greenfield-roots.test.ts:508
    repo, _ = onboarded(tmp_path / "smoke", remote=True)
    plan_create(repo, PlanCreateOptions(title="S", requested_by="@dev", template="smoke"), catalogue=CATALOGUE)
    p = plan(repo)
    for x in p["nodes"]:
        x["status"] = "complete"
    p["specFreeze"] = FREEZE
    save(repo, p)
    commit(repo, "chore: freeze (fixture)")
    run(repo)
    assert "CHG-0001 has no tests or build nodes: nothing to re-plan" in refused(repo, replan=True)


def test_replan_on_a_plan_not_extended_yet_says_so_before_asking_for_roots(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:528
    repo = frozen()
    out = refused(repo, replan=True)
    assert "CHG-0001 is not extended yet, so there is nothing to re-plan" in out
    assert "--replan --root" not in out


def test_replan_refuses_on_a_plan_not_extended_yet_naming_extend(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:536
    repo = frozen()
    assert (
        "CHG-0001 is not extended yet, so there is nothing to re-plan: extend it with --root java=api --root react=web"
        in refused(repo, *ROOTS, replan=True)
    )


def test_replan_still_refuses_a_stack_with_no_root(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:545
    repo = frozen()
    extended_with_guesses(repo)
    assert "extend with --replan --root java=api --root react=<dir>" in refused(repo, "java=api", replan=True)


def test_stacks_changed_rebuilds_phases_3_to_8_while_none_is_used(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:553
    plugins = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web"
    repo = frozen("java", plugins)
    run(repo, "java=api")
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", text.replace("stacks: [java]", "stacks: [java, react]"))
    commit(repo, "chore: react too (fixture)")
    r = run(repo, *ROOTS, replan=True)
    assert r.replaced == [
        "N05-tests-backend", "N06-build-java", "N07-docs", "N08-security", "N09-validate", "N10-pr-review",
    ]  # fmt: skip
    first = frozen("java,react", plugins)
    run(first, *ROOTS)
    assert plan(repo)["nodes"][4:] == plan(first)["nodes"][4:]
    # used: a phase 6 node has run, the stacks changed back
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"].endswith("-security"))["attempts"] = 1
    save(repo, p)
    put(repo, ".harness/config.yaml", text)
    commit(repo, "chore: java only (fixture)")
    out = refused(repo, "java=api", replan=True)
    assert "tests and build nodes would change" in out
    assert "has run (1 attempt)" in out


def test_plan_md_after_a_re_plan_keeps_every_node_file_a_coder_wrote(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:595
    repo = frozen()
    extended_with_guesses(repo)
    plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o1")
    file = f"{SPEC}/plan/{node(repo, 'build-java')['id']}.md"
    written = read(repo, file) + "\nA coder's note.\n"
    put(repo, file, written)
    commit(repo, "docs: plan files (fixture)")
    run(repo, *ROOTS, replan=True)
    again = plan_md(repo, catalogue=CATALOGUE, agent="orchestrator", run_id="o1")
    assert read(repo, file) == written
    assert again.removed == []


# --- greenfield-roots.test.ts: a module with no build file yet -------------------------------------------------------

ALL = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web,sdlc-mobile"
TESTS_AT_ROOT = {
    "java": ["src/test/"], "kotlin": ["src/test/"], "dotnet": ["tests/"], "react": ["src/", "e2e/"],
    "react-native": ["src/"], "swift": ["Tests/"], "flutter": ["test/"],
}  # fmt: skip
CODE_AT_ROOT = {
    "java": "src/main/", "kotlin": "src/main/", "dotnet": "src/", "react": "src/", "react-native": "src/",
    "swift": "Sources/", "flutter": "lib/",
}  # fmt: skip
TESTS_IN_MODULE = {"java": "src/test/", "kotlin": "src/test/"}


def covered(outputs: list[str], path: str) -> bool:
    return any(o == path or (o.endswith("/") and path.startswith(o)) for o in outputs)


def test_every_stack_in_a_module_and_at_the_root_with_and_without_a_build(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:639
    repo = frozen("java", ALL)
    p = plan(repo)
    for stack, files in BUILD.items():
        for folder in ("mod", "."):
            for built in (False, True):
                label = f"{stack} at {folder}, {'with' if built else 'without'} a build"
                nodes = later(
                    repo, p, config=config_of(repo, stacks=[stack]), roots={stack: [folder]},
                    built=lambda _s, _r, b=built: b,
                )  # fmt: skip
                tests = next(n for n in nodes if n["phase"] == "4")
                build = next(n for n in nodes if n["phase"] == "5")
                code = CODE_AT_ROOT[stack]
                stubs = [] if code in TESTS_AT_ROOT[stack] else [code]
                inside = TESTS_IN_MODULE.get(stack)
                if folder == ".":
                    want = [*TESTS_AT_ROOT[stack], *([] if built else [*stubs, *files])]
                elif inside:
                    want = [f"mod/{inside}", *([] if built else [f"mod/{code}", *at("mod", files)])]
                else:
                    want = ["mod/"]
                assert tests["outputs"] == want, label
                assert build["outputs"] == ([code, *files] if folder == "." else ["mod/"]), label
                # the build node extends every build file the tests node may write, and depends on it
                first = code if folder == "." else f"mod/{code}"
                for f in [first, *(files if folder == "." else at("mod", files))]:
                    assert covered(build["outputs"], f), f"{label}: {f}"
                    if not built:
                        assert covered(tests["outputs"], f), f"{label}: {f}"
                assert tests["id"] in build["dependsOn"], label
                assert check_plan({**p, "nodes": [*p["nodes"], *nodes]}, CATALOGUE) == [], label


def test_asks_about_each_module_root_of_the_stack_on_its_own(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:690
    repo = frozen("java", ALL)
    asked: list[str] = []

    def built(stack: str, folder: str) -> bool:
        asked.append(f"{stack}={folder}")
        return folder == "api"

    nodes = later(repo, roots={"java": ["api", "billing"]}, built=built)
    assert asked == ["java=api", "java=billing"]
    assert next(n for n in nodes if n["phase"] == "4")["outputs"] == [
        "api/src/test/", "billing/src/test/", "billing/src/main/", *at("billing", BUILD["java"]),
    ]  # fmt: skip


def test_a_module_has_a_build_when_a_marker_is_a_file_at_its_root(tmp_path: Path) -> None:
    # greenfield-roots.test.ts:714
    d = tmp_path
    assert not has_build(d, "java", "api")  # not there yet
    (d / "api").mkdir()
    assert not has_build(d, "java", "api")
    put(d, "api/mvnw", "#!/bin/sh\n")  # a wrapper alone is no build
    put(d, "api/src/pom.xml", "<project/>\n")  # nor a build file below the root
    assert not has_build(d, "java", "api")
    put(d, "api/pom.xml", "<project/>\n")
    assert has_build(d, "java", "api")
    put(d, "gr/build.gradle.kts", "\n")
    assert has_build(d, "java", "gr")
    assert has_build(d, "kotlin", "gr")
    put(d, "svc/Directory.Build.props", "<Project/>\n")
    assert not has_build(d, "dotnet", "svc")
    put(d, "svc/Svc.csproj", "<Project/>\n")
    assert has_build(d, "dotnet", "svc")
    put(d, "sln/All.sln", "\n")
    assert has_build(d, "dotnet", "sln")
    put(d, "web/tsconfig.json", "{}\n")
    assert not has_build(d, "react", "web")
    put(d, "web/package.json", "{}\n")
    assert has_build(d, "react", "web")
    assert has_build(d, "react-native", "web")
    put(d, "ios/Package.swift", "\n")
    assert has_build(d, "swift", "ios")
    # an Xcode app (a project or workspace directory), a Gradle build known by its settings file
    put(d, "xc/App.xcodeproj/project.pbxproj", "\n")
    assert has_build(d, "swift", "xc")
    put(d, "xc2/App.xcodeproj", "not a project\n")
    assert not has_build(d, "swift", "xc2")
    put(d, "multi/settings.gradle.kts", "\n")
    assert has_build(d, "java", "multi")
    assert has_build(d, "kotlin", "multi")
    put(d, "app/pubspec.yaml", "name: app\n")
    assert has_build(d, "flutter", "app")
    # the repository root
    assert not has_build(d, "flutter", ".")
    put(d, "pubspec.yaml", "name: app\n")
    assert has_build(d, "flutter", ".")
    # a link or a directory by a marker's name is no build file (the module finder never follows links)
    (d / "linked").mkdir()
    (d / "linked/pom.xml").symlink_to(d / "api/pom.xml")
    assert not has_build(d, "java", "linked")
    (d / "odd/pom.xml").mkdir(parents=True)
    assert not has_build(d, "java", "odd")
    # a file where the module directory should be
    put(d, "afile", "x\n")
    assert not has_build(d, "java", "afile")


def test_a_module_whose_build_file_exists_keeps_the_test_directory_only(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:765
    repo = frozen()
    put(repo, "api/pom.xml", "<project/>\n")
    commit(repo, "chore: api build (fixture)")
    run(repo, *ROOTS)
    assert node(repo, "tests-backend")["outputs"] == ["api/src/test/"]
    assert node(repo, "build-java")["outputs"] == ["api/"]


def test_a_react_app_at_the_root_with_no_package_json_yet(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:776
    repo = frozen("react", "sdlc-core,sdlc-quality,sdlc-web")
    run(repo, "react=.")
    assert node(repo, "tests-web")["outputs"] == ["src/", "e2e/", *BUILD["react"]]
    assert node(repo, "build-react")["outputs"] == ["src/", *BUILD["react"]]
    assert check_plan(plan(repo), CATALOGUE) == []


def test_a_dotnet_solution_at_the_root_its_project_files_named_by_pattern(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:790
    repo = frozen("dotnet", "sdlc-core,sdlc-quality,sdlc-backend")
    run(repo, "dotnet=.")
    tests = node(repo, "tests-backend")
    assert tests["outputs"] == ["tests/", "src/", *BUILD["dotnet"]]
    assert node(repo, "build-dotnet")["outputs"] == ["src/", *BUILD["dotnet"]]
    claim(repo, tests["id"], run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    # the claim makes the output directories, and no directory named after a pattern
    assert (repo / "tests").exists()
    assert not (repo / "*.csproj").exists()
    assert not (repo / "tsconfig*.json").exists()


# --- greenfield-roots.test.ts: a re-plan after a tests node wrote its module's build file -------------------------


def test_a_re_plan_keeps_the_build_files_a_tests_node_wrote(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:807
    repo = frozen()
    run(repo, *ROOTS)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"].endswith("-design-ux")).update(status="complete", attempts=1)
    tests = next(n for n in p["nodes"] if n["id"].endswith("-tests-backend"))
    tests.update(status="complete", attempts=1)
    save(repo, p)
    put(repo, "api/pom.xml", "<project/>\n")
    put(repo, "api/src/main/java/Statements.java", "class Statements { int count() { return 0; } }\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"test(api): red with its build\n\nHarness-Node: {tests['id']}")
    assert "nothing to re-plan" in refused(repo, *ROOTS, replan=True)
    r = run(repo, "java=api", "react=client", replan=True)
    assert [x["id"] for x in r.replanned] == [node(repo, "tests-web")["id"], node(repo, "build-react")["id"]]
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS


# --- greenfield-roots.test.ts: a re-plan keeps only what the tests node would have with no build ------------------


def test_at_the_root_the_stubs_and_build_files_it_wrote_stay(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:850
    repo = frozen("java", "sdlc-core,sdlc-quality,sdlc-backend")
    run(repo, "java=.")
    p = plan(repo)
    tests = next(n for n in p["nodes"] if n["id"].endswith("-tests-backend"))
    assert tests["outputs"] == ["src/test/", "src/main/", *BUILD["java"]]
    tests.update(status="complete", attempts=1)
    save(repo, p)
    put(repo, "pom.xml", "<project/>\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"test: red with its build\n\nHarness-Node: {tests['id']}")
    assert "nothing to re-plan" in refused(repo, "java=.", replan=True)
    assert node(repo, "tests-backend")["outputs"] == tests["outputs"]


def test_a_module_dropped_from_the_roots_is_re_planned(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:867
    repo = frozen("react-native", "sdlc-core,sdlc-quality,sdlc-mobile")
    run(repo, "react-native=.", "react-native=app2")
    assert node(repo, "tests-mobile")["outputs"] == ["src/", *BUILD["react-native"], "app2/"]
    r = run(repo, "react-native=app2", replan=True)
    assert [x["id"] for x in r.replanned] == [node(repo, "tests-mobile")["id"], node(repo, "build-react-native")["id"]]
    assert node(repo, "tests-mobile")["outputs"] == ["app2/"]


# --- greenfield-roots.test.ts: a tests node claimed with the outputs of an older plan extend ----------------------


def older(frozen: Callable[..., Path]) -> tuple[Path, str]:
    """The plan as an older extend wrote it: the tests node with its test directory only (no build files)."""
    repo = frozen()
    run(repo, *ROOTS)
    p = plan(repo)
    tests = next(n for n in p["nodes"] if n["id"].endswith("-tests-backend"))
    tests["outputs"] = ["api/src/test/"]
    next(n for n in p["nodes"] if n["id"].endswith("-design-ux")).update(status="complete", attempts=1)
    by_id = {n["id"]: n for n in p["nodes"]}
    for n in p["nodes"]:
        if tests["id"] in n["dependsOn"]:
            n["inputs"] = list(dict.fromkeys(o for d in n["dependsOn"] for o in by_id[d]["outputs"]))
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 with phases 3–8 (older outputs)")  # noqa: RUF001 - upstream text
    return repo, tests["id"]


def test_while_it_runs_re_plan_refuses_with_the_release(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:925
    repo, tests = older(frozen)
    claim(repo, tests, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    out = refused(repo, *ROOTS, replan=True)
    assert (
        f"{tests} is running under r1: give it back first (release {tests} from r1), then re-plan and claim it "
        "again; nothing was re-planned"
    ) in out
    assert not SPEC_ID.search(out)


def test_the_documented_recovery(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:942
    repo, tests = older(frozen)
    claim(repo, tests, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    # the tester's commits on its worktree branch, not merged yet (its agent has stopped)
    change = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    git(repo, "checkout", "-q", "-b", "worktree-agent-a1")
    put(repo, "api/src/test/java/StatementsTest.java", "class StatementsTest {}\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"test(api): statements\n\nHarness-Node: {tests}")
    git(repo, "checkout", "-q", change)
    # 1. re-plan while it runs: refused, with the release and its run id
    assert f"(release {tests} from r1), then re-plan and claim it again" in refused(repo, *ROOTS, replan=True)
    # 2. release
    release(repo, tests, "r1", catalogue=CATALOGUE)
    # 3. re-plan: its outputs grow in place
    r = run(repo, *ROOTS, replan=True)
    assert r.replanned == [{"id": tests, "outputs": JAVA_TESTS}]
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS
    assert node(repo, "build-java")["inputs"] == [*JAVA_TESTS, "web/"]
    assert check_plan(plan(repo), CATALOGUE) == []
    # 4. merge the tester's branch (never cherry-pick)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge worktree-agent-a1", "worktree-agent-a1")
    # 5. claim it again
    assert tests in plan_next(repo).nodes
    claim(repo, tests, run_id="r2", executor="claude-code", catalogue=CATALOGUE)
    assert node(repo, "tests-backend")["claim"]["runId"] == "r2"
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS


def test_while_it_runs_after_a_failed_attempt_refused_for_that(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:978
    repo, tests = older(frozen)
    claim(repo, tests, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == tests)["attempts"] = 1
    save(repo, p)
    commit(repo, "test: a failed attempt (fixture)")
    out = refused(repo, *ROOTS, replan=True)
    assert f"{tests} has run (1 attempt)" in out
    assert not re.search(r"give it back first|from r1", out)


def test_a_build_node_given_back_keeps_the_rule_for_claimed_nodes(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:993
    repo = frozen("java", "sdlc-core,sdlc-quality,sdlc-backend")
    run(repo, "java=.")
    p = plan(repo)
    build = next(n for n in p["nodes"] if n["id"].endswith("-build-java"))
    build["outputs"] = ["src/main/"]  # as an older extend wrote it
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 (older outputs)")
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): claim {build['id']} (r1)")
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): release {build['id']} (r1)")
    assert f"{build['id']} was claimed on this branch" in refused(repo, "java=.", replan=True)


@pytest.mark.parametrize("used", ["verdict", "attempt", "narrower"])
def test_released_refused_once_it_has_a_verdict_has_run_or_would_lose_an_output(
    frozen: Callable[..., Path], used: str
) -> None:
    # greenfield-roots.test.ts:1010
    repo, tests = older(frozen)
    claim(repo, tests, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    release(repo, tests, "r1", catalogue=CATALOGUE)
    p = plan(repo)
    t = next(n for n in p["nodes"] if n["id"] == tests)
    if used == "verdict":
        put(repo, f".harness/changes/CHG-0001/verdicts/history/{tests}.tests-red-first.attempt-1.json", "{}\n")
    if used == "attempt":
        t["attempts"] = 1
    if used == "narrower":
        t["outputs"] = ["api/src/test/", "api/README.md"]
    save(repo, p)
    commit(repo, f"test: {used} (fixture)")
    out = refused(repo, *ROOTS, replan=True)
    why = {"verdict": "has a verdict", "attempt": "has run (1 attempt)", "narrower": "was claimed on this branch"}
    assert f"{tests} {why[used]}" in out
    assert "nothing was re-planned" in out


# --- greenfield-roots.test.ts: the recovery with Claude Code's agent worktrees inside the repository ---------------


def shape(frozen: Callable[..., Path]) -> tuple[Path, str, str]:
    """N07-tests-backend claimed with an older extend's outputs; N08-tests-web running with one attempt and a verdict,
    web/package.json on the branch; N07's tester's commits on its worktree branch; an agent worktree of the change
    branch at .claude/worktrees/agent-web/ (git-ignored, as init writes it)."""
    repo = frozen()
    put(repo, ".gitignore", ".claude/worktrees/\n")
    commit(repo, "chore: ignore agent worktrees (fixture)")
    run(repo, *ROOTS)
    n07, n08 = node(repo, "tests-backend")["id"], node(repo, "tests-web")["id"]
    p = plan(repo)
    by_id = {n["id"]: n for n in p["nodes"]}
    by_id[n07]["outputs"] = ["api/src/test/"]
    next(n for n in p["nodes"] if n["id"].endswith("-design-ux")).update(status="complete", attempts=1)
    for n in p["nodes"]:
        if n07 in n["dependsOn"]:
            n["inputs"] = list(dict.fromkeys(o for d in n["dependsOn"] for o in by_id[d]["outputs"]))
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 with phases 3–8 (older outputs)")  # noqa: RUF001 - upstream text
    claim(repo, n08, run_id="r-web", executor="claude-code", catalogue=CATALOGUE)
    q = plan(repo)
    next(n for n in q["nodes"] if n["id"] == n08)["attempts"] = 1
    save(repo, q)
    put(repo, f".harness/changes/CHG-0001/verdicts/{n08}.tests-red-first.json", "{}\n")
    put(repo, "web/package.json", json.dumps({"devDependencies": {"react": "18.3.1"}}) + "\n")
    put(repo, "web/tests/app.test.ts", "test.todo('app');\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"test(web): red with its build\n\nHarness-Node: {n08}")
    claim(repo, n07, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    change = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    git(repo, "checkout", "-q", "-b", "worktree-agent-api")
    put(repo, "api/src/test/java/StatementsTest.java", "class StatementsTest {}\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"test(api): statements\n\nHarness-Node: {n07}")
    git(repo, "checkout", "-q", change)
    git(repo, "worktree", "add", "-q", "-b", "worktree-agent-web", str(repo / ".claude/worktrees/agent-web"))
    assert (repo / ".claude/worktrees/agent-web/web/package.json").exists()
    assert git(repo, "status", "--porcelain") == ""
    return repo, n07, n08


def test_the_recovery_with_agent_worktrees_re_plans_n07_only(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:1115
    repo, n07, n08 = shape(frozen)
    n08_before = node(repo, "tests-web")
    verdict = repo / f".harness/changes/CHG-0001/verdicts/{n08}.tests-red-first.json"
    # 1. re-plan while N07 runs: refused with the release
    assert f"{n07} is running under r1: give it back first (release {n07} from r1)" in refused(
        repo, "java=api", replan=True
    )
    # 2. release
    release(repo, n07, "r1", catalogue=CATALOGUE)
    # 3. re-plan: N07 only, its build files and code directory added; N08 kept; N09 and N10 take their inputs again
    r = run(repo, "java=api", replan=True)
    assert r.replanned == [{"id": n07, "outputs": JAVA_TESTS}]
    assert node(repo, "tests-web") == n08_before
    assert verdict.exists()
    assert node(repo, "build-java")["inputs"] == [*JAVA_TESTS, "web/"]
    assert node(repo, "build-react")["inputs"] == [*JAVA_TESTS, "web/"]
    assert node(repo, "build-java")["outputs"] == ["api/"]
    assert node(repo, "build-react")["outputs"] == ["web/"]
    assert check_plan(plan(repo), CATALOGUE) == []
    # 4. merge the tester's branch (never cherry-pick)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge worktree-agent-api", "worktree-agent-api")
    # 5. claim it again
    claim(repo, n07, run_id="r2", executor="claude-code", catalogue=CATALOGUE)
    assert node(repo, "tests-backend")["claim"]["runId"] == "r2"
    assert node(repo, "tests-backend")["outputs"] == JAVA_TESTS
    assert node(repo, "tests-web") == n08_before


def test_a_used_tests_node_that_would_gain_a_path_is_still_refused(frozen: Callable[..., Path]) -> None:
    # greenfield-roots.test.ts:1150
    repo, n07, _ = shape(frozen)
    release(repo, n07, "r1", catalogue=CATALOGUE)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == n07)["attempts"] = 1
    save(repo, p)
    commit(repo, "test: a failed attempt (fixture)")
    out = refused(repo, "java=api", replan=True)
    assert f"{n07} has run (1 attempt)" in out
    assert "nothing was re-planned" in out


# --- greenfield-stacks.test.ts: plan extend with no stacks (single-team) -------------------------------------------

STACKS_PLUGINS = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web"  # testharness2's: no sdlc-design
BRANCH = "feature/CHG-0001-statements"
SDD_NO_IMAGE = "# SDD\n\ndelivery: none (a test fixture that ships no image)\n"


def no_stacks(frozen: Callable[..., Path], stacks: str = "") -> Path:
    """Upstream's `change` then `freeze`: init with testharness2's plugins and no stacks, planned and frozen."""
    return frozen(stacks, STACKS_PLUGINS, SDD_NO_IMAGE, roster=bool(stacks))


def extended_without_stacks(repo: Path) -> None:
    """CHG-0001 as the earlier extend left it: the later nodes for `stacks: []` (phases 6-8 only), committed."""
    config = load_config(repo)
    assert config["stacks"] == []
    p = plan(repo)
    owners = GateOwners(product_owners=("@po",), tech_leads=("@po", "@tl"))
    p["nodes"] += later_nodes(p, config, owners, catalogue=CATALOGUE)
    save(repo, p)
    commit(repo, "chore(harness): extend CHG-0001 with phases 6–8")  # noqa: RUF001 - upstream text


def set_stacks_on_develop(repo: Path, stacks: str = "java,react") -> None:
    """A person sets the stacks on develop, merges it, and merges develop into the change branch."""
    git(repo, "switch", "-q", "develop")
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", text.replace("stacks: []\n", f"stacks: [{stacks.replace(',', ', ')}]\n"))
    add_developers(repo)
    commit(repo, "chore: set the stacks")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", BRANCH)
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", "develop")


def ids(repo: Path) -> list[tuple[str, str, str]]:
    return [(n["id"], n["phase"], n["agent"]) for n in plan(repo)["nodes"][4:]]


def test_refuses_when_the_stacks_give_no_tests_or_build_node(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:116
    repo = no_stacks(frozen)
    out = refused(repo)
    assert "CHG-0001 would get no tests or build node" in out
    assert ".harness/config.yaml has no stacks" in out
    assert "sdlc init --stacks java,react" in out
    assert "platform.yaml" in out
    # develop is protected: the stacks go through a branch and a reviewed PR, with the coders in the squad's roster
    assert "On a branch from develop, run sdlc init --stacks" in out
    assert "add the stacks' coders to squad default's roster (roster.developer in .harness/squads/default.yaml)" in out
    assert "merge it into develop through a reviewed PR, merge develop into feature/CHG-0001-statements" in out
    assert "then extend again" in out
    assert not SPEC_ID.search(out)


def test_refuses_a_stack_whose_tester_and_coder_are_not_enabled(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:142
    repo = frozen("java", "sdlc-core", SDD_NO_IMAGE, roster=False)
    out = refused(repo)
    assert "would get no tests or build node" in out
    assert "enable the stack's plugin" in out


def test_a_smoke_plan_extends_with_no_stacks_as_before(tmp_path: Path) -> None:
    # greenfield-stacks.test.ts:158
    repo, _ = onboarded(tmp_path / "smoke", remote=True)
    plan_create(repo, PlanCreateOptions(title="Statements", requested_by="@dev", template="smoke"), catalogue=CATALOGUE)
    p = plan(repo)
    for x in p["nodes"]:
        x["status"] = "complete"
    p["specFreeze"] = FREEZE
    save(repo, p)
    put(repo, f"{SPEC}/sdd.md", SDD_NO_IMAGE)
    commit(repo, "chore: freeze (fixture)")
    run(repo)
    # and a second extend still refuses: the template has no phase 3-5 to add
    assert "already extended" in refused(repo)


# --- greenfield-stacks.test.ts: plan extend adds phases 3-5 to a plan extended without them ------------------------


def test_rebuilds_the_untouched_phase_6_to_8_nodes_as_a_first_extend(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:186
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    # phase 8 before verify in every plan
    assert ids(repo) == [
        ("N05-docs", "8", "okf-documenter"),
        ("N06-security", "6", "security-reviewer"),
        ("N07-validate", "6", "validator"),
        ("N08-pr-review", "6", "critic"),
    ]
    record = read(repo, FREEZE)
    # still no stacks: the same refusal, nothing written
    assert "would get no tests or build node" in refused(repo)
    set_stacks_on_develop(repo)
    r = run(repo, *ROOTS)
    assert r.replaced == ["N05-docs", "N06-security", "N07-validate", "N08-pr-review"]
    p = plan(repo)
    assert check_plan(p, CATALOGUE) == []
    assert ids(repo) == [
        ("N05-tests-backend", "4", "backend-qa"),
        ("N06-tests-web", "4", "web-qa"),
        ("N07-build-java", "5", "java-engineer"),
        ("N08-build-react", "5", "react-engineer"),
        ("N09-docs", "8", "okf-documenter"),
        ("N10-security", "6", "security-reviewer"),
        ("N11-validate", "6", "validator"),
        ("N12-pr-review", "6", "critic"),
    ]
    by_id = {n["id"]: n for n in p["nodes"]}
    assert by_id["N07-build-java"]["dependsOn"] == ["N05-tests-backend", "N06-tests-web"]
    assert by_id["N09-docs"]["dependsOn"] == ["N07-build-java", "N08-build-react"]
    assert by_id["N10-security"]["dependsOn"] == ["N09-docs"]
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): extend CHG-0001 with phases 4–8"  # noqa: RUF001 - upstream text
    # the freeze stays as it was
    assert read(repo, FREEZE) == record
    assert p["specFreeze"] == FREEZE
    assert all(n["status"] == "complete" for n in p["nodes"][:4])
    # the same nodes a first extend gives with the stacks set from the start
    first = no_stacks(frozen, "java,react")
    run(first, *ROOTS)
    assert p["nodes"][4:] == plan(first)["nodes"][4:]
    # once the phases are there, extend refuses again
    assert "already extended" in refused(repo)


def running(repo: Path) -> None:
    p = plan(repo)
    p["nodes"][4].update(
        status="running", claim={"runId": "r", "executor": "claude-code", "leaseUntil": "2099-01-01T00:00:00Z"}
    )
    save(repo, p)
    commit(repo, "test: running (fixture)")


def attempted(repo: Path) -> None:
    p = plan(repo)
    p["nodes"][5]["attempts"] = 1
    save(repo, p)
    commit(repo, "test: attempt (fixture)")


def held(repo: Path) -> None:
    # a hold the plan still shows on a pending node (a blocked one is refused for its status)
    p = plan(repo)
    p["nodes"][6].update(status="pending", blockedReason="overlap")
    save(repo, p)
    commit(repo, "test: held (fixture)")


def verdict(repo: Path) -> None:
    put(repo, ".harness/changes/CHG-0001/verdicts/N08-pr-review.critic-verdict.json", "{}\n")
    commit(repo, "test: verdict (fixture)")


def archived(repo: Path) -> None:
    put(repo, ".harness/changes/CHG-0001/verdicts/history/N06-security.security.attempt-1.json", "{}\n")
    commit(repo, "test: archived verdict (fixture)")


def released(repo: Path) -> None:
    claim(repo, "N05-docs", run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    release(repo, "N05-docs", "r1", catalogue=CATALOGUE)
    assert plan(repo)["nodes"][4]["status"] == "pending"


def named(repo: Path) -> None:
    put(repo, "docs/knowledge/x.md", "x\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "docs: x\n\nHarness-Node: N08-pr-review")


@pytest.mark.parametrize(
    ("touch", "why"),
    [
        (running, "N05-docs is running"),
        (attempted, "N06-security has run (1 attempt)"),
        (held, "N07-validate was held (overlap)"),
        (verdict, "N08-pr-review has a verdict"),
        (archived, "N06-security has a verdict"),
        (released, "N05-docs was claimed on this branch"),
        (named, "N08-pr-review was claimed on this branch"),
    ],
)
def test_refuses_when_a_phase_6_to_8_node_was_used(
    frozen: Callable[..., Path], touch: Callable[[Path], None], why: str
) -> None:
    # greenfield-stacks.test.ts:327 (the seven `touched` cases)
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    touch(repo)
    set_stacks_on_develop(repo)
    out = refused(repo)
    assert "already extended" in out
    assert why in out
    assert "only while no phase 6–8 node has been claimed" in out  # noqa: RUF001 - upstream text
    assert not SPEC_ID.search(out)


def test_reads_the_changes_commits_with_gits_own_config_left_out(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:345
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    # a claim (released since) whose commit carries a signature header, and a config that prints the signature's check
    # before the commit in a log: parsed as git prints it, the claim's entry would no longer start with its sha
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    parent = git(repo, "rev-parse", "HEAD")
    raw = (
        f"tree {tree}\nparent {parent}\nauthor T <t@e> 1700000000 +0000\ncommitter T <t@e> 1700000000 +0000\n"
        "gpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\n\n"
        "chore(harness): claim N05-docs (r1)\n"
    )
    (repo / ".git/raw-commit").write_text(raw)
    signed = git(repo, "hash-object", "-t", "commit", "-w", ".git/raw-commit")
    git(repo, "update-ref", f"refs/heads/{BRANCH}", signed)
    fake = repo / ".git/fake-gpg.sh"
    fake.write_text('#!/bin/sh\necho "[GNUPG:] GOODSIG 0 test"\necho "Good signature from test" >&2\nexit 0\n')
    fake.chmod(0o700)
    git(repo, "config", "gpg.program", str(fake))
    git(repo, "config", "log.showSignature", "true")
    assert git(repo, "log", "-z", "--format=%H%n%B", "-1").startswith("Good signature from test")
    set_stacks_on_develop(repo)
    assert "N05-docs was claimed on this branch" in refused(repo)


def test_refuses_when_it_cannot_tell_this_changes_commits_from_the_bases(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:377
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    set_stacks_on_develop(repo)
    git(repo, "update-ref", "-d", "refs/remotes/origin/develop")
    git(repo, "branch", "-q", "-D", "develop")
    out = refused(repo)
    assert "cannot read develop, the base branch, to tell this change's commits from others: fetch it" in out
    assert not SPEC_ID.search(out)


def test_refuses_a_base_branch_that_is_the_changes_own_branch(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:394
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    set_stacks_on_develop(repo)
    p = plan(repo)
    p["baseBranch"] = BRANCH
    save(repo, p)
    commit(repo, "test: base is the branch (fixture)")
    assert "cannot read <base branch>, the base branch" in refused(repo)


def test_a_claim_of_the_same_node_id_in_another_change_is_not_this_changes(frozen: Callable[..., Path]) -> None:
    # greenfield-stacks.test.ts:408
    repo = no_stacks(frozen)
    extended_without_stacks(repo)
    # develop carries another change's commits naming N05-docs
    git(repo, "switch", "-q", "develop")
    put(repo, "notes.md", "x\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore(harness): claim N05-docs (other-run)\n\nHarness-Node: N05-docs")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", BRANCH)
    set_stacks_on_develop(repo)
    run(repo, *ROOTS)


# --- root-files.test.ts: the root: line of the frozen sdd.md ---------------------------------------------------------

SDD_PATH = "docs/specs/CHG-0001/sdd.md"
FORM = (
    "the root: line is one line of the module layout, at the start of a line and outside code blocks: root: then plain "
    "file names separated by a comma and a space (for example root: .env.example, README.md, .gitignore); nothing was "
    "written"
)
LAYOUT = "## Module layout\n\njava: api/ (api/pom.xml)\nreact: web/ (web/package.json)\n"


def root_refusal(text: str) -> str:
    with pytest.raises(RefusedError) as e:
        root_files(text, SDD_PATH)
    return str(e.value)


def test_reads_the_one_exact_root_line() -> None:
    # root-files.test.ts:60
    assert root_files(f"# SDD\n\n{LAYOUT}root: .env.example, README.md, .gitignore\n", SDD_PATH) == [
        ".env.example", "README.md", ".gitignore",
    ]  # fmt: skip
    # Windows line endings and trailing spaces (a Markdown line break) are not part of a name
    assert root_files(f"{LAYOUT}root: .env.example, README.md  \r\n", SDD_PATH) == [".env.example", "README.md"]


def test_no_root_line_no_files() -> None:
    # root-files.test.ts:71
    assert root_files(f"# SDD\n\n{LAYOUT}", SDD_PATH) == []
    assert root_files("", SDD_PATH) == []
    # a word that merely starts like it in prose is not the line
    assert root_files("The rooted tree: unchanged.\nroots: none\n", SDD_PATH) == []


def test_a_fenced_block_closes() -> None:
    # root-files.test.ts:78
    assert root_files("```yaml\nkey: value\n```\n~~~~\nnothing\n~~~~\nroot: LICENSE\n", SDD_PATH) == ["LICENSE"]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("root: README.md\n\nroot: .env.example\n", "more than one root: line (lines 1, 3)"),
        ("`root: README.md`\n", "line 1 writes root: in backticks"),
        ("Root files go on the `root:` line.\n", "line 1 writes root: in backticks"),
        ("- root: README.md\n", "line 1 writes root: in a list item"),
        ("1. root: README.md\n", "line 1 writes root: in a list item"),
        ("> root: README.md\n", "line 1 writes root: in a quote"),
        ("```\nroot: README.md\n```\n", "line 2 writes root: inside a fenced code block"),
        ("~~~md\nroot: README.md\n~~~\n", "line 2 writes root: inside a fenced code block"),
        ("```\ncode\nroot: README.md\n", "line 3 writes root: inside a fenced code block"),
        ("    root: README.md\n", "line 1 is not the exact form"),
        ("Root: README.md\n", "line 1 is not the exact form"),
        ("root:README.md\n", "line 1 is not the exact form"),
        ("**root:** README.md\n", "line 1 is not the exact form"),
    ],
)
def test_refuses_a_mis_written_root_line_with_the_expected_form(text: str, why: str) -> None:
    # root-files.test.ts:119 (the thirteen `forms`)
    r = root_refusal(text)
    assert why in r
    assert FORM in r
    assert SDD_PATH in r
    assert not SPEC_ID.search(r)


@pytest.mark.parametrize(
    ("names", "why"),
    [
        ("", "the root: line lists no file"),
        ("README.md, , LICENSE", "an empty name"),
        ("README.md, ", "an empty name"),
        ("docs/README.md", '"docs/README.md" is not a file at the repository root (no / or \\)'),
        ("a\\b", '"a\\\\b" is not a file at the repository root'),
        (".", '"." is not a file name'),
        ("..", '".." is not a file name'),
        (".harness", '".harness" is the harness\'s own directory'),
        (".HARNESS", '".HARNESS" is the harness\'s own directory'),
        (".git", '".git" is git\'s own directory'),
        (".Git", '".Git" is git\'s own directory'),
        ("CLAUDE.md", '"CLAUDE.md" is sdlc init\'s own file'),
        ("claude.md", '"claude.md" is sdlc init\'s own file'),
        ("AGENTS.md", '"AGENTS.md" is sdlc init\'s own file'),
        (".mcp.json", '".mcp.json" is sdlc init\'s own file'),
        ("my notes.md", '"my notes.md" is not a plain file name'),
        ("`README.md`", '"`README.md`" is not a plain file name'),
        ("README.md,LICENSE", '"README.md,LICENSE" is not a plain file name'),
        ("*.md", '"*.md" is not a plain file name'),
        ("README.md, README.md", '"README.md" is listed twice'),
    ],
)
def test_refuses_a_root_line_name(names: str, why: str) -> None:
    # root-files.test.ts:150 (the twenty `names`); "harness init's own file" is "sdlc init's own file" here
    r = root_refusal(f"root: {names}\n")
    assert why in r
    assert FORM in r
    assert not SPEC_ID.search(r)


def test_names_every_problem_at_once() -> None:
    # root-files.test.ts:157
    assert re.search(r"CLAUDE\.md.*a/b.*\.harness", root_refusal("root: CLAUDE.md, a/b, .harness\n"))


def test_the_line_reader_takes_its_key() -> None:
    # root-files.test.ts:162
    assert layout_line("delivery: api/\nroot: README.md\n", "delivery", SDD_PATH) == "api/"
    assert layout_line("root: README.md\n", "delivery", SDD_PATH) is None
    with pytest.raises(RefusedError, match="line 1 writes delivery: in a list item"):
        layout_line("- delivery: api/\n", "delivery", SDD_PATH)


def fastest(f: Callable[[], object], n: int = 3) -> float:
    best = float("inf")
    for _ in range(n):
        t = time.perf_counter()
        f()
        best = min(best, time.perf_counter() - t)
    return best


def quietly(text: str) -> None:
    try:
        root_files(text, SDD_PATH)
    except RefusedError:
        pass  # refused, as expected


def test_reads_the_file_in_linear_time() -> None:
    # root-files.test.ts:170 (adversarial growth check: fastest of three, 8x the input, under 32x the time)
    chunk = f"{'> - ' * 50}x\n{'`' * 200}\n{'1. ' * 60}rooty\n"
    a = fastest(lambda: root_files(chunk * 500, SDD_PATH))
    b = fastest(lambda: root_files(chunk * 4000, SDD_PATH))
    assert b < max(a, 0.001) * 32
    # one long line of markers is linear too
    c = fastest(lambda: quietly(f"{'> ' * 20_000}root: x\n"))
    d = fastest(lambda: quietly(f"{'> ' * 160_000}root: x\n"))
    assert d < max(c, 0.001) * 32


# --- root-files.test.ts: later_nodes with the root files (pure: no repository) --------------------------------------

ROOT_OWNERS = GateOwners(product_owners=("@po",), tech_leads=("@tl",), smes=("@sme",))
ROOT_PLUGINS = ["sdlc-core", "sdlc-quality", "sdlc-backend", "sdlc-web", "sdlc-docs", "sdlc-design"]


def frozen_plan(template: str | None = None) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "mode": "greenfield",
        **({"template": template} if template else {}),
        "profile": "lite",
        "specFreeze": FREEZE,
        "intent": None,
        "branch": "feature/CHG-0001-x",
        "baseBranch": "develop",
        "nodes": front_nodes("CHG-0001", "greenfield", template, ROOT_OWNERS, CATALOGUE),
    }


def key_of(node_id: str) -> str:
    return re.sub(r"^N\d+-", "", node_id)


def with_root(
    files: list[str],
    *,
    plugins: list[str] | None = None,
    template: str | None = None,
    roots: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    config = {"version": 1, "profile": "lite", "plugins": plugins or ROOT_PLUGINS, "stacks": ["java", "react"]}
    return later_nodes(
        frozen_plan(template), config, ROOT_OWNERS, catalogue=CATALOGUE,
        roots=roots or {"java": ["api"], "react": ["web"]}, built=lambda _s, _r: True, root_files=files,
    )  # fmt: skip


def thrown(f: Callable[[], object]) -> str:
    with pytest.raises((RefusedError, UsageError)) as e:
        f()
    return str(e.value)


def test_the_docs_node_owns_the_root_files_and_verify_reads_them() -> None:
    # root-files.test.ts:252
    nodes = with_root([".env.example", "README.md"])
    docs = next(n for n in nodes if key_of(n["id"]) == "docs")
    assert docs["agent"] == "okf-documenter"
    assert docs["phase"] == "8"
    assert docs["outputs"] == ["docs/knowledge/", ".env.example", "README.md"]
    assert docs["description"] == (
        "Fold the change into the OKF bundle, and write the files at the repository root the frozen spec's module "
        "layout lists on its root: line (.env.example, README.md)."
    )
    for k in ("security", "validate", "pr-review"):
        inputs = next(n for n in nodes if key_of(n["id"]) == k)["inputs"]
        assert ".env.example" in inputs and "README.md" in inputs
    # no other node owns them
    for n in nodes:
        if key_of(n["id"]) != "docs":
            assert [o for o in n["outputs"] if o in (".env.example", "README.md")] == []


def test_no_root_files_the_docs_node_is_as_before() -> None:
    # root-files.test.ts:270
    docs = next(n for n in with_root([]) if key_of(n["id"]) == "docs")
    assert docs["outputs"] == ["docs/knowledge/"]
    assert docs["description"] == "Fold the change into the OKF bundle."


def test_refuses_a_name_a_tests_or_build_node_owns_at_the_root() -> None:
    # root-files.test.ts:276
    roots = {"java": ["api"], "react": ["."]}
    for name in ("package.json", "tsconfig.app.json", "Package.JSON", "index.html"):
        r = thrown(partial(with_root, [name], roots=roots))
        assert re.search(rf"CHG-0001's root: line lists {re.escape(name)}, which N\d+-(tests-web|build-react) owns", r)
        assert "nothing was written" in r
        assert not SPEC_ID.search(r)
    # a directory a node owns at the root (src/) is not a file the line may name either
    assert re.search(r"lists src, which N\d+-\S+ owns", thrown(lambda: with_root(["src"], roots=roots)))
    # a module in its own directory owns nothing at the root
    assert "package.json" in next(n for n in with_root(["package.json"]) if key_of(n["id"]) == "docs")["outputs"]


def test_refuses_naming_the_files_and_the_cause_a_plan_with_no_docs_node() -> None:
    # root-files.test.ts:296
    off = thrown(
        lambda: with_root([".env.example", "README.md"], plugins=[p for p in ROOT_PLUGINS if p != "sdlc-docs"])
    )
    assert (
        "CHG-0001's frozen spec lists .env.example and README.md at the repository root on its root: line, and this "
        "plan has no docs node to own them: the sdlc-docs plugin is not enabled"
    ) in off
    assert "nothing was written" in off
    assert not SPEC_ID.search(off)
    smoke = thrown(lambda: with_root([".env.example"], template="smoke"))
    assert (
        "lists .env.example at the repository root on its root: line, and this plan has no docs node to own them: "
        "the smoke template has no docs phase"
    ) in smoke
    assert "re-freeze the spec without the root: line" in smoke
    # without the line, a plan with no docs node is as before
    assert not any(key_of(n["id"]) == "docs" for n in with_root([], template="smoke"))


# --- root-files.test.ts: plan extend reads the root: line (testharness2's N12 case) --------------------------------

WITH_ROOT = f"# SDD\n\n{LAYOUT}root: .env.example, README.md\n"
NO_IMAGE = "delivery: none (a test fixture that ships no image)\n"


def rooted(frozen: Callable[..., Path], sdd: str, plugins: str = PLUGINS) -> Path:
    """Upstream root-files' `frozen`: the change ships no image (the delivery: line after the given text)."""
    return frozen(sdd=f"{sdd}{NO_IMAGE}", plugins=plugins)


def test_extend_gives_the_root_files_to_the_docs_node(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:360 (its plan complete half, outputProblems, is plan complete's)
    repo = rooted(frozen, WITH_ROOT)
    run(repo, *ROOTS)
    assert node(repo, "docs")["outputs"] == ["docs/knowledge/", ".env.example", "README.md"]
    inputs = node(repo, "validate")["inputs"]
    assert ".env.example" in inputs and "README.md" in inputs
    assert check_plan(plan(repo), CATALOGUE) == []


def test_the_docs_nodes_outputs_take_in_its_root_files_as_git_reads_outputs(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:668: a file not listed stays outside
    repo = rooted(frozen, WITH_ROOT)
    run(repo, *ROOTS)
    docs = node(repo, "docs")
    put(repo, ".env.example", "API_PORT=8080\n")
    put(repo, "README.md", "# Statements\n")
    put(repo, "LICENSE", "MIT\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "docs: root files", "-m", f"Harness-Node: {docs['id']}")
    specs = output_pathspecs(docs["outputs"])
    tree = ["diff-tree", "--no-commit-id", "--name-only", "-r", "--no-renames", "HEAD", "--", *specs]
    assert sorted(run_git(repo, tree, env=PATHSPEC_ENV).split("\n")) == [".env.example", "README.md"]


def test_no_root_line_no_change(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:389
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}")
    run(repo, *ROOTS)
    assert node(repo, "docs")["outputs"] == ["docs/knowledge/"]
    assert node(repo, "docs")["description"] == "Fold the change into the OKF bundle."


def test_reads_the_committed_frozen_file_never_an_uncommitted_edit(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:397
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}")
    put(repo, SDD_PATH, WITH_ROOT)
    run(repo, *ROOTS)
    assert node(repo, "docs")["outputs"] == ["docs/knowledge/"]


def test_extend_refuses_a_mis_written_root_line(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:405
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}- root: .env.example\n")
    out = refused(repo, *ROOTS)
    assert "docs/specs/CHG-0001/sdd.md: line 7 writes root: in a list item" in out
    assert FORM in out


def test_extend_refuses_a_plan_with_no_docs_node_naming_the_files(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:417
    repo = rooted(frozen, WITH_ROOT, "sdlc-core,sdlc-quality,sdlc-backend,sdlc-web,sdlc-design")
    assert (
        "lists .env.example and README.md at the repository root on its root: line, and this plan has no docs node "
        "to own them: the sdlc-docs plugin is not enabled"
    ) in refused(repo, *ROOTS)


def test_replan_after_a_re_freeze_adds_the_root_line(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:428
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}")
    run(repo, *ROOTS)
    before = plan(repo)
    put(repo, SDD_PATH, WITH_ROOT)  # the re-freeze, as freeze --supersede leaves the spec
    commit(repo, "docs(spec): root files (fixture re-freeze)")
    r = run(repo, *ROOTS, replan=True)
    docs = node(repo, "docs")
    assert docs["outputs"] == ["docs/knowledge/", ".env.example", "README.md"]
    assert [x["id"] for x in r.replanned] == [docs["id"]]
    # the earlier model: verify reads the build and the docs
    assert node(repo, "security")["inputs"] == ["api/", "web/", "docs/knowledge/", ".env.example", "README.md"]
    assert git(repo, "log", "-1", "--format=%s") == (
        f"chore(harness): re-plan {docs['id']} of CHG-0001 from the frozen spec's root: line"
    )
    after = plan(repo)
    for i, n in enumerate(before["nodes"]):
        if key_of(n["id"]) != "docs" and n["phase"] != "6":
            assert after["nodes"][i] == n, n["id"]
    assert check_plan(after, CATALOGUE) == []
    assert "nothing to re-plan" in refused(repo, *ROOTS, replan=True)


def test_replan_refuses_once_the_docs_node_has_been_claimed(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:461
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}")
    run(repo, *ROOTS)
    p = plan(repo)
    docs = next(n for n in p["nodes"] if key_of(n["id"]) == "docs")
    docs["attempts"] = 1
    save(repo, p)
    put(repo, SDD_PATH, WITH_ROOT)
    commit(repo, "docs(spec): root files (fixture re-freeze)")
    out = refused(repo, *ROOTS, replan=True)
    assert f"{docs['id']} has run (1 attempt)" in out
    assert "nothing was re-planned" in out


# --- root-files.test.ts: review round 1, further forms, names, git reads and checks --------------------------------


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("## root: .env.example\n", "line 1 writes root: in a heading"),
        ("| root: | .env.example |\n", "line 1 writes root: in a table"),
        ("root : README.md\n", "line 1 is not the exact form"),
        ("```root: README.md```\n", "line 1 writes root: in backticks"),
    ],
)
def test_refuses_further_forms_of_the_root_line(text: str, why: str) -> None:
    # root-files.test.ts:569 (the four `more`)
    r = root_refusal(text)
    assert why in r
    assert FORM in r


def test_inline_code_is_not_a_fence() -> None:
    # root-files.test.ts:575
    assert "line 3 writes root: inside a fenced code block" in root_refusal(
        "Use ```x``` here.\n```\nroot: README.md\n```\n"
    )


@pytest.mark.parametrize(
    ("names", "why"),
    [
        (".github", '".github" is a directory sdlc init writes into, not a file'),
        (".Claude", '".Claude" is a directory sdlc init writes into, not a file'),
        (".GitIgnore", '".GitIgnore" is .gitignore written in another case: write .gitignore'),
        ("-rf", '"-rf" is not a plain file name'),
    ],
)
def test_refuses_further_root_line_names(names: str, why: str) -> None:
    # root-files.test.ts:587 (the four `names`); "harness init" is "sdlc init" here
    assert why in root_refusal(f"root: {names}\n")


def test_names_the_form_and_the_names_problems_in_one_refusal() -> None:
    # root-files.test.ts:589
    r = root_refusal("root: CLAUDE.md\n- root: x\n")
    assert "line 2 writes root: in a list item" in r
    assert '"CLAUDE.md" is sdlc init\'s own file' in r


def test_root_files_against_other_nodes_outputs() -> None:
    # root-files.test.ts:602
    nodes = [
        {"id": "N05-tests-x", "outputs": ["**/*.lock"]},
        {"id": "N06-build-x", "outputs": ["*.config.*"]},
        {"id": "N07-docs-diagrams", "outputs": ["docs/knowledge/diagrams/"]},
        {"id": "N08-build-y", "outputs": ["README.md"], "repo": "other-repo"},
    ]
    tail = "a file or directory another node owns stays its; take it off the root: line in a re-freeze"
    assert root_file_conflicts("CHG-0001", ["yarn.lock", "vite.config.ts", "docs", "README.md"], nodes) == [
        f"CHG-0001's root: line lists yarn.lock, which N05-tests-x owns (its output **/*.lock): {tail}",
        f"CHG-0001's root: line lists vite.config.ts, which N06-build-x owns (its output *.config.*): {tail}",
        f"CHG-0001's root: line lists docs, which N07-docs-diagrams owns (its output docs/knowledge/diagrams/): {tail}",
    ]


def test_extends_refusal_of_a_build_file_carries_the_expected_form() -> None:
    # root-files.test.ts:620
    assert ROOT_FORM in thrown(lambda: with_root(["package.json"], roots={"java": ["api"], "react": ["."]}))
    # the docs-diagrams node's directory: a name over it is refused too
    assert re.search(r"lists docs, which N\d+-[a-z-]+ owns \(its output docs/", thrown(lambda: with_root(["docs"])))


def test_a_listed_name_that_is_a_directory_at_the_root_is_refused(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:631
    repo = rooted(frozen, f"# SDD\n\n{LAYOUT}root: scripts, README.md\n")
    put(repo, "scripts/run.sh", "echo run\n")
    commit(repo, "chore: scripts (fixture)")
    out = refused(repo, *ROOTS)
    assert '"scripts" is a directory at the repository root, not a file' in out
    assert FORM in out


def test_counts_lines_from_the_files_first_byte(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:642
    repo = rooted(frozen, f"\n\n    root: README.md\n{LAYOUT}")
    assert "sdd.md: line 3 is not the exact form" in refused(repo, *ROOTS)


def test_refuses_an_sdd_larger_than_4_mib_or_not_a_regular_file(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:649
    big = rooted(frozen, f"# SDD\n\n{LAYOUT}{'x' * 80}\n" + "y\n" * 2_200_000)
    assert "cannot read docs/specs/CHG-0001/sdd.md as committed at HEAD (larger than 4 MiB)" in refused(big, *ROOTS)
    link = rooted(frozen, f"# SDD\n\n{LAYOUT}")
    git(link, "rm", "-q", SDD_PATH)
    (link / SDD_PATH).symlink_to("requirements.md")
    commit(link, "chore: link (fixture)")
    assert "sdd.md as committed at HEAD is not a regular file" in refused(link, *ROOTS)


def test_replan_after_a_re_freeze_that_removes_the_root_line(frozen: Callable[..., Path]) -> None:
    # root-files.test.ts:697
    repo = rooted(frozen, WITH_ROOT)
    run(repo, *ROOTS)
    before = plan(repo)
    put(repo, SDD_PATH, f"# SDD\n\n{LAYOUT}")
    commit(repo, "docs(spec): no root files (fixture re-freeze)")
    run(repo, *ROOTS, replan=True)
    assert node(repo, "docs")["outputs"] == ["docs/knowledge/"]
    assert node(repo, "docs")["description"] == "Fold the change into the OKF bundle."
    assert node(repo, "security")["inputs"] == ["api/", "web/", "docs/knowledge/"]
    after = plan(repo)
    for i, x in enumerate(before["nodes"]):
        if key_of(x["id"]) == "docs":
            continue
        assert {**after["nodes"][i], "inputs": []} == {**x, "inputs": []}, x["id"]
        if x["phase"] != "6":
            assert after["nodes"][i]["inputs"] == x["inputs"], x["id"]


# --- root-files-defs.test.ts: the definitions state the root: line as plan extend reads it -------------------------

DEFINITIONS = Path(__file__).resolve().parents[3] / "definitions"


def flat(path: str) -> str:
    return re.sub(r"\s+", " ", (DEFINITIONS / path).read_text())


def test_spec_author_states_the_root_lines_exact_form() -> None:
    # root-files-defs.test.ts:14
    text = flat("agents/sdlc-core/spec-author.md")
    assert re.search(
        r"list them on one more line of the module layout: `root: ` then plain file names separated by a comma and a "
        r"space",
        text,
    )
    assert "at the very start of a line, as plain text outside code blocks" in text
    assert "The docs node is given exactly these files" in text
    assert re.search(
        r"never a name with a `/`, anything under `\.harness/`, `CLAUDE\.md`, `AGENTS\.md`, `\.mcp\.json` or a "
        r"module's build file",
        text,
    )
    assert "Write `root:` nowhere else in the spec" in text
    assert "leave the line out when the change writes no file at the repository root" in text


def test_spec_authors_example_is_a_line_plan_extend_reads() -> None:
    # root-files-defs.test.ts:28
    example = "root: .env.example, README.md, .gitignore"
    assert f"for example {example} (" in flat("agents/sdlc-core/spec-author.md")
    assert root_files(f"{example}\n", "sdd.md") == [".env.example", "README.md", ".gitignore"]


def test_the_critics_spec_rubric_holds_the_root_line() -> None:
    # root-files-defs.test.ts:41 (rewritten wording, REQ-RUN-014: no prompt names a `harness` command)
    text = flat("agents/sdlc-core/critic.md")
    assert "## The spec node (phase 2)" in text
    assert re.search(
        r"a file at the repository root that a requirement names or the design creates or changes .* not on the "
        r"`root:` line",
        text,
    )
    assert "a second `root:` line, `root:` in a list item, a quote, backticks or a code block" in text
    assert "is a major finding: extending the plan refuses the spec, or no node owns the file" in text


# --- delivery-extend.test.ts: plan extend adds the delivery node (a greenfield Java + React change) ----------------

DELIVERY_PLUGINS = "sdlc-core,sdlc-quality,sdlc-docs,sdlc-backend,sdlc-web,sdlc-design,sdlc-release"
LINE = "delivery: api/, web/, compose.yaml, .github/workflows/ci.yml\n"


def delivered(
    frozen: Callable[..., Path], sdd: str, base: dict[str, str] | None = None, template: str | None = None
) -> Path:
    """Upstream delivery-extend's `frozen`: `base` files committed on the integration branch."""
    return frozen(sdd=sdd, plugins=DELIVERY_PLUGINS, base=base, template=template)


def refreeze(repo: Path, sdd: str) -> None:
    """A re-freeze of the spec, as freeze --supersede leaves it."""
    put(repo, SDD_PATH, sdd)
    commit(repo, "docs(spec): delivery (fixture re-freeze)")


def maybe(repo: Path, key: str) -> Any:
    return next((n for n in plan(repo)["nodes"] if key_of(n["id"]) == key), None)


def test_the_delivery_node_after_the_build_nodes(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:90
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}{LINE}")
    r = run(repo, *ROOTS)
    d = node(repo, "delivery")
    assert (d["id"], d["phase"]) in [(x["id"], x["phase"]) for x in r.added]
    assert (d["agent"], d["phase"]) == ("release-manager", "5")
    assert d["outputs"] == ["compose.yaml", ".github/workflows/ci.yml"]
    assert d["dependsOn"] == [node(repo, "build-java")["id"], node(repo, "build-react")["id"]]
    assert "delivery-valid" in d["gates"] and "critic-verdict" in d["gates"]
    assert d["id"] in node(repo, "docs-diagrams")["dependsOn"]
    for k in ("security", "validate", "pr-review"):
        assert d["id"] in node(repo, k)["dependsOn"]
    assert node(repo, "release")["gates"] == []
    assert check_plan(plan(repo), CATALOGUE) == []


def test_plan_md_writes_the_delivery_nodes_plan_file(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:108
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}{LINE}")
    run(repo, *ROOTS)
    plan_md(repo, catalogue=CATALOGUE, author=["@arch"])
    d = node(repo, "delivery")["id"]
    assert d in read(repo, f"{SPEC}/plan/{d}.md")
    assert f"| {d} | release-manager |" in read(repo, f"{SPEC}/plan.md")


def test_the_delivery_node_is_claimed_and_completed_as_a_build_node(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:118
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}{LINE}")
    run(repo, *ROOTS)
    p = plan(repo)
    for n in p["nodes"]:
        if int(n["phase"]) <= 4 or (n.get("agent") or "").endswith("-engineer"):
            n["status"] = "complete"
    save(repo, p)
    plan_md(repo, catalogue=CATALOGUE, author=["@arch"])
    d = node(repo, "delivery")["id"]
    file = f"{SPEC}/plan/{d}.md"
    text = read(repo, file)
    put(
        repo,
        file,
        f"{text[: text.index(chr(10) + '---' + chr(10)) + 5]}\n# {d}\n\n## Files\n\n- `compose.yaml`\n"
        "- `.github/workflows/ci.yml`\n\n## Order\n\n1. Compose\n2. CI\n\n## Risks\n\nNone.\n\n## Proof\n\n"
        "delivery-valid\n\n## Departures\n\n",
    )
    commit(repo, "chore: build done, plan files (fixture)")
    assert node(repo, "delivery")["isolation"] == "none"
    claim(repo, d, run_id="d1", executor="claude-code", catalogue=CATALOGUE)
    put(repo, "compose.yaml", "services: {}\n")
    put(repo, ".github/workflows/ci.yml", "on: pull_request\njobs: {}\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "feat(delivery): compose and ci", "-m", f"Harness-Node: {d}")
    with pytest.raises(RefusedError) as e:
        complete(repo, d, catalogue=CATALOGUE)
    out = str(e.value)
    # only its gates hold it: no plan-file, scope or test-report problem
    assert "delivery-valid" in out
    assert "critic-verdict" in out
    assert not re.search(r"plan/|changed but|under Files|precedes|test report|tests-red-first", out)


def test_an_existing_repositorys_delivery_files_each_in_its_owners_outputs(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:162
    compose = (
        "services:\n  api:\n    build: ./api\n  web:\n    build:\n      context: web\n"
        "      dockerfile: ../docker/web.Dockerfile\n"
    )
    repo = delivered(
        frozen,
        f"# SDD\n\n{LAYOUT}delivery: api/, web/\n",
        {
            "api/Dockerfile": "FROM eclipse-temurin:21\n",
            "docker/web.Dockerfile": "FROM node:22\n",
            "docker/nginx.Dockerfile": "FROM nginx:1.27\n",
            "docker-compose.yml": compose,
            ".github/workflows/build.yml": "on: push\njobs: {}\n",
        },
    )
    run(repo, *ROOTS)
    assert node(repo, "delivery")["outputs"] == [
        ".github/workflows/build.yml", "docker-compose.yml", "docker/nginx.Dockerfile",
    ]  # fmt: skip
    assert node(repo, "build-java")["outputs"] == ["api/"]
    assert node(repo, "build-react")["outputs"] == ["web/", "docker/web.Dockerfile"]
    # the harness's own workflows are never the node's
    assert not any("harness-" in o for o in node(repo, "delivery")["outputs"])


def test_a_compose_file_it_cannot_read_is_named_in_a_note(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:193
    repo = delivered(
        frozen,
        f"# SDD\n\n{LAYOUT}delivery: api/, web/\n",
        {"compose.yaml": "services: [unclosed\n", "docker/web.Dockerfile": "FROM node:22\n"},
    )
    r = run(repo, *ROOTS)
    assert any(x.startswith("compose.yaml is not valid YAML") for x in r.skipped)
    outputs = node(repo, "delivery")["outputs"]
    assert "compose.yaml" in outputs and "docker/web.Dockerfile" in outputs


def test_a_compose_file_that_is_a_link_at_head_is_named_in_a_note(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:206
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: api/, web/\n", {"deploy/compose.base.yaml": "services: {}\n"})
    (repo / "compose.yaml").symlink_to("deploy/compose.base.yaml")
    commit(repo, "chore: a linked Compose file (fixture)")
    r = run(repo, *ROOTS)
    assert (
        "compose.yaml as committed at HEAD is not a regular file: the Dockerfiles it builds stay the delivery node's"
        in r.skipped
    )


def test_delivery_none_no_delivery_node_and_the_reason(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:220
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (a library published to the package registry)\n")
    r = run(repo, *ROOTS)
    assert maybe(repo, "delivery") is None
    assert (
        "no delivery node: the frozen spec's delivery: line says none (a library published to the package registry)"
        in r.skipped
    )


def test_refuses_a_spec_without_the_delivery_line(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:232
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}")
    out = refused(repo, *ROOTS)
    assert "CHG-0001's frozen spec has no delivery: line" in out
    assert not SPEC_ID.search(out)


def test_refuses_a_mis_written_delivery_line_naming_its_line_number(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:244
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}- delivery: api/\n")
    assert "docs/specs/CHG-0001/sdd.md: line 7 writes delivery: in a list item" in refused(repo, *ROOTS)


def test_reads_the_committed_delivery_line_never_an_uncommitted_edit(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:251
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (a library)\n")
    put(repo, SDD_PATH, f"# SDD\n\n{LAYOUT}{LINE}")
    run(repo, *ROOTS)
    assert maybe(repo, "delivery") is None


# --- delivery-extend.test.ts: plan extend --replan follows the delivery: line --------------------------------------


def test_replan_adds_the_node_after_a_re_freeze_and_removes_it_after_none(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:260
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (not yet)\n")
    run(repo, *ROOTS)
    refreeze(repo, f"# SDD\n\n{LAYOUT}{LINE}")
    add = run(repo, *ROOTS, replan=True)
    assert add.replaced  # the CLI prints "rebuilt the unclaimed later nodes"
    assert node(repo, "delivery")["outputs"] == ["compose.yaml", ".github/workflows/ci.yml"]
    assert check_plan(plan(repo), CATALOGUE) == []
    refreeze(repo, f"# SDD\n\n{LAYOUT}delivery: none (a library after all)\n")
    run(repo, *ROOTS, replan=True)
    assert maybe(repo, "delivery") is None
    assert None not in node(repo, "security")["dependsOn"]


def test_replan_re_plans_the_delivery_nodes_outputs_in_place(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:276
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: api/, web/\n")
    run(repo, *ROOTS)
    d = node(repo, "delivery")["id"]
    refreeze(repo, f"# SDD\n\n{LAYOUT}delivery: api/, web/, compose.dev.yaml\n")
    r = run(repo, *ROOTS, replan=True)
    assert [x["id"] for x in r.replanned] == [d]
    assert node(repo, "delivery")["outputs"] == ["compose.dev.yaml", "compose.yaml", ".github/workflows/ci.yml"]
    assert "compose.dev.yaml" in node(repo, "security")["inputs"]
    assert git(repo, "log", "-1", "--format=%s") == (
        f"chore(harness): re-plan {d} of CHG-0001 from the frozen spec's delivery: line"
    )


def test_replan_leaves_a_plan_whose_spec_has_no_line_as_it_is(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:295
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (not yet)\n")
    run(repo, *ROOTS)
    refreeze(repo, f"# SDD\n\n{LAYOUT}")
    assert "nothing to re-plan" in refused(repo, *ROOTS, replan=True)
    # the module directories still re-plan, and still no delivery node
    run(repo, "java=service", "react=web", replan=True)
    assert node(repo, "build-java")["outputs"] == ["service/"]
    assert maybe(repo, "delivery") is None
    assert check_plan(plan(repo), CATALOGUE) == []


def test_a_stack_change_with_no_line_is_refused(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:321
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (not yet)\n")
    run(repo, *ROOTS)
    refreeze(repo, f"# SDD\n\n{LAYOUT}")
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", text.replace("stacks: [java, react]", "stacks: [java]"))
    commit(repo, "chore: java only (fixture)")
    assert "CHG-0001's frozen spec has no delivery: line, and this plan builds java (api/)" in refused(
        repo, "java=api", replan=True
    )


def test_keeps_a_delivery_node_as_it_is_when_a_re_freeze_drops_the_line(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:338
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}{LINE}")
    run(repo, *ROOTS)
    kept = node(repo, "delivery")
    refreeze(repo, f"# SDD\n\n{LAYOUT}")
    assert "nothing to re-plan" in refused(repo, *ROOTS, replan=True)
    run(repo, "java=service", "react=web", replan=True)
    assert node(repo, "build-java")["outputs"] == ["service/"]
    assert node(repo, "delivery") == {**kept, "inputs": ["service/", "web/"]}


# --- delivery-extend.test.ts: review rounds 1 and 2 ----------------------------------------------------------------


def test_replan_with_no_line_keeps_a_root_components_dockerfile(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:377
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: ./, web/\n")
    run(repo, "java=.", "react=web")
    outputs = node(repo, "build-java")["outputs"]
    assert "Dockerfile" in outputs and ".dockerignore" in outputs
    refreeze(repo, f"# SDD\n\n{LAYOUT}")
    assert "nothing to re-plan" in refused(repo, "java=.", "react=web", replan=True)


def test_no_compose_note_when_the_plan_gets_no_delivery_node(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:392
    repo = delivered(
        frozen, f"# SDD\n\n{LAYOUT}delivery: none (a library)\n", {"compose.yaml": "services: [unclosed\n"}
    )
    r = run(repo, *ROOTS)
    assert not any("compose.yaml" in x for x in r.skipped)


def test_a_template_without_a_build_phase_never_reads_the_line(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:401
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}- delivery: api/\n", template="smoke")
    run(repo)
    assert maybe(repo, "delivery") is None


def test_an_extended_plan_is_refused_as_already_extended_whatever_its_line(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:408
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}{LINE}")
    run(repo, *ROOTS)
    refreeze(repo, f"# SDD\n\n{LAYOUT}- delivery: api/\n")
    assert "CHG-0001 is already extended" in refused(repo, *ROOTS)


def test_replan_refuses_to_add_the_node_once_a_later_node_has_been_used(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:417
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: none (not yet)\n")
    run(repo, *ROOTS)
    p = plan(repo)
    next(n for n in p["nodes"] if key_of(n["id"]) == "security")["attempts"] = 1
    save(repo, p)
    refreeze(repo, f"# SDD\n\n{LAYOUT}{LINE}")
    out = refused(repo, *ROOTS, replan=True)
    assert re.search(
        r"the frozen spec's delivery: line adds the delivery node, and N\d+-security has run \(1 attempt\): phases "
        "3–8 are rebuilt only while none of their nodes has been used",  # noqa: RUF001 - upstream text
        out,
    )
    assert "set the stacks back" not in out


def test_replan_with_no_line_refuses_a_root_line_naming_a_kept_delivery_file(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:437
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: ./, web/\n")
    run(repo, "java=.", "react=web")
    for name in ("Dockerfile", "compose.yaml"):
        refreeze(repo, f"# SDD\n\n{LAYOUT}root: {name}\n")
        out = refused(repo, "java=.", "react=web", replan=True)
        assert re.search(rf"CHG-0001's root: line lists {re.escape(name)}, which N\d+-(build-java|delivery) owns", out)


def test_replan_with_no_line_keeps_a_compose_built_dockerfile(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:455
    compose = "services:\n  api:\n    build:\n      context: api\n      dockerfile: ../docker/api.Dockerfile\n"
    repo = delivered(
        frozen,
        f"# SDD\n\n{LAYOUT}delivery: api/, web/\n",
        {"compose.yaml": compose, "docker/api.Dockerfile": "FROM eclipse-temurin:21\n"},
    )
    run(repo, *ROOTS)
    assert node(repo, "build-java")["outputs"] == ["api/", "docker/api.Dockerfile"]
    refreeze(repo, f"# SDD\n\n{LAYOUT}")
    assert "nothing to re-plan" in refused(repo, *ROOTS, replan=True)


def test_counts_a_compose_files_left_out_builds_in_one_note(frozen: Callable[..., Path]) -> None:
    # delivery-extend.test.ts:470
    services = "\n".join(f"  s{i}: 1" for i in range(12))
    repo = delivered(frozen, f"# SDD\n\n{LAYOUT}delivery: api/, web/\n", {"compose.yaml": f"services:\n{services}\n"})
    r = run(repo, *ROOTS)
    notes = [x for x in r.skipped if x.startswith("compose.yaml")]
    assert len(notes) == 1
    assert re.fullmatch(
        r"compose\.yaml: plan extend leaves 12 builds out "
        r"\(compose\.yaml: service s0 is not a mapping; .*; and 2 more\)",
        notes[0],
    )


# --- plan-dag.test.ts: plan extend (after the freeze) ---------------------------------------------------------------

DAG_PLUGINS = "sdlc-core,sdlc-design,sdlc-backend,sdlc-web,sdlc-quality,sdlc-docs,sdlc-release"


def dag(frozen: Callable[..., Path], **kw: Any) -> Path:
    """plan-dag.test.ts's `change` then `freeze`: init with its plugins and java,react, planned, frozen."""
    return frozen(**{"plugins": DAG_PLUGINS, "sdd": SDD_NO_IMAGE, "roster": False, **kw})


def test_refuses_before_the_freeze(tmp_path: Path) -> None:
    # plan-dag.test.ts:360
    repo, _ = onboarded(tmp_path / "unfrozen", remote=True)
    plan_create(repo, PlanCreateOptions(title="Statements", requested_by="@dev"), catalogue=CATALOGUE)
    assert "after the freeze" in refused(repo)


def test_adds_design_test_first_build_verify_release_and_docs_nodes(frozen: Callable[..., Path]) -> None:
    # plan-dag.test.ts:367 (its afterMerge assertion is the post-merge rules', PR 8)
    repo = dag(frozen)
    r = run(repo, *ROOTS)
    p = plan(repo)
    assert check_plan(p, CATALOGUE) == []
    assert [(n["id"], n["phase"], n.get("agent") or n["kind"]) for n in p["nodes"][4:]] == [
        ("N05-solution-arch", "2", "drawio-architect"),
        ("N06-design-ux", "3", "ux-designer"),
        ("N07-tests-backend", "4", "backend-qa"),
        ("N08-tests-web", "4", "web-qa"),
        ("N09-build-java", "5", "java-engineer"),
        ("N10-build-react", "5", "react-engineer"),
        ("N11-docs-diagrams", "8", "drawio-architect"),
        ("N12-docs", "8", "okf-documenter"),
        ("N13-security", "6", "security-reviewer"),
        ("N14-validate", "6", "validator"),
        ("N15-pr-review", "6", "critic"),
        ("N16-release", "7", "release-manager"),
    ]
    by_id = {n["id"]: n for n in p["nodes"]}
    assert not any("design-arch" in n["id"] for n in p["nodes"])
    assert by_id["N11-docs-diagrams"]["dependsOn"] == ["N09-build-java", "N10-build-react"]
    assert by_id["N11-docs-diagrams"]["outputs"] == ["docs/knowledge/diagrams/"]
    assert by_id["N12-docs"]["dependsOn"] == ["N11-docs-diagrams"]
    assert by_id["N12-docs"]["outputs"] == ["docs/knowledge/"]
    # every build node depends on every phase 4 node
    assert by_id["N09-build-java"]["dependsOn"] == ["N07-tests-backend", "N08-tests-web"]
    assert by_id["N09-build-java"]["isolation"] == "worktree"
    assert by_id["N10-build-react"]["dependsOn"] == ["N07-tests-backend", "N08-tests-web"]
    phase4 = sorted(n["id"] for n in p["nodes"] if n["phase"] == "4")
    for b in (n for n in p["nodes"] if n["phase"] == "5"):
        assert sorted(b["dependsOn"]) == phase4, b["id"]
    assert "tests-red-first" in by_id["N07-tests-backend"]["gates"]
    # branches.test.ts:282: without branching, every phase 6 node waits for the last docs node
    assert "branching" not in p
    for v in ("N13-security", "N14-validate", "N15-pr-review"):
        assert by_id[v]["dependsOn"] == ["N12-docs"], v
    assert by_id["N16-release"]["dependsOn"] == ["N13-security", "N14-validate", "N15-pr-review"]
    assert len(r.added) == 11
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): extend CHG-0001 with phases 3–8"  # noqa: RUF001 - upstream text
    assert "already extended" in refused(repo)


def test_puts_each_stacks_outputs_under_the_root_the_module_finder_finds(frozen: Callable[..., Path]) -> None:
    # plan-dag.test.ts:434
    repo = dag(frozen)
    put(repo, "service/pom.xml", "<project/>\n")
    put(repo, "web/package.json", json.dumps({"dependencies": {"react": "19.0.0"}}) + "\n")
    commit(repo, "chore: monorepo (fixture)")
    run(repo)
    by_id = {n["id"]: n for n in plan(repo)["nodes"]}
    assert by_id["N07-tests-backend"]["outputs"] == ["service/src/test/"]
    assert by_id["N08-tests-web"]["outputs"] == ["web/"]
    assert by_id["N09-build-java"]["outputs"] == ["service/"]
    assert by_id["N10-build-react"]["outputs"] == ["web/"]
    assert by_id["N11-docs-diagrams"]["inputs"] == ["service/", "web/"]
    # verify still reads the build (and the docs before it), so a merge-in of code stales its review
    assert by_id["N13-security"]["inputs"] == ["service/", "web/", "docs/knowledge/"]
    assert check_plan(plan(repo), CATALOGUE) == []


def test_ends_a_changes_plan_at_merge_non_prod_deploy_and_docs(frozen: Callable[..., Path]) -> None:
    # plan-dag.test.ts:453
    repo = dag(frozen)
    run(repo, *ROOTS)
    p = plan(repo)
    releases = [n for n in p["nodes"] if n.get("agent") == "release-manager"]
    assert len(releases) == 1
    assert releases[0]["gates"] == []
    assert "non-prod" in releases[0]["description"]
    for n in p["nodes"]:
        assert "prod-release-approval" not in n["gates"], n["id"]
        assert "feature-acceptance" not in n["gates"], n["id"]
        text = f"{n.get('description')} {' '.join(n.get('outputs') or [])}"
        assert not re.search(r"(?<!non-)\bprod\b|production|staging", text, re.I), n["id"]


def test_regulated_adds_the_pr_approval_human_gate_before_release(
    frozen: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # plan-dag.test.ts:471
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    repo = dag(frozen, profile="regulated", plugins=f"{DAG_PLUGINS},sdlc-governance")
    run(repo, *ROOTS)
    p = plan(repo)
    gate = next(n for n in p["nodes"] if "pr-approval" in n["gates"])
    assert (gate["kind"], gate["phase"], gate["approvers"]) == ("human-gate", "7", ["@po", "@tl"])
    assert next(n for n in p["nodes"] if n.get("agent") == "release-manager")["dependsOn"] == [gate["id"]]


def test_smoke_extends_with_phases_6_and_7_only(frozen: Callable[..., Path]) -> None:
    # plan-dag.test.ts:481
    repo = dag(frozen, template="smoke")
    run(repo)
    assert [n["phase"] for n in plan(repo)["nodes"][4:]] == ["6", "6", "6", "7"]


def test_next_never_offers_a_phase_3_node_while_spec_freeze_is_null(frozen: Callable[..., Path]) -> None:
    # plan-dag.test.ts:492
    repo = dag(frozen)
    run(repo, *ROOTS)
    assert plan_next(repo).nodes == ["N06-design-ux"]
    p = plan(repo)
    p["specFreeze"] = None
    save(repo, p)
    commit(repo, "chore: unfreeze (fixture)")
    assert plan_next(repo).nodes == []


# --- plan-dag-edges.test.ts: later_nodes follows plugins and stacks -------------------------------------------------

EDGE_OWNERS = GateOwners(product_owners=("@po",), tech_leads=("@tl",), smes=("@sme",))


def edge_plan(mode: str, template: str | None = None) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "mode": "as-is" if template == "docs-only" else mode,
        **({"template": template} if template else {}),
        "profile": "lite",
        "specFreeze": FREEZE,
        "intent": None,
        "branch": "feature/CHG-0001-x",
        "baseBranch": "develop",
        "nodes": front_nodes("CHG-0001", mode, template, EDGE_OWNERS, CATALOGUE),
    }


def edge_later(
    plugins: list[str], stacks: list[str], roots: dict[str, list[str]] | None = None, mode: str = "greenfield",
    template: str | None = None,
) -> list[dict[str, Any]]:  # fmt: skip
    config = {"version": 1, "profile": "lite", "plugins": plugins, "stacks": stacks, "executors": ["claude-code"]}
    return later_nodes(edge_plan(mode, template), config, EDGE_OWNERS, catalogue=CATALOGUE, roots=roots)


def outputs_of(nodes: list[dict[str, Any]], agent: str) -> Any:
    return next(n for n in nodes if n.get("agent") == agent)["outputs"]


def test_mobile_stacks_get_mobile_qa_and_their_coders() -> None:
    # plan-dag-edges.test.ts:68
    nodes = edge_later(
        ["sdlc-core", "sdlc-mobile", "sdlc-quality"], ["flutter", "kotlin"], {"flutter": ["app"], "kotlin": ["android"]}
    )
    assert [n["id"] for n in nodes] == [
        "N05-tests-mobile", "N06-build-flutter", "N07-build-kotlin", "N08-security", "N09-validate", "N10-pr-review",
    ]  # fmt: skip


def test_without_qa_coders_depend_on_design_without_design_on_the_freeze() -> None:
    # plan-dag-edges.test.ts:85
    with_design = edge_later(["sdlc-core", "sdlc-design", "sdlc-web"], ["react"], {"react": ["web"]})
    assert next(n for n in with_design if n.get("agent") == "react-engineer")["dependsOn"] == ["N05-design-ux"]
    no_ui = edge_later(["sdlc-core", "sdlc-design", "sdlc-backend"], ["java"], {"java": ["api"]})
    assert next(n for n in no_ui if n.get("agent") == "java-engineer")["dependsOn"] == ["N04-spec-freeze"]
    bare = edge_later(["sdlc-core", "sdlc-backend"], ["java"], {"java": ["api"]})
    assert next(n for n in bare if n.get("agent") == "java-engineer")["dependsOn"] == ["N04-spec-freeze"]


def test_stack_roots_the_root_several_modules_and_no_guessed_directory() -> None:
    # plan-dag-edges.test.ts:112
    plugins = ["sdlc-core", "sdlc-backend", "sdlc-web", "sdlc-quality"]
    nodes = edge_later(plugins, ["java", "react"], {"java": [".", "billing"], "react": ["web"]})
    assert outputs_of(nodes, "backend-qa") == ["src/test/", "billing/src/test/"]
    # a root module's code goes to the stack's source directory; its build node also owns the root's build files
    assert outputs_of(nodes, "java-engineer") == ["src/main/", *BUILD["java"], "billing/"]
    assert outputs_of(nodes, "web-qa") == ["web/"]
    assert outputs_of(nodes, "react-engineer") == ["web/"]
    # react without a root: refused, naming it, never tests/web/ or src/react/
    with pytest.raises(RefusedError, match=r"react has none here .*extend with --root react=<dir>"):
        edge_later(plugins, ["java", "react"], {"java": ["api"]})


def test_a_root_module_of_each_stack_never_the_repo_root() -> None:
    # plan-dag-edges.test.ts:137
    stacks = ["java", "kotlin", "dotnet", "react", "react-native", "swift", "flutter"]
    plugins = ["sdlc-core", "sdlc-backend", "sdlc-web", "sdlc-mobile", "sdlc-quality"]
    nodes = edge_later(plugins, stacks, {s: ["."] for s in stacks})
    assert outputs_of(nodes, "java-engineer") == ["src/main/", *BUILD["java"]]
    assert outputs_of(nodes, "react-engineer") == ["src/", *BUILD["react"]]
    assert outputs_of(nodes, "backend-qa") == ["src/test/", "tests/"]
    assert outputs_of(nodes, "web-qa") == ["src/", "e2e/"]
    for n in nodes:
        for o in n["outputs"]:
            assert not root_output(o), f"{n['id']} {o}"


def test_root_output_names_an_output_that_is_the_repository_itself() -> None:
    # plan-dag-edges.test.ts:155
    for o in (".", "./", "", "/", "a/..", "./."):
        assert root_output(o), o
    for o in ("src/", "src/main/", "web/"):
        assert not root_output(o), o


def test_brownfield_continues_the_numbering() -> None:
    # plan-dag-edges.test.ts:160
    assert [n["id"] for n in edge_later(["sdlc-core"], [], mode="brownfield")] == [
        "N16-security", "N17-validate", "N18-pr-review",
    ]  # fmt: skip


def test_refuses_a_plan_without_a_freeze_node() -> None:
    # plan-dag-edges.test.ts:165
    with pytest.raises(RefusedError, match="no freeze node"):
        edge_later(["sdlc-core"], [], mode="brownfield", template="docs-only")


# --- plan-dag-review.test.ts ----------------------------------------------------------------------------------------


def test_extend_writes_only_to_the_changes_own_branch(frozen: Callable[..., Path]) -> None:
    # plan-dag-review.test.ts:74 (its extend part: plan extend from another branch, even with the change named)
    repo = dag(frozen)
    branch = plan(repo)["branch"]
    git(repo, "switch", "-q", "develop")
    git(repo, "checkout", "-q", branch, "--", ".harness")
    git(repo, "reset", "-q")
    before = git(repo, "log", "-1", "--format=%s", "develop")
    with pytest.raises(RefusedError, match=f"only on {re.escape(branch)}"):
        extend(repo, catalogue=CATALOGUE, change="CHG-0001", roots=ROOTS)
    assert git(repo, "log", "-1", "--format=%s", "develop") == before


def test_phase_6_has_a_critic_review_phase_8_adds_drawio_qa_in_worktrees(frozen: Callable[..., Path]) -> None:
    # plan-dag-review.test.ts:212
    repo = frozen("react", "sdlc-core,sdlc-design,sdlc-web,sdlc-quality,sdlc-docs,sdlc-release", SDD_NO_IMAGE)
    run(repo, "react=web")
    nodes = plan(repo)["nodes"]
    p6 = [n for n in nodes if n["phase"] == "6"]
    assert [n["agent"] for n in p6] == ["security-reviewer", "validator", "critic"]
    assert next(n for n in p6 if n["agent"] == "critic")["gates"] == ["critic-verdict"]
    assert next(n for n in nodes if n.get("agent") == "release-manager")["dependsOn"] == [n["id"] for n in p6]
    assert [n["agent"] for n in nodes if n["phase"] == "8"] == ["drawio-architect", "okf-documenter"]
    assert next(n for n in nodes if n.get("agent") == "web-qa")["isolation"] == "worktree"
    for n in nodes:
        assert n.get("description"), n["id"]


# --- plan-extend-repos.test.ts: covers(), pattern against pattern -------------------------------------------------


def test_a_squads_glob_covers_itself_and_not_another_squads() -> None:
    # plan-extend-repos.test.ts:238
    for g in ("src/main/java/**/accounts/**", "src/test/java/**/accounts/**", "src/accounts/**", "e2e/accounts/**",
              "services/accounts/**"):  # fmt: skip
        assert covers(g, g), g
    assert not covers("src/main/java/**/cards/**", "src/main/java/**/accounts/**")
    assert not covers("src/main/java/**/accounts/**", "src/main/java/**/cards/**")
    assert not covers("services/cards/**", "services/accounts/**")
    # a narrower pattern never covers a wider one (outputs are judged as the pattern they are)
    assert not covers("src/main/java/com/accounts/**", "src/main/java/**/accounts/**")
    assert covers("src/main/java/**", "src/main/java/**/accounts/**")


# --- delivery-line.test.ts: the delivery: line of the frozen sdd.md -------------------------------------------------


def line_refusal(text: str) -> str:
    with pytest.raises(RefusedError) as e:
        delivery_line(text, SDD_PATH)
    return str(e.value)


def test_the_delivery_line_states_its_expected_form() -> None:
    # delivery-line.test.ts:23
    assert DELIVERY_FORM.startswith(
        "the delivery: line is one line of the module layout, at the start of a line and outside code blocks: "
        "delivery: then none (<reason>) or"
    )
    assert "for example delivery: api/, web/, compose.yaml, .github/workflows/ci.yml" in DELIVERY_FORM
    assert DELIVERY_FORM.endswith("nothing was written")
    assert not SPEC_ID.search(DELIVERY_FORM)


# Beyond upstream's cases (fails closed): a delivery path under .claude/ is sdlc init's, as the root: line says
def test_a_delivery_path_under_claude_is_a_harness_file() -> None:
    assert '".claude/settings.json" is a harness file' in line_refusal(
        f"{LAYOUT}delivery: api/, .claude/settings.json\n"
    )


def test_reads_components_and_files() -> None:
    # delivery-line.test.ts:34
    assert delivery_line(f"{LAYOUT}delivery: api/, web/, compose.yaml, .github/workflows/ci.yml\n", SDD_PATH) == (
        DeliveryLine(
            "entries",
            entries=(
                DeliveryEntry("api/", True),
                DeliveryEntry("web/", True),
                DeliveryEntry("compose.yaml", False),
                DeliveryEntry(".github/workflows/ci.yml", False),
            ),
        )
    )
    # the root module, a nested module, Windows line endings and a trailing space
    assert delivery_line("delivery: ./, services/api/, docker/api.Dockerfile  \r\n", SDD_PATH) == DeliveryLine(
        "entries",
        entries=(
            DeliveryEntry("./", True),
            DeliveryEntry("services/api/", True),
            DeliveryEntry("docker/api.Dockerfile", False),
        ),
    )


def test_reads_another_repositorys_entries() -> None:
    # delivery-line.test.ts:57
    assert delivery_line("delivery: api/, payments-web:web/, payments-web:compose.yaml\n", SDD_PATH) == DeliveryLine(
        "entries",
        entries=(
            DeliveryEntry("api/", True),
            DeliveryEntry("web/", True, "payments-web"),
            DeliveryEntry("compose.yaml", False, "payments-web"),
        ),
    )


def test_reads_none_with_its_reason() -> None:
    # delivery-line.test.ts:70
    assert delivery_line(f"{LAYOUT}delivery: none (a library published to the package registry)\n", SDD_PATH) == (
        DeliveryLine("none", reason="a library published to the package registry")
    )


def test_no_delivery_line_absent() -> None:
    # delivery-line.test.ts:76
    assert delivery_line(LAYOUT, SDD_PATH) == DeliveryLine("absent")
    assert delivery_line("The delivery: of the goods is out of scope.\n", SDD_PATH) == DeliveryLine("absent")


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("delivery: api/\n\ndelivery: none (x)\n", r"more than one delivery: line \(lines 1, 3\)"),
        ("- delivery: api/\n", r"line 1 writes delivery: in a list item"),
        ("`delivery: api/`\n", r"line 1 writes delivery: in backticks"),
        ("```\ndelivery: api/\n```\n", r"line 2 writes delivery: inside a fenced code block"),
        ("delivery:api/\n", r"line 1 is not the exact form"),
        ("delivery: \n", r"the delivery: line names nothing"),
        ("delivery: none\n", r"none needs its reason: none \(<reason>\)"),
        ("delivery: none ()\n", r"none needs its reason"),
        ("delivery: none (lib), api/\n", r"none needs its reason: none \(<reason>\)"),
        ("delivery: api/, none (x)\n", r'"none \(x\)" is not a plain path'),
        ("delivery: api/, , compose.yaml\n", r"an empty entry"),
        ("delivery: api/, \n", r"an empty entry"),
        ("delivery: api/, /etc/compose.yaml\n", r'"/etc/compose\.yaml" is absolute'),
        ("delivery: api/, ../compose.yaml\n", r'"\.\./compose\.yaml" holds \.\. or \.'),
        ("delivery: api/./, compose.yaml\n", r'"api/\./" holds \.\. or \.'),
        ("delivery: api\\, compose.yaml\n", r'"api\\\\" holds a \\'),
        ("delivery: api/, .harness/compose.yaml\n", r'"\.harness/compose\.yaml" lies under \.harness/'),
        ("delivery: api/, .HARNESS/x\n", r"lies under \.harness/"),
        ("delivery: api/, CLAUDE.md\n", r'"CLAUDE\.md" is a harness file'),
        ("delivery: api/, agents.md\n", r'"agents\.md" is a harness file'),
        ("delivery: api/, .mcp.json\n", r'"\.mcp\.json" is a harness file'),
        (
            "delivery: api/, .github/workflows/harness-gates.yml\n",
            r'"\.github/workflows/harness-gates\.yml" is a harness',
        ),
        ("delivery: api/, .github/workflows/copilot-setup-steps.yml\n", r"is a harness file"),
        ("delivery: api/, .github/agents/x.agent.md\n", r'"\.github/agents/x\.agent\.md" is a harness file'),
        ("delivery: api/, .github/hooks/\n", r'"\.github/hooks/" is a harness file'),
        ("delivery: api/, *.yml\n", r'"\*\.yml" is not a plain path'),
        ("delivery: api/, my compose.yaml\n", r'"my compose\.yaml" is not a plain path'),
        ("delivery: api/, compose.yaml, Compose.yaml\n", r'"Compose\.yaml" is listed twice'),
        (
            "delivery: compose.yaml, .github/workflows/ci.yml\n",
            r"the delivery: line names files and no component directory: a change that ships no image says none "
            r"\(<reason>\)",
        ),
        (
            "delivery: api/, payments-web:compose.yaml\n",
            r"the delivery: line names files of payments-web and no component directory there",
        ),
        ("delivery: api/, -x:web/\n", r'"-x:web/" is not a plain path'),
    ],
)
def test_refuses_a_mis_written_delivery_line_with_the_expected_form(text: str, why: str) -> None:
    # delivery-line.test.ts:161 (the thirty-one `forms`)
    r = line_refusal(text)
    assert re.search(why, r)
    assert DELIVERY_FORM in r
    assert SDD_PATH in r
    assert not SPEC_ID.search(r)


def test_the_delivery_line_names_every_problem_at_once() -> None:
    # delivery-line.test.ts:169
    assert re.search(
        r'"/a" is absolute.*"\.\./b" holds \.\. or \..*"CLAUDE\.md" is a harness file',
        line_refusal("delivery: /a, ../b, CLAUDE.md\n"),
    )


def test_the_delivery_line_is_linear_in_its_length() -> None:
    # delivery-line.test.ts:176
    def line(k: int) -> str:
        return f"delivery: {', '.join(f'm{i}/' for i in range(k))}\n"

    def repos(k: int) -> str:
        return f"delivery: {', '.join(f'r{i}:m/, r{i}:f{i}.yml' for i in range(k))}\n"

    c = fastest(lambda: delivery_line(repos(5_000), SDD_PATH), 5)
    d = fastest(lambda: delivery_line(repos(40_000), SDD_PATH), 5)
    assert d < max(c, 0.001) * 32
    a = fastest(lambda: delivery_line(line(10_000), SDD_PATH), 5)
    b = fastest(lambda: delivery_line(line(80_000), SDD_PATH), 5)
    assert b < max(a, 0.001) * 32


# --- delivery-node.test.ts: the delivery node (later_nodes is pure: the line and the base come in as data) ---------

NODE_PLUGINS = ["sdlc-core", "sdlc-quality", "sdlc-backend", "sdlc-web", "sdlc-docs", "sdlc-design", "sdlc-release"]


def node_plan(mode: str = "greenfield", template: str | None = None) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "mode": mode,
        **({"template": template} if template else {}),
        "profile": "lite",
        "specFreeze": FREEZE,
        "intent": None,
        "branch": "feature/CHG-0001-x",
        "baseBranch": "develop",
        "nodes": front_nodes("CHG-0001", mode, template, EDGE_OWNERS, CATALOGUE),
    }


def given(
    line: str | None, files: list[str] | None = None, builds: list[ComposeBuild] | None = None, *, rm: bool = True
) -> DeliveryInput:
    """Upstream's `input`: the line (None: the spec has none), the base's delivery files and Compose builds."""
    text = "# SDD\n" if line is None else f"# SDD\n\ndelivery: {line}\n"
    return DeliveryInput(delivery_line(text, SDD_PATH), find_delivery(files or []), builds or [], rm)


def with_delivery(
    d: DeliveryInput | None,
    *,
    branching: bool = False,
    plugins: list[str] | None = None,
    stacks: list[str] | None = None,
    roots: dict[str, list[str]] | None = None,
    root_names: list[str] | None = None,
    mode: str = "greenfield",
    template: str | None = None,
) -> list[dict[str, Any]]:
    config = {
        "version": 1,
        "profile": "lite",
        "plugins": plugins or NODE_PLUGINS,
        "stacks": stacks or ["java", "react"],
    }
    p = node_plan(mode, template)
    return later_nodes(
        {**p, "branching": THREE_LEVEL} if branching else p, config, EDGE_OWNERS, catalogue=CATALOGUE,
        roots=roots or {"java": ["api"], "react": ["web"]}, built=lambda _s, _r: True, root_files=root_names or [],
        delivery=d,
    )  # fmt: skip


def by_key(nodes: list[dict[str, Any]], k: str) -> dict[str, Any]:
    return next(n for n in nodes if key_of(n["id"]) == k)


def whole(nodes: list[dict[str, Any]], *, branching: bool = False) -> dict[str, Any]:
    p = node_plan()
    made = {**p, "nodes": [*p["nodes"], *nodes]}
    return as_three_level(made) if branching else made


GREENFIELD = with_delivery(given("api/, web/, compose.yaml, .github/workflows/ci.yml"))
DELIVERY = by_key(GREENFIELD, "delivery")
THREE = with_delivery(given("api/, web/"), branching=True)  # delivery-node.test.ts's input("api/, web/")


def test_a_three_level_delivery_node_works_on_a_node_branch_cut_from_p5_build() -> None:
    # delivery-node.test.ts:361
    d = by_key(THREE, "delivery")
    assert d["isolation"] == "worktree"
    assert phase_branch_name({**node_plan(), "branching": THREE_LEVEL}, d["phase"]) == "feature/CHG-0001-x--p5-build"


def test_a_three_level_verify_reads_the_delivery_nodes_outputs_and_the_plan_validates() -> None:
    # delivery-node.test.ts:368
    d = by_key(THREE, "delivery")
    security = by_key(THREE, "security")
    assert d["id"] in security["dependsOn"]
    assert {"compose.yaml", ".github/workflows/ci.yml"} <= set(security["inputs"])
    checked = validate_plan(whole(THREE, branching=True), agents=list(CATALOGUE.agents), agent_gates=CATALOGUE.agents)
    assert checked.issues == []


def test_the_delivery_node_is_the_release_managers_phase_5_node() -> None:
    # delivery-node.test.ts:125
    d = DELIVERY
    assert (d["kind"], d["agent"], d["phase"], d["status"], d["executor"]) == (
        "agent", "release-manager", "5", "pending", "any",
    )  # fmt: skip
    assert d["dependsOn"] == [by_key(GREENFIELD, "build-java")["id"], by_key(GREENFIELD, "build-react")["id"]]
    assert "delivery-valid" in d["gates"] and "critic-verdict" in d["gates"]
    assert "api/, web/" in d["description"]
    # the node comes right after the build nodes
    keys = [key_of(n["id"]) for n in GREENFIELD]
    assert keys.index("delivery") == keys.index("build-react") + 1


def test_the_delivery_node_owns_the_root_compose_file_and_the_ci_workflow() -> None:
    # delivery-node.test.ts:144
    assert DELIVERY["outputs"] == ["compose.yaml", ".github/workflows/ci.yml"]
    assert by_key(GREENFIELD, "build-java")["outputs"] == ["api/"]
    assert by_key(GREENFIELD, "build-react")["outputs"] == ["web/"]
    assert DELIVERY["inputs"] == ["api/", "web/"]


def test_the_docs_diagrams_and_phase_6_nodes_depend_on_the_delivery_node() -> None:
    # delivery-node.test.ts:151
    assert DELIVERY["id"] in by_key(GREENFIELD, "docs-diagrams")["dependsOn"]
    for k in ("security", "validate", "pr-review"):
        deps = by_key(GREENFIELD, k)["dependsOn"]
        assert DELIVERY["id"] in deps and by_key(GREENFIELD, "docs")["id"] in deps
    assert by_key(GREENFIELD, "release")["gates"] == []


def test_verify_reads_every_build_nodes_outputs_and_the_delivery_files() -> None:
    # delivery-node.test.ts:160
    for k in ("security", "validate", "pr-review"):
        inputs = by_key(GREENFIELD, k)["inputs"]
        for o in ("api/", "web/", "compose.yaml", ".github/workflows/ci.yml"):
            assert o in inputs, (k, o)


def test_the_delivery_node_passes_plan_validate() -> None:
    # delivery-node.test.ts:167
    assert check_plan(whole(GREENFIELD), CATALOGUE) == []


def test_the_delivery_node_is_a_build_node() -> None:
    # delivery-node.test.ts:173 (its overlaps half, isBuild, is the build-time overlaps')
    assert is_build_node(DELIVERY)


def delivery_outputs(line: str, files: list[str], **kw: Any) -> Any:
    return by_key(with_delivery(given(line, files), **kw), "delivery")["outputs"]


def test_an_existing_compose_file_the_line_does_not_list_is_the_nodes_too() -> None:
    # delivery-node.test.ts:188
    assert delivery_outputs("api/, web/, compose.yaml", ["docker-compose.yml"]) == [
        "compose.yaml", "docker-compose.yml", ".github/workflows/ci.yml",
    ]  # fmt: skip
    # no compose.yaml by default when the base has a root Compose file
    assert delivery_outputs("api/, web/", ["docker-compose.yml"]) == ["docker-compose.yml", ".github/workflows/ci.yml"]


def test_another_ci_systems_file_no_ci_yml_by_default() -> None:
    # delivery-node.test.ts:201
    assert delivery_outputs("api/, web/", [".gitlab-ci.yml"]) == ["compose.yaml"]
    assert delivery_outputs("api/, web/", ["Jenkinsfile"]) == ["compose.yaml"]


def test_an_existing_product_workflow_no_ci_yml_by_default() -> None:
    # delivery-node.test.ts:206
    files = [
        ".github/workflows/build.yml",
        ".github/workflows/harness-gates.yml",
        ".github/workflows/copilot-setup-steps.yml",
    ]
    assert delivery_outputs("api/, web/", files) == [".github/workflows/build.yml", "compose.yaml"]
    # only the harness's workflows: ci.yml by default
    assert delivery_outputs("api/, web/", [".github/workflows/harness-gates.yml"]) == [
        "compose.yaml", ".github/workflows/ci.yml",
    ]  # fmt: skip


def test_an_existing_brownfield_set_all_in_the_outputs() -> None:
    # delivery-node.test.ts:221
    files = [
        "deploy/Dockerfile", "docker-compose.yml", "docker-compose.override.yml", ".github/workflows/build.yml",
        "api/Dockerfile", "api/.dockerignore", "web/Dockerfile",
    ]  # fmt: skip
    assert delivery_outputs("api/, web/", files) == [
        ".github/workflows/build.yml", "deploy/Dockerfile", "docker-compose.override.yml", "docker-compose.yml",
    ]  # fmt: skip


def test_a_compose_built_dockerfile_goes_to_its_components_build_node() -> None:
    # delivery-node.test.ts:240
    builds = [
        ComposeBuild("api", "api", "docker/api.Dockerfile"),
        ComposeBuild("tools", "tools", "docker/tools.Dockerfile"),
    ]
    files = ["compose.yaml", "docker/api.Dockerfile", "docker/tools.Dockerfile"]
    nodes = with_delivery(given("api/, web/", files, builds))
    assert by_key(nodes, "build-java")["outputs"] == ["api/", "docker/api.Dockerfile"]
    assert by_key(nodes, "delivery")["outputs"] == [
        "compose.yaml",
        "docker/tools.Dockerfile",
        ".github/workflows/ci.yml",
    ]
    # a module the line leaves out ships no image: its Compose-built Dockerfile stays the delivery node's
    assert by_key(with_delivery(given("api/", files, builds)), "build-react")["outputs"] == ["web/"]


ROOT_JAVA: dict[str, Any] = {"stacks": ["java"], "roots": {"java": ["."]}}


def test_a_root_modules_build_node_owns_dockerfile_and_dockerignore() -> None:
    # delivery-node.test.ts:258
    nodes = with_delivery(given("./", ["Dockerfile"]), **ROOT_JAVA)
    outputs = by_key(nodes, "build-java")["outputs"]
    for o in ("src/main/", "pom.xml", "Dockerfile", ".dockerignore"):
        assert o in outputs
    assert by_key(nodes, "delivery")["outputs"] == ["compose.yaml", ".github/workflows/ci.yml"]
    # without the root component on the line, nothing changes for the build node
    assert "Dockerfile" not in by_key(with_delivery(given("none (a library)"), **ROOT_JAVA), "build-java")["outputs"]


def test_a_root_components_delivery_outputs_never_overlap_the_root_files() -> None:
    # delivery-node.test.ts:270
    nodes = with_delivery(given("./"), **ROOT_JAVA, root_names=[".env.example", "README.md"])
    assert by_key(nodes, "docs")["outputs"] == ["docs/knowledge/", ".env.example", "README.md"]
    for n in nodes:
        if key_of(n["id"]) != "docs":
            assert [x for x in n["outputs"] if x in (".env.example", "README.md")] == []


def test_the_delivery_node_is_linear_in_the_lines_files_and_the_bases() -> None:
    # delivery-node.test.ts:284
    def go(k: int) -> Callable[[], object]:
        files = [f"deploy/f{i}.yml" for i in range(k)]
        base = [f"docker/s{i}/Dockerfile" for i in range(k)]
        d = given(f"api/, web/, {', '.join(files)}", base)
        return lambda: with_delivery(d)

    a = fastest(go(2_000), 5)
    b = fastest(go(16_000), 5)
    assert b < max(a, 0.001) * 32


def test_none_no_delivery_node_the_plan_as_before() -> None:
    # delivery-node.test.ts:308
    none = with_delivery(given("none (a library published to the package registry)"))
    assert not any(n.get("agent") == "release-manager" and n["phase"] == "5" for n in none)
    assert none == with_delivery(None)


def test_a_plan_with_no_deployable_stack_needs_no_line() -> None:
    # delivery-node.test.ts:314
    nodes = with_delivery(
        given(None), stacks=["swift", "kotlin"], plugins=[*NODE_PLUGINS, "sdlc-mobile"],
        roots={"swift": ["ios"], "kotlin": ["android"]},
    )  # fmt: skip
    assert not any(key_of(n["id"]) == "delivery" for n in nodes)


def test_templates_without_a_build_phase_get_no_delivery_node() -> None:
    # delivery-node.test.ts:323
    assert not any(key_of(n["id"]) == "delivery" for n in with_delivery(given(None), template="smoke"))
    assert not any(key_of(n["id"]) == "delivery" for n in with_delivery(given("api/"), template="smoke"))


def test_brownfield_and_upgrade_templates_get_the_delivery_node() -> None:
    # delivery-node.test.ts:331
    assert by_key(with_delivery(given("api/, web/"), mode="brownfield"), "delivery")["phase"] == "5"
    up = with_delivery(given("api/"), mode="upgrade", template="upgrade", plugins=[*NODE_PLUGINS, "sdlc-modernise"])
    assert by_key(up, "delivery")["dependsOn"] == [n["id"] for n in up if key_of(n["id"]).startswith("build-")]


def test_without_the_docs_plugins_phase_6_depends_on_the_build_and_delivery_nodes() -> None:
    # delivery-node.test.ts:344
    nodes = with_delivery(
        given("api/, web/"), plugins=[p for p in NODE_PLUGINS if p not in ("sdlc-docs", "sdlc-design")]
    )
    assert by_key(nodes, "security")["dependsOn"] == [
        by_key(nodes, "build-java")["id"], by_key(nodes, "build-react")["id"], by_key(nodes, "delivery")["id"],
    ]  # fmt: skip


def node_refusal(f: Callable[[], object]) -> str:
    r = thrown(f)
    assert "nothing was written" in r
    assert not SPEC_ID.search(r)
    return r


@pytest.mark.parametrize(
    ("f", "why"),
    [
        (
            lambda: with_delivery(given(None)),
            r"CHG-0001's frozen spec has no delivery: line, and this plan builds java \(api/\) and react \(web/\), "
            r"which ship a container image unless the spec says otherwise: add the line to the module layout of "
            r"docs/specs/CHG-0001/sdd\.md in a re-freeze",
        ),
        (
            lambda: with_delivery(given("api/, lib/")),
            r'"lib/" is not a component: a component is the directory of a module this plan builds with a deployable '
            r"stack \(here api/, web/\)",
        ),
        (lambda: with_delivery(given("./")), r'"\./" is not a component'),
        (
            lambda: with_delivery(given("api/, api/Dockerfile")),
            r'"api/Dockerfile" is N\d+-build-java\'s \(its output api/\)',
        ),
        (
            lambda: with_delivery(given("./, src/test/x.yml"), **ROOT_JAVA),
            r'"src/test/x\.yml" is N\d+-tests-backend\'s',
        ),
        (
            lambda: with_delivery(given("api/, compose.yaml"), root_names=["compose.yaml"]),
            r'"compose\.yaml" is on the root',
        ),
        (
            lambda: with_delivery(given("api/, payments-web:web/")),
            r'"payments-web:web/" names another repository, and this change has one',
        ),
        (
            lambda: with_delivery(given("./"), roots={"java": ["."], "react": ["."]}),
            r"two deployable modules at the repository root \(java and react\): one image per directory",
        ),
    ],
)
def test_the_refusals_of_the_delivery_line_against_the_plan(f: Callable[[], object], why: str) -> None:
    # delivery-node.test.ts:420 (the eight `cases`)
    assert re.search(why, node_refusal(f))


def test_names_the_lines_form_for_the_lines_own_problems() -> None:
    # delivery-node.test.ts:427
    assert "the delivery: line is one line of the module layout" in thrown(lambda: with_delivery(given("api/, lib/")))
    assert "delivery: none (<reason>) for a change that ships no image" in thrown(lambda: with_delivery(given(None)))


def test_refuses_a_component_while_sdlc_release_is_not_enabled() -> None:
    # delivery-node.test.ts:436 ("harness init" is "sdlc init" here)
    r = thrown(lambda: with_delivery(given("api/, web/"), plugins=[p for p in NODE_PLUGINS if p != "sdlc-release"]))
    assert (
        "the frozen spec's delivery: line names api/, web/, and the release-manager who writes their delivery files "
        "is not enabled: enable the sdlc-release plugin (sdlc init)"
    ) in r
    assert "or say delivery: none (<reason>) in a re-freeze; nothing was written" in r
    assert not SPEC_ID.search(r)


def test_refuses_a_component_while_release_manager_is_in_no_roster() -> None:
    # delivery-node.test.ts:447
    r = thrown(lambda: with_delivery(given("api/, web/", rm=False)))
    assert (
        "release-manager is in neither the squad's roster nor the platform's shared teams: add it to the platform's "
        "shared teams (sharedTeams.release.agents) or the squad's roster"
    ) in r
    assert not SPEC_ID.search(r)


def test_the_root_lines_own_check_names_the_delivery_node_for_a_default_file() -> None:
    # delivery-node.test.ts:455
    assert re.search(
        r"CHG-0001's root: line lists compose\.yaml, which N\d+-delivery owns",
        thrown(lambda: with_delivery(given("api/, web/"), root_names=["compose.yaml"])),
    )
    assert re.search(
        r"root: line lists \.dockerignore, which N\d+-build-java owns",
        thrown(lambda: with_delivery(given("./"), **ROOT_JAVA, root_names=[".dockerignore"])),
    )


def test_refuses_a_root_components_dockerfile_on_the_line() -> None:
    # delivery-node.test.ts:480
    assert re.search(
        r'"Dockerfile" is N\d+-build-java\'s \(its output Dockerfile\)',
        node_refusal(lambda: with_delivery(given("./, Dockerfile"), **ROOT_JAVA)),
    )
    assert re.search(
        r'"\.dockerignore" is N\d+-build-java\'s',
        node_refusal(lambda: with_delivery(given("./, .dockerignore"), **ROOT_JAVA)),
    )


def test_refuses_on_the_line_a_dockerfile_a_compose_service_builds_from_a_component() -> None:
    # delivery-node.test.ts:489
    d = given(
        "api/, web/, docker/api.Dockerfile",
        ["compose.yaml", "docker/api.Dockerfile"],
        [ComposeBuild("api", "api", "docker/api.Dockerfile")],
    )
    assert re.search(
        r'"docker/api\.Dockerfile" is N\d+-build-java\'s \(its output docker/api\.Dockerfile\)',
        node_refusal(lambda: with_delivery(d)),
    )


def test_moves_only_a_dockerfile_the_base_has() -> None:
    # delivery-node.test.ts:499
    d = given(
        "api/, web/",
        [".github/workflows/build.yml", "compose.yaml", "docker/gone.Dockerfile"],
        [
            ComposeBuild("api", "api", ".github/workflows/build.yml"),
            ComposeBuild("web", "web", "README.md"),
            ComposeBuild("web2", "web", "docker/missing.Dockerfile"),
        ],
    )
    nodes = with_delivery(d)
    assert by_key(nodes, "build-java")["outputs"] == ["api/"]
    assert by_key(nodes, "build-react")["outputs"] == ["web/"]
    assert by_key(nodes, "delivery")["outputs"] == [
        ".github/workflows/build.yml",
        "compose.yaml",
        "docker/gone.Dockerfile",
    ]
    assert d.notes == [
        "3 Compose builds at the base name a path that is no Dockerfile there (api: .github/workflows/build.yml, web: "
        "README.md, web2: docker/missing.Dockerfile): no build node takes them"
    ]


def test_leaves_out_and_counts_base_delivery_files_with_odd_paths() -> None:
    # delivery-node.test.ts:522
    d = given("api/, web/", ["deploy/my*.Dockerfile", ".github/agents/Dockerfile", "deploy/Dockerfile"])
    assert by_key(with_delivery(d), "delivery")["outputs"] == [
        "deploy/Dockerfile", "compose.yaml", ".github/workflows/ci.yml",
    ]  # fmt: skip
    assert d.notes == [
        '2 delivery files at the base are left out of the delivery node\'s outputs: ".github/agents/Dockerfile" is a '
        'harness file; "deploy/my*.Dockerfile" is not a plain path (letters, digits and . _ - @ + separated by /)'
    ]


def test_names_the_directory_two_deployable_modules_share() -> None:
    # delivery-node.test.ts:537
    assert re.search(
        r"two deployable modules in app/ \(java and react\): one image per directory",
        node_refusal(lambda: with_delivery(given("app/"), roots={"java": ["app"], "react": ["app"]})),
    )


def test_a_file_entry_naming_a_directory_a_node_owns() -> None:
    # delivery-node.test.ts:544
    assert re.search(
        r'"api" is N\d+-\S+\'s \(its output api/[^)]*\): a component directory ends in /',
        node_refusal(lambda: with_delivery(given("web/, api"))),
    )


def test_says_a_reason_may_hold_no_parentheses() -> None:
    # delivery-node.test.ts:550
    assert "none's reason holds no parentheses: none (<reason>)" in line_refusal("delivery: none (a lib (v2))\n")


def test_the_delivery_node_is_linear_in_the_modules_and_their_builds() -> None:
    # delivery-node.test.ts:556
    def go(k: int) -> Callable[[], object]:
        dirs = [f"m{i}" for i in range(k)]
        d = given(
            ", ".join(f"{x}/" for x in dirs),
            [*(f"docker/{x}.Dockerfile" for x in dirs), *(f"other/{x}/Dockerfile" for x in dirs)],
            [ComposeBuild(x, x, f"docker/{x}.Dockerfile") for x in dirs],
        )
        return lambda: with_delivery(d, stacks=["java"], roots={"java": dirs})

    a = fastest(go(250))
    b = fastest(go(2_000))
    assert b < max(a, 0.001) * 32


def test_an_old_plan_still_validates_when_release_manager_produces_delivery_valid() -> None:
    # delivery-node.test.ts:583
    agents = {**CATALOGUE.agents, "release-manager": AgentGates(must_pass=(), produces=("delivery-valid",))}
    old = replace(CATALOGUE, agents=agents)
    assert check_plan(whole(with_delivery(given("none (a library)"))), old) == []
    assert check_plan(whole(with_delivery(given("api/, web/"))), old) == []


def test_the_delivery_node_is_linear_in_compose_builds_that_share_one_context() -> None:
    # delivery-node.test.ts:621
    def go(k: int) -> Callable[[], object]:
        files = [f"docker/s{i}.Dockerfile" for i in range(k)]
        d = given("api/, web/", files, [ComposeBuild(f"s{i}", "api", f) for i, f in enumerate(files)])
        return lambda: with_delivery(d)

    a = fastest(go(2_000))
    b = fastest(go(16_000))
    assert b < max(a, 0.001) * 32


def test_a_compose_build_inside_its_component_is_no_missing_dockerfile() -> None:
    # delivery-node.test.ts:645
    d = given("api/, web/", ["compose.yaml"], [ComposeBuild("api", "api", "api/Dockerfile.dev")])
    with_delivery(d)
    assert d.notes == []


def test_says_a_component_directory_ends_in_a_slash_only_for_a_component() -> None:
    # delivery-node.test.ts:655
    assert re.search(
        r'"web/src" is N\d+-\S+\'s \(its output web/\): a component\'s own files stay its build node\'s',
        thrown(lambda: with_delivery(given("api/, web/src"))),
    )


# --- delivery-defs.test.ts: the definitions state the delivery: line as plan extend reads it -----------------------


def test_spec_author_states_the_delivery_lines_form() -> None:
    # delivery-defs.test.ts:173 (rewritten wording, REQ-RUN-014: no prompt names a `harness` command)
    text = flat("agents/sdlc-core/spec-author.md")
    for pattern in (
        r"When the change builds a deployable stack \(a Java, \.NET, Go, Python or Ruby module, or a React web app; "
        r"never a mobile app\), write one more line of the module layout",
        r"`none \(<reason>\)` when the change ships no container image",
        r"each component directory that ships an image, ending in `/` \(`\./` for a module at the repository root\)",
        r"`<repo>:<dir>/` or `<repo>:<file>`",
        r"Never list a component's own `Dockerfile` or `\.dockerignore`",
        r"files with no directory \(a change that ships no image says `none`\)",
        r"extending the plan refuses a change that builds a deployable stack whose spec has no such line",
        r"and never a delivery file: a root component's `Dockerfile` and `\.dockerignore` are its build node's \(the "
        r"`\./` entry on the `delivery:` line names the component; never list them by name\), and the root Compose "
        r"file such as `compose\.yaml` goes on the `delivery:` line",
        r"holds a `\.` or `\.\.` segment or a `\\`",
    ):
        assert re.search(pattern, text), pattern


def test_spec_authors_delivery_example_is_a_line_plan_extend_reads() -> None:
    # delivery-defs.test.ts:194
    example = "delivery: api/, web/, compose.yaml, .github/workflows/ci.yml"
    assert f"for example {example} (" in flat("agents/sdlc-core/spec-author.md")
    assert delivery_line(f"# SDD\n\n{example}\n", "sdd.md") == DeliveryLine(
        "entries",
        entries=(
            DeliveryEntry("api/", True),
            DeliveryEntry("web/", True),
            DeliveryEntry("compose.yaml", False),
            DeliveryEntry(".github/workflows/ci.yml", False),
        ),
    )


def test_the_critics_spec_rubric_fails_a_deployable_spec_without_the_line() -> None:
    # delivery-defs.test.ts:211
    text = flat("agents/sdlc-core/critic.md")
    for pattern in (
        r"\*\*The `delivery:` line\*\* \(`sdd\.md`\)",
        r"is a major finding \(extending the plan refuses the spec, or a service ships with no image\): no "
        r"`delivery:` line in such a spec",
        r"`none` without a reason, or `none` for a change whose requirements or design deploy a service or web app",
        r"a path that starts with `/`, holds a `\.` or `\.\.` segment or a `\\` or is no plain path \(a glob\), a path "
        r"under `\.harness/` or `\.git/`",
        r"a file a tests or build node owns \(a module's build file\)",
        r"A root component's `Dockerfile` and `\.dockerignore` are its build node's \(the `\./` entry on `delivery:` "
        r"names the component\), and the root Compose file such as `compose\.yaml` belongs on the `delivery:` line: "
        r"either on `root:` is the major finding",
    ):
        assert re.search(pattern, text), pattern


# The migration and upgrade templates' later nodes. Upstream runs these through init, plan create and plan extend
# (equivalence.test.ts's and upgrade.test.ts's helpers); ported as pure later_nodes cases on the same plugins, stacks
# and squad, since init and the characterisation and recipe commands are not ported here.
# The front nodes are planned with the SMEs; `owners` is the squad later_nodes reads (equivalence.test.ts's smes: false
# removes the squad's smes after B4/B6 were planned, so extend must refuse the approval node).
MODERNISE = ["sdlc-core", "sdlc-reverse", "sdlc-docs", "sdlc-design", "sdlc-quality", "sdlc-modernise"]
UPGRADE_PLUGINS = ["sdlc-core", "sdlc-reverse", "sdlc-docs", "sdlc-design", "sdlc-quality", "sdlc-backend"]
NO_SMES = GateOwners(product_owners=("@po",), tech_leads=("@tl",))


def modern(
    template: str, plugins: list[str], owners: GateOwners = EDGE_OWNERS, mode: str = "brownfield"
) -> list[dict[str, Any]]:
    p = {
        **node_plan(),
        "mode": template if mode == "brownfield" else mode,
        "template": template,
        "nodes": front_nodes("CHG-0001", mode, None if mode == "greenfield" else template, EDGE_OWNERS, CATALOGUE),
    }
    if mode == "greenfield":
        del p["template"]
    config = {"version": 1, "profile": "lite", "plugins": plugins, "stacks": ["java"]}
    return later_nodes(p, config, owners, catalogue=CATALOGUE, roots={"java": ["."]}, built=lambda _s, _r: True)


def maybe_key(nodes: list[dict[str, Any]], k: str) -> dict[str, Any] | None:
    return next((n for n in nodes if key_of(n["id"]) == k), None)


def test_migration_extend_adds_the_parallel_run_plan_the_smes_approval_and_the_cutover() -> None:
    # equivalence.test.ts:217
    nodes = modern("migration", MODERNISE)
    prp, pra, cut = (by_key(nodes, k) for k in ("parallel-run-plan", "parallel-run-approval", "cutover"))
    assert (prp["kind"], prp["agent"], prp["phase"], prp["gates"]) == (
        "agent", "characterisation-tester", "6", ["critic-verdict"],
    )  # fmt: skip
    assert ".harness/changes/CHG-0001/evidence/parallel-run-plan/" in prp["outputs"]
    assert (pra["kind"], pra["phase"], pra["gates"], pra["approvers"], pra["dependsOn"]) == (
        "human-gate", "6", ["parallel-run-approval"], ["@sme"], [prp["id"]],
    )  # fmt: skip
    assert (cut["agent"], cut["phase"], cut["dependsOn"]) == ("characterisation-tester", "7", [pra["id"]])
    assert {"critic-verdict", "equivalence"} <= set(cut["gates"])


def test_refuses_the_approval_node_without_smes_and_an_upgrade_plan_has_no_cutover() -> None:
    # equivalence.test.ts:244
    with pytest.raises(UsageError, match="no approvers for parallel-run-approval: add smes to the squad's gateOwners"):
        modern("migration", MODERNISE, NO_SMES)
    up = modern("upgrade", MODERNISE)
    assert maybe_key(up, "cutover") is None
    assert maybe_key(up, "parallel-run-approval") is None


def test_an_upgrade_plans_java_build_is_the_upgrade_engineers_a_greenfield_plan_keeps_the_coder() -> None:
    # upgrade.test.ts:189
    build = next(n for n in modern("upgrade", [*MODERNISE, "sdlc-backend"]) if n["phase"] == "5")
    assert (build["agent"], build["phase"]) == ("upgrade-engineer", "5")
    assert {"critic-verdict", "security"} <= set(build["gates"])
    assert build["description"].startswith("Upgrade the java build: the upgrade recipe first")
    green = next(n for n in modern("greenfield", [*MODERNISE, "sdlc-backend"], mode="greenfield") if n["phase"] == "5")
    assert (green["agent"], green["phase"]) == ("java-engineer", "5")
    # a migration plan's build is unchanged too
    migration = next(n for n in modern("migration", [*MODERNISE, "sdlc-backend"]) if n["phase"] == "5")
    assert (migration["agent"], migration["phase"]) == ("java-engineer", "5")


def test_refuses_an_upgrade_plans_java_build_without_the_sdlc_modernise_plugin() -> None:
    # upgrade.test.ts:200 (the message names sdlc init, not harness init)
    with pytest.raises(UsageError) as e:
        modern("upgrade", UPGRADE_PLUGINS)
    assert str(e.value) == (
        "an upgrade plan's java build is the upgrade engineer's: enable the sdlc-modernise plugin; run sdlc init "
        "--mode brownfield --template upgrade (it enables the plugins and squad roles this work needs) and merge "
        "what it writes through a reviewed PR"
    )


def test_the_migration_refusal_names_sdlc_init_with_the_plans_mode_and_template() -> None:
    # init-plugins.test.ts:469
    owners = GateOwners(product_owners=("@po",), tech_leads=("@po",), smes=("@sme",))
    p = {**node_plan(), "mode": "migration", "template": "migration",
         "nodes": front_nodes("CHG-0001", "brownfield", "migration", owners, CATALOGUE)}  # fmt: skip
    config = {"version": 1, "profile": "lite", "plugins": ["sdlc-core", "sdlc-backend"], "stacks": ["java"]}
    with pytest.raises(UsageError) as e:
        later_nodes(p, config, owners, catalogue=CATALOGUE)
    assert str(e.value) == (
        "a migration plan needs the sdlc-modernise plugin (its cutover is the characterisation tester's); run sdlc "
        "init --mode brownfield --template migration (it enables the plugins and squad roles this work needs) and "
        "merge what it writes through a reviewed PR"
    )
