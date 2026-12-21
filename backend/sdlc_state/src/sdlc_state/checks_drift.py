"""What GitHub enforces on the base, read with read-level calls only, and whether a check could ever report on a PR into
it (carried D-54; REQ-GOV-005, REQ-GOV-008; carried SH-02 §6 "Checks on the change PR", SDD 10 §8). A read that fails is
unknown, never a match.

Ported from sdlc-harness `21adf8c` `packages/cli/src/checks-drift.ts` (`checksConfigured`, `addChecks`, `configPr`,
`driftItems`, `githubDrift`, `verifyDrift`) and `merge.ts` (`workflowsInChange`). The reads themselves (`branchRules`,
`workflowsOn`, classic protection's approvals) are the GitHub Protocol's. Not carried: `autoMergeProblem` and the
repository's auto-merge setting (no auto-merge, frozen REQ-GOV-005).
Upstream's ways out named the workflows and the branch protection file its init wrote; `sdlc init` writes neither
(its "not carried" list), so these name the harness's `harness-gates.yml` template instead.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NamedTuple

from sdlc_state.catalogue import Catalogue
from sdlc_state.git import GitError, git, safe_git
from sdlc_state.github import BranchRules, GitHub, api_branch_ok, origin_repo
from sdlc_state.plan_create import load_config
from sdlc_state.platform import mapping

_WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")


@dataclass(frozen=True)
class Configured:
    """`configured` (a workflow file on the base, or a required status check on it), `none` (both read, neither there)
    or `unknown` (a read failed and nothing showed a check); `why` says which."""

    state: Literal["configured", "none", "unknown"]
    why: str


def _first_line(err: Exception) -> str:
    """gh's own message where the client kept it (`stderr`), else the error's: its first line."""
    text = getattr(err, "stderr", None) or str(err)
    return (str(text).strip().split("\n", 1)[0] or "no answer").removeprefix("gh: ")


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


class DriftItems(NamedTuple):
    """The config against GitHub: each mismatch as `<what differs>: <fix>`; the facts that must be read to compare and
    could not be (unknown, never a match); and what was not compared (patterns, branches not on GitHub, approvals it
    could not read)."""

    problems: list[str]
    unknown: list[str]
    notes: list[str]


class Drift(NamedTuple):
    """What gate verify reports of the drift: lite's items are warnings, regulated's failures; notes go to --json."""

    failures: list[str]
    warnings: list[str]
    notes: list[str]


def _protect(slug: str, b: str) -> str:
    # sdlc init writes no branch protection file (upstream's --input), so where the setting is made is named instead
    return (
        f"{slug}'s Settings, Branches, or gh api -X PUT repos/{slug}/branches/{b}/protection with its settings as the "
        "body"
    )


def drift_items(
    root: Path | str, github: GitHub, slug: str, config: Mapping[str, Any], *, regulated: bool
) -> DriftItems:
    """The config against GitHub (carried D-54): branch protection and its required check on the integration branch
    and each branch of `git.protectedBranches` under `enforcement: github` (a pattern is noted, not read), required
    approvals in the regulated profile, and whether any check can report on the integration branch against
    `github.checks`."""
    root = Path(root)
    out = DriftItems([], [], [])
    gh = mapping(config.get("github"))
    if not gh:
        return out
    g = mapping(config.get("git"))
    integration = str(g.get("integrationBranch") or "develop")
    listed = g.get("protectedBranches") or ["main", integration, f"{g.get('releaseBranchPrefix') or 'release/'}*"]
    # the integration branch always: merge_request merges into it, whatever the list says
    branches = list(dict.fromkeys([*map(str, listed), integration]))
    enforced = gh.get("enforcement") == "github"
    claim = "github.enforcement: github"
    if mapping(gh.get("capabilities")).get("branchProtection") is True:
        claim += " and capabilities.branchProtection: true"
    integration_rules: BranchRules | None = None
    for b in branches:
        if "*" in b:
            out.notes.append(f"{b} is a pattern: not checked (its branches are not read)")
            continue
        try:
            r = github.branch_rules(root, b)
        except Exception as err:  # whatever the GitHub client raises is unknown, never a match (fails closed)
            out.unknown.append(f"cannot read {b}'s protection on GitHub ({_first_line(err)}): unknown, never a match")
            continue
        if b == integration:
            integration_rules = r
        if not r.exists:
            if b == integration:
                out.unknown.append(f"{b} is not on GitHub (the integration branch): unknown, never a match")
            else:
                out.notes.append(f"{b} is not on GitHub: not checked")
            continue
        if not enforced:
            continue
        if not r.protected:
            fallback = (
                ""
                if regulated
                else "; or set github.enforcement: harness-fallback in .harness/config.yaml "
                f"{config_pr('the integration branch')}"
            )
            out.problems.append(
                f"{claim}, but {b} has no branch protection on GitHub: protect {b} on GitHub, requiring the status "
                f"check harness gate verify ({_protect(slug, b)}); harness gate verify runs from "
                f".github/workflows/harness-gates.yml (the harness's harness-gates.yml template){fallback}"
            )
            continue
        if not r.checks:
            out.problems.append(
                f"{b}'s protection requires no status check: require the status check harness gate verify on {b} "
                f"({_protect(slug, b)}): GitHub would merge a PR whose checks failed"
            )
        if regulated and r.approvals < 1:
            try:
                n = github.classic_approvals(root, b)
            except Exception as err:  # an admin-level read: unreadable is a note, never a failure
                out.notes.append(
                    f"{b}'s required approvals: unknown (cannot read {b}'s protection settings: {_first_line(err)}; "
                    "they need admin access)"
                )
                continue
            if n < 1:
                out.problems.append(
                    f"{b}'s protection requires no approving review: the regulated profile needs one: require an "
                    f"approving review on {b} ({_protect(slug, b)})"
                )
    # whether any check can report on a PR into the integration branch, against github.checks
    c = checks_configured(root, github, integration)
    declared = gh.get("checks") == "none"
    # an integration branch GitHub says is not there is reported once, above
    if c.state == "unknown" and (integration_rules is None or integration_rules.exists):
        out.unknown.append(f"{c.why}: unknown, never a match")
    elif c.state == "configured" and declared:
        out.problems.append(
            f"github.checks: none, but {c.why}: remove github.checks from .harness/config.yaml on {integration} "
            f"{config_pr(integration)}"
        )
    elif c.state == "none" and not declared:
        out.problems.append(
            f"{slug} has no CI checks ({c.why}): merge_request cannot tell a green PR: "
            f"{add_checks(not regulated, integration)}"
        )
    return out


def verify_drift(root: Path | str, github: GitHub, *, catalogue: Catalogue) -> Drift:
    """gate verify's and merge_request's comparison (carried D-54): nothing without a `github` block or a GitHub origin
    (an origin that is not a github.com URL is a warning). Lite: every mismatch and unknown is a warning. Regulated
    (and any profile this harness does not know): they are failures. Notes, what was not compared, are apart."""
    root = Path(root)
    config = load_config(root)
    if not mapping(config.get("github")):
        return Drift([], [], [])
    slug = origin_repo(root)
    if not slug:
        try:
            git(root, ["config", "--get", "remote.origin.url"])
        except GitError:
            return Drift([], [], [])  # no origin: no GitHub to compare
        return Drift([], ["github: origin is not a github.com repository: the config is not compared with GitHub"], [])
    regulated = catalogue.is_regulated(config.get("profile") if isinstance(config.get("profile"), str) else None)
    d = drift_items(root, github, slug, config, regulated=regulated)
    items = [f"github: {x}" for x in [*d.problems, *d.unknown]]
    notes = [f"github: {x}" for x in d.notes]
    return Drift(items, [], notes) if regulated else Drift([], items, notes)
