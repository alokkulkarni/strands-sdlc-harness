"""GitHub as the person's own `gh` login reads it (D-50): the one interface the state library reaches GitHub through.

The CLI implements it on `gh`; the tests use a fake. Each call raises when GitHub cannot be read, and every caller turns
that into a refusal (CLAUDE.md rule 21). `github_repo` is ported from sdlc-harness `21adf8c`
`packages/cli/src/github.ts`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from sdlc_state.git import GitError, git

_GITHUB_URL = re.compile(
    r"(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9._-]+?)(?:\.git)?/?",
    re.ASCII,
)


@dataclass(frozen=True)
class PullRequest:
    number: int
    head: str
    base: str
    state: Literal["open", "closed", "merged"]
    auto_merge: bool
    # owner/repo of the repository its head branch is in ("" when that repository is deleted): a fork's is another's
    head_repo: str = ""
    # the login of the person who opened it
    author: str = ""
    # GitHub's merge_commit_sha: for a merged PR, the commit its merge made on the base ("" before)
    merge_commit: str = ""
    # the commit at the head of its branch ("" where the read does not say)
    head_sha: str = ""
    draft: bool = False
    # whether GitHub can merge it cleanly: None until GitHub has worked it out (a listing never says)
    mergeable: bool | None = None


@dataclass(frozen=True)
class Review:
    """A pull request review as GitHub lists it; identity is GitHub's user object, never the review's text."""

    id: int
    login: str  # "" for a deleted user
    state: str  # APPROVED, CHANGES_REQUESTED, COMMENTED, DISMISSED, PENDING
    commit: str  # the commit it was given on ("" when GitHub names none)
    submitted_at: str
    url: str
    body: str = ""


@dataclass(frozen=True)
class Check:
    """One entry of a pull request's status check rollup (a check run or a commit status), as upstream's `checksOf`
    reads it: `success`, `pending` (not finished, or a required status not reported yet) or `failed`."""

    name: str
    state: Literal["success", "pending", "failed"]


@dataclass(frozen=True)
class WorkflowRun:
    """An Actions run and the environment approvals given on it."""

    head_sha: str
    head_branch: str
    path: str  # the workflow file, `.github/workflows/<name>.yml`
    head_repo: str  # owner/repo of the code it ran ("" when that repository is deleted)
    approved_by: tuple[str, ...]  # the logins whose environment approval of it is `approved`
    actor: str = ""  # the login that triggered it ("" when GitHub names none)


# checks-drift.ts `branchOk`: a branch name the harness puts in an API path (git's rules, narrowed: no leading dot or
# dash, no `..`)
_API_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._/-]*")


def api_branch_ok(name: str) -> bool:
    return bool(
        _API_BRANCH.fullmatch(name)
        and ".." not in name
        and "//" not in name
        and not name.endswith("/")
        and not name.endswith(".lock")
    )


@dataclass(frozen=True)
class BranchRules:
    """A branch's protection as read-level calls show it (carried D-54; upstream's `branchRules`): classic protection's
    summary and the rulesets that apply. Required approvals of classic protection need admin access, so are not
    here."""

    exists: bool  # False: GitHub has no such branch
    protected: bool  # classic protection, or a ruleset that applies
    checks: tuple[str, ...]  # required status checks, from classic protection and rulesets
    approvals: int  # required approving reviews, from rulesets


class GitHub(Protocol):
    """GitHub as the person's own `gh` login reads it (D-50), for the repository at `root` (its GitHub remote). Each
    call raises when GitHub cannot be read."""

    def login(self) -> str:
        """The authenticated user's login (`gh api user`)."""
        ...

    def pull_requests(self, root: Path) -> Sequence[PullRequest]:
        """Every pull request of the repository's GitHub remote, in every state; none for a repository without one. A
        listing cut short raises."""
        ...

    def pull_request(self, root: Path, ref: str) -> PullRequest:
        """The pull request a link or number names."""
        ...

    def reviews(self, root: Path, number: int) -> Sequence[Review]:
        """Every review of pull request `number`, every page, in GitHub's order. A listing cut short raises."""
        ...

    def workflow_run(self, root: Path, run_id: str) -> WorkflowRun:
        """The Actions run `run_id` and its environment approvals."""
        ...

    def compare(self, root: Path, base: str, head: str) -> str:
        """GitHub's comparison of `head` with `base`: `ahead`, `identical`, `behind` or `diverged`."""
        ...

    def checks(self, root: Path, number: int) -> Sequence[Check]:
        """Pull request `number`'s status check rollup at its head, in GitHub's order; none when no check has
        reported."""
        ...

    def branch_rules(self, root: Path, branch: str) -> BranchRules:
        """`branch`'s protection and the rulesets that apply (read-level calls). Raises when it cannot be read, when the
        rules fill a page (the list may go on), or for a branch name it does not put in an API path."""
        ...

    def classic_approvals(self, root: Path, branch: str) -> int:
        """Classic protection's required approving reviews on `branch` (an admin-level read; rulesets' are in
        `branch_rules`). Raises when it cannot be read, and for a branch name it does not put in an API path."""
        ...

    def workflows(self, root: Path, ref: str) -> Sequence[str]:
        """The workflow files (`.github/workflows/*.yml|yaml`) on `ref`; none when the directory is not there. Raises
        when it cannot be read, when the listing reaches its cap, or for a ref name it does not put in an API path."""
        ...

    def merge(self, root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        """Merges pull request `number` at exactly `head` (GitHub refuses it when the branch moved), with a merge commit
        or squashed, then deletes its head branch `branch` (already gone is no failure). Returns GitHub's merge commit;
        raises with GitHub's message when it does not merge."""
        ...


def github_repo(url: str) -> str | None:
    """owner/repo of a github.com remote URL (https, scp-style or ssh), else None."""
    m = _GITHUB_URL.fullmatch(url)
    return f"{m[1]}/{m[2]}" if m else None


def origin_repo(root: Path | str) -> str | None:
    """owner/repo of origin as configured (before insteadOf rewrites), when it is on GitHub."""
    try:
        return github_repo(git(root, ["config", "--get", "remote.origin.url"]))
    except GitError:
        return None
