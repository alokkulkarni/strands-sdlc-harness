"""merge_request in a three-level change (D-48, D-51, SDD 02 §6 "Merging at each level"; REQ-ORC-008, REQ-GOV-005,
REQ-GOV-006, REQ-GOV-008), under the checkout's write lock from the verify to the record: the PR's level from the
plan's record of its head branch, refused unless its base and head are a recorded node → phase, phase → change or
change → base pair; open, ready, mergeable, its head origin's and the commit this level's verify passed on, and a listed
approver's approving review of that head (no auto-merge at any level). GitHub merges a node or phase PR with a merge
commit, bound to that head; the change PR, its required checks green too, squashed into the base.

Ported from sdlc-harness `21adf8c` `packages/cli/src/merge-levels.ts` (`mergeLevelPr`, `recordedMerge`, `approved`,
`levelProblems`, `nodeLevel`, `phaseLevel`, `doMerge`, `recover`, `record`) and `pr-levels.ts` (`levelOf`,
`approvalOfHead`). Not carried: the node worktree's removal and its check for work left in it (node checkouts are the
worker's, M07); the multi-repository refusal's repository locks and the change PR's cross-squad overlaps
(`mergeOverlaps`, M13); bringing a checked-out base up to date after the change PR's merge (the merge is GitHub's API
call, so the checkout stays on the change branch).
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_yaml

from sdlc_state.approvals import decisive_reviews
from sdlc_state.branching import is_three_level, remote_ref, tip_of, with_write_lock
from sdlc_state.catalogue import Catalogue
from sdlc_state.checks_drift import add_checks, checks_configured, verify_drift, workflows_in_change
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.gate_verify import gate_verify
from sdlc_state.git import RECEIVE_PACK, UPLOAD_PACK, GitError, clean_merge, git, git_ok, has_remote, safe_git
from sdlc_state.github import Check, GitHub, PullRequest, Review, origin_repo
from sdlc_state.governance import Governance, governance
from sdlc_state.level_verify import node_verify_problems, phase_of_node, phase_verify_problems
from sdlc_state.plan_dag import ActivePlan, abandoned_problem, active_plan, change_record, downgrade_problem
from sdlc_state.plan_write import Change, write_plan
from sdlc_state.platform import PLATFORM_FILE, PREFIX
from sdlc_state.post_merge import MERGE_COMMIT, MERGED_PR, POST_MERGE_PR, PostMerge, finish_merge, plan_at
from sdlc_state.post_merge_rules import after_merge, is_post_merge, pending_after_merge
from sdlc_state.pr_levels import Approvers, _same, _short, branching_problems, draft_run, level_approvers
from sdlc_state.run_records import end_run
from sdlc_state.state import set_feature_status
from sdlc_state.verdicts import requester

_SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class LevelMerge:
    """What merge_request did: the PR, its level, the branch it went into and GitHub's merge commit ("" for a PR
    merged and recorded before, `already`). `warning`: the change PR merged, but its record could not all be written."""

    pr: int
    level: str
    base: str
    merge_commit: str
    already: bool = False
    warning: str = ""
    # carried D-54: "none-configured" when the change PR merged with no check configured (github.checks: none)
    checks: str = ""
    # carried D-56: the plan on its post-merge branch, when nodes run after the change PR's merge
    post_merge: PostMerge | None = None


@dataclass(frozen=True)
class _Level:
    level: str  # node | phase | change
    base: str
    item: dict[str, Any]  # the node, the phase cut, or the plan


def _marker(root: Path, n: int) -> Path:
    """merge_request's record of a merge it started (DEV-234), one per PR, written right before GitHub's merge: a re-run
    after a crash finishes only its own merge, and only once that merge's verify and approval hold again."""
    return root / ".harness" / "tmp" / f"merging-{n}.json"


def merge_request(
    root: Path | str, pr: int, *, catalogue: Catalogue, github: GitHub, change: str | None = None
) -> LevelMerge:
    """Merges node, phase or change PR `pr` of the change (see the module), or says it already did."""
    if pr < 1:
        raise UsageError("name the PR: a PR number (a node, phase or change PR of the change; plan status lists them)")
    a = active_plan(root, change)
    if not is_three_level(a.plan):
        downgraded = downgrade_problem(a.root, a.change_id, a.plan)
        if downgraded:
            raise RefusedError(downgraded)
        base, current = a.plan["baseBranch"], git(a.root, ["branch", "--show-current"])
        if current == base != a.plan["branch"]:
            # carried D-56: on the base, where the change merged, the move of its post-merge nodes finishes (or the
            # plan is found moved, or every node of it complete)
            return with_write_lock(a.root, lambda: _on_base(a, pr, catalogue, github))
        return with_write_lock(a.root, lambda: _merge_change(a, pr, catalogue, github))
    return with_write_lock(a.root, lambda: _merge(a, pr, catalogue, github))


def _merge_change(a: ActivePlan, n: int, catalogue: Catalogue, github: GitHub) -> LevelMerge:
    """merge.ts `merge` for a change of the earlier model (two levels; carried SH-02 §6 "Checks on the change PR"):
    an active or marked change, never into main; its PR from the plan's branch into the plan's base, open and ready;
    the checkout on that branch, clean, at the PR's head; no squad or platform edit (D-33); every node before the merge
    complete; gate verify passing. An unmarked plan is then marked complete in a commit of its own, and the run stops:
    the next run merges that head, once a listed approver approved it and its checks are green (no auto-merge, frozen
    REQ-GOV-005), squashed. Upstream's lite merge read no review: an approval is needed in every profile here."""
    plan, cid = a.plan, a.change_id
    gone = abandoned_problem(a.root, cid, plan)
    if gone is not None:
        raise RefusedError(gone)
    if plan.get("status") not in ("active", "complete"):
        raise RefusedError(f"{cid} is {plan.get('status')}: merge_request merges an active change")
    base, branch = plan["baseBranch"], plan["branch"]
    if base == "main":
        raise RefusedError("the plan's base branch is main; merge_request never merges into main")
    slug = origin_repo(a.root)
    if not slug:
        raise RefusedError("this repository's origin is not on GitHub: the change PR merges on GitHub")
    try:
        gov = governance(a.root, cid, plan, catalogue=catalogue)
    except GitError as err:
        raise RefusedError(f"governance: {err}") from None
    info = _read_pull(a.root, github, n)
    if info.head != branch:
        raise RefusedError(f"PR #{n} is from {info.head or 'unknown'}, not {branch}")
    if info.head_repo.lower() != slug.lower():
        raise RefusedError(
            f"PR #{n} is from {info.head_repo or 'a deleted repository'}, not {slug}: merge_request merges the "
            f"change's own branch; ask the author to push to {slug}"
        )
    if info.base != base:
        raise RefusedError(f"PR #{n} targets {info.base or 'unknown'}; merge_request merges only into {base}")
    level = _Level("change", base, plan)
    if info.state == "merged":
        return _then_move(a, _recover(a, n, level, info, gov, catalogue, github), catalogue, github)
    _ready_checkout(a)
    if info.state != "open":
        raise RefusedError(f"PR #{n} is {info.state}: reopen it on GitHub, then run merge_request again")
    if info.draft:
        raise RefusedError(f"PR #{n} is a draft: mark it ready for review, then run merge_request again")
    has_base = git_ok(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}"])
    base_ref = remote_ref(base, True)
    if not has_base or not git_ok(a.root, ["rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}"]):
        raise RefusedError(f"the plan's base branch {base} is not here or on origin: fetch it (git fetch origin)")
    squad = _squad_edits(a, gov, base_ref)
    if squad:
        raise RefusedError(squad)
    docs = is_post_merge(plan)
    waiting = [x for x in plan["nodes"] if x["status"] != "complete" and (docs or not after_merge(x))]
    if waiting:
        named = ", ".join(f"{x['id']} ({x['status']})" for x in waiting)
        raise RefusedError(
            f"{cid} has {len(waiting)} node(s) not complete: {named}; merge_request merges "
            + (
                f"{branch} once every post-merge node is complete"
                if docs
                else "a change whose nodes before the merge are complete"
            ),
            {"pending": [{"id": x["id"], "status": x["status"]} for x in waiting]},
        )
    failures = gate_verify(a.root, cid, catalogue=catalogue, github=github, pr=n)
    if failures:
        raise RefusedError(f"gate verify fails; nothing merged: {'; '.join(failures)}", {"failures": failures})
    # carried D-54: in regulated, the comparison of the config with GitHub that gate verify runs; lite's differences
    # are warnings, which sdlc gate verify prints, so lite's merge does not read them
    drift = verify_drift(a.root, github, catalogue=catalogue).failures if catalogue.is_regulated(gov.profile) else []
    if drift:
        raise RefusedError(f"gate verify fails; nothing merged: {'; '.join(drift)}", {"failures": drift})
    head = git(a.root, ["rev-parse", "HEAD"])
    if info.head_sha != head:
        raise RefusedError(
            f"PR #{n} is at {_short(info.head_sha)}, not the verified HEAD {_short(head)}; push or pull so they match"
        )
    if info.mergeable is None:
        raise RefusedError(
            f"GitHub has not yet worked out whether PR #{n} merges cleanly: run merge_request again in a minute"
        )
    if info.mergeable is False:
        raise RefusedError(f"PR #{n} conflicts with {base}: merge {base} into {branch}, then run merge_request again")
    # carried D-54: before the mark, so a repository no check can ever report on is refused with nothing written
    checks = _read_checks(a, n, github)
    none, why = (False, "") if checks else _no_check(a, gov, catalogue, github, slug, base_ref)
    if plan.get("status") != "complete":
        # the head that merges carries the mark, so the approval and the checks must cover it: this run stops here
        def mark(b: ActivePlan) -> Change[None]:
            b.plan["status"] = "complete"
            return Change(f"chore(harness): mark {cid} complete for merge", None)

        write_plan(a.root, cid, mark, catalogue=catalogue)
        marked = _short(git(a.root, ["rev-parse", "HEAD"]))
        earlier = "(an approval of an earlier commit does not)"
        raise RefusedError(
            f"marked {cid} complete in {marked} and pushed it; run merge_request again once a listed approver's "
            f"approving review of {marked} covers that commit {earlier}: PR #{n} has no checks to wait for "
            "(github.checks: none)"
            if none
            else f"marked {cid} complete in {marked} and pushed it; run merge_request again once PR #{n}'s checks and "
            f"a listed approver's approving review of {marked} cover that commit {earlier}"
        )
    review = _approved(a, n, head, level, gov, catalogue, github)
    _green(n, checks, none, why)
    return _then_move(a, _do_merge(a, n, level, head, review, gov, github, catalogue, none=none), catalogue, github)


def _on_base(a: ActivePlan, n: int, catalogue: Catalogue, github: GitHub) -> LevelMerge:
    """merge_request on the base for a merged change with nodes after its merge (post-merge.ts `finishMerge`): the
    move finished, or the plan found on its post-merge branch already (nothing written)."""
    done = finish_merge(a.root, a.change_id, github=github, catalogue=catalogue, pr=n)
    return LevelMerge(done.pr, "change", a.plan["baseBranch"], done.commit, already=not done.moved, post_merge=done)


def _then_move(a: ActivePlan, r: LevelMerge, catalogue: Catalogue, github: GitHub) -> LevelMerge:
    """A two-level change PR just merged (or found merged and recorded) with nodes still to run after it: the checkout
    goes to the base, as origin has it, and the plan moves to its post-merge branch. The merge stands whatever the move
    does: a move that fails is a warning naming the way on (merge_request on the base)."""
    if r.warning or is_post_merge(a.plan) or not pending_after_merge(a.plan):
        return r
    base = a.plan["baseBranch"]
    try:
        git(a.root, ["switch", "-q", base])
        git(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}"])
        git(a.root, ["merge", "-q", "--ff-only", f"refs/remotes/origin/{base}"])
        done = finish_merge(a.root, a.change_id, github=github, catalogue=catalogue, pr=r.pr)
    except Exception as err:  # merged on GitHub whatever the move does: a re-run on the base moves it
        first = str(err).strip().split("\n", 1)[0]
        return replace(
            r,
            warning=f"merged, but {a.change_id}'s post-merge nodes were not moved to their branch ({first}): run "
            f"merge_request for PR #{r.pr} with change {a.change_id} on {base}",
        )
    return replace(r, post_merge=done)


def _merge(a: ActivePlan, n: int, catalogue: Catalogue, github: GitHub) -> LevelMerge:
    if any("repo" in x for x in a.plan["nodes"]):
        raise RefusedError(
            f"{a.change_id} spans several repositories, whose PRs merge_request does not merge level by level yet "
            "(M13): leave them open"
        )
    slug = origin_repo(a.root)
    if not slug:
        raise RefusedError("this repository's origin is not on GitHub: a three-level change's PRs merge on GitHub")
    info = _read_pull(a.root, github, n)
    done = _recorded_merge(a.plan, info.head, n)
    if done is not None and info.state == "merged":
        return LevelMerge(n, done[0], done[1], info.merge_commit, already=True)
    unknown = _level_of(a.plan, info.head, n) is None
    if unknown or info.state == "merged":
        behind = _behind_problem(a, info, n, unknown)
        if behind:
            raise RefusedError(behind)
    if info.head_repo.lower() != slug.lower():
        raise RefusedError(
            f"PR #{n} is from {info.head_repo or 'a deleted repository'}, not {slug}: merge_request merges the "
            f"change's own branches; ask the author to push to {slug}"
        )
    level = _level_of(a.plan, info.head, n)
    if level is None:
        raise RefusedError(
            f"PR #{n} ({info.head or 'unknown'} into {info.base or 'unknown'}) is no node, phase or change PR "
            f"{a.change_id}'s plan records: each level's PR is opened with pr_open"
        )
    if info.base != level.base:
        raise RefusedError(
            f"PR #{n} goes from {info.head} into {info.base or 'unknown'}, not {level.base}: a {level.level} PR goes "
            f"into {level.base}; retarget it"
        )
    # carried SH-02 §6: an abandoned change's PRs never merge, nor is a merge of one recorded (fails closed)
    gone = abandoned_problem(a.root, a.change_id, a.plan)
    if gone is not None:
        raise RefusedError(gone)
    try:
        gov = governance(a.root, a.change_id, a.plan, catalogue=catalogue)
    except GitError as err:
        raise RefusedError(f"governance: {err}") from None
    if info.state == "merged":
        return _recover(a, n, level, info, gov, catalogue, github)
    _ready_checkout(a)
    if info.state != "open":
        raise RefusedError(f"PR #{n} is closed: reopen it on GitHub, then run merge_request again")
    if info.draft:
        raise RefusedError(f"PR #{n} is a draft: its gates come first, then pr_ready marks it ready")
    if info.mergeable is None:
        raise RefusedError(
            f"GitHub has not yet worked out whether PR #{n} merges cleanly: run merge_request again in a minute"
        )
    if info.mergeable is False:
        raise RefusedError(
            f"PR #{n} conflicts with {level.base}: plan reopen {level.item['id']}, and its agent merges {level.base} "
            "into its node branch"
            if level.level == "node"
            else f"PR #{n} conflicts with {level.base}: reopen a node of the phase with plan reopen <node> --conflict "
            "(or merge the base with merge_base)"
        )
    head = info.head_sha
    tip = tip_of(a.root, info.head, has_remote(a.root))
    if not _SHA.fullmatch(head) or tip != head:
        raise RefusedError(
            f"PR #{n}'s head {_short(head)} is not origin's {info.head} ({_short(tip)}): run merge_request again once "
            "GitHub has the push"
        )
    if level.level != "change":  # the change PR's checkout is checked against its head
        _at_origin(a)
    problems = _level_problems(a, level, head, gov, catalogue, github, pr=n)
    if problems:
        raise RefusedError(f"PR #{n} does not merge yet: {'; '.join(problems)}", {"failures": problems})
    review = _approved(a, n, head, level, gov, catalogue, github)
    if level.level == "change":
        _checks_green(a, n, github)
    return _do_merge(a, n, level, head, review, gov, github, catalogue)


def _read_pull(root: Path, github: GitHub, n: int) -> PullRequest:
    try:
        return github.pull_request(root, str(n))
    except Exception as err:  # whatever the GitHub client raises, the merge refuses (fails closed)
        raise RefusedError(f"cannot read PR #{n} on GitHub: {err}; run merge_request again once it can") from None


def _recorded_merge(plan: dict[str, Any], head_ref: str, n: int) -> tuple[str, str] | None:
    """The level and base of a PR the plan already records as merged, or None."""
    for x in plan["nodes"]:
        if x["status"] == "complete" and (x.get("pr") or {}).get("number") == n and x["pr"].get("head"):
            if x.get("branch") == head_ref:
                return "node", f"{x['id']}'s phase branch"
    for c in plan.get("phases") or []:
        if c["status"] == "merged" and (c.get("pr") or {}).get("number") == n and c["branch"] == head_ref:
            return "phase", plan["branch"]
    return None


def _level_of(plan: dict[str, Any], head_ref: str, n: int) -> _Level | None:
    """The level of PR `n` from `head_ref` (upstream's `levelOf`): a node's or a phase cut's recorded PR."""
    node = next(
        (x for x in plan["nodes"] if x.get("branch") == head_ref and (x.get("pr") or {}).get("number") == n), None
    )
    if node is not None:
        cut = phase_of_node(plan, node)
        return _Level("node", cut["branch"] if cut else "(its phase has no open cut)", node)
    cut = next(
        (c for c in plan.get("phases") or [] if c["branch"] == head_ref and (c.get("pr") or {}).get("number") == n),
        None,
    )
    if cut is not None:
        return _Level("phase", plan["branch"], cut)
    if head_ref == plan["branch"] and (plan.get("pr") or {}).get("number") == n:
        return _Level("change", plan["baseBranch"], plan)
    return None


def _ready_checkout(a: ActivePlan, what: str = "merge_request") -> None:
    """The checkout merge_request verifies and records from: the change branch, every change committed."""
    current = git(a.root, ["branch", "--show-current"])
    if current != a.plan["branch"]:
        raise RefusedError(
            f"run {what} in the checkout on {a.plan['branch']} (it is on {current or 'a detached HEAD'})"
        )
    if git(a.root, ["status", "--porcelain"]) != "":
        raise RefusedError(
            "the checkout has uncommitted changes: commit or stash them; merge_request verifies only committed work"
        )


def _behind_problem(a: ActivePlan, info: PullRequest, n: int, unknown: bool) -> str | None:
    """Why a checkout behind origin's change branch cannot read PR `n`, or None: origin's plan records its merge, or,
    where this plan does not know the PR, records the PR. Never read as a merge outside merge_request, nor as none of
    the change's. A recovery's merge is not recorded yet, on origin either: it goes on. Unreadable, it says nothing."""
    branch = a.plan["branch"]
    if not git_ok(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"]):
        return None
    theirs = plan_at(a.root, f"refs/remotes/origin/{branch}", a.change_id)
    if theirs is None:
        return None
    try:
        recorded = _recorded_merge(theirs, info.head, n) is not None or (
            unknown and _level_of(theirs, info.head, n) is not None
        )
    except (KeyError, TypeError, AttributeError):  # origin's plan as committed, not schema-checked here
        return None
    if not recorded:
        return None
    return (
        f"PR #{n} is recorded on origin's {branch} but not in this checkout, which is behind: git pull --ff-only, then "
        "run merge_request again"
    )


def _at_origin(a: ActivePlan) -> None:
    """A node or phase PR's verify reads the plan from this checkout, so it is origin's change branch: neither behind a
    push from another checkout (a reopen it would miss) nor ahead of it with work not pushed. A PR found merged is
    recovered without it: origin's change branch is ahead once a phase PR merged."""
    branch = a.plan["branch"]
    if not git_ok(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"]):
        raise RefusedError(
            f"cannot fetch {branch} from origin: a node or phase PR merges from a checkout at origin's change branch; "
            "run merge_request again once origin has it"
        )
    local = git(a.root, ["rev-parse", "HEAD"])
    theirs = git(a.root, ["rev-parse", f"refs/remotes/origin/{branch}"])
    if local != theirs:
        raise RefusedError(
            f"the checkout's {branch} ({_short(local)}) is not origin's ({_short(theirs)}): bring it to origin's (git "
            "pull --ff-only, or reconcile it with origin), then run merge_request again"
        )


def _level_problems(
    a: ActivePlan,
    level: _Level,
    head: str,
    gov: Governance,
    catalogue: Catalogue,
    github: GitHub,
    *,
    onto: str | None = None,
    pr: int = 0,
) -> list[str]:
    """This level's verify on `head`, with the change's branching check unless recovering (`onto`: a recovered merge
    is not on the change branch yet, or is this very merge). The change PR `pr`'s is the whole change's gate verify,
    which has the branching check."""
    x = level.item
    if level.level == "change":
        return _change_problems(a, pr, head, gov, catalogue, github)
    if level.level == "node":
        if x["status"] != "awaiting-merge" and not draft_run(x):
            out = [
                f"{x['id']} is {x['status']}: a node PR merges once its gates pass (plan complete {x['id']} leaves it "
                "awaiting-merge)"
            ]
        else:
            out = node_verify_problems(a, x, head, catalogue=catalogue, profile=gov.profile, onto=onto)
    elif (x.get("pr") or {}).get("head") != head:
        out = [
            f"{x['branch']} moved since its PR's head was recorded ({_short((x.get('pr') or {}).get('head'))}, now "
            f"{_short(head)}): open its PR again, which records the new head"
        ]
    else:
        out = phase_verify_problems(a, x, head, gov, github, catalogue, onto=onto)
    if onto is None:
        out += branching_problems(a, gov, github, catalogue)
    return out


def _change_problems(
    a: ActivePlan, n: int, head: str, gov: Governance, catalogue: Catalogue, github: GitHub
) -> list[str]:
    """The change PR as before D-48 (SDD 02 §6 "Change PR"; merge-levels.ts `changeLevel`): every node before the
    merge complete, the plan marked complete, every phase merged, the checkout at the PR's head, no squad or platform
    edit (D-33), and the whole change's gate verify."""
    plan = a.plan
    if plan["baseBranch"] == "main":
        return ["the plan's base branch is main; merge_request never merges into main"]
    waiting = [x for x in plan["nodes"] if x["status"] != "complete" and not after_merge(x)]
    if waiting:
        named = ", ".join(f"{x['id']} ({x['status']})" for x in waiting)
        return [
            f"{named} not complete: every node before the merge completes, then pr_ready marks the change PR ready "
            "again"
        ]
    if plan.get("status") != "complete":
        return [
            f"{a.change_id} is not marked complete: pr_ready builds the final evidence and marks it, then the person "
            "approves that head"
        ]
    unmerged = [c for c in plan.get("phases") or [] if c["status"] != "merged"]
    if unmerged:
        return [f"every phase merges first: {', '.join(f'{c["branch"]} ({c["status"]})' for c in unmerged)}"]
    branch = plan["branch"]
    git(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"])
    if git(a.root, ["rev-parse", "HEAD"]) != head:
        return [
            f"the checkout's {branch} is not the PR's head {_short(head)}: git pull --ff-only, then run merge_request "
            "again"
        ]
    base = remote_ref(plan["baseBranch"], True)
    if not git_ok(a.root, ["rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"]):
        return [f"the plan's base branch {plan['baseBranch']} is not on origin here: fetch it (git fetch origin)"]
    squad = _squad_edits(a, gov, base)
    if squad:
        return [squad]
    failures = gate_verify(a.root, a.change_id, catalogue=catalogue, github=github, pr=n)
    return [f"gate verify fails: {'; '.join(failures)}"] if failures else []


def _squad_edits(a: ActivePlan, gov: Governance, base_ref: str) -> str:
    """D-33: why the change may not merge, if it edits a squad or platform file against `base_ref` (a person merges
    those; --no-renames: a squad file moved away is an edit of it too), or ""."""
    changed = safe_git(a.root, ["diff", "--name-only", "-z", "--no-renames", f"{base_ref}...HEAD"]).split("\0")
    listed, unread = _squad_files(a.root, list(dict.fromkeys([base_ref, remote_ref(gov.integration, True)])))
    if unread:
        return unread
    squad = [f for f in changed if f.startswith(".harness/squads/") or f == PLATFORM_FILE or f in listed]
    if not squad:
        return ""
    return (
        f"{a.change_id} edits {', '.join(squad)}: a person merges squad and platform changes (D-33); move them to a PR "
        "of their own"
    )


def _squad_files(root: Path, refs: Sequence[str]) -> tuple[set[str], str]:
    """The squad files the platform at each of `refs` names (its `squads` entries, under `.harness/`): a squad file
    outside `.harness/squads/` is one too. A ref without a platform file names none; one whose platform file cannot be
    read, or whose `squads` is not a list, is the problem returned (fails closed)."""
    files: set[str] = set()
    for ref in refs:
        if not git_ok(root, ["cat-file", "-e", f"{ref}:{PLATFORM_FILE}"]):
            continue
        try:
            platform = parse_yaml(safe_git(root, ["show", f"{ref}:{PLATFORM_FILE}"]))
        except (GitError, DataError, UnicodeDecodeError) as err:
            return set(), f"{PLATFORM_FILE} on {ref} cannot be read ({err}): it names the squad files a person merges"
        entries = platform.get("squads") if isinstance(platform, dict) else None
        if not isinstance(entries, list):
            return set(), f"{PLATFORM_FILE} on {ref} has no list of squads: it names the squad files a person merges"
        files |= {posixpath.normpath(f"{PREFIX}{e}") for e in entries if isinstance(e, str) and e}
    return files, ""


# merge.ts `checksOf`: no check reported is pending, while one could still report
_NO_CHECK = "no check has reported yet"


def _read_checks(a: ActivePlan, n: int, github: GitHub) -> list[Check]:
    try:
        return list(github.checks(a.root, n))
    except Exception as err:  # whatever the GitHub client raises, the merge refuses (fails closed)
        raise RefusedError(f"cannot read PR #{n}'s checks: {err}; run merge_request again once it can") from None


def _checks_green(a: ActivePlan, n: int, github: GitHub) -> None:
    """The change PR's required checks green (SDD 02 §6: GitHub checks are required only on the change PR)."""
    _green(n, _read_checks(a, n, github), False, "")


def _no_check(
    a: ActivePlan, gov: Governance, catalogue: Catalogue, github: GitHub, slug: str, base_ref: str
) -> tuple[bool, str]:
    """Carried D-54 on a change PR no check has reported on (merge.ts): whether none is to wait for (`github.checks:
    none`, lite, and GitHub shows none configured), else why it stays pending. A repository no check could ever report
    on, and that declares nothing, is refused with the ways out. A read that fails, or a check configured, keeps it
    pending."""
    base = a.plan["baseBranch"]
    lite = not catalogue.is_regulated(gov.profile)
    c = checks_configured(a.root, github, base)
    own = workflows_in_change(a.root, base_ref) if c.state == "none" else 0
    if own is None:
        return False, "cannot read the change's workflows"
    if own:
        return False, f"{own} workflow{'' if own == 1 else 's'} in this change"
    if c.state == "none" and lite and gov.checks == "none":
        return True, ""
    if c.state == "none":
        raise RefusedError(f"{slug} has no CI checks ({c.why}): {add_checks(lite, base)}")
    if c.state == "configured" and gov.checks == "none":
        return False, f"github.checks: none, but GitHub shows {c.why}: any workflow file on {base} counts"
    return False, c.why


def _green(n: int, checks: list[Check], none: bool, why: str) -> None:
    """Every check reported green; none reported is pending (saying why) unless there is none to wait for."""
    failed = [f"{c.name} failed" for c in checks if c.state == "failed"]
    pending = [f"{c.name} pending" for c in checks if c.state == "pending"]
    if not checks and not none:
        pending = [f"{_NO_CHECK} ({why})" if why else _NO_CHECK]
    if failed or pending:
        raise RefusedError(
            f"the change PR's required checks are not green: {', '.join(failed + pending)}; run merge_request again "
            "once they pass (no auto-merge)"
        )


def _approved(
    a: ActivePlan, n: int, head: str, level: _Level, gov: Governance, catalogue: Catalogue, github: GitHub
) -> str:
    """A listed approver's approving review of `head` (SDD 02 §6), its URL; refused with how to ask for it."""
    who = level_approvers(gov, catalogue, requester(a), level=level.level)
    if who.gap:
        raise RefusedError(
            f"PR #{n} does not merge: approver ≠ requester cannot be checked: {who.gap} (ADR-0004); plan changes with "
            "--requested-by @<login> or GITHUB_ACTOR, or have GitHub enforce the reviews"
        )
    try:
        reviews = list(github.reviews(a.root, n))
    except Exception as err:  # whatever the GitHub client raises, the merge refuses (fails closed)
        raise RefusedError(f"cannot read PR #{n}'s reviews: {err}; run merge_request again once it can") from None
    if len(reviews) >= 100:
        raise RefusedError(f"PR #{n} has 100 reviews or more, beyond the one page read: a person merges it")
    why = _approval_of_head(reviews, head, who)
    if isinstance(why, Review):
        return why.url
    raise RefusedError(
        f"PR #{n} needs {why} before merge_request merges it: ask for it (gh pr review {n} --approve), then run "
        "merge_request again"
    )


def _approval_of_head(reviews: list[Review], head: str, who: Approvers) -> Review | str:
    """The most recent approving review of `head` itself by a listed approver who is not excluded, or why there is
    none (upstream's `approvalOfHead`; the lite author's "Approved" comment stays withdrawn, REQ-GOV-005)."""
    objecting, approvals = decisive_reviews(reviews, who.approvers)
    if objecting:
        names = ", ".join(f"@{r.login.lower()}" for r in objecting)
        return f"{names}'s requested changes resolved and then an approving review of {_short(head)}"
    ok = next(
        (r for r in approvals if r.commit == head and not any(_same(p, r.login) for p in who.not_by)),
        None,
    )
    if ok is not None:
        return ok
    people = [p for p in who.approvers if not any(_same(x, p) for x in who.not_by)]
    not_by = f" (not the requester {who.not_by[0]})" if who.not_by else ""
    return f"an approving review of {_short(head)} by {', '.join(people) or 'a listed approver'}{not_by}"


def _do_merge(
    a: ActivePlan,
    n: int,
    level: _Level,
    head: str,
    review: str,
    gov: Governance,
    github: GitHub,
    catalogue: Catalogue,
    *,
    none: bool = False,
) -> LevelMerge:
    """GitHub's merge bound to `head`, its record written first so a crash after it is finished by a re-run. A call that
    fails with the PR merged anyway is recovered as any PR found merged: GitHub may have merged another head."""
    marker = _marker(a.root, n)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"pr": n, "head": head, "review": review, "level": level.level}) + "\n")
    try:
        merge_commit = github.merge(a.root, n, head=head, branch=level.item["branch"], squash=level.level == "change")
    except Exception as err:  # whatever the GitHub client raises, GitHub's state of the PR decides
        try:
            now = github.pull_request(a.root, str(n))
        except Exception:  # GitHub cannot be read: the record stays, so a re-run finishes or makes the merge
            raise RefusedError(
                f"GitHub's merge of PR #{n} failed and its state cannot be read: run merge_request again (it finishes "
                "the merge it started, or makes it)"
            ) from None
        if now.state != "merged":
            marker.unlink(missing_ok=True)
            raise RefusedError(f"GitHub did not merge PR #{n}: {err}; fix that and run merge_request again") from None
        return _recover(a, n, level, now, gov, catalogue, github)
    return _record(a, n, level, head, review, merge_commit, catalogue, none=none)


def _drop_merged_branch(root: Path, branch: str, head: str) -> None:
    """The local node branch, once GitHub merged and deleted origin's, goes too when the merged head holds all of it;
    one with a commit never pushed is kept (nothing here is lost)."""
    ref = f"refs/heads/{branch}"
    if git_ok(root, ["rev-parse", "--verify", "--quiet", ref]) and git_ok(
        root, ["merge-base", "--is-ancestor", ref, head]
    ):
        git(root, ["update-ref", "-d", ref])


def _recover(
    a: ActivePlan, n: int, level: _Level, info: PullRequest, gov: Governance, catalogue: Catalogue, github: GitHub
) -> LevelMerge:
    """A PR found merged with merge_request's own record of the merge (DEV-234): finished only when that record names
    this PR and level, the merge's second parent is the head it names, and the level's verify and a listed approver's
    approval of that head hold again, read now (the record is a local file, never trusted alone). Anything else was
    merged outside merge_request and is never recorded: the branching check fails the change."""
    outside = (
        f"PR #{n} was merged outside merge_request: it is not recorded, and the branching check fails the change; a "
        f"person reverts that merge on {level.base}, then the PR goes through merge_request"
    )
    try:
        m = json.loads(_marker(a.root, n).read_text())
    except (OSError, ValueError):
        m = None
    if not isinstance(m, dict) or m.get("pr") != n or m.get("level") != level.level:
        raise RefusedError(outside)
    head = m.get("head")
    mc = info.merge_commit
    if not isinstance(head, str) or not _SHA.fullmatch(head) or not _SHA.fullmatch(mc):
        raise RefusedError(outside)
    if level.level == "change":
        # squashed, so no parent names the head: the change PR merged at the head merge_request verified and was
        # approved at, as the plan records it
        recorded = not is_three_level(a.plan) or (a.plan.get("pr") or {}).get("number") == n
        if info.head_sha != head or not recorded or a.plan.get("status") != "complete":
            raise RefusedError(outside)
        # recorded already (the index entry names this PR's merge): nothing is recorded, so a re-run from any checkout
        # says so; an entry that records another PR's merge is never overwritten
        e = change_record(a.root, a.change_id)[1] or {}
        found = e.get("links")
        links: dict[str, Any] = found if isinstance(found, dict) else {}
        if is_post_merge(a.plan):
            merged = links.get(POST_MERGE_PR) == str(n)
        else:
            recorded_pr = links.get(MERGED_PR)
            if e.get("status") == "merged" and recorded_pr not in (None, str(n)):
                raise RefusedError(f"{outside} ({a.change_id}'s index entry records PR #{recorded_pr}'s merge)")
            merged = e.get("status") == "merged" and recorded_pr == str(n)
        problems, none = ([], False) if merged else _recovered_change_problems(a, n, head, gov, catalogue, github)
        if problems:
            raise RefusedError(f"{outside} (its verify does not hold: {'; '.join(problems)})")
        return _record(
            a,
            n,
            level,
            head,
            _recovered_review(a, n, head, level, gov, catalogue, github, outside),
            mc,
            catalogue,
            none=none,
        )
    try:
        git(
            a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{level.base}:refs/remotes/origin/{level.base}"]
        )
        parents = git(a.root, ["rev-list", "--parents", "-n", "1", mc]).split()
    except GitError as err:
        raise RefusedError(f"cannot read PR #{n}'s merge ({err}): run merge_request again once git can") from None
    if len(parents) != 3 or parents[2] != head:
        raise RefusedError(outside)
    problems = _level_problems(a, level, head, gov, catalogue, github, onto=parents[1])
    if problems:
        raise RefusedError(f"{outside} (its verify does not hold: {'; '.join(problems)})")
    return _record(
        a, n, level, head, _recovered_review(a, n, head, level, gov, catalogue, github, outside), mc, catalogue
    )


def _recovered_change_problems(
    a: ActivePlan, n: int, head: str, gov: Governance, catalogue: Catalogue, github: GitHub
) -> tuple[list[str], bool]:
    """A recovered change PR's gates again, read now at the head its record names (the record is a local file): the
    checkout on the change branch at that head, every node before the merge complete (three-level: every phase merged
    too), no squad or platform edit against the base (origin's, the squash on it: the diff is still the change's own
    commits, from where it left the base), gate verify (a regulated two-level change's comparison with GitHub too), and
    its checks green; for a two-level change with none reported, carried D-54 again from GitHub (the record is never
    trusted for it). Returns the problems, and whether none was to wait for."""
    try:
        _ready_checkout(a)
    except RefusedError as err:
        return [str(err)], False
    if git(a.root, ["rev-parse", "HEAD"]) != head:
        return [f"the checkout is not at the merged head {_short(head)}"], False
    base = a.plan["baseBranch"]
    if not git_ok(a.root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}"]):
        return [f"the base branch {base} cannot be fetched from origin"], False
    docs = is_post_merge(a.plan)
    waiting = [x for x in a.plan["nodes"] if x["status"] != "complete" and (docs or not after_merge(x))]
    if waiting:
        return [f"{', '.join(f'{x["id"]} ({x["status"]})' for x in waiting)} not complete"], False
    unmerged = [c for c in a.plan.get("phases") or [] if c["status"] != "merged"]
    if unmerged:
        return [f"{', '.join(f'{c["branch"]} ({c["status"]})' for c in unmerged)} not merged"], False
    squad = _squad_edits(a, gov, remote_ref(base, True))
    if squad:
        return [squad], False
    failures = gate_verify(a.root, a.change_id, catalogue=catalogue, github=github, pr=n)
    if failures:
        return [f"gate verify fails: {'; '.join(failures)}"], False
    # carried D-54: as a two-level merge does, in regulated, the config against what GitHub enforces, read now
    if not is_three_level(a.plan) and catalogue.is_regulated(gov.profile):
        drift = verify_drift(a.root, github, catalogue=catalogue).failures
        if drift:
            return [f"gate verify fails: {'; '.join(drift)}"], False
    checks = _read_checks(a, n, github)
    try:
        none, why = (
            _no_check(a, gov, catalogue, github, origin_repo(a.root) or "", remote_ref(base, True))
            if not checks and not is_three_level(a.plan)
            else (False, "")
        )
        _green(n, checks, none, why)
    except RefusedError as err:
        return [str(err)], False
    return [], none


def _recovered_review(
    a: ActivePlan,
    n: int,
    head: str,
    level: _Level,
    gov: Governance,
    catalogue: Catalogue,
    github: GitHub,
    outside: str,
) -> str:
    """A listed approver's approval of the recovered merge's head, read again now."""
    try:
        return _approved(a, n, head, level, gov, catalogue, github)
    except RefusedError as err:
        if str(err).startswith("cannot read"):
            raise
        raise RefusedError(f"{outside} (no listed approver's approval of {_short(head)})") from None


def _record(
    a: ActivePlan,
    n: int,
    level: _Level,
    head: str,
    review: str,
    merge_commit: str,
    catalogue: Catalogue,
    *,
    none: bool = False,
) -> LevelMerge:
    """Records a merge merge_request made: the node complete with its `pr` and its run ended, the phase merged, or the
    change's index entry merged (on the state branch: the change branch is gone, so its plan is not written; its record
    of the merge stays, so a re-run finds it and says the change merged)."""
    if level.level == "change":
        state_branch, current = change_record(a.root, a.change_id)
        # the post-merge PR records its merge on an entry a release may have moved past merged, and keeps its status
        later = (current or {}).get("status") if is_post_merge(a.plan) else None
        status = later if later in ("ready-for-release", "released") else "merged"
        try:
            extra = {"checks": "none-configured"} if none else None
            # carried D-56: the merge's anchor, which the move to the post-merge branch proves again from GitHub
            links = (
                {POST_MERGE_PR: str(n)} if is_post_merge(a.plan) else {MERGED_PR: str(n), MERGE_COMMIT: merge_commit}
            )
            changed = set_feature_status(a.root, state_branch, a.change_id, status, extra, links)
        except Exception as err:  # merged on GitHub whatever the state branch says: a re-run writes it
            first = str(err).split("\n", 1)[0]
            return LevelMerge(
                n,
                "change",
                level.base,
                merge_commit,
                warning=f"merged, but could not set {a.change_id}'s index entry merged on {state_branch}: {first}; "
                "run merge_request again",
                checks="none-configured" if none else "",
            )
        return LevelMerge(
            n, "change", level.base, merge_commit, already=not changed, checks="none-configured" if none else ""
        )
    pr = {"number": n, "head": head, "review": review}
    key = level.item["id"] if level.level == "node" else level.item["branch"]
    what = f"{key}'s PR #{n} merged into {level.base} ({_short(merge_commit)})"

    def mutate(b: ActivePlan) -> Change[None]:
        if level.level == "phase":
            cut = next(c for c in b.plan["phases"] if c["branch"] == key)
            cut.update(status="merged", pr=pr)
            return Change(f"chore(harness): {what}", None)
        node = next(x for x in b.plan["nodes"] if x["id"] == key)
        held = node.pop("claim", None)
        # a re-freeze's draft run holds its claim until its PR merges: its run ends here
        ended = end_run(b, node, held, "succeeded", at=datetime.now(UTC), who="merge_request") if held else None
        node.update(status="complete", pr=pr)
        node.pop("blockedReason", None)
        return Change(
            f"chore(harness): {what}",
            None,
            paths=ended.paths if ended else (),
            undo=ended.undo if ended else None,
        )

    write_plan(a.root, a.change_id, mutate, catalogue=catalogue)
    _marker(a.root, n).unlink(missing_ok=True)
    if level.level == "node":
        _drop_merged_branch(a.root, level.item["branch"], head)
    return LevelMerge(n, level.level, level.base, merge_commit)


@dataclass(frozen=True)
class BaseMerge:
    base: str
    branch: str
    merged: bool


def merge_base(root: Path | str, *, catalogue: Catalogue, change: str | None = None) -> BaseMerge:
    """The base merged into the change branch (SDD 02 §6 "The base moves"; upstream's `mergeBase`): git's clean
    automatic merge of the two, written as `CLEAN_MERGE merge-tree` writes it (no merge driver the repository names and
    none of this checkout's merge settings: the branching check recomputes it exactly), committed as the state
    library's own merge commit (no rebase) and pushed. Refused unless the local change branch is origin's; a conflict or
    a failed push leaves nothing behind. A node's agent resolves a conflict through its PRs."""
    a = active_plan(root, change)
    if not is_three_level(a.plan):
        raise RefusedError(f"merge_base is for a three-level change: {a.change_id} plans two levels")
    _ready_checkout(a, "merge_base")
    return with_write_lock(a.root, lambda: _merge_base(a, catalogue))


def _merge_base(a: ActivePlan, catalogue: Catalogue) -> BaseMerge:
    # the base is the one governance anchors outside the change (its record on the state branch), plan.json agreeing
    try:
        base = governance(a.root, a.change_id, a.plan, catalogue=catalogue).base
    except (GitError, RefusedError) as err:
        raise RefusedError(f"governance: {err}") from None
    branch = a.plan["branch"]
    remote = has_remote(a.root)
    if not tip_of(a.root, base, remote):
        raise RefusedError(f"{base} is not on origin: fetch it (git fetch origin)")
    theirs = tip_of(a.root, branch, remote)
    if theirs and theirs != git(a.root, ["rev-parse", "HEAD"]):
        if not git_ok(a.root, ["merge-base", "--is-ancestor", "HEAD", theirs]):
            raise RefusedError(f"the local {branch} is not origin's: push or reconcile it first (git pull --ff-only)")
        git(a.root, ["merge", "-q", "--ff-only", theirs])
    start = git(a.root, ["rev-parse", "HEAD"])
    ref = remote_ref(base, remote)
    if git_ok(a.root, ["merge-base", "--is-ancestor", ref, "HEAD"]):
        return BaseMerge(base, branch, merged=False)
    tree, conflicted, clean = clean_merge(a.root, start, ref)
    if not clean:
        shown = ", ".join(conflicted[:5]) + (f" and {len(conflicted) - 5} more" if len(conflicted) > 5 else "")
        raise RefusedError(
            f"{base} does not merge cleanly into {branch} ({shown}): plan a coder node whose node branch merges {base} "
            "and resolves it, through its node and phase PRs (plan extend --replan)"
        )
    message = f"chore(harness): merge {base} into {branch}"
    merged = git(a.root, ["commit-tree", tree, "-p", start, "-p", ref, "-m", message])
    git(a.root, ["merge", "-q", "--ff-only", merged])
    if remote:
        try:
            git(a.root, ["push", "-q", RECEIVE_PACK, "origin", f"HEAD:refs/heads/{branch}"])
        except GitError as err:
            git(a.root, ["reset", "-q", "--hard", start])
            raise RefusedError(
                f"the merge of {base} could not be pushed ({str(err).splitlines()[0]}): nothing kept; run merge_base "
                "again"
            ) from None
    return BaseMerge(base, branch, merged=True)
