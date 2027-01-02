"""GitHub as the person's own `gh` login reads it (D-50): the one interface the state library reaches GitHub through.

The CLI implements it on `gh`, the worker on its squad App (M07); the tests use a fake. Each call raises when GitHub
cannot be read, and every caller turns that into a refusal (CLAUDE.md rule 21). Both clients read GitHub's REST answers
with the parsers below, so they answer alike. `github_repo` is ported from sdlc-harness `21adf8c`
`packages/cli/src/github.ts`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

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


# --- GitHub's REST answers, parsed (the `gh` client's and the App client's) ----------------------------------------

RULES_PAGE = 100  # at this many rules (one page) the list may go on
CONTENTS_CAP = 1000  # a directory listing returns at most this many entries


def at_path(value: Any, *keys: str) -> Any:
    """`value[k1][k2]…`, or None where a level is missing or not an object."""
    for k in keys:
        value = value.get(k) if isinstance(value, dict) else None
    return value


def text_of(value: Any) -> str:
    return value if isinstance(value, str) else ""


def pull_from(p: dict[str, Any]) -> PullRequest:
    """A pull request from GitHub's object for it (a listing's item or a read)."""
    state = "merged" if p.get("merged_at") else text_of(p.get("state"))
    number = p.get("number")
    if not isinstance(number, int) or state not in ("open", "closed", "merged"):
        raise RuntimeError("unexpected answer from GitHub for a pull request")
    return PullRequest(
        number,
        text_of(at_path(p, "head", "ref")),
        text_of(at_path(p, "base", "ref")),
        state,  # type: ignore[arg-type]
        p.get("auto_merge") is not None,
        text_of(at_path(p, "head", "repo", "full_name")),
        text_of(at_path(p, "user", "login")),
        # an open PR's merge_commit_sha is GitHub's test merge, not a merge: only a merged PR's is kept
        text_of(p.get("merge_commit_sha")) if state == "merged" else "",
        text_of(at_path(p, "head", "sha")),
        p.get("draft") is True,
        mergeable if isinstance(mergeable := p.get("mergeable"), bool) else None,
    )


def check_from(c: Any, number: int) -> Check:
    """merge.ts `checksOf` on one rollup entry: a commit status by its `state`, a check run by its `status` and
    `conclusion` (finished as SUCCESS, NEUTRAL or SKIPPED passes)."""
    if not isinstance(c, dict):
        raise RuntimeError(f"unexpected answer from GitHub for PR #{number}'s checks")
    name = text_of(c.get("name")) or text_of(c.get("context")) or "check"
    state = c.get("state")
    if isinstance(state, str):
        return Check(
            name, "pending" if state in ("PENDING", "EXPECTED") else "success" if state == "SUCCESS" else "failed"
        )
    if c.get("status") != "COMPLETED":
        return Check(name, "pending")
    return Check(name, "success" if c.get("conclusion") in ("SUCCESS", "NEUTRAL", "SKIPPED") else "failed")


def review_from(r: dict[str, Any]) -> Review:
    return Review(
        int(r.get("id") or 0),
        text_of(at_path(r, "user", "login")),
        text_of(r.get("state")),
        text_of(r.get("commit_id")),
        text_of(r.get("submitted_at")),
        text_of(r.get("html_url")),
        text_of(r.get("body")),
    )


def workflow_run_from(r: dict[str, Any], approvals: Any) -> WorkflowRun:
    """An Actions run from GitHub's object for it and its environment approvals' listing."""
    if not isinstance(approvals, list):
        raise RuntimeError("unexpected answer from GitHub for approvals")
    approved = tuple(
        login
        for a in approvals
        if isinstance(a, dict) and a.get("state") == "approved" and (login := text_of(at_path(a, "user", "login")))
    )
    return WorkflowRun(
        text_of(r.get("head_sha")),
        text_of(r.get("head_branch")),
        text_of(r.get("path")),
        text_of(at_path(r, "head_repository", "full_name")),
        approved,
        text_of(at_path(r, "actor", "login")),
    )


def branch_rules_from(br: dict[str, Any], listed: Any, path: str) -> BranchRules:
    """checks-drift.ts `branchRules` on a branch GitHub has: its `GET branches/<b>` object and the rulesets that apply
    (`listed`, read from `path`)."""
    if not isinstance(listed, list):
        raise RuntimeError(f"unexpected answer from GitHub for {path}: the rules are not a list")
    if len(listed) >= RULES_PAGE:
        raise RuntimeError(f"{len(listed)} rules, a full page: the list may go on")
    rsc = at_path(br, "protection", "required_status_checks")
    checks: dict[str, None] = {}
    contexts = at_path(rsc, "contexts")
    for c in contexts if isinstance(contexts, list) else []:
        if isinstance(c, str):
            checks[c] = None
    runs = at_path(rsc, "checks")
    for c in runs if isinstance(runs, list) else []:
        if isinstance(ctx := at_path(c, "context"), str):
            checks[ctx] = None
    approvals = 0
    for r in listed:
        kind = at_path(r, "type")
        if kind == "required_status_checks":
            required = at_path(r, "parameters", "required_status_checks")
            for c in required if isinstance(required, list) else []:
                if isinstance(ctx := at_path(c, "context"), str):
                    checks[ctx] = None
        if kind == "pull_request":
            n = at_path(r, "parameters", "required_approving_review_count")
            if isinstance(n, int) and not isinstance(n, bool) and n > approvals:
                approvals = n
    return BranchRules(True, br.get("protected") is True or len(listed) > 0, tuple(checks), approvals)


def workflow_names(listed: Any, path: str) -> list[str]:
    """checks-drift.ts `workflowsOn` on the `.github/workflows` listing read from `path`: its YAML files."""
    if not isinstance(listed, list):
        raise RuntimeError(f"unexpected answer from GitHub for {path}: the workflows directory is not a list")
    if len(listed) >= CONTENTS_CAP:
        raise RuntimeError(f"{len(listed)} entries, the listing's cap")
    return [
        name
        for e in listed
        if isinstance(name := at_path(e, "name"), str)
        and re.search(r"\.ya?ml$", name)
        and (at_path(e, "type") or "file") == "file"
    ]


def approvals_from(protection: dict[str, Any]) -> int:
    """checks-drift.ts `driftItems`' regulated read: classic protection's required approving reviews (0: none)."""
    n = at_path(protection, "required_pull_request_reviews", "required_approving_review_count")
    return n if isinstance(n, int) and not isinstance(n, bool) else 0
