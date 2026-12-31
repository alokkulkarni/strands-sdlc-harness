"""The worker's GitHub (owner 2026-12-31; D-90, SDD §5): the squad App's REST client, which `merge_request`'s library
and the run's PR open reach GitHub through.

It is `sdlc_state.github.GitHub` (M04's protocol, unchanged) plus the PR create, over httpx on the App's installation
token. The App's JWT (RS256, issued a minute back and lasting nine minutes, under GitHub's ten) is signed only to mint
that token, and to read the App itself for `login`; the token is cached until five minutes before it expires. GitHub's
answers are read with `sdlc_state.github`'s parsers, as the `gh` client reads them.

Neither credential reaches an error's text: an error names the call, GitHub's status and the first line of its message
(CLAUDE.md rule 20). A call GitHub refuses, or that does not answer in time, raises, and every caller refuses on it
(rule 21). The App's key comes from the worker's secrets; this module never reads a file or the environment for it.
"""

from __future__ import annotations

import re
import time
import urllib.parse
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
from sdlc_state.github import (
    RULES_PAGE,
    BranchRules,
    Check,
    PullRequest,
    Review,
    WorkflowRun,
    api_branch_ok,
    approvals_from,
    at_path,
    branch_rules_from,
    check_from,
    origin_repo,
    pull_from,
    review_from,
    text_of,
    workflow_names,
    workflow_run_from,
)

API = "https://api.github.com"
API_VERSION = "2022-11-28"
TIMEOUT = 30.0  # seconds; GitHub answers a REST or GraphQL call well within it
REFRESH = 5 * 60  # seconds before its expiry that the installation token is minted again

_CHECKS = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      commits(last: 1) {
        nodes {
          commit {
            statusCheckRollup {
              contexts(first: 100) {
                pageInfo { hasNextPage }
                nodes {
                  __typename
                  ... on CheckRun { name status conclusion }
                  ... on StatusContext { context state }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


class GitHubCallError(RuntimeError):
    """A call GitHub answered with an error: its status and the first line of its message."""

    def __init__(self, what: str, status: int, message: str) -> None:
        super().__init__(f"{what}: HTTP {status}: {message}")
        self.status, self.message = status, message


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    text = text_of(at_path(body, "message")) or response.reason_phrase or "no message"
    return text.splitlines()[0][:200]


class AppGitHub:
    """GitHub as the squad App's installation `installation_id` (see the module)."""

    def __init__(
        self,
        app_id: str,
        installation_id: int,
        private_key: bytes,
        *,
        api: str = API,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] | None = None,
        timeout: float = TIMEOUT,
    ) -> None:
        self._app, self._installation, self._key = app_id, installation_id, private_key
        self._clock = clock or time.time
        self._http = httpx.Client(
            base_url=api,
            transport=transport,
            timeout=timeout,
            headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION},
        )
        self._token: tuple[str, float] | None = None  # the installation token and when it expires

    # --- transport ---------------------------------------------------------------------------------------------------

    def _jwt(self) -> str:
        now = int(self._clock())
        return jwt.encode({"iat": now - 60, "exp": now + 9 * 60, "iss": self._app}, self._key, algorithm="RS256")

    def _send(self, method: str, path: str, authorization: str, body: Any = None) -> httpx.Response:
        what = f"{method} {path.split('?', 1)[0]}"
        try:
            response = self._http.request(method, path, json=body, headers={"Authorization": authorization})
        except httpx.TimeoutException:
            raise RuntimeError(f"{what}: no answer from GitHub within the timeout") from None
        except httpx.HTTPError as err:
            raise RuntimeError(f"{what}: no answer from GitHub ({type(err).__name__})") from None
        if response.is_error:
            raise GitHubCallError(what, response.status_code, _message(response))
        return response

    def _installation_token(self) -> str:
        now = self._clock()
        if self._token is None or self._token[1] - REFRESH <= now:
            path = f"/app/installations/{self._installation}/access_tokens"
            done = self._send("POST", path, f"Bearer {self._jwt()}").json()
            token, expires = at_path(done, "token"), at_path(done, "expires_at")
            if not isinstance(token, str) or not token or not isinstance(expires, str):
                raise RuntimeError(f"POST {path}: unexpected answer from GitHub")
            self._token = (token, datetime.fromisoformat(expires).timestamp())
        return self._token[0]

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        response = self._send(method, path, f"token {self._installation_token()}", body)
        return response.json() if response.content else None

    def _object(self, path: str) -> dict[str, Any]:
        found = self._call("GET", path)
        if not isinstance(found, dict):
            raise RuntimeError(f"unexpected answer from GitHub for {path.split('?', 1)[0]}")
        return found

    def _pages(self, path: str) -> list[dict[str, Any]]:
        """Every item of every page of a listing, following GitHub's `Link: rel="next"`."""
        items: list[dict[str, Any]] = []
        url: str | None = path
        while url is not None:
            response = self._send("GET", url, f"token {self._installation_token()}")
            page = response.json()
            if not isinstance(page, list) or not all(isinstance(i, dict) for i in page):
                raise RuntimeError(f"unexpected answer from GitHub for {path.split('?', 1)[0]}")
            items.extend(page)
            nxt = response.links.get("next", {}).get("url")
            url = self._on_api(nxt) if isinstance(nxt, str) else None
        return items

    def _on_api(self, url: str) -> str:
        """A next page's URL, only on the API's own scheme, host and port: the token goes nowhere else. Another
        fails the listing, since a listing cut short could hide a PR."""
        base, u = self._http.base_url, httpx.URL(url)
        if (u.scheme, u.host, u.port, u.userinfo) != (base.scheme, base.host, base.port, b""):
            raise RuntimeError("GitHub's next page is not on its API host: the listing is not read")
        return url

    @staticmethod
    def _slug(root: Path) -> str:
        slug = origin_repo(root)
        if slug is None:
            raise RuntimeError("origin is not a GitHub repository: GitHub cannot be read for it")
        return slug

    @staticmethod
    def _branch(name: str) -> str:
        if not api_branch_ok(name):
            raise RuntimeError(f"{name!r} is not a branch name it reads")
        return name

    # --- sdlc_state.github.GitHub ------------------------------------------------------------------------------------

    def login(self) -> str:
        """The App's bot login: an installation token cannot read `/user`."""
        slug = at_path(self._send("GET", "/app", f"Bearer {self._jwt()}").json(), "slug")
        if not isinstance(slug, str) or not slug:
            raise RuntimeError("unexpected answer from GitHub for the App")
        return f"{slug}[bot]"

    def pull_requests(self, root: Path) -> Sequence[PullRequest]:
        slug = origin_repo(root)
        if slug is None:
            return []
        return [pull_from(p) for p in self._pages(f"/repos/{slug}/pulls?state=all&per_page=100")]

    def pull_request(self, root: Path, ref: str) -> PullRequest:
        number = ref.rstrip("/").rsplit("/", 1)[-1]
        if not re.fullmatch(r"[1-9][0-9]*", number):
            raise RuntimeError(f"{ref} is not a pull request number or link")
        return pull_from(self._object(f"/repos/{self._slug(root)}/pulls/{number}"))

    def reviews(self, root: Path, number: int) -> Sequence[Review]:
        return [review_from(r) for r in self._pages(f"/repos/{self._slug(root)}/pulls/{number}/reviews?per_page=100")]

    def workflow_run(self, root: Path, run_id: str) -> WorkflowRun:
        if not re.fullmatch(r"[1-9][0-9]*", run_id):
            raise RuntimeError(f"{run_id} is not a workflow run ID")
        slug = self._slug(root)
        run = self._object(f"/repos/{slug}/actions/runs/{run_id}")
        return workflow_run_from(run, self._call("GET", f"/repos/{slug}/actions/runs/{run_id}/approvals"))

    def compare(self, root: Path, base: str, head: str) -> str:
        return text_of(self._object(f"/repos/{self._slug(root)}/compare/{base}...{head}").get("status"))

    def checks(self, root: Path, number: int) -> Sequence[Check]:
        owner, name = self._slug(root).split("/", 1)
        done = self._call(
            "POST", "/graphql", {"query": _CHECKS, "variables": {"owner": owner, "name": name, "number": number}}
        )
        errors = at_path(done, "errors")
        if errors:
            first = errors[0] if isinstance(errors, list) and errors else {}
            raise RuntimeError(
                f"PR #{number}'s checks: {text_of(at_path(first, 'message')) or 'GitHub refused the read'}"
            )
        commits = at_path(done, "data", "repository", "pullRequest", "commits", "nodes")
        if not isinstance(commits, list):
            raise RuntimeError(f"unexpected answer from GitHub for PR #{number}'s checks")
        if not commits:
            return []
        contexts = at_path(commits[-1], "commit", "statusCheckRollup", "contexts")
        if at_path(contexts, "pageInfo", "hasNextPage") is True:
            raise RuntimeError(f"PR #{number} has more than 100 checks: they cannot all be read")
        nodes = at_path(contexts, "nodes") or []
        if not isinstance(nodes, list):
            raise RuntimeError(f"unexpected answer from GitHub for PR #{number}'s checks")
        return [check_from(c, number) for c in nodes]

    def branch_rules(self, root: Path, branch: str) -> BranchRules:
        slug, b = self._slug(root), self._branch(branch)
        try:
            br = self._object(f"/repos/{slug}/branches/{b}")
        except GitHubCallError as err:
            if err.status == 404:
                return BranchRules(False, False, (), 0)
            raise
        path = f"/repos/{slug}/rules/branches/{b}?per_page={RULES_PAGE}"
        try:
            listed = self._call("GET", path)
        except GitHubCallError as err:
            if "Upgrade to GitHub" not in err.message:
                raise
            listed = []
        return branch_rules_from(br, listed, path)

    def classic_approvals(self, root: Path, branch: str) -> int:
        return approvals_from(self._object(f"/repos/{self._slug(root)}/branches/{self._branch(branch)}/protection"))

    def workflows(self, root: Path, ref: str) -> Sequence[str]:
        slug, r = self._slug(root), self._branch(ref)
        path = f"/repos/{slug}/contents/.github/workflows?ref={urllib.parse.quote(r, safe='')}"
        try:
            listed = self._call("GET", path)
        except GitHubCallError as err:
            if err.status == 404:
                return []
            raise
        return workflow_names(listed, path)

    def merge(self, root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        slug = self._slug(root)
        body = {"sha": head, "merge_method": "squash" if squash else "merge"}
        done = self._call("PUT", f"/repos/{slug}/pulls/{number}/merge", body)
        sha = at_path(done, "sha")
        if at_path(done, "merged") is not True or not isinstance(sha, str) or not sha:
            raise RuntimeError(f"unexpected answer from GitHub for the merge of PR #{number}")
        with suppress(RuntimeError):  # merged: a head branch already gone is no failure
            self._call("DELETE", f"/repos/{slug}/git/refs/heads/{self._branch(branch)}")
        return sha

    # --- the PR create (sdlc_worker.pulls.Opener) --------------------------------------------------------------------

    def open_pull_request(self, root: Path, *, head: str, base: str, title: str, body: str, draft: bool) -> PullRequest:
        found = self._call(
            "POST",
            f"/repos/{self._slug(root)}/pulls",
            {"title": title, "body": body, "head": head, "base": base, "draft": draft},
        )
        if not isinstance(found, dict):
            raise RuntimeError("unexpected answer from GitHub for the PR it opened")
        return pull_from(found)
