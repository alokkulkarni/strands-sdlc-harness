"""The M04 exit fixture (plan/build-plan.md M04's exit criteria; REQ-ORC-008, REQ-GOV-005, REQ-APR-005; carried D-48):
on a private fixture repository a greenfield change planned with `branching` left out is three-level; its node and
phase PRs and its change PR merge through merge_request only after their gates and a listed approver's review of
their head, never the requester's, the change PR squashed into the base once its checks are green.

The change uses only the gates M04 ports (D-52): phases 0-2 (clarify, requirements, the spec and its freeze), as 8b's
`ready_change` drives them, here unpinned (no `earlier_model`), so plan create's default decides the model. The node
and phase PRs merge in `ready_change`, each after a listed approver's review of its head; their refusals of the
requester and of an earlier head are `test_merge_request.py`'s cases. Here the change PR's refusals are exercised.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from scratch import git
from sdlc_state.errors import RefusedError
from sdlc_state.github import Check
from sdlc_state.plan_dag import active_plan, plan_status
from test_branches import BRANCH, origin_of, plan, take, three  # noqa: F401 - the fixture, as pytest finds it
from test_merge_request import feature_status, merge, ready_change, review

pytestmark = pytest.mark.usefixtures("no_actor")


def test_the_m04_exit_a_default_greenfield_change_merges_level_by_level_only_with_a_listed_approvers_review(
    three: Callable[..., Path],  # noqa: F811 (the imported fixture)
    tmp_path: Path,
) -> None:
    repo, gh, change_head = ready_change(lambda **o: three(**{**o, "branching": None}), tmp_path)
    p = plan(repo)
    assert p["branching"] == "three-level"
    # every node and phase PR merged through merge_request, with a merge commit, each after its approval
    assert gh.merges == [1, 2, 3, 4]
    assert {c["status"] for c in p["phases"]} == {"merged"}
    # its gates first: the change PR's required checks green
    review(gh, 9, "tl", "APPROVED", change_head)
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 9)
    assert str(err.value).startswith("the change PR's required checks are not green: no check has reported yet")
    gh.reviews_of[9] = []
    gh.checks_of[9] = [Check("sdlc gate verify", "success")]
    # the requester's own approval of the change PR's head never counts
    needs = (
        f"PR #9 needs an approving review of {change_head[:12]} by @po, @tl (not the requester @dev) before "
        "merge_request merges it: ask for it (gh pr review 9 --approve), then run merge_request again"
    )
    review(gh, 9, "dev", "APPROVED", change_head)
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 9)
    assert str(err.value) == needs
    assert (gh.merges, feature_status(repo)) == ([1, 2, 3, 4], "analysis")
    # a listed approver's approval of an earlier head does not either
    review(gh, 9, "tl", "APPROVED", git(repo, "rev-parse", f"{change_head}~1"))
    with pytest.raises(RefusedError) as err:
        merge(repo, gh, 9)
    assert str(err.value) == needs
    review(gh, 9, "tl", "APPROVED", change_head)
    r = merge(repo, gh, 9)
    assert (r.pr, r.level, r.base, r.already, r.warning) == (9, "change", "develop", False, "")
    develop = git(origin_of(repo), "rev-parse", "refs/heads/develop")
    assert r.merge_commit == develop
    assert len(git(origin_of(repo), "rev-list", "--parents", "-n", "1", develop).split()) == 2
    assert git(origin_of(repo), "branch", "--list", BRANCH) == ""
    assert feature_status(repo) == "merged"
    # three-level-after-merge.test.ts:12, its waiting half: a merged change waits on no person (its merged header and
    # its release node after the merge: no post-merge path for a three-level change yet, M20e)
    assert plan_status(repo).waiting == []
    # owner 2026-12-22: no node of a merged three-level change is claimed, a release node after the merge included
    # (it has no post-merge path); the refusal comes before the node's own checks
    change_id = active_plan(repo).change_id
    with pytest.raises(RefusedError) as err:
        take(repo, p["nodes"][-1]["id"])
    assert str(err.value) == (
        f"{change_id}'s change PR has merged (features/{change_id}.json on harness-state says merged): a three-level "
        "change runs no node after its merge; its remaining work goes in a new change"
    )
