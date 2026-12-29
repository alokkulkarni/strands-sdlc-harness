"""A two-level change merged with nodes still to run after it (carried D-56; carried SH-02 §1 and §6; REQ-ORC-008,
REQ-GOV-005): its merge proved (the anchor), recorded on the index entry, and its plan moved to
`docs/<the change branch less feature/ or bugfix/>`, cut from the base.

Ported from sdlc-harness `21adf8c` `packages/cli/src/post-merge.ts` (`mergeAnchor`, `finishMerge`, `movePlan`). Not
carried: the PR found by its branch for a change merged before D-56 (no two-level change merged before this harness
recorded its merges, so the PR is the entry's `merged-pr` or the one merge_request names), the auto-merge link (no
auto-merge, frozen REQ-GOV-005), P2-8's correction of phase 8 docs nodes (phase 8 runs before the merge here), and
`liveCopy` (the readers on the base). Every fetch passes `UPLOAD_PACK` and a name from a
record is checked before it names a ref.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdlc_core.load import DataError, parse_json

from sdlc_state.catalogue import Catalogue
from sdlc_state.change_trace import backfill_trace
from sdlc_state.errors import RefusedError
from sdlc_state.git import UPLOAD_PACK, GitError, cat_blobs, git, git_ok, has_remote
from sdlc_state.github import GitHub
from sdlc_state.plan_dag import ActivePlan, active_plan, change_record, check_plan
from sdlc_state.platform import mapping
from sdlc_state.post_merge_rules import after_merge, docs_branch_of, is_post_merge, pending_after_merge
from sdlc_state.state import set_feature_status

# the index entry's links merge_request writes for a change PR's merge (the `links` map, no schema change)
MERGED_PR = "merged-pr"
MERGE_COMMIT = "merge-commit"
# the post-merge PR merge_request merged (its merge is recorded once: a re-run says so)
POST_MERGE_PR = "post-merge-pr"
_HEX40 = re.compile(r"[0-9a-f]{40}")
_PR = re.compile(r"[1-9][0-9]{0,9}")


@dataclass(frozen=True)
class Anchor:
    """A merged change's anchor: its PR, the squash commit on the base, the change branch it merged."""

    pr: int
    commit: str
    branch: str
    base: str


@dataclass(frozen=True)
class PostMerge:
    """The plan on its post-merge branch: `moved` False when it was there already (nothing written); `pending`, the
    nodes still to run there."""

    change_id: str
    pr: int
    commit: str
    branch: str
    moved: bool
    pending: list[str]


def _short(sha: str) -> str:
    return sha[:12]


def _branch_ok(root: Path, name: str) -> bool:
    return bool(name) and not name.startswith("-") and git_ok(root, ["check-ref-format", "--branch", name])


def _on_origin(root: Path, branch: str) -> str | None:
    """origin's copy of `branch`, fetched now (`refs/remotes/origin/<branch>`); None when origin has no such branch.
    A fetch that fails for another reason raises (fails closed)."""
    listed = git(root, ["ls-remote", UPLOAD_PACK, "--heads", "origin", f"refs/heads/{branch}"])
    if not listed:
        return None
    ref = f"refs/remotes/origin/{branch}"
    git(root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{branch}:{ref}"])
    return ref


def plan_at(root: Path, ref: str, change_id: str) -> dict[str, Any] | None:
    """The change's plan at `ref`, as committed; None when it is not there or not a JSON object."""
    try:
        blob = cat_blobs(root, [f"{ref}:.harness/changes/{change_id}/plan.json"])[0]
        found = parse_json(blob.decode("utf-8")) if blob is not None else None
    except (GitError, DataError, UnicodeDecodeError):
        return None
    return found if isinstance(found, dict) else None


def _links(entry: dict[str, Any] | None) -> dict[str, str]:
    found = mapping((entry or {}).get("links"))
    return {k: v for k, v in found.items() if isinstance(v, str)}


def merge_anchor(root: Path, a: ActivePlan, github: GitHub, pr: int | None) -> Anchor:
    """The anchor of a merged change (owner decision 139 (b)): the PR its index entry records (`links["merged-pr"]`),
    else `pr` (None: the entry's alone); never taken on the entry's word. GitHub must say that PR merged into the plan's
    base, with the recorded merge commit when one is recorded; the merge commit must be on origin's base, and the plan
    at it this change's, naming the PR's head branch. Any doubt refuses (fails closed)."""
    cid, base = a.change_id, a.plan["baseBranch"]

    def refuse(why: str) -> RefusedError:
        return RefusedError(f"cannot prove {cid}'s merge: {why}")

    state_branch, entry = change_record(root, cid)
    links = _links(entry)
    recorded = links.get(MERGED_PR)
    if recorded is not None and not _PR.fullmatch(recorded):
        raise refuse(f"its index entry on {state_branch} records {recorded[:20]!r}, no PR number")
    if pr is None:
        if recorded is None:
            raise refuse(
                f"its index entry on {state_branch} records no merged change PR (merge_request records the change PR "
                "it merges)"
            )
        pr = int(recorded)
    if recorded is not None and int(recorded) != pr:
        raise refuse(f"its index entry records PR #{recorded} as its merged change PR, not #{pr}")
    try:
        p = github.pull_request(root, str(pr))
    except Exception as err:  # whatever the GitHub client raises: the merge is not proved
        raise refuse(
            f"cannot read PR #{pr} on GitHub: {str(err).splitlines()[0] if str(err) else 'no answer'}"
        ) from None
    if p.number != pr:
        raise refuse(f"GitHub answered another PR for PR #{pr}")
    if p.state == "open":
        raise refuse(f"PR #{pr} is open: merge_request merges it first, run on {p.head}")
    if p.state != "merged":
        raise refuse(f"PR #{pr} is {p.state}, not merged")
    if p.base != base:
        raise refuse(f"PR #{pr} merged into {p.base}, not {cid}'s base {base}")
    oid = p.merge_commit
    if not _HEX40.fullmatch(oid):
        raise refuse(f"GitHub names no merge commit for PR #{pr}")
    commit = links.get(MERGE_COMMIT)
    if commit is not None and commit != oid:
        raise refuse(f"the recorded merge commit {_short(commit[:40])} is not PR #{pr}'s ({_short(oid)})")
    if not _branch_ok(root, base):
        raise refuse(f"{base!r} is not a branch name git takes")
    try:
        base_ref = _on_origin(root, base)
    except GitError:
        base_ref = None
    if base_ref is None:
        raise refuse(f"the base branch {base} cannot be read on origin: fetch it")
    if not git_ok(root, ["merge-base", "--is-ancestor", oid, base_ref]):
        raise refuse(f"PR #{pr}'s merge commit {_short(oid)} is not on {base}: fetch it")
    merged = plan_at(root, oid, cid)
    if merged is None or merged.get("changeId") != cid or merged.get("branch") != p.head:
        raise refuse(f"the plan PR #{pr}'s merge commit {_short(oid)} holds is not {cid}'s from {p.head}")
    return Anchor(pr, oid, p.head, base)


def finish_merge(root: Path | str, change: str | None, *, github: GitHub, catalogue: Catalogue, pr: int) -> PostMerge:
    """merge_request for a change whose PR `pr` has merged with nodes still to run after it (owner decisions 139-141):
    run on the base, right after its own merge or again. It proves the merge (`merge_anchor`), records it on the index
    entry (`merged`; `links["merged-pr"]`, `links["merge-commit"]`, the post-merge branch as `links.branch`), then cuts
    the post-merge branch from the base as origin has it, moves the plan there (`branch`, `status: active`) in a commit
    of its own and pushes it. Run again, it says the plan is there already and writes nothing."""
    a = active_plan(root, change)
    root, cid, plan = a.root, a.change_id, a.plan
    if is_post_merge(plan) and all(n["status"] == "complete" for n in plan["nodes"]):
        raise RefusedError(
            f"{cid} has merged, and every node of it is complete (the last on {plan['branch']}): nothing to merge or "
            "move"
        )
    if is_post_merge(plan):
        raise RefusedError(f"{cid}'s plan is on its post-merge branch {plan['branch']} already: nothing to move")
    pending = [n["id"] for n in pending_after_merge(plan)]
    if not pending:
        raise RefusedError(f"{cid} has no node to run after its merge: nothing to move (plan status shows it)")
    base = plan["baseBranch"]
    docs = docs_branch_of(plan["branch"])
    current = git(root, ["branch", "--show-current"])
    if current != base:
        raise RefusedError(
            f"run merge_request for PR #{pr} with change {cid} on {base}, where {cid} merged (the checkout is on "
            f"{current or 'a detached HEAD'})"
        )
    if not _branch_ok(root, docs):
        raise RefusedError(f"{docs} is not a branch name git takes: the plan's branch cannot be moved")
    try:
        there = _on_origin(root, docs)
    except GitError as err:
        raise RefusedError(f"cannot read {docs} on origin ({err}): run merge_request again once git can") from None
    if there is not None:
        live = plan_at(root, there, cid)
        if live is not None and is_post_merge(live) and live.get("branch") == docs:
            anchor = merge_anchor(root, a, github, pr)
            waiting = [n["id"] for n in live["nodes"] if n["status"] != "complete"]
            return PostMerge(cid, anchor.pr, anchor.commit, docs, False, waiting)
        raise RefusedError(
            f"{docs} exists but does not hold {cid}'s post-merge plan: a person removes it or names the change's "
            "branch; nothing was moved"
        )
    # a local branch of that name origin does not have is someone's work: never cut over or removed
    if git_ok(root, ["rev-parse", "--verify", "--quiet", f"refs/heads/{docs}^{{commit}}"]):
        raise RefusedError(
            f"a local branch {docs} exists that origin does not have: push it if it is {cid}'s post-merge work, or "
            "rename or remove it (a person decides); nothing was moved"
        )
    if git(root, ["status", "--porcelain"]) != "":
        raise RefusedError(
            "the checkout has uncommitted changes: commit or stash them; merge_request cuts the post-merge branch "
            "from a clean checkout"
        )
    # merge_request's record of a merge it made (`_record`, after an approval and gate verify): a PR merged outside it
    # is never recorded nor moved here (merge_request's `_recover` rule; no auto-merge, frozen REQ-GOV-005)
    state_branch, entry = change_record(root, cid)
    status = (entry or {}).get("status")
    if status not in ("merged", "ready-for-release", "released"):
        raise RefusedError(
            f"{cid}'s index entry on {state_branch} does not say merged: PR #{pr} was not merged by merge_request, so "
            f"its merge is not recorded and nothing is moved; a person reverts that merge on {base}, then the PR goes "
            "through merge_request"
        )
    anchor = merge_anchor(root, a, github, pr)
    # every node that runs before the merge was complete in the plan the merge landed, else the post-merge branch
    # would never verify (a PR merged outside merge_request), and nothing is written
    at_merge = plan_at(root, anchor.commit, cid) or {"nodes": []}
    open_ = [n for n in at_merge["nodes"] if n["status"] != "complete" and not after_merge(n)]
    if open_:
        named = ", ".join(f"{n['id']} ({n['status']})" for n in open_)
        raise RefusedError(
            f"{named} did not complete before {cid} merged (PR #{anchor.pr}): its post-merge nodes cannot verify "
            "against that merge; a person decides how the change goes on; nothing was moved"
        )
    # the links first: a run that stops after them moves the plan when run again (the entry's merged PR is the record)
    set_feature_status(
        root,
        state_branch,
        cid,
        str(status),
        links={"branch": docs, MERGED_PR: str(anchor.pr), MERGE_COMMIT: anchor.commit},
    )
    _move(a, anchor, docs, catalogue)
    return PostMerge(cid, anchor.pr, anchor.commit, docs, True, pending)


def _move(a: ActivePlan, anchor: Anchor, docs: str, catalogue: Catalogue) -> None:
    """The move: cut, write, commit, push; undone on a failure (the base checked out again, the branch removed)."""
    root, base = a.root, anchor.base
    remote = has_remote(root)
    start = f"refs/remotes/origin/{base}" if remote else f"refs/heads/{base}"
    if remote:
        git(root, ["fetch", "-q", UPLOAD_PACK, "origin", f"+refs/heads/{base}:{start}"])
    if not git_ok(root, ["merge-base", "--is-ancestor", anchor.commit, start]):
        raise RefusedError(f"{base} does not hold PR #{anchor.pr}'s merge commit: fetch it")
    # only a branch this run created is removed on a failure
    git(root, ["switch", "-q", "-c", docs, start])
    try:
        path = root / a.path
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan.update(branch=docs, status="active")
        backfill_trace(plan, a.change_id)  # D-70: as every plan write does
        issues = check_plan(plan, catalogue)
        if issues:
            raise RefusedError(
                f"refusing to write an invalid plan: {'; '.join(f'{i.path} {i.message}' for i in issues)}"
            )
        path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        git(root, ["add", "--", a.path])
        message = (
            f"chore(harness): {a.change_id}'s post-merge nodes on {docs} (merged in PR #{anchor.pr} as "
            f"{_short(anchor.commit)})"
        )
        git(root, ["commit", "-q", "-m", message, "--", a.path])
        if remote:
            git(root, ["push", "-q", "-u", "origin", f"HEAD:refs/heads/{docs}"])
    except BaseException:
        git_ok(root, ["checkout", "-q", "-f", base])
        git_ok(root, ["branch", "-D", docs])
        raise


@dataclass(frozen=True)
class Scope:
    """gate verify's reading of a post-merge branch: the nodes the merge proved (never checked again) and the
    problems; `anchored` False when the anchor itself fails, and nothing else is checked (fail closed)."""

    merged: frozenset[str]
    problems: list[str]
    anchored: bool


# a node's fields a run changes; every other field stays as merged (post-merge.ts `RUN_FIELDS`)
RUN_FIELDS = frozenset({"status", "claim", "executor", "attempts", "blockedReason", "dispatch"})
# the plan's fields a run changes (post-merge.ts `PLAN_RUN_FIELDS`)
PLAN_RUN_FIELDS = frozenset({"status", "spentUsd", "pausedReason", "budgetUsd", "nodes"})


def post_merge_scope(a: ActivePlan, github: GitHub) -> Scope:
    """gate verify of a change on its post-merge branch (post-merge.ts `postMergeScope`, owner decision 139 (b)): the
    merge proved the nodes that ran before it, so they are checked against its anchor, never reviewed again. The plan
    as merged (at the merge commit, moved as merge_request moves it) is the record, never the live plan's word: a node
    added, dropped or changed outside what a run changes fails; so does any path of the change's own changed since the
    merge, or any path this branch changes against the base, that is not a post-merge node's output, verdict or new run
    record, or the plan. Beyond upstream: an anchor that holds but a branch that is not its post-merge branch, or does
    not hold its merge commit, fails on that alone, as an anchor that fails does."""
    root, cid, live = a.root, a.change_id, a.plan
    try:
        anchor = merge_anchor(root, a, github, None)
    except RefusedError as err:
        return Scope(frozenset(), [f"merged: {err}"], False)

    def fail(why: str) -> Scope:
        return Scope(frozenset(), [f"merged: {why}"], False)

    docs = docs_branch_of(anchor.branch)
    if live["branch"] != docs:
        return fail(
            f"{live['branch']} is not {cid}'s post-merge branch {docs} (PR #{anchor.pr} merged {anchor.branch})"
        )
    if not git_ok(root, ["merge-base", "--is-ancestor", anchor.commit, "HEAD"]):
        return fail(
            f"{docs} does not hold PR #{anchor.pr}'s merge commit {_short(anchor.commit)}: cut it from {anchor.base} "
            "again"
        )
    at_merge = plan_at(root, anchor.commit, cid)
    if at_merge is None or at_merge.get("baseBranch") != anchor.base or not isinstance(at_merge.get("nodes"), list):
        return fail(f"the plan PR #{anchor.pr} merged cannot be read for {anchor.base}")
    expected = copy.deepcopy(at_merge)
    expected["branch"] = docs
    merged = frozenset(n["id"] for n in expected["nodes"] if n.get("status") == "complete" and not after_merge(n))
    post = [n for n in expected["nodes"] if n["id"] not in merged]
    problems = [
        f"merged: {n['id']} ran neither before {cid}'s merge (PR #{anchor.pr}) nor after it: a post-merge branch runs "
        "only the nodes after the merge"
        for n in post
        if not after_merge(n)
    ]
    drift = plan_drift(expected, live, merged, anchor.pr)
    if drift:
        more = f"; and {len(drift) - 10} more" if len(drift) > 10 else ""
        problems.append(
            f"merged: the plan on {docs} differs from the plan PR #{anchor.pr} merged ({'; '.join(drift[:10])}{more}): "
            "the post-merge nodes run as merged; restore it"
        )
    changes = f".harness/changes/{cid}"
    evidence = f"{changes}/evidence/"

    def diff(*args: str) -> set[str]:
        return {p for p in git(root, ["diff", "-z", "--name-only", "--no-renames", *args]).split("\0") if p}

    try:
        own = diff(anchor.commit, "HEAD", "--", f"{changes}/", f"docs/specs/{cid}/")
        runs = diff("--diff-filter=A", anchor.commit, "HEAD", "--", f"{changes}/runs/")
        fork = git(root, ["merge-base", f"refs/remotes/origin/{anchor.base}", "HEAD"])
        branch = diff(fork, "HEAD")
    except GitError:
        problems.append(f"merged: cannot read what {docs} changed since {cid}'s merge (git)")
        return Scope(merged, problems, True)

    def output(path: str, o: str) -> bool:
        if not o.endswith("/"):
            return path == o
        # an attachment's record: the index, or its kind's records (evidence attach)
        return path.startswith(o) or (
            o.startswith(evidence)
            and (path == f"{evidence}attachments.json" or path.startswith(f"{evidence}index/{o[len(evidence) :]}"))
        )

    def mine(path: str) -> bool:
        return (
            path == a.path
            or path in runs
            or any(
                path.startswith((f"{changes}/verdicts/{n['id']}.", f"{changes}/verdicts/history/{n['id']}."))
                or any(output(path, o) for o in n.get("outputs") or [])
                for n in post
            )
        )

    outside = sorted(p for p in own | branch if not mine(p))
    if outside:
        more = f" and {len(outside) - 10} more" if len(outside) > 10 else ""
        problems.append(
            f"merged: {', '.join(outside[:10])}{more} changed after {cid}'s merge (PR #{anchor.pr} as "
            f"{_short(anchor.commit)}): the merged nodes stand as merged, and {docs} changes only its post-merge "
            f"nodes' outputs ({', '.join(n['id'] for n in post)}); restore the rest"
        )
    return Scope(merged, problems, True)


def plan_drift(expected: dict[str, Any], live: dict[str, Any], merged: frozenset[str], pr: int) -> list[str]:
    """How the live plan differs from the plan as merged and moved (post-merge.ts `planDrift`): a node added or
    dropped, a merged node changed in any way, a post-merge node changed outside what a run changes, a plan field
    changed. Linear in the plan's size."""
    out = [
        f"plan {k[:40]}"
        for k in sorted(set(expected) | set(live))
        if k not in PLAN_RUN_FIELDS and expected.get(k) != live.get(k)
    ]
    want = {n["id"]: n for n in expected["nodes"]}
    have = {n.get("id"): n for n in live["nodes"]}
    out += [f"{str(i)[:100]} is not in the plan PR #{pr} merged" for i in have if i not in want]
    for i, n in want.items():
        h = have.get(i)
        if h is None:
            out.append(f"{i[:100]} is gone")
            continue
        out += [
            f"{i[:100]}: {k[:40]}"
            for k in sorted(set(n) | set(h))
            if (i in merged or k not in RUN_FIELDS) and n.get(k) != h.get(k)
        ]
    return out
