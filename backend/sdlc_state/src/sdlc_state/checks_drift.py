"""What GitHub enforces on the base, read with read-level calls only, and whether a check could ever report on a PR into
it (carried D-54; REQ-GOV-005, REQ-GOV-008; carried SH-02 §6 "Checks on the change PR", SDD 10 §8). A read that fails is
unknown, never a match.

Ported from sdlc-harness `21adf8c` `packages/cli/src/checks-drift.ts` (`checksConfigured`, `addChecks`, `configPr`) and
`merge.ts` (`workflowsInChange`). The reads themselves (`branchRules`, `workflowsOn`) are the GitHub Protocol's.
Upstream's ways out named the workflows and the branch protection file its init wrote; `sdlc init` writes neither
(its "not carried" list), so these name the harness's `harness-gates.yml` template instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sdlc_state.git import GitError, safe_git
from sdlc_state.github import BranchRules, GitHub, api_branch_ok

_WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")


@dataclass(frozen=True)
class Configured:
    """`configured` (a workflow file on the base, or a required status check on it), `none` (both read, neither there)
    or `unknown` (a read failed and nothing showed a check); `why` says which."""

    state: Literal["configured", "none", "unknown"]
    why: str


def _first_line(err: Exception) -> str:
    return (str(err).strip().split("\n", 1)[0] or "no answer").removeprefix("gh: ")


def checks_configured(root: Path | str, github: GitHub, base: str) -> Configured:
    """Could any check ever report on a PR into `base`?"""
    root = Path(root)
    if not api_branch_ok(base):
        return Configured("unknown", f"{base!r} is not a branch name it reads")
    workflows: list[str] | None = None
    rules: BranchRules | None = None
    try:
        workflows = list(github.workflows(root, base))
    except Exception as err:  # whatever the GitHub client raises is unknown, never "none" (fails closed)
        wf_why = _first_line(err)
    try:
        rules = github.branch_rules(root, base)
    except Exception as err:  # as above
        rules_why = _first_line(err)
    seen = []
    if workflows:
        seen.append(f"{len(workflows)} workflow{'' if len(workflows) == 1 else 's'} on {base}")
    if rules is not None and rules.checks:
        seen.append(f"required status check {', '.join(rules.checks)} on {base}")
    if seen:
        return Configured("configured", ", ".join(seen))
    if workflows is None:
        return Configured("unknown", f"cannot read the workflows on {base} ({wf_why})")
    if rules is None:
        return Configured("unknown", f"cannot read {base}'s protection ({rules_why})")
    # the PR targets the base, so a base GitHub says is not there is a read that failed, not "none"
    if not rules.exists:
        return Configured("unknown", f"GitHub says {base} is not there")
    return Configured("none", f"no workflow on {base}, no required status check on {base}")


def workflows_in_change(root: Path | str, base_ref: str) -> int | None:
    """Workflow files (`.github/workflows/*.yml|yaml`) the change adds or edits against `base_ref`: they count. None
    when the diff cannot be read (the caller keeps the PR pending: fails closed)."""
    try:
        out = safe_git(
            root,
            [
                "diff",
                "-z",
                "--name-only",
                "--no-renames",
                "--diff-filter=AM",
                f"{base_ref}...HEAD",
                "--",
                ".github/workflows/",
            ],
        )
    except GitError:
        return None
    return sum(1 for f in out.split("\0") if _WORKFLOW.fullmatch(f))


def config_pr(base: str) -> str:
    """How a setting of `.harness/config.yaml` reaches the integration branch `base` (DEV-292): a person's reviewed PR
    into it, outside any change (owner decision 15: these settings change only on the base)."""
    return (
        f"through a person's reviewed PR into {base}, outside any change (sdlc init commits nothing, and no node of a "
        "change owns .harness/config.yaml)"
    )


def add_checks(lite: bool, base: str) -> str:
    """The way out of "no CI checks" (lite adds `github.checks: none`)."""
    way = "add a workflow that runs on pull_request (as the harness's harness-gates.yml template does)"
    if not lite:
        return way
    return f"{way}, or declare github.checks: none in .harness/config.yaml on {base} (lite only) {config_pr(base)}"
