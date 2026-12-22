"""The solution architecture's checks at plan complete: the drawio-architect node's lint and two first changes (carried
SDD 02 §13, SDD 07 §6, D-44 (12); REQ-AGT-010, REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/test/solution-arch.test.ts` 490 and 513, and `diagram-lint.test.ts`
478 and 531, at the library level: upstream asks `harness plan complete`, which refuses with
`<node id> cannot complete: ` and `drawio_node_problems` joined by `; ` (`refusal` builds that string). The plan
complete halves (the attempt 531 counts and archives, the verdict 478 waits on) are `test_plan_complete.py`'s; 513's
gate verify half is here, and the other gate verify cases are `test_gate_verify_solution_arch.py`'s. Upstream's hint
"(harness docs diagram lint)" is dropped: the command is not in D-51's `sdlc` command list. The other cases of
`solution-arch.test.ts` test plan create (ported in `test_plan_create.py` and `test_templates.py`), the chain stamp,
footprints, freeze and the render, which come with their commands. The cases marked "coverage" are this port's own,
for the branches upstream's cases do not reach.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import IDENTITY, git, onboarded, put
from sdlc_state.errors import RefusedError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.plan_claim import claim
from sdlc_state.plan_complete import complete as done
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from sdlc_state.solution_arch import (
    ARCHITECTURE_DIR,
    SOLUTION_DOC,
    base_ref_of,
    drawio_node_problems,
    first_change_conflict,
    fork_point,
    missing_base,
    solution_arch_node,
)
from test_diagram_lint import GOOD, doc, page, vertex
from test_plan_claim import CATALOGUE, complete, edit, plan
from test_plan_complete import AUTHOR, put_verdict

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")

ARCH = "N05-solution-arch"
DOC = "docs/architecture/solution.md"
CTX = "docs/architecture/drawio/ctx.drawio"
FIX = "fix each finding, export again, commit, then complete the node"
BARE = doc(page(vertex("a", 0, 0, 10, 10)))


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def problems(repo: Path, node_id: str = ARCH) -> list[str]:
    a = active_plan(repo)
    return drawio_node_problems(repo, a, by_id(a.plan, node_id))


def refusal(repo: Path, node_id: str = ARCH) -> str:
    """What plan complete refuses a drawio-architect node with (upstream's `${nodeId} cannot complete: `)."""
    return f"{node_id} cannot complete: {'; '.join(problems(repo, node_id))}"


@pytest.fixture
def claimed(change: Any) -> Path:
    """CHG-0001 with phases 0-1 complete and the solution-arch node claimed (upstream's fixture of 478, 490, 531)."""
    repo: Path = change()
    edit(repo, complete("N01-clarify", "N02-requirements"), "chore: phases 0-1 (fixture)")
    claim(repo, ARCH, run_id="r1", executor="claude-code", catalogue=CATALOGUE)
    return repo


# --- diagram-lint.test.ts ---------------------------------------------------------------------------------------------


def test_lints_the_uncommitted_and_committed_drawio_under_the_nodes_outputs_then_passes_once_they_pass(
    claimed: Path,
) -> None:
    # diagram-lint.test.ts:478
    put(claimed, DOC, "# Solution\n")
    put(claimed, CTX, BARE)
    assert refusal(claimed).startswith(f"{ARCH} cannot complete: {CTX}: title: no title block")
    assert problems(claimed)[-1] == FIX
    commit(claimed, "docs: views")
    assert any(x.startswith(f"{CTX}: legend:") for x in problems(claimed))
    put(claimed, CTX, GOOD)
    commit(claimed, "docs: views fixed")
    # the lint passes; the node now waits only on its review (plan complete's half)
    assert problems(claimed) == []


def test_the_lint_refuses_a_committed_view_that_fails_it_the_attempt_is_plan_completes(claimed: Path) -> None:
    # diagram-lint.test.ts:531, the lint's half: a committed view with no title block and no legend refuses the node
    put(claimed, DOC, "# Solution\n")
    put(claimed, CTX, BARE)
    commit(claimed, "docs: views")
    found = problems(claimed)
    assert f"{CTX}: title: no title block" in "; ".join(found)
    assert any(p.startswith(f"{CTX}: legend:") for p in found)
    assert found[-1] == FIX


# --- diagram-lint.test.ts 478 and 531: plan complete's halves -------------------------------------------------------


def review(repo: Path, outcome: str = "pass", **extra: Any) -> None:
    """The critic's review of the solution-arch node at HEAD, as gate record writes it."""
    agent = by_id(plan(repo), ARCH)["agent"]
    author = {**AUTHOR, "agent": agent, "agentRunId": "d1"}
    put_verdict(
        repo,
        ARCH,
        "critic-verdict",
        outcome,
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {**AUTHOR, "agent": "critic", "agentRunId": "c1"},
        },
        authors=[author],
        reviewedCommit=git(repo, "rev-parse", "HEAD"),
        **extra,
    )


def completing(repo: Path) -> RefusedError:
    with pytest.raises(RefusedError) as err:
        done(repo, ARCH, catalogue=CATALOGUE)
    return err.value


def test_plan_complete_lints_the_nodes_drawio_with_its_reviews_and_completes_once_both_pass(claimed: Path) -> None:
    # diagram-lint.test.ts:478, plan complete's half: the lint's findings come first, then the review it waits on
    put(claimed, DOC, "# Solution\n")
    put(claimed, CTX, BARE)
    r = str(completing(claimed))
    assert r.startswith(f"{ARCH} cannot complete: {CTX}: title: no title block")
    assert FIX in r
    assert "critic-verdict" in r
    commit(claimed, "docs: views")
    assert f"{CTX}: legend" in str(completing(claimed))
    put(claimed, CTX, GOOD)
    commit(claimed, "docs: views fixed")
    now = str(completing(claimed))
    assert "drawio" not in now
    assert "critic-verdict" in now
    # beyond upstream's case: with its review recorded, the lint no longer refuses; the outputs check is next (the
    # views were committed without the node's Harness-Node line and have no exports), spending no attempt
    review(claimed)
    outputs = str(completing(claimed))
    assert outputs.startswith(f"{ARCH}: commit ")
    assert "title block" not in outputs
    assert by_id(plan(claimed), ARCH).get("attempts", 0) == 0


def test_the_lint_refuses_a_node_whose_review_passed_without_spending_an_attempt(claimed: Path) -> None:
    # the lint refuses once the gates pass, never spending an attempt (no review failed)
    put(claimed, DOC, "# Solution\n")
    put(claimed, CTX, BARE)
    commit(claimed, "docs: views")
    review(claimed)
    head = git(claimed, "rev-parse", "HEAD")
    assert str(completing(claimed)) == refusal(claimed)
    assert git(claimed, "rev-parse", "HEAD") == head
    node = by_id(plan(claimed), ARCH)
    assert (node["status"], node.get("attempts", 0)) == ("running", 0)


def test_a_failed_review_counts_its_attempt_and_is_archived_even_while_the_lint_refuses(claimed: Path) -> None:
    # diagram-lint.test.ts:531, plan complete's half: the lint never loses a failed review
    put(claimed, DOC, "# Solution\n")
    put(claimed, CTX, BARE)
    commit(claimed, "docs: views")
    review(
        claimed,
        "changes-required",
        summary="The context view has no title block.",
        findings=[{"id": "F1", "severity": "major", "message": "add a title block"}],
    )
    r = str(completing(claimed))
    node = by_id(plan(claimed), ARCH)
    assert (node["attempts"], node["status"]) == (1, "running")
    verdicts = claimed / ".harness/changes/CHG-0001/verdicts"
    assert (verdicts / f"history/{ARCH}.critic-verdict.attempt-1.json").is_file()
    assert not (verdicts / f"{ARCH}.critic-verdict.json").exists()
    assert "critic-verdict: changes-required" in r
    assert "add a title block" in r
    assert f"{CTX}: title: no title block" in r
    # a second call with no new verdict spends nothing more: the lint and the missing review refuse it
    completing(claimed)
    assert by_id(plan(claimed), ARCH)["attempts"] == 1


# --- solution-arch.test.ts --------------------------------------------------------------------------------------------


def test_plan_complete_refuses_a_drawio_architect_node_when_the_base_is_not_here(claimed: Path) -> None:
    # solution-arch.test.ts:490
    edit(claimed, lambda p: p.update(baseBranch="gone"), "chore: base gone (fixture)")
    assert problems(claimed) == [missing_base("gone")]
    assert "gone is not here: fetch it (git fetch origin gone)" in refusal(claimed)
    assert refusal(claimed).count("gone is not here") == 1


def test_the_second_to_create_the_document_is_refused_at_plan_complete_until_it_merges_the_base(tmp_path: Path) -> None:
    # solution-arch.test.ts:513
    repo, _ = onboarded(tmp_path, remote=False)
    plan_create(repo, PlanCreateOptions(title="A", requested_by="@dev"), catalogue=CATALOGUE)
    a = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    plan_create(repo, PlanCreateOptions(title="B", requested_by="@dev"), catalogue=CATALOGUE)
    # change A lands its document on develop first
    git(repo, "switch", "-q", a)
    put(repo, DOC, "# A's solution\n")
    commit(repo, "docs: A's architecture")
    git(repo, "switch", "-q", "develop")
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", a)
    # change B created its own document, without A's
    git(repo, "switch", "-q", "feature/CHG-0002-b")
    put(repo, DOC, "# B's solution\n")
    path = repo / ".harness/changes/CHG-0002/plan.json"
    p = json.loads(path.read_text())
    for n in p["nodes"]:
        if n["id"] in ("N01-clarify", "N02-requirements"):
            n["status"] = "complete"
    by_id(p, ARCH)["status"] = "running"
    path.write_text(json.dumps(p, indent=2))
    commit(repo, "docs: B's architecture")
    found = problems(repo)
    assert len(found) == 1
    assert found[0].startswith("develop has a commit touching docs/architecture/ (")
    assert found[0].endswith(
        ") that this change does not contain, and this change created docs/architecture/solution.md: merge the "
        "up-to-date develop and amend the document instead"
    )
    ahead = git(repo, "rev-list", "-1", "HEAD..develop", "--", "docs/architecture/")
    assert f"({ahead[:12]})" in found[0]
    assert first_change_conflict(repo, active_plan(repo).plan) == found[0]
    verified = gate_verify(repo, "CHG-0002", catalogue=CATALOGUE, github=FakeGitHub(), gate="spec-integrity")
    assert verified == [f"spec-integrity: {found[0]}"]
    # merging the up-to-date base and amending the document clears it
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", "-X", "ours", "develop")
    assert problems(repo) == []


# --- coverage ---------------------------------------------------------------------------------------------------------


def test_the_constants_and_the_solution_arch_node() -> None:
    # coverage: the document and its folder; the node is drawio-architect's in phase 2, never a human gate
    assert (ARCHITECTURE_DIR, SOLUTION_DOC) == ("docs/architecture", "docs/architecture/solution.md")
    node = {"id": "N05", "kind": "agent", "agent": "drawio-architect", "phase": "2"}
    assert solution_arch_node({"nodes": [node]}) == node
    assert solution_arch_node({"nodes": [{**node, "phase": "3"}]}) is None
    assert solution_arch_node({"nodes": [{**node, "kind": "human-gate"}]}) is None


def test_only_a_drawio_architect_agent_node_is_linted(claimed: Path) -> None:
    # coverage: a human gate and another agent's node are not this check's; a node without outputs is only checked for
    # two first changes
    put(claimed, CTX, BARE)
    assert problems(claimed, "N04-spec-freeze") == []
    assert problems(claimed, "N02-requirements") == []
    edit(claimed, lambda p: by_id(p, ARCH).update(outputs=["", *[]]))
    assert problems(claimed) == []
    # another drawio-architect node is linted, but two first changes are the solution-arch node's alone
    put(claimed, DOC, "# Solution\n")
    a = active_plan(claimed)
    views = {**by_id(a.plan, ARCH), "id": "N09-views", "phase": "3", "outputs": ["docs/architecture/drawio/"]}
    assert drawio_node_problems(claimed, a, views)[0].startswith(f"{CTX}: title: no title block")


def test_a_link_and_a_diagram_deleted_in_the_working_tree(claimed: Path) -> None:
    # coverage: a .drawio that is a link is not linted, and says why; one deleted in the working tree is not read
    put(claimed, "docs/architecture/drawio/gone.drawio", BARE)
    commit(claimed, "docs: a view")
    os.remove(claimed / "docs/architecture/drawio/gone.drawio")
    put(claimed, "elsewhere.drawio", GOOD)
    os.symlink(claimed / "elsewhere.drawio", claimed / "docs/architecture/drawio/link.drawio")
    assert problems(claimed) == [
        "docs/architecture/drawio/link.drawio: symlink: not linted (commit the diagram itself, not a link)",
        FIX,
    ]


def test_a_base_with_no_history_in_common(claimed: Path) -> None:
    # coverage: a base branch that shares no history with HEAD cannot be compared, for the document or the views
    empty = git(claimed, "hash-object", "-t", "tree", "/dev/null")
    orphan = git(claimed, *IDENTITY, "commit-tree", empty, "-m", "an unrelated root (fixture)")
    git(claimed, "branch", "orphan", orphan)
    edit(claimed, lambda p: p.update(baseBranch="orphan"))
    no_fork = "HEAD has no merge-base with orphan: fetch its history"
    assert problems(claimed) == [no_fork, no_fork]
    assert first_change_conflict(claimed, active_plan(claimed).plan) == no_fork


def test_first_change_conflict_needs_a_solution_arch_node_and_a_readable_base(claimed: Path) -> None:
    # coverage: no solution-arch node, no base, a document the fork already has, a head without one
    p = plan(claimed)
    assert first_change_conflict(claimed, {**p, "nodes": []}) is None
    assert first_change_conflict(claimed, {**p, "baseBranch": "gone"}) == missing_base("gone")
    assert first_change_conflict(claimed, p) is None  # HEAD has no document
    put(claimed, DOC, "# Solution\n")
    commit(claimed, "docs: solution")
    assert first_change_conflict(claimed, p) is None  # the base did not move under docs/architecture/
    git(claimed, "switch", "-q", "develop")
    put(claimed, DOC, "# on develop\n")
    commit(claimed, "docs: the base's own (fixture)")
    git(claimed, "switch", "-q", "-")
    git(claimed, *IDENTITY, "merge", "-q", "--no-edit", "-X", "ours", "develop")
    assert first_change_conflict(claimed, p) is None  # the fork has the document: an amendment, not a first change


def test_base_ref_of_and_fork_point(claimed: Path, tmp_path: Path) -> None:
    # coverage: origin's ref first, then the local branch; a name that is no branch or starts with - is none; the fork
    # point of a commit that is not here, or not a commit name, is none
    assert base_ref_of(claimed, "develop") == "refs/heads/develop"
    assert base_ref_of(claimed, "-develop") is None
    assert base_ref_of(claimed, "a..b") is None
    assert base_ref_of(claimed, "gone") is None
    git(claimed, "update-ref", "refs/remotes/origin/develop", "develop")
    assert base_ref_of(claimed, "develop") == "refs/remotes/origin/develop"
    head = git(claimed, "rev-parse", "HEAD")
    develop = git(claimed, "rev-parse", "develop")
    assert fork_point(claimed, "refs/heads/develop", "HEAD") == develop
    assert fork_point(claimed, "refs/heads/develop", head[:12]) == develop
    assert fork_point(claimed, "refs/heads/develop", "main~1") is None
    assert fork_point(claimed, "refs/heads/develop", "0" * 40) is None
