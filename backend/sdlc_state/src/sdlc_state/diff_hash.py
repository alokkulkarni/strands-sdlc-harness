"""A review's `diffHash` (carried SDD 02 §5, SDD 12 §5; fix pack A1, U5; REQ-GOV-006): the SHA-256 of the diff it
reviewed.

Ported from sdlc-harness `21adf8c` `packages/cli/src/diff-hash.ts` (`reviewedPaths`, `diffHash`, `reviewDiffHash`; the
base and fork point are `solution_arch`'s `base_ref_of` and `fork_point`). The hash is of the raw diff (`--raw
--full-index -z`: modes and blob IDs, so no diff setting can move it) from the review's fork point (the merge-base of
the base branch and the reviewed commit) to the reviewed commit, over the node's inputs and outputs. `diffStaleIssue`,
which recomputes it, comes with gate verify (PR 5).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sdlc_state.plan_claim import in_repo
from sdlc_state.plan_complete import output_pathspecs
from sdlc_state.plan_extend import root_output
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
    ref = base_ref_of(root, base_branch)
    if not ref:
        raise ValueError(f"the base branch {base_branch} is not here; fetch it")
    fork = fork_point(root, ref, commit)
    if not fork:
        raise ValueError(f"{commit[:12]} and {base_branch} have no common commit here; fetch them")
    raw = _raw(root, [*_DIFF, fork, commit, "--", *output_pathspecs(paths)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
