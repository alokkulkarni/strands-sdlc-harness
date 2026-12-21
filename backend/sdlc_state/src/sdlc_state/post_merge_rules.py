"""Which nodes run after a change PR's merge, and where (carried D-56; carried SH-02 §1 and §6).

Ported from sdlc-harness `21adf8c` `packages/cli/src/post-merge-rules.ts`. Not carried: phase 8 after the merge in a
plan of the earlier model laid out before D-56 (`docsBeforeVerify`): every plan this harness lays out runs phase 8
before verify (carried SH-02 §6). Its own module, so gate verify and merge_request both read it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sdlc_state.branching import is_three_level

# the branch a change's post-merge nodes run on: `docs/<the change branch less feature/ or bugfix/>`
POST_MERGE_PREFIX = "docs/"


def docs_branch_of(branch: str) -> str:
    return POST_MERGE_PREFIX + re.sub(r"^(feature|bugfix)/", "", branch)


def after_merge(node: Mapping[str, Any]) -> bool:
    """A node that runs after the change PR's merge (post-merge-rules.ts `afterMerge`, SDD 02 §1): phase 7's
    release-manager node, which watches the deploy of the merge commit. Every other node, regulated pr-approval and a
    migration's cutover included, completes before merge_request merges."""
    return bool(node["phase"] == "7" and node.get("kind") != "human-gate" and node.get("agent") == "release-manager")


def is_post_merge(plan: Mapping[str, Any]) -> bool:
    """A two-level change whose PR has merged and whose plan now lives on its post-merge branch."""
    return not is_three_level(plan) and str(plan.get("branch", "")).startswith(POST_MERGE_PREFIX)


def pending_after_merge(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The nodes still to run after the merge (not complete)."""
    return [n for n in plan["nodes"] if n["status"] != "complete" and after_merge(n)]
