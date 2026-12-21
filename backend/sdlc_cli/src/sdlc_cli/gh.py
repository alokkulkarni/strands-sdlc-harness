"""GitHub through the person's own `gh` login (D-50): the `GitHub` the state library reads and `sdlc init`'s
`RepoReads` (D-49), each a `gh api` call on the repository of origin's GitHub URL.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gh.ts` (`gh`, `GhError`) and the reads its modules made with it
(`github.ts`'s `protection` and `prodReviewers`, the pull request, review, run and compare reads). `gh` runs with an
argument list, never a shell, and with the person's own login; this module reads no credential (CLAUDE.md rule 20).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.parse
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any

from sdlc_state.errors import UsageError
from sdlc_state.github import BranchRules, Check, PullRequest, Review, WorkflowRun, api_branch_ok, origin_repo
from sdlc_state.init import Repository


class GhError(RuntimeError):
    """A gh command failed; `stderr` carries gh's message (GitHub's, with the HTTP status)."""

    def __init__(self, args: Sequence[str], stderr: str) -> None:
        super().__init__(f"gh {' '.join(args)}: {stderr.strip()}")
        self.stderr = stderr


GH_TIMEOUT = 120  # seconds; a paginated listing of a large repository stays well within it


def gh(cwd: Path | str, args: Sequence[str]) -> str:
    """Runs the GitHub CLI and returns its trimmed standard output."""
    exe = shutil.which("gh")
    if exe is None:
        raise UsageError("gh not found; install the GitHub CLI and run gh auth login")
    try:
        done = subprocess.run(  # noqa: S603 - an argument list, never a shell
            [exe, *args], cwd=cwd, capture_output=True, text=True, check=False, timeout=GH_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        # CLAUDE.md rule 21: a read that hangs fails; init and gate verify refuse on it
        raise GhError(args, f"no answer within {GH_TIMEOUT} s") from None
    if done.returncode != 0:
        raise GhError(args, done.stderr or done.stdout)
    return done.stdout.strip()


def _json(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise RuntimeError(f"gh's answer for {what} is not JSON") from None


def _object(value: Any, what: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RuntimeError(f"unexpected answer from GitHub for {what}")
    return value


def _get(value: Any, *keys: str) -> Any:
    """`value[k1][k2]…`, or None where a level is missing or not an object."""
    for k in keys:
        value = value.get(k) if isinstance(value, dict) else None
    return value


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _pull(p: dict[str, Any]) -> PullRequest:
    state = "merged" if p.get("merged_at") else _str(p.get("state"))
    number = p.get("number")
    if not isinstance(number, int) or state not in ("open", "closed", "merged"):
        raise RuntimeError("unexpected answer from GitHub for a pull request")
    return PullRequest(
        number,
        _str(_get(p, "head", "ref")),
        _str(_get(p, "base", "ref")),
        state,  # type: ignore[arg-type]
        p.get("auto_merge") is not None,
        _str(_get(p, "head", "repo", "full_name")),
        _str(_get(p, "user", "login")),
        # an open PR's merge_commit_sha is GitHub's test merge, not a merge: only a merged PR's is kept
        _str(p.get("merge_commit_sha")) if state == "merged" else "",
        _str(_get(p, "head", "sha")),
        p.get("draft") is True,
        mergeable if isinstance(mergeable := p.get("mergeable"), bool) else None,
    )


def _check(c: Any, number: int) -> Check:
    """merge.ts `checksOf` on one rollup entry: a commit status by its `state`, a check run by its `status` and
    `conclusion` (finished as SUCCESS, NEUTRAL or SKIPPED passes)."""
    if not isinstance(c, dict):
        raise RuntimeError(f"unexpected answer from GitHub for PR #{number}'s checks")
    name = _str(c.get("name")) or _str(c.get("context")) or "check"
    state = c.get("state")
    if isinstance(state, str):
        return Check(
            name, "pending" if state in ("PENDING", "EXPECTED") else "success" if state == "SUCCESS" else "failed"
        )
    if c.get("status") != "COMPLETED":
        return Check(name, "pending")
    return Check(name, "success" if c.get("conclusion") in ("SUCCESS", "NEUTRAL", "SKIPPED") else "failed")


_RULES_PAGE = 100  # at this many rules (one page) the list may go on
_CONTENTS_CAP = 1000  # a directory listing returns at most this many entries


def _api_branch(name: str) -> str:
    if not api_branch_ok(name):
        raise RuntimeError(f"{json.dumps(name)} is not a branch name it reads")
    return name


class GhGitHub:
    """`sdlc_state.github.GitHub` and `sdlc_state.init.RepoReads` on `gh api`."""

    def _slug(self, root: Path) -> str:
        slug = origin_repo(root)
        if slug is None:
            raise RuntimeError("origin is not a GitHub repository: GitHub cannot be read for it")
        return slug

    def _api(self, root: Path, path: str) -> dict[str, Any]:
        return _object(_json(gh(root, ["api", path]), path), path)

    def _pages(self, root: Path, path: str) -> list[dict[str, Any]]:
        """Every item of every page of a listing, one JSON object a line (`--jq '.[]'`)."""
        text = gh(root, ["api", "--paginate", path, "--jq", ".[]"])
        return [_object(_json(line, path), path) for line in text.splitlines() if line.strip()]

    def login(self) -> str:
        login = _get(_object(_json(gh(Path.cwd(), ["api", "user"]), "user"), "user"), "login")
        if not isinstance(login, str) or not login:
            raise RuntimeError("unexpected answer from GitHub for user")
        return login

    def pull_requests(self, root: Path) -> Sequence[PullRequest]:
        slug = origin_repo(root)
        if slug is None:
            return []
        return [_pull(p) for p in self._pages(root, f"repos/{slug}/pulls?state=all&per_page=100")]

    def pull_request(self, root: Path, ref: str) -> PullRequest:
        number = ref.rstrip("/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"[1-9][0-9]*", number):
            raise RuntimeError(f"{ref} is not a pull request number or link")
        return _pull(self._api(root, f"repos/{self._slug(root)}/pulls/{number}"))

    def reviews(self, root: Path, number: int) -> Sequence[Review]:
        items = self._pages(root, f"repos/{self._slug(root)}/pulls/{number}/reviews?per_page=100")
        return [
            Review(
                int(r.get("id") or 0),
                _str(_get(r, "user", "login")),
                _str(r.get("state")),
                _str(r.get("commit_id")),
                _str(r.get("submitted_at")),
                _str(r.get("html_url")),
                _str(r.get("body")),
            )
            for r in items
        ]

    def workflow_run(self, root: Path, run_id: str) -> WorkflowRun:
        if not re.fullmatch(r"[1-9][0-9]*", run_id):
            raise RuntimeError(f"{run_id} is not a workflow run ID")
        slug = self._slug(root)
        r = self._api(root, f"repos/{slug}/actions/runs/{run_id}")
        approvals = _json(gh(root, ["api", f"repos/{slug}/actions/runs/{run_id}/approvals"]), "approvals")
        if not isinstance(approvals, list):
            raise RuntimeError("unexpected answer from GitHub for approvals")
        approved = tuple(
            login
            for a in approvals
            if isinstance(a, dict) and a.get("state") == "approved" and (login := _str(_get(a, "user", "login")))
        )
        return WorkflowRun(
            _str(r.get("head_sha")),
            _str(r.get("head_branch")),
            _str(r.get("path")),
            _str(_get(r, "head_repository", "full_name")),
            approved,
            _str(_get(r, "actor", "login")),
        )

    def compare(self, root: Path, base: str, head: str) -> str:
        return _str(self._api(root, f"repos/{self._slug(root)}/compare/{base}...{head}").get("status"))

    def checks(self, root: Path, number: int) -> Sequence[Check]:
        what = f"PR #{number}'s checks"
        args = ["pr", "view", str(number), "--repo", self._slug(root), "--json", "statusCheckRollup"]
        rollup = _object(_json(gh(root, args), what), what).get("statusCheckRollup") or []
        if not isinstance(rollup, list):
            raise RuntimeError(f"unexpected answer from GitHub for {what}")
        return [_check(c, number) for c in rollup]

    def merge(self, root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        slug = self._slug(root)
        method = "squash" if squash else "merge"
        path = f"repos/{slug}/pulls/{number}/merge"
        done = _object(
            _json(gh(root, ["api", "-X", "PUT", path, "-f", f"sha={head}", "-f", f"merge_method={method}"]), path), path
        )
        sha = done.get("sha")
        if done.get("merged") is not True or not isinstance(sha, str) or not sha:
            raise RuntimeError(f"unexpected answer from GitHub for the merge of PR #{number}")
        with suppress(GhError):  # merged: a head branch already gone (GitHub's own deletion, say) is no failure
            gh(root, ["api", "-X", "DELETE", f"repos/{slug}/git/refs/heads/{branch}"])
        return sha

    def branch_rules(self, root: Path, branch: str) -> BranchRules:
        """checks-drift.ts `branchRules`: `GET branches/<b>` (404: no such branch) and the rulesets that apply (a plan
        without rulesets, 403 "Upgrade", has none)."""
        slug, b = self._slug(root), _api_branch(branch)
        try:
            br = self._api(root, f"repos/{slug}/branches/{b}")
        except GhError as err:
            if "HTTP 404" in err.stderr:
                return BranchRules(False, False, (), 0)
            raise
        path = f"repos/{slug}/rules/branches/{b}?per_page={_RULES_PAGE}"
        try:
            listed: Any = _json(gh(root, ["api", path]), path)
        except GhError as err:
            if "Upgrade to GitHub" not in err.stderr:
                raise
            listed = []
        if not isinstance(listed, list):
            raise RuntimeError(f"unexpected answer from GitHub for {path}: the rules are not a list")
        if len(listed) >= _RULES_PAGE:
            raise RuntimeError(f"{len(listed)} rules, a full page: the list may go on")
        rsc = _get(br, "protection", "required_status_checks")
        checks: dict[str, None] = {}
        contexts = _get(rsc, "contexts")
        for c in contexts if isinstance(contexts, list) else []:
            if isinstance(c, str):
                checks[c] = None
        runs = _get(rsc, "checks")
        for c in runs if isinstance(runs, list) else []:
            if isinstance(ctx := _get(c, "context"), str):
                checks[ctx] = None
        approvals = 0
        for r in listed:
            kind = _get(r, "type")
            if kind == "required_status_checks":
                required = _get(r, "parameters", "required_status_checks")
                for c in required if isinstance(required, list) else []:
                    if isinstance(ctx := _get(c, "context"), str):
                        checks[ctx] = None
            if kind == "pull_request":
                n = _get(r, "parameters", "required_approving_review_count")
                if isinstance(n, int) and not isinstance(n, bool) and n > approvals:
                    approvals = n
        return BranchRules(True, br.get("protected") is True or len(listed) > 0, tuple(checks), approvals)

    def workflows(self, root: Path, ref: str) -> Sequence[str]:
        """checks-drift.ts `workflowsOn`: the `.github/workflows` listing on `ref` (404: none)."""
        slug, r = self._slug(root), _api_branch(ref)
        path = f"repos/{slug}/contents/.github/workflows?ref={urllib.parse.quote(r, safe='')}"
        try:
            listed = _json(gh(root, ["api", path]), path)
        except GhError as err:
            if "HTTP 404" in err.stderr:
                return []
            raise
        if not isinstance(listed, list):
            raise RuntimeError(f"unexpected answer from GitHub for {path}: the workflows directory is not a list")
        if len(listed) >= _CONTENTS_CAP:
            raise RuntimeError(f"{len(listed)} entries, the listing's cap")
        return [
            name
            for e in listed
            if isinstance(name := _get(e, "name"), str)
            and re.search(r"\.ya?ml$", name)
            and (_get(e, "type") or "file") == "file"
        ]

    def classic_approvals(self, root: Path, branch: str) -> int:
        """checks-drift.ts `driftItems`' regulated read: `GET branches/<b>/protection` (it needs admin access), its
        required approving reviews; none when the protection requires no reviews."""
        slug, b = self._slug(root), _api_branch(branch)
        n = _get(
            self._api(root, f"repos/{slug}/branches/{b}/protection"),
            "required_pull_request_reviews",
            "required_approving_review_count",
        )
        return n if isinstance(n, int) and not isinstance(n, bool) else 0

    def repository(self, root: Path) -> Repository:
        slug = self._slug(root)
        r = self._api(root, f"repos/{slug}")
        owner = _get(r, "owner", "login")
        if not isinstance(owner, str) or not isinstance(r.get("private"), bool):
            raise RuntimeError(f"unexpected answer from GitHub for repos/{slug}")
        org = _get(r, "owner", "type") == "Organization"
        return Repository(owner, "organization" if org else "user", r["private"], _str(r.get("default_branch")))

    def protected(self, root: Path, branch: str) -> bool | None:
        try:
            gh(root, ["api", f"repos/{self._slug(root)}/branches/{branch}/protection"])
        except GhError as err:
            if "Branch not protected" in err.stderr or re.search(r"Upgrade to GitHub Pro|HTTP 403", err.stderr):
                return False  # not protected, or not available on the repository's plan
            if "HTTP 404" in err.stderr:
                return None  # no such branch on GitHub
            raise
        return True

    def prod_reviewers(self, root: Path) -> bool:
        try:
            env = self._api(root, f"repos/{self._slug(root)}/environments/prod")
        except GhError as err:
            if "HTTP 404" in err.stderr:
                return False
            raise
        rules = env.get("protection_rules")
        return isinstance(rules, list) and any(
            isinstance(x, dict) and x.get("type") == "required_reviewers" for x in rules
        )
