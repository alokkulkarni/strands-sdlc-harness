"""What plan complete refuses about a node's outputs once its gates pass (carried DEV-170, DEV-171, owner decision 142;
REQ-ORC-003, REQ-GOV-006, REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/test/run-integrity.test.ts` 110, 137, 156, 184, 215, 243, 272, 323,
329, 336, 377, 535, 564, 586, 636 and 656, and `conformance.test.ts` 1602 (the register is never a path to restore), at
the library level: upstream asks `harness plan complete`, which refuses with each of `output_problems` prefixed
`<node id>: ` and joined by `; ` (`refusal` builds that string). Upstream records a passing review before each complete;
`output_problems` reads no verdict, so these record none. Its hints "(run harness docs diagram export)" and ": run
harness docs diagram export" are dropped (the command is not in D-51's `sdlc` command list), so 336's and 586's
assertions of them are not ported. Not here: run-integrity's carried DEV-172 (gate record's authors: 401-473, 608, 617)
and DEV-173 (497) cases, and P2-5 (680, plan complete's commit), which are `gate record`'s and `plan complete`'s;
`root-files.test.ts`'s `.gitignore` cases (carried owner decision 122), which come with `gitignoreProblems`
(`sdlc init`, PR 8); `branches.test.ts` 1395 (a node branch's untagged commit: three-level branching, PR 7);
`gate-integrity.test.ts` 580-660 (gate verify runs the export check on complete nodes: `test_gate_verify.py`). Upstream
has no `node-outputs.test.ts`. The cases marked "coverage" are this port's own, for the branches upstream's cases do not
reach, and so are those marked "links": a committed diagram or a manifest that is a symbolic link or a FIFO is never
read through.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from scratch import GIT, IDENTITY, git, put
from sdlc_state.diagram_lint import MAX_BYTES
from sdlc_state.node_outputs import _declares, export_problems, output_problems
from sdlc_state.plan_claim import claim
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from test_diagram_export import NOT_REGULAR, promptly
from test_plan_claim import CATALOGUE, edit, plan

pytestmark = pytest.mark.usefixtures("no_actor")

CHG = ".harness/changes/CHG-0001"
SPEC = "docs/specs/CHG-0001"
REQS = f"{SPEC}/requirements.md"
DIAGRAMS = f"{SPEC}/design/architecture"
N02 = "N02-requirements"
SETTINGS = {"border": 20, "scale": 2, "pdf": "crop"}


def commit(repo: Path, *message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", *(arg for m in message for arg in ("-m", m)))


def commit_for(repo: Path, node: str, files: dict[str, str], subject: str = "docs: node work") -> None:
    """The orchestrator's commit of an agent's files, with the node's `Harness-Node` line."""
    for path, text in files.items():
        put(repo, path, text)
    git(repo, "add", "--", *files)
    git(repo, *IDENTITY, "commit", "-q", "-m", subject, "-m", f"Harness-Node: {node}")


def take(repo: Path, node_id: str = N02, run_id: str = "r1") -> None:
    claim(repo, node_id, run_id=run_id, executor="claude-code", catalogue=CATALOGUE)


def found(repo: Path, node_id: str = N02) -> list[str]:
    a = active_plan(repo)
    return output_problems(repo, a, by_id(a.plan, node_id), catalogue=CATALOGUE)


def refusal(repo: Path, node_id: str = N02) -> str:
    """What plan complete refuses the node with (upstream's `${nodeId}: ` before each, joined by `; `)."""
    return "; ".join(f"{node_id}: {p}" for p in found(repo, node_id))


def short(repo: Path) -> str:
    return git(repo, "rev-parse", "--short=7", "HEAD")


def sha(repo: Path, path: str) -> str:
    return hashlib.sha256((repo / path).read_bytes()).hexdigest()


def outputs(node_id: str, value: list[str], **more: Any) -> Callable[[Any], None]:
    def change(p: Any) -> None:
        by_id(p, node_id).update(outputs=value, **more)

    return change


@pytest.fixture
def changed(change: Callable[..., Path]) -> Path:
    """Upstream's `change()`: CHG-0001 planned, its clarifications answered and phase 0 complete."""
    repo = change()
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\n## Q1. Scope?\n\n**Answer:** As written.\n")
    p = plan(repo)
    p["nodes"][0]["status"] = "complete"
    put(repo, f"{CHG}/plan.json", json.dumps(p, indent=2))
    commit(repo, "chore: phase 0 (fixture)")
    return repo


# --- carried DEV-170: a node's commits stay in its outputs -----------------------------------------------------------


def test_refuses_a_node_whose_harness_node_commit_touches_a_path_outside_its_outputs_whoever_committed(
    changed: Path,
) -> None:
    # run-integrity.test.ts:110
    take(changed)
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    commit_for(changed, N02, {"README.md": "# stray\n", REQS: "# R v2\n"}, "docs: more")
    stray = short(changed)
    # the harness's own files (.harness/) are no node's output and never count
    commit_for(changed, N02, {f"{CHG}/notes.txt": "scratch\n"}, "chore: notes")
    r = refusal(changed)
    assert f"{N02}: commit {stray} (Harness-Node: {N02}) changes README.md, outside the node's outputs ({REQS})" in r
    assert "notes.txt" not in r


def test_passes_when_every_harness_node_commit_stays_in_the_outputs_untagged_and_other_nodes_commits_are_not_its(
    changed: Path,
) -> None:
    # run-integrity.test.ts:137: the untagged commit comes before the claim (carried decision 142 refuses one after)
    put(changed, "notes.md", "untagged\n")
    commit(changed, "docs: untagged")
    take(changed)
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    commit_for(changed, "N03-spec", {"README.md": "# another node's\n"})
    assert found(changed) == []


def test_does_not_judge_a_node_whose_agent_commits_for_itself(changed: Path) -> None:
    # run-integrity.test.ts:156: release-manager's command list grants git
    assert "release-manager" in CATALOGUE.committers
    edit(changed, lambda p: by_id(p, N02).update(agent="release-manager"), "chore: an agent with a git grant")
    take(changed)
    commit_for(changed, N02, {"README.md": "# outside\n"})
    assert found(changed) == []


# --- carried owner decision 142: a commit with no Harness-Node line since the node's claim ---------------------------


def test_refuses_an_untagged_commit_naming_it_and_the_way_back_a_restoring_commit_clears_it(changed: Path) -> None:
    # run-integrity.test.ts:184
    take(changed)
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    put(changed, "CHANGELOG.md", "# no trailer\n")
    git(changed, "add", "CHANGELOG.md")
    commit(changed, "docs: no trailer")
    bad = short(changed)
    put(changed, f"{CHG}/notes.txt", "the harness's own\n")
    commit(changed, "chore: notes")
    r = refusal(changed)
    assert f'{N02}: commit {bad} ("docs: no trailer") has no Harness-Node line and changes CHANGELOG.md' in r
    assert "restor" in r
    assert "notes.txt" not in r
    # the way back: a new commit, with the node's line, restoring the path
    git(changed, "rm", "-q", "CHANGELOG.md")
    commit(changed, "docs: restore", f"Harness-Node: {N02}")
    assert found(changed) == []


def test_redoing_the_change_in_a_commit_with_the_nodes_line_clears_it_too(changed: Path) -> None:
    # run-integrity.test.ts:215
    take(changed)
    put(changed, REQS, "# Requirements\n\nREQ-X-001\n")
    commit(changed, "docs: requirements, no trailer")
    assert f"has no Harness-Node line and changes {REQS}" in refusal(changed)
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001 (with the line)\n"})
    assert found(changed) == []


def test_passes_past_another_nodes_completion_commit_and_a_refreeze_draft(changed: Path) -> None:
    # run-integrity.test.ts:243
    edit(changed, lambda p: by_id(p, "N05-solution-arch").update(dependsOn=["N01-clarify"]), "chore: N05 parallel")
    take(changed)
    take(changed, "N05-solution-arch", "r2")
    out = next(o for o in by_id(plan(changed), "N05-solution-arch")["outputs"] if not o.startswith(".harness/"))
    put(changed, f"{out}notes.md" if out.endswith("/") else out, "# another node's output, committed with no line\n")
    commit(changed, "chore(harness): complete N05-solution-arch")
    put(changed, "docs/proposals/CHG-0001/supersede-1/sdd.md", "# draft\n")
    commit(changed, "chore: a re-freeze draft")
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    assert found(changed) == []


def test_a_path_no_node_declares_still_counts_an_output_without_its_slash_or_with_globstar_is_another_nodes(
    changed: Path,
) -> None:
    # run-integrity.test.ts:272
    def n05(p: Any) -> None:
        node = by_id(p, "N05-solution-arch")
        node.update(dependsOn=["N01-clarify"], outputs=[*node["outputs"], "infra", "ops/**/*.yaml"])

    edit(changed, n05, "chore: N05 parallel (fixture)")
    take(changed)
    put(changed, "infra/main.tf", "# N05's\n")
    put(changed, "ops/env/dev/app.yaml", "a: 1\n")
    put(changed, "TODO.md", "no node's\n")
    commit(changed, "chore: untagged")
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    r = refusal(changed)
    assert "has no Harness-Node line and changes TODO.md:" in r
    assert "infra" not in r
    assert "ops/" not in r


@pytest.mark.parametrize(
    ("glob", "refused"),
    [
        ("src/*", True),  # run-integrity.test.ts:323: src/* does not cover src/a/b.ts
        ("src/**", False),  # run-integrity.test.ts:329: src/** covers it, the commit is N05's
    ],
)
def test_another_nodes_glob_output_read_as_gits_glob(changed: Path, glob: str, refused: bool) -> None:
    def n05(p: Any) -> None:
        node = by_id(p, "N05-solution-arch")
        node.update(dependsOn=["N01-clarify"], outputs=[*node["outputs"], glob])

    edit(changed, n05, "chore: N05 parallel (fixture)")
    take(changed)
    put(changed, "src/a/b.ts", "export const b = 1;\n")
    commit(changed, "chore: untagged")
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n"})
    assert ("has no Harness-Node line and changes src/a/b.ts:" in refusal(changed)) is refused
    assert (found(changed) == []) is not refused


# --- carried DEV-171: a node's diagrams have current exports ---------------------------------------------------------


def png(width: int, height: int) -> bytes:
    """A PNG header as draw.io writes it (the bytes `pngSize` reads)."""
    b = bytearray(33)
    b[0:8] = b"\x89PNG\r\n\x1a\n"
    b[8:12] = (13).to_bytes(4, "big")
    b[12:16] = b"IHDR"
    b[16:20] = width.to_bytes(4, "big")
    b[20:24] = height.to_bytes(4, "big")
    return bytes(b)


def test_refuses_a_drawio_without_current_exports_and_passes_once_they_are_current(changed: Path) -> None:
    # run-integrity.test.ts:336
    edit(changed, outputs(N02, [REQS, f"{DIAGRAMS}/"]), "chore: a node with diagram outputs (fixture)")
    take(changed)
    commit_for(changed, N02, {f"{DIAGRAMS}/context.drawio": "<mxfile/>\n"})
    r = refusal(changed)
    assert f"{N02}: stale diagram exports" in r
    assert "context.drawio: no PNG export" in r
    # the exports and the manifest, as the export writes them (a PNG and a one-page PDF of its shape, the settings)
    (changed / DIAGRAMS / "png").mkdir(parents=True)
    (changed / DIAGRAMS / "png/context.png").write_bytes(png(400, 240))
    git(changed, "add", "--", f"{DIAGRAMS}/png/context.png")
    manifest = {
        "settings": SETTINGS,
        "exports": {"context.drawio": sha(changed, f"{DIAGRAMS}/context.drawio")},
        "exportedWith": {"context.drawio": SETTINGS},
    }
    commit_for(
        changed,
        N02,
        {
            f"{DIAGRAMS}/pdf/context.pdf": "%PDF-1.7\n<< /Type /Page /MediaBox [ 0 0 144 86.4 ] >>\n",
            f"{DIAGRAMS}/diagram-exports.json": f"{json.dumps(manifest)}\n",
        },
    )
    assert found(changed) == []


def test_refuses_a_diagram_changed_since_its_export(changed: Path) -> None:
    # run-integrity.test.ts:377
    edit(changed, outputs(N02, [f"{DIAGRAMS}/"]), "chore: a node with diagram outputs (fixture)")
    take(changed)
    commit_for(
        changed,
        N02,
        {
            f"{DIAGRAMS}/context.drawio": "<mxfile>v2</mxfile>\n",
            f"{DIAGRAMS}/png/context.png": "png\n",
            f"{DIAGRAMS}/pdf/context.pdf": "pdf\n",
            f"{DIAGRAMS}/diagram-exports.json": f"{json.dumps({'exports': {'context.drawio': '0' * 64}})}\n",
        },
    )
    assert "context.drawio: changed since its export" in refusal(changed)


def test_clears_the_scope_refusal_once_a_later_commit_restores_the_stray_path(changed: Path) -> None:
    # run-integrity.test.ts:535
    take(changed)
    before = git(changed, "rev-parse", "HEAD")
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n", "docs/stray.md": "# stray\n"})
    assert "changes docs/stray.md, outside the node's outputs" in refusal(changed)
    # the revert, tagged like the orchestrator's other commits for the node
    git(changed, "rm", "-q", "docs/stray.md")
    commit(changed, "revert: the stray path", f"Harness-Node: {N02}")
    assert git(changed, "diff", "--name-only", before, "HEAD", "--", "docs/stray.md") == ""
    assert found(changed) == []


def test_judges_only_diagrams_the_change_touched_one_already_on_the_base_is_cis(changed: Path) -> None:
    # run-integrity.test.ts:564
    git(changed, "switch", "-q", "develop")
    put(changed, f"{DIAGRAMS}/legacy.drawio", "<mxfile>old</mxfile>\n")
    commit(changed, "docs: an old diagram (fixture)")
    git(changed, "switch", "-q", "-")
    git(changed, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge develop", "develop")
    edit(changed, outputs(N02, [f"{DIAGRAMS}/"]), "chore: a node with diagram outputs (fixture)")
    take(changed)
    assert found(changed) == []


@pytest.mark.parametrize(
    "manifest",
    [
        "{ not json\n",  # run-integrity.test.ts:586
        "null\n",  # run-integrity.test.ts:656
    ],
)
def test_refuses_an_unreadable_export_manifest_as_a_stale_export_not_a_crash(changed: Path, manifest: str) -> None:
    edit(changed, outputs(N02, [f"{DIAGRAMS}/"]), "chore: a node with diagram outputs (fixture)")
    take(changed)
    commit_for(
        changed,
        N02,
        {
            f"{DIAGRAMS}/context.drawio": "<mxfile/>\n",
            f"{DIAGRAMS}/png/context.png": "png\n",
            f"{DIAGRAMS}/pdf/context.pdf": "pdf\n",
            f"{DIAGRAMS}/diagram-exports.json": manifest,
        },
    )
    assert refusal(changed) == f"{N02}: {DIAGRAMS}/diagram-exports.json is not readable"


def exported_context(repo: Path) -> None:
    """A node's diagram with current exports and manifest, as the export writes them, committed for the node."""
    edit(repo, outputs(N02, [f"{DIAGRAMS}/"]), "chore: a node with diagram outputs (fixture)")
    take(repo)
    put(repo, f"{DIAGRAMS}/context.drawio", "<mxfile/>\n")
    (repo / DIAGRAMS / "png").mkdir(parents=True)
    (repo / DIAGRAMS / "png/context.png").write_bytes(png(400, 240))
    git(repo, "add", "--", f"{DIAGRAMS}/png/context.png")
    manifest = {
        "settings": SETTINGS,
        "exports": {"context.drawio": sha(repo, f"{DIAGRAMS}/context.drawio")},
        "exportedWith": {"context.drawio": SETTINGS},
    }
    commit_for(
        repo,
        N02,
        {
            f"{DIAGRAMS}/context.drawio": "<mxfile/>\n",
            f"{DIAGRAMS}/pdf/context.pdf": "%PDF-1.7\n<< /Type /Page /MediaBox [ 0 0 144 86.4 ] >>\n",
            f"{DIAGRAMS}/diagram-exports.json": f"{json.dumps(manifest)}\n",
        },
    )
    assert found(repo) == []


@pytest.mark.parametrize("kind", ["fifo", "link to the manifest outside", "over the read limit"])
def test_refuses_a_manifest_that_is_a_fifo_or_a_link_promptly_naming_it(
    changed: Path, tmp_path_factory: pytest.TempPathFactory, kind: str
) -> None:
    # links: a FIFO with no writer would block a read; the manifest outside is the one the export wrote
    exported_context(changed)
    manifest = changed / DIAGRAMS / "diagram-exports.json"
    if kind == "over the read limit":  # coverage
        os.truncate(manifest, MAX_BYTES + 1)
    else:
        outside = tmp_path_factory.mktemp("outside") / "diagram-exports.json"
        outside.write_bytes(manifest.read_bytes())
        manifest.unlink()
        if kind == "fifo":
            os.mkfifo(manifest)
        else:
            manifest.symlink_to(outside)
    with promptly():
        assert refusal(changed) == f"{N02}: {DIAGRAMS}/diagram-exports.json is not readable"


@pytest.mark.parametrize("target", ["the diagram outside", "nothing"])
def test_refuses_a_committed_diagram_that_is_a_link_naming_it(
    changed: Path, tmp_path_factory: pytest.TempPathFactory, target: str
) -> None:
    # links: the diagram outside is the one exported (its hash recorded); a link to nothing is not a removed diagram
    exported_context(changed)
    source = changed / DIAGRAMS / "context.drawio"
    outside = tmp_path_factory.mktemp("outside") / "context.drawio"
    outside.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(outside if target == "the diagram outside" else outside.parent / "gone.drawio")
    commit(changed, "docs: the diagram as a link", f"Harness-Node: {N02}")
    with promptly():
        assert refusal(changed) == (
            f"{N02}: stale diagram exports: {DIAGRAMS}/context.drawio: {DIAGRAMS}/context.drawio {NOT_REGULAR}: "
            "replace it with the diagram file itself, then export it again"
        )


@pytest.mark.parametrize("outside_holds", ["the diagram and its exports", "nothing"])
@pytest.mark.parametrize("linked", ["drawio", "the exports' folder"])
def test_judges_a_diagram_whose_folder_became_a_link_never_reading_outside(
    changed: Path, tmp_path_factory: pytest.TempPathFactory, outside_holds: str, linked: str
) -> None:
    # links: the base has a current diagram; the node commits a folder above it as a link to a folder outside. git
    # lists the diagram as removed (it is beyond a link now): it is judged, never read through and never skipped
    git(changed, "switch", "-q", "develop")
    put(changed, f"{DIAGRAMS}/drawio/legacy.drawio", "<mxfile/>\n")
    (changed / DIAGRAMS / "png").mkdir(parents=True)
    (changed / DIAGRAMS / "png/legacy.png").write_bytes(png(400, 240))
    put(changed, f"{DIAGRAMS}/pdf/legacy.pdf", "%PDF-1.7\n<< /Type /Page /MediaBox [ 0 0 144 86.4 ] >>\n")
    manifest = {
        "settings": SETTINGS,
        "exports": {"drawio/legacy.drawio": sha(changed, f"{DIAGRAMS}/drawio/legacy.drawio")},
        "exportedWith": {"drawio/legacy.drawio": SETTINGS},
    }
    put(changed, f"{DIAGRAMS}/diagram-exports.json", f"{json.dumps(manifest)}\n")
    commit(changed, "docs: a diagram on the base (fixture)")
    git(changed, "switch", "-q", "-")
    git(changed, *IDENTITY, "merge", "-q", "--no-ff", "-m", "merge develop", "develop")
    # the outputs cover the folder that becomes a link, so only the diagram is judged
    edit(changed, outputs(N02, [f"{SPEC}/design/"]), "chore: a node with diagram outputs (fixture)")
    take(changed)
    assert found(changed) == []  # on the base and current: CI's
    folder = changed / (f"{DIAGRAMS}/drawio" if linked == "drawio" else DIAGRAMS)
    outside = tmp_path_factory.mktemp("outside") / "folder"
    if outside_holds == "nothing":
        outside.mkdir()
        shutil.rmtree(folder)
    else:
        folder.rename(outside)
    folder.symlink_to(outside)
    commit(changed, "docs: the folder as a link", f"Harness-Node: {N02}")
    with promptly():
        problems = refusal(changed)
    if linked == "drawio":
        source = f"{DIAGRAMS}/drawio/legacy.drawio"
        assert problems == (
            f"{N02}: stale diagram exports: {source}: {source} {NOT_REGULAR}: replace it with the diagram file itself, "
            "then export it again"
        )
    else:
        assert problems == f"{N02}: {DIAGRAMS}/diagram-exports.json is not readable"


def test_still_refuses_the_stray_path_with_git_literal_pathspecs_set(
    changed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # run-integrity.test.ts:636
    take(changed)
    commit_for(changed, N02, {REQS: "# Requirements\n\nREQ-X-001\n", "docs/stray.md": "# stray\n"})
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
    assert "changes docs/stray.md, outside the node's outputs" in refusal(changed)


# --- conformance.test.ts ---------------------------------------------------------------------------------------------


def test_a_stray_path_is_refused_with_the_nodes_outputs_as_declared_and_the_register_is_never_a_path_to_restore(
    changed: Path,
) -> None:
    # conformance.test.ts:1602, at the library level: the validator node (phase 6) whose plan, made before the register
    # was its output, declares only the traceability file; upstream builds the register with `harness trace build`
    validate = "N09-validate"

    def validator(p: Any) -> None:
        p["nodes"].append(
            {
                **by_id(p, N02),
                "id": validate,
                "agent": "validator",
                "phase": "6",
                "outputs": [f"{CHG}/traceability.json"],
                "dependsOn": [N02],
                "status": "pending",
            }
        )

    edit(changed, validator, "chore: a validator node (fixture)")
    register = {
        f"{CHG}/traceability.json": "{}\n",
        f"{CHG}/conformance.json": "{}\n",
        f"{SPEC}/conformance.md": "# Conformance\n",
        "docs/stray.md": "# stray\n",
    }
    commit_for(changed, validate, register, "chore(trace): register and a stray file")
    stray = short(changed)
    r = refusal(changed, validate)
    assert (
        f"commit {stray} (Harness-Node: {validate}) changes docs/stray.md, outside the node's outputs "
        f"({CHG}/traceability.json, {CHG}/conformance.json, {SPEC}/conformance.md)"
    ) in r
    assert "outputs (none)" not in r
    assert "changes docs/stray.md, " in r
    assert f"changes {SPEC}/conformance.md" not in r


# --- coverage ---------------------------------------------------------------------------------------------------------


def test_nodes_that_are_not_judged(changed: Path) -> None:
    # coverage: a human gate, a build node, a node of another repository, the cloud agent's node and a node that was
    # never claimed have none of these refusals; a node without outputs in this repository has no export check
    put(changed, "README.md", "# untagged\n")
    commit(changed, "docs: untagged", "Harness-Node: N04-spec-freeze")
    a = active_plan(changed)
    assert output_problems(changed, a, by_id(a.plan, "N04-spec-freeze"), catalogue=CATALOGUE) == []
    node = by_id(a.plan, N02)
    for other in ({**node, "phase": "5"}, {**node, "repo": "other"}, {**node, "executor": "copilot-cloud"}):
        assert output_problems(changed, a, other, catalogue=CATALOGUE) == []
    assert export_problems(changed, a, {**node, "outputs": [".harness/x", "/elsewhere"]}) == []
    assert found(changed) == []  # not claimed: no window for untagged commits
    take(changed)
    put(changed, "CHANGELOG.md", "# no trailer\n")
    commit(changed, "docs: no trailer")
    a = active_plan(changed)
    cloud = {**by_id(a.plan, N02), "claim": {"executor": "copilot-cloud"}}
    assert output_problems(changed, a, cloud, catalogue=CATALOGUE) == []


def test_a_node_with_no_outputs_and_a_base_that_is_not_here(changed: Path) -> None:
    # coverage: every path of a node without outputs is outside them; with no base branch, every commit is the
    # branch's and the fork point is the empty tree
    edit(changed, outputs(N02, []), "chore: no outputs (fixture)")
    edit(changed, lambda p: p.update(baseBranch="gone"), "chore: base gone (fixture)")
    take(changed)
    commit_for(changed, N02, {"README.md": "# outside\n"})
    assert (
        f"{N02}: commit {short(changed)} (Harness-Node: {N02}) changes README.md, outside the node's outputs (none)"
        in (refusal(changed))
    )


def test_a_base_with_no_history_in_common_forks_from_the_empty_tree(changed: Path) -> None:
    # coverage: no merge-base with the base branch: every file the change has is new
    empty = git(changed, "hash-object", "-t", "tree", "/dev/null")
    git(changed, "branch", "orphan", git(changed, *IDENTITY, "commit-tree", empty, "-m", "unrelated (fixture)"))
    edit(changed, outputs(N02, [f"{DIAGRAMS}/"], dependsOn=["N01-clarify"]), "chore: diagram outputs (fixture)")
    edit(changed, lambda p: p.update(baseBranch="orphan"), "chore: an unrelated base (fixture)")
    take(changed)
    put(changed, f"{DIAGRAMS}/drawio/new.drawio", "<mxfile/>\n")  # new, not committed: under drawio/
    r = refusal(changed)
    assert f"{DIAGRAMS}/drawio/new.drawio: no PNG export" in r
    assert "\n" not in r


def test_reads_a_path_that_is_not_utf8(changed: Path) -> None:
    # coverage: git's output is read as Node reads it, a byte that is not UTF-8 replaced, never a failed read (the
    # replaced name matches no path, as upstream's)
    take(changed)
    blob = git(changed, "hash-object", "-w", "--stdin")
    entry = b"100644," + blob.encode() + b",caf\xe9.md"
    subprocess.run([GIT, "update-index", "--add", "--cacheinfo", entry], cwd=changed, check=True)
    git(changed, *IDENTITY, "commit", "-q", "-m", "docs: a Latin-1 name", "-m", f"Harness-Node: {N02}")
    assert found(changed) == []


def test_declares_reads_outputs_as_gits_pathspecs() -> None:
    # coverage: a path covers what is under it, with or without its slash; `*` and `?` stay in a segment, `**` spans any
    # number of them; an empty output covers nothing
    assert _declares("./infra/", "infra/main.tf")
    assert _declares("infra", "infra")
    assert not _declares("infra", "infrastructure/x")
    assert not _declares("./", "README.md")
    assert _declares("ops/**/*.yaml", "ops/a/b/c.yaml")
    assert _declares("ops/**/*.yaml", "ops/c.yaml")
    assert not _declares("ops/**/*.yaml", "ops/c.yml")
    assert _declares("src/?.ts", "src/a.ts")
    assert not _declares("src/?.ts", "src/ab.ts")
    assert not _declares("src/*", "src/a/b.ts")
    assert _declares("src/*.ts", "src/a.ts")
