"""The worker's GitHub (owner 2026-12-31; D-90, SDD §5): the squad App's REST client, `sdlc_state.github.GitHub` plus
the PR create, on its installation token. The App's JWT (RS256, ten minutes at most) is signed only to mint that token,
which is cached until five minutes before it expires. Credentials never reach an error's text (CLAUDE.md rule 20), and
a call that fails or does not answer in time raises (rule 21).

GitHub is an `httpx.MockTransport`; the App's key is generated per test (rule 18). The test organisation's cases run
locally only (D-92)."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from scratch import git
from sdlc_state.github import BranchRules, Check, PullRequest
from sdlc_worker.github_app import AppGitHub
from sdlc_worker.pulls import Opener

SLUG = "acme/shop"
TOKEN = f"ghs_{secrets.token_hex(8)}"  # the fake GitHub's, made per run (rule 18)


@pytest.fixture(scope="module")
def key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def pem(k: rsa.RSAPrivateKey) -> bytes:
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    return tmp_path


class GitHubApi:
    """GitHub's REST API as routes: (method, path with query) → (status, JSON, headers). Every request is kept."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], tuple[int, Any, dict[str, str]]] = {}
        self.requests: list[httpx.Request] = []
        self.minted = 0
        self.expires = "2026-12-31T13:00:00Z"

    def on(self, method: str, path: str, body: Any, status: int = 200, **headers: str) -> None:
        self.routes[(method, path)] = (status, body, headers)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.raw_path.decode()
        if request.method == "POST" and path == "/app/installations/42/access_tokens":
            self.minted += 1
            return httpx.Response(201, json={"token": f"{TOKEN}{self.minted}", "expires_at": self.expires})
        found = self.routes.get((request.method, path))
        if found is None:
            return httpx.Response(404, json={"message": "Not Found"})
        status, body, headers = found
        return httpx.Response(status, json=body, headers=headers)


def test_the_app_client_is_the_github_the_runs_pr_port_takes(key: rsa.RSAPrivateKey) -> None:
    opener: Opener = AppGitHub("1234", 42, pem(key))  # mypy checks it is M04's GitHub plus the PR create
    assert opener is not None


def client(key: rsa.RSAPrivateKey, api: GitHubApi, now: Callable[[], float] | None = None) -> AppGitHub:
    return AppGitHub(
        "1234", 42, pem(key), transport=httpx.MockTransport(api), clock=now or (lambda: 1_798_718_400.0)
    )  # 2026-12-31T12:00:00Z


def pull(n: int, head: str = "feature/x", base: str = "develop", **extra: Any) -> dict[str, Any]:
    return {
        "number": n,
        "state": "open",
        "head": {"ref": head, "sha": "a" * 40, "repo": {"full_name": SLUG}},
        "base": {"ref": base},
        "user": {"login": "squad-app[bot]"},
        "draft": True,
        **extra,
    }


def test_the_installation_token_is_minted_with_a_short_rs256_jwt_once_and_sent_on_every_call(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/pulls/3", pull(3))
    gh = client(key, api)
    assert gh.pull_request(repo, "3").number == 3
    assert gh.pull_request(repo, f"https://github.com/{SLUG}/pull/3").number == 3
    mint, *calls = api.requests
    token = mint.headers["authorization"].removeprefix("Bearer ")
    claims = jwt.decode(
        token, key.public_key(), algorithms=["RS256"], options={"verify_exp": False, "verify_iat": False}
    )
    assert claims["iss"] == "1234" and claims["iat"] == 1_798_718_400 - 60
    assert claims["exp"] - claims["iat"] <= 600
    assert api.minted == 1
    for c in calls:
        assert c.headers["authorization"] == f"token {TOKEN}1"
        assert c.headers["accept"] == "application/vnd.github+json"
        assert c.headers["x-github-api-version"] == "2022-11-28"


def test_the_token_is_minted_again_five_minutes_before_it_expires(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/pulls/3", pull(3))
    t = [1_798_718_400.0]  # 12:00; the token expires at 13:00
    gh = client(key, api, lambda: t[0])
    gh.pull_request(repo, "3")
    t[0] += 54 * 60  # 12:54: six minutes left
    gh.pull_request(repo, "3")
    assert api.minted == 1
    t[0] += 2 * 60  # 12:56: four minutes left
    gh.pull_request(repo, "3")
    assert api.minted == 2 and api.requests[-1].headers["authorization"] == f"token {TOKEN}2"


def test_pull_requests_lists_every_page_of_every_state(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    nxt = f'<https://api.github.com/repos/{SLUG}/pulls?state=all&per_page=100&page=2>; rel="next"'
    api.on("GET", f"/repos/{SLUG}/pulls?state=all&per_page=100", [pull(1)], link=nxt)
    api.on(
        "GET",
        f"/repos/{SLUG}/pulls?state=all&per_page=100&page=2",
        [pull(2, merged_at="2026-12-30T10:00:00Z", merge_commit_sha="b" * 40)],
    )
    prs = client(key, api).pull_requests(repo)
    assert [(p.number, p.state, p.merge_commit) for p in prs] == [(1, "open", ""), (2, "merged", "b" * 40)]
    assert prs[0] == PullRequest(
        1, "feature/x", "develop", "open", False, SLUG, "squad-app[bot]", "", "a" * 40, True, None
    )


def test_a_pr_ref_that_is_not_a_number_or_link_is_refused_unsent(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    with pytest.raises(RuntimeError, match=r"pull/1x is not a pull request number or link"):
        client(key, api).pull_request(repo, "pull/1x")
    assert api.requests == []


def test_open_pull_request_creates_the_draft_and_returns_githubs_pr(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    api.on("POST", f"/repos/{SLUG}/pulls", pull(7), status=201)
    pr = client(key, api).open_pull_request(repo, head="feature/x", base="develop", title="T", body="B", draft=True)
    assert (pr.number, pr.draft) == (7, True)
    assert json.loads(api.requests[-1].content) == {
        "title": "T",
        "body": "B",
        "head": "feature/x",
        "base": "develop",
        "draft": True,
    }


def test_merge_binds_githubs_merge_to_the_head_then_deletes_the_branch_already_gone_is_no_failure(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    api = GitHubApi()
    api.on("PUT", f"/repos/{SLUG}/pulls/3/merge", {"merged": True, "sha": "c" * 40})
    assert client(key, api).merge(repo, 3, head="a" * 40, branch="feature/x", squash=True) == "c" * 40
    put, delete = api.requests[-2:]
    assert json.loads(put.content) == {"sha": "a" * 40, "merge_method": "squash"}
    assert (delete.method, delete.url.raw_path.decode()) == ("DELETE", f"/repos/{SLUG}/git/refs/heads/feature/x")
    api.on("PUT", f"/repos/{SLUG}/pulls/3/merge", {"merged": False, "message": "no"})
    with pytest.raises(RuntimeError, match=r"unexpected answer from GitHub for the merge of PR #3"):
        client(key, api).merge(repo, 3, head="a" * 40, branch="feature/x", squash=False)
    api.on("PUT", f"/repos/{SLUG}/pulls/3/merge", {"message": "Head branch was modified."}, status=409)
    with pytest.raises(RuntimeError, match=r"HTTP 409: Head branch was modified\."):
        client(key, api).merge(repo, 3, head="a" * 40, branch="feature/x", squash=False)


def test_checks_read_the_prs_status_check_rollup_through_graphql(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    rollup = [
        {"__typename": "CheckRun", "name": "build", "status": "COMPLETED", "conclusion": "SUCCESS"},
        {"__typename": "CheckRun", "name": "lint", "status": "IN_PROGRESS", "conclusion": None},
        {"__typename": "StatusContext", "context": "ci/legacy", "state": "FAILURE"},
    ]
    commit = {"commit": {"statusCheckRollup": {"contexts": {"nodes": rollup}}}}
    api.on("POST", "/graphql", {"data": {"repository": {"pullRequest": {"commits": {"nodes": [commit]}}}}})
    assert client(key, api).checks(repo, 3) == [
        Check("build", "success"),
        Check("lint", "pending"),
        Check("ci/legacy", "failed"),
    ]
    sent = json.loads(api.requests[-1].content)
    assert sent["variables"] == {"owner": "acme", "name": "shop", "number": 3}
    api.on("POST", "/graphql", {"data": {"repository": {"pullRequest": {"commits": {"nodes": []}}}}})
    assert client(key, api).checks(repo, 3) == []
    api.on("POST", "/graphql", {"errors": [{"message": "Could not resolve to a PullRequest"}]})
    with pytest.raises(RuntimeError, match=r"Could not resolve to a PullRequest"):
        client(key, api).checks(repo, 3)


def test_reviews_runs_compare_rules_workflows_and_approvals_read_as_the_gh_client_reads_them(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    api = GitHubApi()
    api.on(
        "GET",
        f"/repos/{SLUG}/pulls/3/reviews?per_page=100",
        [{"id": 9, "user": {"login": "tl"}, "state": "APPROVED", "commit_id": "a" * 40, "html_url": "u"}],
    )
    api.on("GET", f"/repos/{SLUG}/actions/runs/77", {"head_sha": "a" * 40, "path": ".github/workflows/ci.yml"})
    api.on("GET", f"/repos/{SLUG}/actions/runs/77/approvals", [{"state": "approved", "user": {"login": "po"}}])
    api.on("GET", f"/repos/{SLUG}/compare/develop...feature/x", {"status": "ahead"})
    api.on("GET", f"/repos/{SLUG}/branches/develop", {"protected": True})
    api.on(
        "GET",
        f"/repos/{SLUG}/rules/branches/develop?per_page=100",
        [{"type": "pull_request", "parameters": {"required_approving_review_count": 2}}],
    )
    api.on(
        "GET",
        f"/repos/{SLUG}/contents/.github/workflows?ref=develop",
        [{"name": "ci.yml", "type": "file"}, {"name": "x.txt"}],
    )
    api.on(
        "GET",
        f"/repos/{SLUG}/branches/develop/protection",
        {"required_pull_request_reviews": {"required_approving_review_count": 1}},
    )
    gh = client(key, api)
    assert [(r.id, r.login, r.state) for r in gh.reviews(repo, 3)] == [(9, "tl", "APPROVED")]
    assert gh.workflow_run(repo, "77").approved_by == ("po",)
    assert gh.compare(repo, "develop", "feature/x") == "ahead"
    assert gh.branch_rules(repo, "develop") == BranchRules(True, True, (), 2)
    assert gh.branch_rules(repo, "gone") == BranchRules(False, False, (), 0)  # 404: GitHub has no such branch
    assert gh.workflows(repo, "develop") == ["ci.yml"]
    assert gh.workflows(repo, "gone") == []  # 404: no workflows directory
    assert gh.classic_approvals(repo, "develop") == 1
    with pytest.raises(RuntimeError, match=r"is not a workflow run ID"):
        gh.workflow_run(repo, "../1")


def test_rulesets_a_plan_does_not_have_read_as_none(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/branches/develop", {"protected": False})
    api.on(
        "GET",
        f"/repos/{SLUG}/rules/branches/develop?per_page=100",
        {"message": "Upgrade to GitHub Pro or make this repository public to enable this feature."},
        status=403,
    )
    assert client(key, api).branch_rules(repo, "develop") == BranchRules(True, False, (), 0)


def test_login_is_the_apps_bot_read_with_its_jwt(key: rsa.RSAPrivateKey, repo: Path) -> None:
    api = GitHubApi()
    api.on("GET", "/app", {"slug": "acme-squad"})
    assert client(key, api).login() == "acme-squad[bot]"
    assert api.requests[-1].headers["authorization"].startswith("Bearer ") and api.minted == 0


def test_no_error_names_the_token_or_the_jwt_and_a_call_that_does_not_answer_fails(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/pulls/3", {"message": "Bad credentials", "token": f"{TOKEN}1"}, status=401)
    gh = client(key, api)
    with pytest.raises(RuntimeError) as raised:
        gh.pull_request(repo, "3")
    text = str(raised.value)
    assert text == f"GET /repos/{SLUG}/pulls/3: HTTP 401: Bad credentials"
    assert TOKEN not in text and "Bearer" not in text

    def hangs(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    slow = AppGitHub("1234", 42, pem(key), transport=httpx.MockTransport(hangs), clock=lambda: 1_798_718_400.0)
    with pytest.raises(RuntimeError, match=r"POST /app/installations/42/access_tokens: no answer from GitHub"):
        slow.pull_request(repo, "3")


def test_a_repository_whose_origin_is_not_on_github_is_never_read(key: rsa.RSAPrivateKey, tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    api = GitHubApi()
    gh = client(key, api)
    assert gh.pull_requests(tmp_path) == []
    with pytest.raises(RuntimeError, match=r"origin is not a GitHub repository"):
        gh.pull_request(tmp_path, "3")
    assert api.requests == []


def test_odd_answers_and_refusals_other_than_none_found_raise_never_read_as_nothing(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    def raises(call: Callable[[AppGitHub], object], match: str, api: GitHubApi) -> None:
        with pytest.raises(RuntimeError, match=match):
            call(client(key, api))

    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/pulls/3", ["not", "an", "object"])
    api.on("GET", f"/repos/{SLUG}/pulls/3/reviews?per_page=100", {"not": "a list"})
    api.on("GET", "/app", {"name": "no slug"})
    api.on("POST", f"/repos/{SLUG}/pulls", [])
    api.on("GET", f"/repos/{SLUG}/branches/develop", {"message": "Server Error"}, status=500)
    api.on("GET", f"/repos/{SLUG}/branches/main", {"protected": True})
    api.on("GET", f"/repos/{SLUG}/rules/branches/main?per_page=100", {"message": "Forbidden"}, status=403)
    api.on("GET", f"/repos/{SLUG}/contents/.github/workflows?ref=develop", {"message": "Forbidden"}, status=403)
    raises(lambda g: g.pull_request(repo, "3"), r"unexpected answer from GitHub for /repos/acme/shop/pulls/3", api)
    raises(lambda g: g.reviews(repo, 3), r"unexpected answer from GitHub for /repos/acme/shop/pulls/3/reviews", api)
    raises(lambda g: g.login(), r"unexpected answer from GitHub for the App", api)
    raises(
        lambda g: g.open_pull_request(repo, head="a", base="b", title="t", body="", draft=True),
        r"unexpected answer from GitHub for the PR it opened",
        api,
    )
    raises(lambda g: g.branch_rules(repo, "develop"), r"HTTP 500: Server Error", api)
    raises(lambda g: g.branch_rules(repo, "main"), r"HTTP 403: Forbidden", api)
    raises(lambda g: g.workflows(repo, "develop"), r"HTTP 403: Forbidden", api)
    raises(lambda g: g.branch_rules(repo, "-x"), r"'-x' is not a branch name it reads", api)
    for answer, match in [
        ({"data": {"repository": {"pullRequest": {"commits": {"nodes": "x"}}}}}, r"unexpected answer"),
        (
            {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "commits": {
                                "nodes": [
                                    {
                                        "commit": {
                                            "statusCheckRollup": {
                                                "contexts": {"pageInfo": {"hasNextPage": True}, "nodes": []}
                                            }
                                        }
                                    }
                                ]
                            }
                        }
                    }
                }
            },
            r"more than 100 checks",
        ),
        (
            {
                "data": {
                    "repository": {
                        "pullRequest": {
                            "commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": "x"}}}}]}
                        }
                    }
                }
            },
            r"unexpected answer",
        ),
    ]:
        api.on("POST", "/graphql", answer)
        raises(lambda g: g.checks(repo, 3), match, api)


def test_a_token_answer_github_does_not_give_or_a_non_json_error_still_names_only_the_call(
    key: rsa.RSAPrivateKey, repo: Path
) -> None:
    def odd(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/access_tokens"):
            return httpx.Response(201, json={"token": ""})
        return httpx.Response(502, text="<html>Bad Gateway</html>")

    gh = AppGitHub("1234", 42, pem(key), transport=httpx.MockTransport(odd), clock=lambda: 1_798_718_400.0)
    with pytest.raises(RuntimeError, match=r"POST /app/installations/42/access_tokens: unexpected answer"):
        gh.pull_request(repo, "3")
    with pytest.raises(RuntimeError, match=r"^GET /app: HTTP 502: Bad Gateway$"):
        gh.login()

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    down = AppGitHub("1234", 42, pem(key), transport=httpx.MockTransport(refused), clock=lambda: 1_798_718_400.0)
    with pytest.raises(RuntimeError, match=r"no answer from GitHub \(ConnectError\)"):
        down.login()


@pytest.mark.parametrize(
    "nxt",
    [
        "https://api.github.com.evil.example/repos/acme/shop/pulls?page=2",
        "https://api.github.com@evil.example/repos/acme/shop/pulls?page=2",
        "https://api.github.com:8443/repos/acme/shop/pulls?page=2",
        "http://api.github.com/repos/acme/shop/pulls?page=2",
    ],
)
def test_a_next_page_off_githubs_api_host_is_never_fetched_and_the_listing_fails(
    key: rsa.RSAPrivateKey, repo: Path, nxt: str
) -> None:
    api = GitHubApi()
    api.on("GET", f"/repos/{SLUG}/pulls?state=all&per_page=100", [pull(1)], link=f'<{nxt}>; rel="next"')
    with pytest.raises(RuntimeError, match=r"GitHub's next page is not on its API host: the listing is not read"):
        client(key, api).pull_requests(repo)
    assert all(r.url.host == "api.github.com" and r.url.port is None for r in api.requests)
    assert all(r.url.scheme == "https" for r in api.requests)
