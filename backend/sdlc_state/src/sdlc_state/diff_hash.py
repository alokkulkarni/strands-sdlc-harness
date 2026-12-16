"""A review's `diffHash` (carried SDD 02 §5, SDD 12 §5; fix pack A1, U5; REQ-GOV-006): the SHA-256 of the diff it
reviewed.

Ported from sdlc-harness `21adf8c` `packages/cli/src/diff-hash.ts` (`reviewedPaths`, `diffHash`, `reviewDiffHash`; the
base and fork point are `solution_arch`'s `base_ref_of` and `fork_point`). The hash is of the raw diff (`--raw
--full-index -z`: modes and blob IDs, so no diff setting can move it) from the review's fork point (the merge-base of
the base branch and the reviewed commit) to the reviewed commit, over the node's inputs and outputs. gate verify
recomputes it (`diff_stale_issue`, upstream's `diffStaleIssue`): a merge-in of the integration branch that changed one
of the node's paths makes the review stale.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sdlc_state.git import GitError
from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_complete import output_pathspecs
from sdlc_state.plan_extend import root_output
from sdlc_state.readiness import shown_paths
from sdlc_state.solution_arch import _raw, base_ref_of, fork_point

_DIFF = (
    "diff",
    "--raw",
    "--no-renames",
    "--full-index",
    "--no-abbrev",
    "--no-relative",
    "--no-ext-diff",
    "--no-textconv",
    "--ignore-submodules=none",
    "--no-color",
    "-O/dev/null",
    "-z",
)


def reviewed_paths(root: Path, change_id: str, node: Mapping[str, Any]) -> list[str]:
    """The node's paths a review covers: its inputs and outputs in the repository, not its verdicts or evidence (never
    reviewed)."""
    own = f".harness/changes/{change_id}/"
    paths = dict.fromkeys([*(node.get("inputs") or []), *(node.get("outputs") or [])])
    return [
        p
        for p in paths
        if p
        and in_repo(root, p)
        and not p.startswith(f"{own}verdicts/")
        and not p.startswith(f"{own}evidence/")
        and not root_output(p)
    ]


def review_diff_hash(root: Path, change_id: str, base_branch: str, node: Mapping[str, Any], commit: str) -> str | None:
    """The diffHash gate record writes for a review of `node` at `commit`; None when the node names no path. ValueError
    when the base branch or the fork point is not here, GitError when git fails."""
    paths = reviewed_paths(root, change_id, node)
    if not paths:
        return None
    return _diff_hash(root, _fork(root, base_branch, commit), commit, paths)


def diff_stale_issue(
    root: Path, change_id: str, base_branch: str, node: Mapping[str, Any] | None, v: Mapping[str, Any]
) -> str | None:
    """Why a review no longer covers its node after a merge-in, or None (carried SDD 12 §5). The reviewed diff hashed
    again from the review's fork point must match its diffHash; from the current fork point, a different hash names the
    node's paths the merge-in changed. A review without a diffHash gets the comparison of the paths between the two
    fork points. A base or fork point that cannot be read is a problem (fails closed)."""
    commit = v.get("reviewedCommit")
    if not node or v["reviewer"]["kind"] != "agent" or not commit:
        return None
    paths = reviewed_paths(root, change_id, node)
    if not paths:
        return None
    try:
        then = _fork(root, base_branch, commit)
        now = _fork(root, base_branch, "HEAD")
        recorded = v.get("diffHash")
        if recorded and _diff_hash(root, then, commit, paths) != recorded:
            return "stale: its diffHash does not match the reviewed diff: record the review again"
        if now == then or (recorded and _diff_hash(root, now, commit, paths) == recorded):
            return None
        names = ["diff", "--name-only", "--no-renames", "--no-relative", "--ignore-submodules=none", "-z", then, now]
        changed = [p for p in _raw(root, [*names, "--", *output_pathspecs(paths)]).split("\0") if p]
    except (ValueError, GitError) as err:
        return f"cannot recompute its diff hash: {str(err).splitlines()[0] if str(err) else 'git failed'}"
    if not changed:  # a moved hash always has a changed path between the fork points
        return None
    shown = shown_paths(changed)
    return f"stale: the integration branch changed {shown} since the review (a merge-in): record the review again"


def _fork(root: Path, base_branch: str, commit: str) -> str:
    ref = base_ref_of(root, base_branch)
    if not ref:
        raise ValueError(f"the base branch {base_branch} is not here; fetch it")
    fork = fork_point(root, ref, commit)
    if not fork:
        raise ValueError(f"{commit[:12]} and {base_branch} have no common commit here; fetch them")
    return fork


def _diff_hash(root: Path, fork: str, commit: str, paths: list[str]) -> str:
    raw = _raw(root, [*_DIFF, fork, commit, "--", *output_pathspecs(paths)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
