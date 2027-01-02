"""pr_open's level and record (D-90, REQ-RUN-015; owner 2026-12-31): the PR a run opens, from its branch into the
branch the plan says, and the plan's record of its number. A three-level node's run opens its node PR into its phase's
cut not yet merged, recorded as the node's `pr`; a run on the change branch opens the change PR into the plan's base,
in a three-level change once a phase merged, recorded as the plan's `pr` (three-level only, as the schema says). A
number recorded is the PR, never replaced by another.

Ported, minimally, from sdlc-harness `21adf8c` `packages/cli/src/pr-open.ts` (`nodeOpen`, `changeOpen`: the running
node, the open cut, the merged phase, a recorded PR returned); its worktree, stamping and generated body are not ported:
the worker's run commits and pushes through its own tools, and the agent writes the title and body.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from scratch import git
from sdlc_state.errors import RefusedError
from sdlc_state.pr_open import PrTarget, pr_target, record_pr
from test_branches import (  # noqa: F401 - the fixtures, as pytest finds them
    BRANCH,
    CATALOGUE,
    origin_of,
    plan,
    requirements_claimed,
    save,
    take,
    three,
)

NODE = "N02-requirements"
NODE_BRANCH = f"{BRANCH}--{NODE}"
P1 = f"{BRANCH}--p1-requirements"


def node_of(repo: Path, node_id: str = NODE) -> dict[str, object]:
    return next(n for n in plan(repo)["nodes"] if n["id"] == node_id)


def on_origin(repo: Path) -> str:
    return git(origin_of(repo), "rev-parse", f"refs/heads/{BRANCH}")


def test_a_running_node_opens_its_node_pr_into_its_phase_cut_and_the_plan_records_its_number(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_claimed(three, tmp_path / "run")
    t = pr_target(repo, NODE, "r-1")
    assert t == PrTarget("node", NODE_BRANCH, P1, recorded=None)
    assert record_pr(repo, NODE, "r-1", t, 4, catalogue=CATALOGUE) is True
    assert node_of(repo)["pr"] == {"number": 4}
    assert git(repo, "log", "-1", "--format=%s") == f"chore(harness): {NODE}'s PR #4"
    assert git(repo, "rev-parse", "HEAD") == on_origin(repo)  # the record is pushed, as every plan write is
    # the PR recorded is returned, and the same number again writes nothing
    assert pr_target(repo, NODE, "r-1").recorded == 4
    before = git(repo, "rev-parse", "HEAD")
    assert record_pr(repo, NODE, "r-1", t, 4, catalogue=CATALOGUE) is False
    assert git(repo, "rev-parse", "HEAD") == before
    with pytest.raises(RefusedError, match=rf"{NODE} records PR #4: PR #5 is never recorded in its place"):
        record_pr(repo, NODE, "r-1", t, 5, catalogue=CATALOGUE)
    assert node_of(repo)["pr"] == {"number": 4}


def test_a_pr_opened_into_a_branch_the_plan_no_longer_names_is_not_recorded(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_claimed(three, tmp_path / "run")
    moved = PrTarget("node", NODE_BRANCH, f"{BRANCH}--p1-requirements-s1", recorded=None)
    with pytest.raises(RefusedError, match=rf"{NODE}'s PR is now {NODE_BRANCH} into {P1}: PR #4 is not recorded"):
        record_pr(repo, NODE, "r-1", moved, 4, catalogue=CATALOGUE)
    assert "pr" not in node_of(repo)


def test_a_node_pr_needs_its_node_running_under_the_run_and_its_phase_cut_not_merged(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, _ = requirements_claimed(three, tmp_path / "run")
    with pytest.raises(RefusedError, match=rf"{NODE} is not running under r-2: it opens no PR"):
        pr_target(repo, NODE, "r-2")
    t = pr_target(repo, NODE, "r-1")
    p = plan(repo)
    next(c for c in p["phases"] if c["branch"] == P1)["status"] = "pr-open"  # a phase PR open still takes node PRs
    save(repo, p, "chore: phase 1's PR open (fixture)")
    assert pr_target(repo, NODE, "r-1").base == P1
    p = plan(repo)
    next(c for c in p["phases"] if c["branch"] == P1)["status"] = "merged"
    save(repo, p, "chore: phase 1 merged (fixture)")
    with pytest.raises(RefusedError, match=rf"{NODE}'s phase has no open phase branch to take its PR"):
        pr_target(repo, NODE, "r-1")
    with pytest.raises(RefusedError, match=rf"{NODE}'s phase has no open phase branch to take its PR"):
        record_pr(repo, NODE, "r-1", t, 4, catalogue=CATALOGUE)  # asked again under the write
    assert "pr" not in node_of(repo)


def test_a_run_on_the_change_branch_opens_the_change_pr_once_a_phase_merged_recorded_as_the_plans(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three()
    take(repo, "N01-clarify", run_id="o-1")  # the orchestrator's node: no node branch, so it runs on the change branch
    with pytest.raises(RefusedError, match=r"the change PR opens when its first phase PR merges"):
        pr_target(repo, "N01-clarify", "o-1")
    p = plan(repo)
    p["phases"] = [{"phase": "1", "branch": P1, "status": "merged"}]
    save(repo, p, "chore: phase 1 merged (fixture)")
    t = pr_target(repo, "N01-clarify", "o-1")
    assert t == PrTarget("change", BRANCH, "develop", recorded=None)
    assert record_pr(repo, "N01-clarify", "o-1", t, 9, catalogue=CATALOGUE) is True
    assert plan(repo)["pr"] == {"number": 9}
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): the change PR #9"
    assert pr_target(repo, "N01-clarify", "o-1").recorded == 9


@pytest.mark.usefixtures("earlier_model")  # a plan planned before three-level greenfield plans keeps its two levels
def test_a_two_level_change_pr_goes_into_the_base_and_the_plan_records_none(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
) -> None:
    repo = three(branching=None)
    take(repo, "N01-clarify", run_id="o-1")
    t = pr_target(repo, "N01-clarify", "o-1")
    assert t == PrTarget("change", BRANCH, "develop", recorded=None, records=False)
    before = git(repo, "rev-parse", "HEAD")
    assert record_pr(repo, "N01-clarify", "o-1", t, 9, catalogue=CATALOGUE) is False
    assert git(repo, "rev-parse", "HEAD") == before and "pr" not in plan(repo)
