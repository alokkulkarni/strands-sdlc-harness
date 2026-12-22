"""plan md, a build node's plan file and the `Harness-Node:` line (REQ-ORC-013; carried SDD 02 §13, D-32).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-md.test.ts` 113-663, 715, 750, 788 and 848 (DEV-118 claim
and next, D-32 complete), 917, 937 and 955 (claim's halves), and `node-trailer.test.ts`. `plan complete` asks
`build_node_problems` (prefixed `${id}: `, as upstream) and `plan claim` asks `plan_file_problem`; most cases ask the
library directly. Not here: 971 (dispatch to copilot-cloud: Copilot surfaces are withdrawn, D-01 and carried
REQ-PLT-002) and the three-level (D-48) branches (`test_branches.py`). Upstream extends the plan with `harness plan
extend`; the fixture adds a phase 4 node and two build nodes by hand, as `plan extend` lays them out (java at the root,
the React app in web/). The DEV-181 cases (`plan-reopen.test.ts` 351, 391) are ported at the library level here:
their code is `build_node_problems`'s.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from scratch import GIT, IDENTITY, git, onboarded, put, read
from sdlc_core.load import parse_frontmatter
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import git as strict_git
from sdlc_state.node_trailer import messages_of, nodes_named
from sdlc_state.plan_claim import claim, release
from sdlc_state.plan_complete import complete
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import check_plan, next_nodes
from sdlc_state.plan_md import (
    assert_chain_metadata,
    build_node_problems,
    build_nodes,
    hashes,
    is_plan_build_node,
    plan_file_problem,
    plan_md,
)
from test_plan_claim import CATALOGUE, edit, plan

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")

CHANGE = "CHG-0001"
CHG = f".harness/changes/{CHANGE}"
PLAN = f"{CHG}/plan.json"
FREEZE = f"{CHG}/spec-freeze.json"
SPEC = f"docs/specs/{CHANGE}"
SDD_NO_IMAGE = "# SDD\n\ndelivery: none (a test fixture that ships no image)\n"
QA, JAVA, REACT = "N06-tests-web", "N07-build-java", "N08-build-react"
SESSION = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
SECTIONS = ("Files", "Order", "Risks", "Proof", "Departures")
FULL = {
    "Files": "- `web/src/Statements.tsx`\n- `web/src/api.ts`",
    "Order": "1. API client\n2. Component",
    "Risks": "Pagination of large lists.",
    "Proof": "web/src/Statements.test.tsx (REQ-STM-001 AC-1); critic-verdict",
}
JAVA_PLAN = {**FULL, "Files": "- `src/main/java/Statements.java`"}


@pytest.fixture(autouse=True)
def no_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test starts without the squad session a run or the person's shell may have set: plan md mints one."""
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)


def agent_node(node_id: str, agent: str, phase: str, depends_on: list[str], **extra: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "kind": "agent",
        "agent": agent,
        "phase": phase,
        "inputs": [],
        "outputs": [],
        "dependsOn": depends_on,
        "gates": ["critic-verdict"],
        "status": "pending",
        **extra,
    }


def save(repo: Path, p: Any) -> None:
    put(repo, PLAN, json.dumps(p, indent=2))


def commit(repo: Path, message: str, *more: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message, *(arg for m in more for arg in ("-m", m)))


@pytest.fixture
def planned(tmp_path: Path) -> Callable[[], Path]:
    """A new onboarded repository with CHG-0001 "Statements" planned by @dev, each in its own folder."""
    n = count()

    def make() -> Path:
        repo, _ = onboarded(tmp_path / f"scratch-{next(n)}", remote=False)
        plan_create(repo, PlanCreateOptions(title="Statements", requested_by="@dev"), catalogue=CATALOGUE)
        put(repo, ".gitignore", ".harness/tmp/\n")  # as init writes it: the session cache is never committed
        commit(repo, "chore: ignore the scratch folder (fixture)")
        return repo

    return make


@pytest.fixture
def extended(planned: Callable[[], Path]) -> Callable[..., Path]:
    """Upstream's `extended`: the requirements and SDD written, phases 0-2 complete and frozen, then the plan extended
    with a phase 4 web-qa node and two build nodes (java at the root, the React app in web/); a smoke plan's extension
    builds nothing (one phase 3 node)."""

    def make(*, smoke: bool = False) -> Path:
        repo = planned()
        put(repo, f"{SPEC}/requirements.md", "## REQ-STM-001 List\n- AC-1: lists\n")
        put(repo, f"{SPEC}/sdd.md", SDD_NO_IMAGE)
        put(repo, FREEZE, '{"fixture": "a freeze record"}\n')
        p = plan(repo)
        p["specFreeze"] = FREEZE
        for n in p["nodes"]:
            n["status"] = "complete"
        if smoke:
            p["nodes"].append(agent_node("N06-design", "spec-author", "3", ["N04-spec-freeze"]))
        else:
            p["nodes"] += [
                agent_node(QA, "web-qa", "4", ["N04-spec-freeze"], gates=["critic-verdict", "tests-red-first"]),
                agent_node(JAVA, "java-engineer", "5", [QA], outputs=["src/main/java/"], description="The API."),
                agent_node(REACT, "react-engineer", "5", [QA], outputs=["web/src/"], description="The | page\nof it."),
            ]
        assert check_plan(p, CATALOGUE) == []
        save(repo, p)
        commit(repo, "chore: frozen and extended (fixture)")
        return repo

    return make


def md(repo: Path, **authors: Any) -> Any:
    """`sdlc plan md --agent orchestrator --run-id o1` unless other authors are given."""
    return plan_md(repo, catalogue=CATALOGUE, **(authors or {"agent": "orchestrator", "run_id": "o1"}))


def build_ids(repo: Path) -> list[str]:
    """The phase 5 nodes' ids, as plan complete passes them."""
    return [n["id"] for n in plan(repo)["nodes"] if n["phase"] == "5"]


def problems(repo: Path, node_id: str) -> list[str]:
    """What plan complete refuses a build node for (its plan file and its departures)."""
    return build_node_problems(repo, CHANGE, node_id, "develop", build_ids(repo))


def sections(fill: dict[str, str]) -> str:
    return "\n".join(f"## {s}\n\n{fill.get(s, '')}\n" for s in SECTIONS)


def fill(repo: Path, node_id: str, body: dict[str, str]) -> None:
    """Fills a node's plan file body, keeping its frontmatter (uncommitted)."""
    path = f"{SPEC}/plan/{node_id}.md"
    text = read(repo, path)
    front = text[: text.index("\n---\n") + 5]
    put(repo, path, f"{front}\n# {node_id}\n\n{sections(body)}")


def take(repo: Path, node_id: str, run_id: str) -> None:
    claim(repo, node_id, run_id=run_id, executor="claude-code", catalogue=CATALOGUE)


def readied(repo: Path) -> None:
    """Every node before the build complete (fixture), committed with whatever else is in the work tree."""

    def earlier(p: Any) -> None:
        for n in p["nodes"]:
            if int(n["phase"]) < 5:
                n["status"] = "complete"

    edit(repo, earlier, "chore: earlier phases done (fixture)")


def claimed(repo: Path) -> str:
    """Makes every node before the build complete, then claims the react build node."""
    readied(repo)
    take(repo, REACT, "r1")
    return REACT


def code(repo: Path, *files: str) -> None:
    for f in files:
        put(repo, f, f"export const x = {len(f)};\n")


STATEMENTS = ("web/src/Statements.tsx", "web/src/api.ts")


def front_of(text: str) -> Any:
    front, _ = parse_frontmatter(text)
    return front


# --- harness plan md --------------------------------------------------------------------------------------------------


# plan-md.test.ts 113
def test_writes_plan_md_index_and_one_plan_file_per_build_node_with_chain_metadata(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    r = md(repo)
    ids = [n["id"] for n in build_nodes(plan(repo))]
    assert ids == [JAVA, REACT]
    assert r.index == f"{SPEC}/plan.md"
    assert r.written == [f"{SPEC}/plan/{i}.md" for i in ids]
    assert (r.kept, r.removed) == ([], [])
    index = read(repo, f"{SPEC}/plan.md")
    front = front_of(index)
    assert validate_schema("artifact-frontmatter", front).issues == []
    assert front["stage"] == "plan"
    assert front["changeId"] == CHANGE
    assert [u["path"] for u in front["upstream"]] == [f"{SPEC}/requirements.md", f"{SPEC}/sdd.md"]
    [author] = front["authors"]
    assert re.fullmatch(r"SQS-default-[0-9A-HJKMNP-TV-Z]{26}", author.pop("squadSessionId"))
    assert author == {"changeId": CHANGE, "agent": "orchestrator", "agentRunId": "o1"}
    assert "# Implementation plan — CHG-0001: Statements" in index
    # a description's pipe and line break stay inside its table cell
    assert f"| {REACT} | react-engineer | The \\| page of it. | [plan/{REACT}.md](plan/{REACT}.md) |" in index
    for i in ids:
        assert f"[plan/{i}.md](plan/{i}.md)" in index
        node = read(repo, f"{SPEC}/plan/{i}.md")
        nf = front_of(node)
        assert validate_schema("artifact-frontmatter", nf).issues == []
        assert nf["stage"] == "plan-node"
        for s in SECTIONS:
            assert f"## {s}\n" in node
    assert f"# {JAVA} — java-engineer\n\nThe API.\n" in read(repo, f"{SPEC}/plan/{JAVA}.md")


# plan-md.test.ts 138
def test_re_running_keeps_what_coders_wrote_adds_new_nodes_files_and_removes_dropped_ones(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    fill(repo, REACT, FULL)
    written = read(repo, f"{SPEC}/plan/{REACT}.md")
    p = plan(repo)
    p["nodes"] = [n for n in p["nodes"] if n["id"] != JAVA]
    save(repo, p)
    r = md(repo)
    assert read(repo, f"{SPEC}/plan/{REACT}.md") == written
    assert not (repo / f"{SPEC}/plan/{JAVA}.md").exists()
    assert JAVA not in read(repo, f"{SPEC}/plan.md")
    assert (r.written, r.kept, r.removed) == ([], [f"{SPEC}/plan/{REACT}.md"], [f"{SPEC}/plan/{JAVA}.md"])


# plan-md.test.ts 153
def test_a_smoke_plan_has_an_empty_index_authors_are_required(extended: Callable[..., Path]) -> None:
    repo = extended(smoke=True)
    with pytest.raises(UsageError, match="plan md needs its authors"):
        plan_md(repo, catalogue=CATALOGUE)
    r = md(repo, author=["@tl"])
    assert (r.written, r.kept, r.removed) == ([], [], [])
    index = read(repo, f"{SPEC}/plan.md")
    assert "No build nodes" in index
    assert not (repo / f"{SPEC}/plan").exists()
    # a login is quoted in the frontmatter (a plain `@` starts no YAML scalar) and reads back as written
    assert front_of(index)["authors"] == [{"login": "@tl"}]
    assert validate_schema("artifact-frontmatter", front_of(index)).issues == []


# --- plan complete: a build node's plan file --------------------------------------------------------------------------


# plan-md.test.ts 165
def test_refuses_an_empty_files_order_risks_or_proof_section(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, {**FULL, "Order": "<!-- later -->"})
    commit(repo, "docs(plan): react node")
    assert problems(repo, node_id) == [f"plan/{node_id}.md has an empty Order section"]
    fill(repo, node_id, {"Files": FULL["Files"]})
    assert problems(repo, node_id) == [
        f"plan/{node_id}.md has an empty {s} section" for s in ("Order", "Risks", "Proof")
    ]


# plan-md.test.ts 176
def test_refuses_a_code_commit_before_the_commit_that_filled_the_plan_file(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    first = git(repo, "rev-parse", "HEAD")
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): react node, afterwards")
    assert problems(repo, node_id) == [f"first code commit {first[:7]} precedes the commit that filled its plan file"]


# plan-md.test.ts 192
def test_refuses_unrecorded_departures_both_ways_recorded_ones_pass_to_the_gates(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, {**FULL, "Files": f"{FULL['Files']}\n- `web/src/unused.ts`"})
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS, "web/src/hooks.ts")
    commit(repo, "feat(web): statements")
    found = problems(repo, node_id)
    assert "web/src/hooks.ts changed but is not under Files or Departures" in found
    assert "web/src/unused.ts is under Files but the node did not change it" in found
    fill(
        repo,
        node_id,
        {
            **FULL,
            "Files": f"{FULL['Files']}\n- `web/src/unused.ts`",
            "Departures": "- `web/src/hooks.ts`: a shared hook the plan missed\n"
            "- `web/src/unused.ts`: not needed after all",
        },
    )
    commit(repo, "docs(plan): departures")
    assert problems(repo, node_id) == []


# plan-md.test.ts 218 (the library half: plan complete asks only a build node)
def test_other_nodes_are_not_held_to_plan_files(extended: Callable[..., Path]) -> None:
    repo = extended()
    p = plan(repo)
    qa = next(n for n in p["nodes"] if n["phase"] == "4")
    assert not is_plan_build_node(qa)
    assert plan_file_problem(repo, CHANGE, qa) is None
    # a phase 5 human gate (a build node's cross-squad approval) is no build node either
    assert not is_plan_build_node({**qa, "phase": "5", "kind": "human-gate"})
    assert is_plan_build_node(next(n for n in p["nodes"] if n["id"] == REACT))
    take(repo, qa["id"], "q1")


# --- plan md edges (coverage top-up) ----------------------------------------------------------------------------------


# plan-md.test.ts 232
def test_agent_needs_run_id_an_invalid_agent_id_is_not_valid_chain_metadata(extended: Callable[..., Path]) -> None:
    repo = extended()
    with pytest.raises(UsageError, match="--agent and --run-id go together"):
        md(repo, agent="orchestrator")
    with pytest.raises(UsageError, match="--agent and --run-id go together"):
        md(repo, run_id="o1")
    with pytest.raises(UsageError, match="--agent and --run-id go together"):
        md(repo, agent="", run_id="o1")  # an empty value is no value, as upstream reads it
    md(repo, agent="", run_id="", author=["@tl"])
    assert front_of(read(repo, f"{SPEC}/plan.md"))["authors"] == [{"login": "@tl"}]
    (repo / f"{SPEC}/plan.md").unlink()
    with pytest.raises(RefusedError, match=r"plan\.md frontmatter is not valid chain metadata"):
        md(repo, agent="Orchestrator!", run_id="o1")
    assert not (repo / f"{SPEC}/plan.md").exists()


# plan-md.test.ts 242
def test_a_build_node_without_a_plan_file_is_refused_a_plan_filled_before_the_claim_and_a_directory_pass(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    readied(repo)
    # since DEV-142 the claim needs the committed plan file: written, claimed, then removed (fixture)
    md(repo)
    commit(repo, "docs(plan): plan md")
    take(repo, REACT, "r1")
    git(repo, "rm", "-q", f"{SPEC}/plan/{REACT}.md")
    commit(repo, "chore: the plan file removed (fixture)")
    assert problems(repo, REACT) == [f"plan/{REACT}.md is missing: run sdlc plan md"]

    repo2 = extended()
    md(repo2)
    fill(repo2, REACT, {**FULL, "Files": "- `web/src/`"})
    node_id = claimed(repo2)
    code(repo2, "web/src/Statements.tsx")
    commit(repo2, "feat(web): statements")
    assert problems(repo2, node_id) == []


# --- plan md / plan complete: review findings -------------------------------------------------------------------------


# plan-md.test.ts 277
def test_a_merge_from_the_base_branch_is_not_the_nodes_work_a_worktree_branch_merged_back_is(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    branch = git(repo, "branch", "--show-current")
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): react node")
    git(repo, "switch", "-q", "-c", "wt/react")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements (worktree)")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", "wt/react")
    git(repo, "switch", "-q", "develop")
    put(repo, "other/hotfix.txt", "hotfix\n")
    commit(repo, "fix: hotfix on develop")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", "develop")
    assert problems(repo, node_id) == []


# plan-md.test.ts 298
def test_a_departure_is_named_exactly_not_by_a_longer_path_that_contains_it(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, {**FULL, "Departures": "- `web/src/hooks.ts.orig`: an old copy"})
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS, "web/src/hooks.ts")
    commit(repo, "feat(web): statements")
    assert "web/src/hooks.ts changed but is not under Files or Departures" in problems(repo, node_id)


# plan-md.test.ts 314 (DEV-205)
def test_a_departures_item_names_every_path_in_its_list_never_one_in_its_reason(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    departures = [
        "- `web/src/a.ts`, `web/src/b.ts` and `web/src/c.ts`: generated files written by hand",
        "- `web/src/d.ts`, and `web/src/e.ts`: shared helpers",
        "- `web/src/f.ts` (used by `web/src/g.ts` and `web/src/h.ts`): a test helper",
        "- `web/src/i.ts`: same reason as `web/src/j.ts`",
    ]
    fill(repo, node_id, {**FULL, "Departures": "\n".join(departures)})
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS, *(f"web/src/{f}.ts" for f in "abcdefghij"))
    commit(repo, "feat(web): statements")
    out = "\n".join(problems(repo, node_id))
    for f in "abcdefi":
        assert f"web/src/{f}.ts changed" not in out
    # a path in the parenthesis or the reason is not departed
    for f in "ghj":
        assert f"web/src/{f}.ts changed but is not under Files or Departures" in out


# plan-md.test.ts 341
def test_the_nodes_own_plan_file_listed_under_files_counts_as_changed_when_the_node_changed_it(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, {**FULL, "Files": f"{FULL['Files']}\n- `{SPEC}/plan/{node_id}.md`"})
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, node_id) == []


# plan-md.test.ts 354 (critic round 1, F-15)
def test_the_nodes_own_plan_file_listed_under_files_and_not_changed_after_the_claim_is_not_refused(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    readied(repo)
    md(repo)
    fill(repo, REACT, {**FULL, "Files": f"{FULL['Files']}\n- `{SPEC}/plan/{REACT}.md`"})
    commit(repo, "docs(plan): plan md and the react node's plan, before the claim")
    take(repo, REACT, "r1")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, REACT) == []


# plan-md.test.ts 371
def test_files_takes_list_items_of_paths_a_glob_or_a_bare_line_is_refused(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, {**FULL, "Files": "- `web/src/*.tsx`\nweb/src/api.ts"})
    commit(repo, "docs(plan): react node")
    assert problems(repo, node_id) == [
        "web/src/*.tsx: globs are not supported under Files; list paths (a directory ends with /)",
        'Files lists paths as list items (- `path`); not: "web/src/api.ts"',
    ]


# plan-md.test.ts 382
def test_reads_a_plan_file_with_crlf_line_endings_and_a_heading_with_trailing_text(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, FULL)
    path = f"{SPEC}/plan/{node_id}.md"
    (repo / path).write_bytes(
        read(repo, path).replace("## Files\n", "## Files (planned)\n").replace("\n", "\r\n").encode()
    )
    commit(repo, "docs(plan): react node (CRLF)")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, node_id) == []


# plan-md.test.ts 400
def test_a_node_that_edits_another_nodes_plan_file_is_flagged(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS)
    put(repo, f"{SPEC}/plan/{JAVA}.md", f"{read(repo, f'{SPEC}/plan/{JAVA}.md')}\nedited by react\n")
    commit(repo, "feat(web): statements")
    assert f"{SPEC}/plan/{JAVA}.md changed but is not under Files or Departures" in problems(repo, node_id)


# not upstream: the repository's content is data (CLAUDE.md 19), so a committed link never sends plan md's writes, or
# its removal of a dropped node's file, outside the repository
@pytest.mark.parametrize("link", [f"{SPEC}/plan", f"{SPEC}/plan.md", f"{SPEC}/plan/{REACT}.md"])
def test_plan_md_refuses_to_write_or_remove_through_a_symbolic_link(
    extended: Callable[..., Path], tmp_path: Path, link: str
) -> None:
    repo = extended()
    outside = tmp_path / "outside"
    outside.mkdir()
    keep = outside / "N99-dropped.md"
    keep.write_text("---\nstage: plan-node\n---\n", encoding="utf-8")
    target = outside if link.endswith("/plan") else outside / "target.md"
    (repo / link).parent.mkdir(parents=True, exist_ok=True)
    (repo / link).symlink_to(target)
    with pytest.raises(RefusedError, match="is a symbolic link; plan md writes only regular files in the repository"):
        md(repo)
    assert sorted(p.name for p in outside.iterdir()) == ["N99-dropped.md"]


# plan-md.test.ts 420
def test_plan_md_refuses_before_plan_extend_and_without_requirements_or_sdd_keeps_notes_that_are_not_node_files(
    planned: Callable[[], Path], extended: Callable[..., Path]
) -> None:
    early = planned()
    with pytest.raises(RefusedError, match="the plan has no nodes past phase 2"):
        md(early)

    ext = extended()
    git(ext, "rm", "-q", f"{SPEC}/sdd.md")
    commit(ext, "chore: no sdd")
    with pytest.raises(RefusedError, match=r"docs/specs/CHG-0001/sdd\.md is missing: plan files follow it"):
        md(ext)

    keep = extended()
    md(keep)
    put(keep, f"{SPEC}/plan/notes.md", "# Notes\n")
    put(keep, f"{SPEC}/plan/broken.md", "---\nstage: [plan-node\n---\n\nnot YAML\n")
    put(keep, f"{SPEC}/plan/list.md", "---\n- plan-node\n---\n\na list\n")
    put(keep, f"{SPEC}/plan/other.md", "---\nstage: plan\n---\n\nanother stage\n")
    (keep / f"{SPEC}/plan/folder.md").mkdir()
    md(keep)
    for f in ("notes.md", "broken.md", "list.md", "other.md", "folder.md"):
        assert (keep / f"{SPEC}/plan/{f}").exists(), f


# --- plan complete: commits on a worktree branch ----------------------------------------------------------------------


# plan-md.test.ts 446
def test_code_before_the_plan_in_a_worktree_merged_back_with_no_ff_is_refused(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "-c", "wt/react")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): code first")
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): afterwards")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", "wt/react")
    [problem] = problems(repo, node_id)
    assert re.fullmatch(r"first code commit [0-9a-f]{7} precedes the commit that filled its plan file", problem)


# plan-md.test.ts 464
def test_a_worktree_that_merged_the_base_branch_does_not_bring_the_bases_files_into_the_node(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    put(repo, "other/hotfix.txt", "hotfix\n")
    commit(repo, "fix: hotfix on develop")
    git(repo, "switch", "-q", branch)
    git(repo, "switch", "-q", "-c", "wt/react")
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): react node")
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", "develop")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", "wt/react")
    assert problems(repo, node_id) == []


# --- plan complete: build nodes sharing a branch (Harness-Node line) --------------------------------------------------


def both(repo: Path) -> None:
    """Every node before the build complete, then both build nodes claimed."""
    readied(repo)
    take(repo, JAVA, "j1")
    take(repo, REACT, "r1")


def tagged(repo: Path, node_id: str, message: str) -> None:
    commit(repo, message, f"Harness-Node: {node_id}")


# plan-md.test.ts 515
def test_each_node_is_judged_on_the_commits_that_name_it_other_nodes_tagged_commits_are_not_its_work(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    both(repo)
    fill(repo, JAVA, JAVA_PLAN)
    tagged(repo, JAVA, "docs(plan): java node")
    put(repo, "src/main/java/Statements.java", "class Statements {}\n")
    tagged(repo, JAVA, "feat(api): statements")
    fill(repo, REACT, FULL)
    tagged(repo, REACT, "docs(plan): react node")
    code(repo, *STATEMENTS)
    tagged(repo, REACT, "feat(web): statements")
    for node_id in (JAVA, REACT):
        assert problems(repo, node_id) == [], node_id


# plan-md.test.ts 535
def test_an_untagged_commit_still_counts_for_every_build_node(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    both(repo)
    fill(repo, REACT, FULL)
    tagged(repo, REACT, "docs(plan): react node")
    put(repo, "src/main/java/Statements.java", "class Statements {}\n")
    commit(repo, "feat(api): untagged")
    assert "src/main/java/Statements.java changed but is not under Files or Departures" in problems(repo, REACT)


# plan-md.test.ts 552
def test_a_line_naming_no_build_node_of_the_plan_counts_as_untagged_one_naming_two_counts_for_both(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    both(repo)
    fill(repo, JAVA, JAVA_PLAN)
    tagged(repo, JAVA, "docs(plan): java")
    fill(repo, REACT, FULL)
    tagged(repo, REACT, "docs(plan): react")
    put(repo, "src/main/java/Backdoor.java", "class Backdoor {}\n")
    commit(repo, "feat: typo tag", "Harness-Node: java-1x")
    assert "src/main/java/Backdoor.java changed but is not under Files or Departures" in problems(repo, REACT)
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    code(repo, *STATEMENTS)
    commit(repo, "feat: shared", f"Harness-Node: {JAVA}\nHarness-Node: {REACT}")
    assert not [p for p in problems(repo, REACT) if "changed but" in p or "precedes" in p]
    assert "web/src/Statements.tsx changed but is not under Files or Departures" in problems(repo, JAVA)


# --- Harness-Node: read anywhere in the message (decision 52) ---------------------------------------------------------


def by_claude(repo: Path, node_id: str, subject: str) -> None:
    """A commit as Claude Code writes it: the node's line, a blank line, then its co-author paragraph."""
    commit(
        repo,
        f"{subject}\n\nWhat it does.\n\nHarness-Node: {node_id}\n\n"
        "Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>",
    )


# plan-md.test.ts 631
def test_reads_the_line_before_claude_codes_co_authored_by_paragraph(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    both(repo)
    fill(repo, JAVA, JAVA_PLAN)
    by_claude(repo, JAVA, "docs(plan): java node")
    put(repo, "src/main/java/Statements.java", "class Statements {}\n")
    by_claude(repo, JAVA, "feat(api): statements")
    code(repo, "web/src/Statements.tsx")
    by_claude(repo, REACT, "feat(web): statements before react's plan")
    assert problems(repo, JAVA) == []


# plan-md.test.ts 645
def test_a_parallel_nodes_commits_merged_in_after_the_claim_are_not_this_nodes(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    both(repo)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "-c", "worktree-agent-react")
    code(repo, "web/src/Statements.tsx")
    by_claude(repo, REACT, "feat(web): statements")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge react worktree", "worktree-agent-react")
    fill(repo, JAVA, JAVA_PLAN)
    by_claude(repo, JAVA, "docs(plan): java node")
    put(repo, "src/main/java/Statements.java", "class Statements {}\n")
    by_claude(repo, JAVA, "feat(api): statements")
    assert problems(repo, JAVA) == []


# plan-md.test.ts 663
def test_reads_the_line_inside_the_body_too(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    both(repo)
    fill(repo, JAVA, JAVA_PLAN)
    by_claude(repo, JAVA, "docs(plan): java node")
    code(repo, "web/src/Statements.tsx")
    commit(repo, f"feat(web): statements\n\nHarness-Node: {REACT}\nThe react node's work.\n\nRefs: REQ-1")
    found = problems(repo, JAVA)
    assert not [p for p in found if "web/src/Statements.tsx changed but" in p or "precedes" in p]


# --- a build node's plan file is committed before its claim (DEV-142) -------------------------------------------------


def how(node_id: str) -> re.Pattern[str]:
    return re.compile(
        rf"{node_id} is a build node and its plan file {SPEC}/plan/{node_id}\.md is not committed on this branch "
        rf"\(carried DEV-142\): run sdlc plan md .*commit {SPEC}/plan\.md and {SPEC}/plan/, then claim it; its coder "
        "fills Files, Order, Risks and Proof in that file before its first code commit"
    )


def problem_for(repo: Path, node_id: str) -> str | None:
    return plan_file_problem(repo, CHANGE, next(n for n in plan(repo)["nodes"] if n["id"] == node_id))


def refused_claim(repo: Path, node_id: str) -> str:
    """Claim's refusal of `node_id` for run r1, after checking that it wrote nothing."""
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RefusedError) as e:
        take(repo, node_id, "r1")
    assert git(repo, "rev-parse", "HEAD") == head
    assert next(n for n in plan(repo)["nodes"] if n["id"] == node_id)["status"] != "running"
    return str(e.value)


# plan-md.test.ts 917
def test_claim_refuses_writing_nothing_until_plan_mds_file_is_committed_the_empty_template_is_enough(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    readied(repo)
    assert how(REACT).search(refused_claim(repo, REACT))
    # written but not committed: still refused (the claim's base is HEAD)
    md(repo)
    assert how(REACT).search(refused_claim(repo, REACT))
    commit(repo, "docs(plan): plan md")
    assert problem_for(repo, REACT) is None
    take(repo, REACT, "r1")
    assert next(n for n in plan(repo)["nodes"] if n["id"] == REACT)["status"] == "running"


# plan-md.test.ts 937
def test_a_directory_at_the_plan_files_path_is_no_plan_file_nodes_before_phase_5_need_none(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    assert problem_for(repo, QA) is None
    take(repo, QA, "q1")
    repo2 = extended()
    readied(repo2)
    put(repo2, f"{SPEC}/plan/{REACT}.md/notes.md", "not a plan file\n")
    commit(repo2, "docs: a directory (fixture)")
    assert how(REACT).search(refused_claim(repo2, REACT))


# plan-md.test.ts 955
def test_a_complete_build_node_keeps_its_own_refusal_the_how_to_points_at_a_pull_too(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    readied(repo)
    p = plan(repo)
    next(n for n in p["nodes"] if n["id"] == REACT)["status"] = "complete"
    save(repo, p)
    commit(repo, "chore: react complete (fixture)")
    done = refused_claim(repo, REACT)
    assert "DEV-142" not in done
    assert "is already complete: there is nothing to claim" in done
    repo2 = extended()
    readied(repo2)
    assert "; if another checkout committed it, pull first" in refused_claim(repo2, REACT)


# --- a reopened build node (DEV-181), the library half of plan-reopen.test.ts 351 and 391 -----------------------------


def test_a_reopened_build_node_leaves_out_the_commits_made_while_it_was_complete(extended: Callable[..., Path]) -> None:
    """plan-reopen.test.ts 351 and 391: the claim and complete commits stand for plan reopen's (fixture subjects)."""
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, FULL)
    tagged(repo, node_id, "docs(plan): react node")
    code(repo, *STATEMENTS)
    tagged(repo, node_id, "feat(web): statements")
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): complete {node_id}")
    # while it is complete: a commit outside its Files, another branch merged in (--no-ff)
    put(repo, "docs/notes.md", "notes\n")
    commit(repo, "docs: notes")
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "-c", "side")
    put(repo, "docs/side.md", "side\n")
    commit(repo, "docs: side")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): claim {node_id} (r2)")
    # its own commits before the first complete still count: no unchanged entry under Files
    assert problems(repo, node_id) == []
    # a second cycle: each complete-to-claim window is left out
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): complete {node_id}")
    put(repo, "docs/more.md", "more\n")
    commit(repo, "docs: more")
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): claim {node_id} (r3)")
    assert problems(repo, node_id) == []
    # a commit outside its Files after the re-claim is still its own
    code(repo, "web/src/b.ts")
    tagged(repo, node_id, "feat: b")
    assert problems(repo, node_id) == ["web/src/b.ts changed but is not under Files or Departures"]


# --- coverage top-up (not upstream cases) -----------------------------------------------------------------------------


def test_a_build_node_never_claimed_on_this_branch_has_no_claim_commit(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    fill(repo, REACT, FULL)
    commit(repo, "docs(plan): react node")
    assert build_node_problems(repo, CHANGE, REACT, "develop") == [f"no claim commit for {REACT} on this branch"]


def test_a_plan_file_written_after_the_claim_counts_from_the_commit_that_filled_it(
    extended: Callable[..., Path],
) -> None:
    """Before DEV-142 a claim could come first; its claim commit (by hand: claim refuses that since DEV-142) has no plan
    file, so the commit that filled it is the one that counts. plan md's file for another build node, committed in this
    node's window, is this node's change: why DEV-142 has plan md committed before any claim."""
    repo = extended()
    readied(repo)
    git(repo, *IDENTITY, "commit", "-q", "--allow-empty", "-m", f"chore(harness): claim {REACT} (r1)")
    md(repo)
    fill(repo, REACT, FULL)
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, REACT) == [f"{SPEC}/plan/{JAVA}.md changed but is not under Files or Departures"]


def test_plan_md_needs_its_templates_in_the_catalogue(extended: Callable[..., Path]) -> None:
    repo = extended()
    bare = replace(CATALOGUE, templates={"plan.md": CATALOGUE.templates["plan.md"]})
    with pytest.raises(UsageError, match=r"definitions/templates/plan-node\.md is not in the catalogue"):
        plan_md(repo, catalogue=bare, author=["tl"])
    assert not (repo / f"{SPEC}/plan.md").exists()  # refused before anything is written
    md(repo, author=["tl"])
    assert front_of(read(repo, f"{SPEC}/plan.md"))["authors"] == [{"login": "@tl"}]  # `@` added to a bare login


def test_the_catalogue_carries_the_plan_templates() -> None:
    assert CATALOGUE.templates["plan.md"].startswith("# Implementation plan — {{changeId}}: {{title}}")
    assert "## Departures" in CATALOGUE.templates["plan-node.md"]
    assert all(name.endswith(".md") for name in CATALOGUE.templates)


def test_a_given_squad_session_is_the_authors(extended: Callable[..., Path], monkeypatch: pytest.MonkeyPatch) -> None:
    repo = extended()
    monkeypatch.setenv("HARNESS_SQUAD_SESSION_ID", SESSION)
    md(repo, agent="orchestrator", run_id="o1", author=["@tl"])
    assert front_of(read(repo, f"{SPEC}/plan.md"))["authors"] == [
        {"squadSessionId": SESSION, "changeId": CHANGE, "agent": "orchestrator", "agentRunId": "o1"},
        {"login": "@tl"},
    ]


def test_a_plan_without_its_squad_takes_the_checkouts(extended: Callable[..., Path]) -> None:
    repo = extended(smoke=True)
    p = plan(repo)
    del p["squad"]
    save(repo, p)
    md(repo)
    [author] = front_of(read(repo, f"{SPEC}/plan.md"))["authors"]
    assert author["squadSessionId"].startswith("SQS-default-")


def test_hashes_skip_what_is_not_there_and_chain_metadata_is_checked(tmp_path: Path) -> None:
    put(tmp_path, "a.md", "a\n")
    (tmp_path / "dir.md").mkdir()
    assert hashes(tmp_path, ["a.md", "missing.md", "dir.md"]) == [
        {"path": "a.md", "sha256": "87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7"}
    ]
    with pytest.raises(RefusedError, match=r"x\.md frontmatter is not valid chain metadata: .*stage"):
        assert_chain_metadata(
            "x.md", {"stage": "nope", "changeId": CHANGE, "authors": [{"login": "@a"}], "upstream": []}
        )


def test_sections_inside_a_fenced_block_or_after_an_unclosed_comment_are_not_read(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    body = {
        **FULL,
        "Order": "```\n## Risks\n```\n1. API client",
        "Risks": "<!-- an unclosed comment\nPagination.",
    }
    fill(repo, node_id, body)
    commit(repo, "docs(plan): react node")
    assert problems(repo, node_id) == [f"plan/{node_id}.md has an empty Risks section"]
    fill(repo, node_id, {**FULL, "Files": "1. `web/src/Statements.tsx`\n2) web/src/api.ts\n* `web/src/`"})
    commit(repo, "docs(plan): numbered items")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, node_id) == []


def test_a_departure_without_backticks_is_its_first_word_another_heading_ends_a_section(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    departures = "Prose before the items.\n- web/src/hooks.ts\n\n## Notes\n\n- `web/src/extra.ts`"
    fill(repo, node_id, {**FULL, "Departures": departures})
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS, "web/src/hooks.ts", "web/src/extra.ts")
    commit(repo, "feat(web): statements")
    # the item under ## Notes is no departure: that heading ends the Departures section
    assert problems(repo, node_id) == ["web/src/extra.ts changed but is not under Files or Departures"]


def test_a_commit_message_that_is_not_utf8_is_read_leniently(extended: Callable[..., Path]) -> None:
    """git commit re-encodes such a message; a commit object written directly (or a log re-encoded by the person's
    i18n.logOutputEncoding) keeps the bytes, which upstream's Node strings replace."""
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, FULL)
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS)
    git(repo, "add", "-A")
    tree, parent = git(repo, "write-tree"), git(repo, "rev-parse", "HEAD")
    who = b"T <t@example.invalid> 1700000000 +0000"
    raw = b"tree %s\nparent %s\nauthor %s\ncommitter %s\n\nfeat(web): statements \xff\n\nHarness-Node: %s\n" % (
        tree.encode(),
        parent.encode(),
        who,
        who,
        node_id.encode(),
    )
    done = subprocess.run(
        [GIT, "hash-object", "-t", "commit", "-w", "--stdin"], cwd=repo, input=raw, capture_output=True
    )
    git(repo, "update-ref", "HEAD", done.stdout.decode().strip())
    with pytest.raises(UnicodeDecodeError):
        strict_git(repo, ["log", "-1", "--format=%s"])  # the state library's own git() reads strictly
    assert problems(repo, node_id) == []


def test_run_ids_that_read_as_numbers_or_keywords_stay_strings_in_the_frontmatter(
    extended: Callable[..., Path],
) -> None:
    repo = extended(smoke=True)
    for run in ("1e3", "010", "-.5", "true", "null", "~"):
        md(repo, agent="orchestrator", run_id=run)
        front = front_of(read(repo, f"{SPEC}/plan.md"))
        assert front["authors"][0]["agentRunId"] == run
        assert validate_schema("artifact-frontmatter", front).issues == []


def test_a_plan_file_that_is_not_utf8_is_read_leniently(extended: Callable[..., Path]) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    fill(repo, node_id, FULL)
    path = repo / f"{SPEC}/plan/{node_id}.md"
    path.write_bytes(path.read_bytes() + b"\n\xff\n")
    commit(repo, "docs(plan): react node")
    code(repo, *STATEMENTS)
    commit(repo, "feat(web): statements")
    assert problems(repo, node_id) == []


# --- node-trailer.test.ts ---------------------------------------------------------------------------------------------


def test_nodes_named_reads_each_line_keeps_distinct_ids_in_order_ignores_lines_that_only_look_alike() -> None:
    message = (
        "feat: x\n\nHarness-Node: N07\r\nbody Harness-Node: N08\n  Harness-Node: N09\nHarness-Node:\tN07 \n\n"
        "Co-Authored-By: C <c@x>"
    )
    assert nodes_named(message) == ["N07"]
    assert nodes_named("a\n\nHarness-Node: N07\nHarness-Node: N08") == ["N07", "N08"]
    assert nodes_named("Harness-Node: two words") == []
    # one line at a time, split at \n only: a line break of another kind joins its neighbours
    assert nodes_named("Harness-Node: N07\u2028Harness-Node: N08") == []


def test_nodes_named_stays_linear_in_the_number_of_distinct_ids() -> None:
    many = "\n".join(f"Harness-Node: N{i}" for i in range(200_000))
    t = time.perf_counter()
    assert len(nodes_named(many)) == 200_000
    assert time.perf_counter() - t < 2


def test_messages_of_splits_git_log_z_output_into_each_commits_message() -> None:
    a, b = "a" * 40, "b" * 40
    assert list(messages_of(f"{a}\nfeat: one\n\nHarness-Node: N1\n\0{b}\0junk").items()) == [
        (a, "feat: one\n\nHarness-Node: N1\n"),
        (b, ""),
    ]


# --- D-32: a phase 4 node's work and a build node's window (M09d finding 2, DEV-118), plan-md.test.ts 687-900 ---------

API_QA = "N09-tests-api"


def web_qa_running(repo: Path) -> None:
    """Phase 4 done except web-qa, still running (fixture); a worktree branch forked here sees it running."""

    def under_way(p: Any) -> None:
        for n in p["nodes"]:
            if int(n["phase"]) < 5:
                n["status"] = "running" if n["id"] == QA else "complete"

    edit(repo, under_way, "chore: phase 4 under way (fixture)")


def old_shape(repo: Path) -> None:
    """A plan extended before DEV-118 (fixture): the java node depends on its own stack's QA node only."""

    def old(p: Any) -> None:
        p["nodes"].append(
            agent_node(
                API_QA,
                "backend-qa",
                "4",
                ["N04-spec-freeze"],
                gates=["critic-verdict", "tests-red-first"],
                status="complete",
            )
        )
        next(n for n in p["nodes"] if n["id"] == JAVA)["dependsOn"] = [API_QA]

    edit(repo, old, "chore: a plan extended before DEV-118 (fixture)")


def set_status(repo: Path, node_id: str, status: str, message: str) -> None:
    def change(p: Any) -> None:
        next(n for n in p["nodes"] if n["id"] == node_id)["status"] = status

    edit(repo, change, message)


def offered(repo: Path) -> list[str]:
    return [str(n["id"]) for n in next_nodes(plan(repo), datetime.now(UTC))]


# plan-md.test.ts 715
def test_no_build_node_is_offered_or_claimable_while_a_phase_4_node_runs_it_is_once_phase_4_completes(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    web_qa_running(repo)
    assert JAVA not in offered(repo)
    assert re.search(rf"{JAVA} is not ready", refused_claim(repo, JAVA))
    set_status(repo, QA, "complete", "chore: web-qa complete (fixture)")
    take(repo, JAVA, "j1")


# plan-md.test.ts 750
def test_an_old_shape_build_node_is_refused_while_another_phase_4_node_runs_and_not_offered(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    old_shape(repo)
    web_qa_running(repo)
    assert JAVA not in offered(repo)
    assert f"{JAVA} waits for every phase 4 node to complete (carried DEV-118): {QA} is running" in refused_claim(
        repo, JAVA
    )
    set_status(repo, QA, "complete", "chore: web-qa complete (fixture)")
    assert JAVA in offered(repo)
    take(repo, JAVA, "j1")


# plan-md.test.ts 788
def test_a_live_claims_renewal_by_its_own_run_passes_a_blocked_build_node_is_not_ready(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    old_shape(repo)
    web_qa_running(repo)
    set_status(repo, QA, "complete", "chore: web-qa complete (fixture)")
    take(repo, JAVA, "j1")
    set_status(repo, QA, "running", "chore: web-qa running again (fixture)")
    take(repo, JAVA, "j1")
    # a blocked build node is refused as not ready, not told to wait for phase 4
    release(repo, JAVA, "j1", catalogue=CATALOGUE)

    def blocked(p: Any) -> None:
        n = next(x for x in p["nodes"] if x["id"] == JAVA)
        n["status"] = "blocked"
        n["blockedReason"] = "attempts-exhausted"
        n.pop("claim", None)

    edit(repo, blocked, "chore: java blocked (fixture)")
    with pytest.raises(RefusedError, match=rf"{JAVA} is not ready \(status blocked"):
        take(repo, JAVA, "j2")


# plan-md.test.ts 848
def test_a_phase_4_commit_merged_after_a_build_nodes_claim_counts_for_it_even_with_a_line_on_the_merge(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    web_qa_running(repo)
    branch = git(repo, "branch", "--show-current")
    git(repo, "branch", "worktree-agent-web-qa")
    set_status(repo, QA, "complete", "chore: web-qa complete (fixture)")
    take(repo, JAVA, "j1")
    git(repo, "switch", "-q", "worktree-agent-web-qa")
    put(repo, "web/src/Statements.test.tsx", "test.todo('lists');\n")
    tagged(repo, QA, "test(web): rework")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "-m", "Merge web-qa worktree", "-m", f"Harness-Node: {QA}",
        "worktree-agent-web-qa")  # fmt: skip
    fill(repo, JAVA, JAVA_PLAN)
    tagged(repo, JAVA, "docs(plan): java node")
    put(repo, "src/main/java/Statements.java", "class Statements {}\n")
    tagged(repo, JAVA, "feat(api): statements")
    with pytest.raises(
        RefusedError,
        match=rf"^{JAVA}: .*precedes the commit that filled its plan file; .*web/src/Statements.test.tsx changed but "
        "is not under Files or Departures",
    ):
        complete(repo, JAVA, catalogue=CATALOGUE)


# not upstream as such: plan complete asks build_node_problems before the gates, so a refused build node spends no
# attempt and writes nothing; a node before phase 5 is not held to a plan file
def test_complete_refuses_a_build_node_whose_plan_file_is_empty_before_its_gates_spending_no_attempt(
    extended: Callable[..., Path],
) -> None:
    repo = extended()
    md(repo)
    node_id = claimed(repo)
    head = git(repo, "rev-parse", "HEAD")
    with pytest.raises(RefusedError, match=rf"^{node_id}: plan/{node_id}\.md has an empty Files section"):
        complete(repo, node_id, catalogue=CATALOGUE)
    assert git(repo, "rev-parse", "HEAD") == head
    n = next(x for x in plan(repo)["nodes"] if x["id"] == node_id)
    assert (n["status"], n.get("attempts")) == ("running", None)
