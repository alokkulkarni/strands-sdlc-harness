"""GitHub through the person's own `gh` login (D-50): `sdlc_cli.gh.GhGitHub`, the `GitHub` the state library reads and
init's repository reads (D-49), on `gh api`. A fake `gh` on PATH answers with canned output (upstream's `fakeGh`,
`packages/cli/test/helpers.ts`): each route matches the arguments by their longest prefix.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from scratch import IDENTITY, configure, git, put
from sdlc_cli.gh import GhGitHub
from sdlc_state.errors import UsageError
from sdlc_state.github import BranchRules, Check, PullRequest, Review, WorkflowRun

FAKE = """\
import json, os, sys
args = " ".join(sys.argv[1:])
with open(os.environ["FAKE_GH_CALLS"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
routes = json.load(open(os.environ["FAKE_GH_ROUTES"]))
best = None
for r in routes:
    if args.startswith(r["args"]) and (best is None or len(r["args"]) > len(best["args"])):
        best = r
if best is None:
    sys.stderr.write("gh: no route for " + args + "\\n")
    sys.exit(1)
out = best.get("stdout", "")
sys.stdout.write(out if isinstance(out, str) else json.dumps(out))
sys.stderr.write(best.get("stderr", ""))
sys.exit(best.get("code", 0))
"""
SLUG = "acme/web"


class Gh:
    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        script = bin_dir / "gh"
        script.write_text(f"#!{sys.executable}\n{FAKE}")
        script.chmod(0o755)
        self.routes_file = tmp / "routes.json"
        self.calls_file = tmp / "calls.jsonl"
        self.routes([])
        monkeypatch.setenv("FAKE_GH_ROUTES", str(self.routes_file))
        monkeypatch.setenv("FAKE_GH_CALLS", str(self.calls_file))
        monkeypatch.setenv("PATH", f"{bin_dir}:{__import__('os').environ['PATH']}")

    def routes(self, routes: list[dict[str, Any]]) -> None:
        self.routes_file.write_text(json.dumps(routes))

    def calls(self) -> list[list[str]]:
        if not self.calls_file.exists():
            return []
        return [json.loads(line) for line in self.calls_file.read_text().splitlines()]


@pytest.fixture
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Gh:
    return Gh(tmp_path, monkeypatch)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    configure(r, "T", "t@example.invalid")
    put(r, "README.md", "x\n")
    git(r, "add", "-A")
    git(r, *IDENTITY, "commit", "-q", "-m", "i")
    git(r, "remote", "add", "origin", f"https://github.com/{SLUG}.git")
    return r


def lines(*objs: dict[str, Any]) -> str:
    return "".join(json.dumps(o) + "\n" for o in objs)


def test_login_is_the_authenticated_user(gh: Gh, repo: Path) -> None:
    gh.routes([{"args": "api user", "stdout": {"login": "dev", "id": 1}}])
    assert GhGitHub().login() == "dev"
    gh.routes([{"args": "api user", "stderr": "You are not logged into any GitHub hosts", "code": 1}])
    with pytest.raises(RuntimeError, match="not logged into any GitHub hosts"):
        GhGitHub().login()


def test_without_gh_installed_the_command_says_how_to_get_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(UsageError, match="gh not found; install the GitHub CLI and run gh auth login"):
        GhGitHub().login()


def test_a_gh_that_does_not_answer_in_time_fails(gh: Gh, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # CLAUDE.md rule 21: a GitHub read that hangs fails, and init and gate verify refuse on it (critic F-7)
    seen: dict[str, Any] = {}

    def hangs(args: list[str], **options: Any) -> None:
        seen.update(options)
        raise subprocess.TimeoutExpired(args, options.get("timeout") or 0)

    monkeypatch.setattr("sdlc_cli.gh.subprocess.run", hangs)
    with pytest.raises(RuntimeError, match="gh api user: no answer within"):
        GhGitHub().login()
    assert seen["timeout"] > 0


def test_pull_requests_lists_every_state_and_every_page(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {
                "args": f"api --paginate repos/{SLUG}/pulls?state=all&per_page=100",
                "stdout": lines(
                    {
                        "number": 3,
                        "head": {"ref": "feature/CHG-0001-x", "repo": {"full_name": SLUG}},
                        "base": {"ref": "develop"},
                        "state": "closed",
                        "merged_at": "2026-12-01T00:00:00Z",
                        "merge_commit_sha": "c" * 40,
                        "auto_merge": None,
                        "user": {"login": "dev"},
                    },
                    {
                        "number": 4,
                        "head": {"ref": "fork-branch", "repo": None},
                        "base": {"ref": "develop"},
                        "state": "open",
                        "merged_at": None,
                        "merge_commit_sha": "d" * 40,  # an open PR's is GitHub's test merge
                        "auto_merge": {"merge_method": "squash"},
                        "user": None,
                    },
                    {"number": 5, "head": {"ref": "y"}, "base": {"ref": "develop"}, "state": "closed"},
                ),
            }
        ]
    )
    prs = GhGitHub().pull_requests(repo)
    assert prs == [
        # GitHub's merge commit, which the branching check compares with the merge on the change branch (7c)
        PullRequest(3, "feature/CHG-0001-x", "develop", "merged", False, SLUG, "dev", "c" * 40),
        PullRequest(4, "fork-branch", "develop", "open", True, "", ""),
        PullRequest(5, "y", "develop", "closed", False, "", ""),
    ]
    assert gh.calls()[0][:2] == ["api", "--paginate"]
    assert "--jq" in gh.calls()[0]


def test_a_repository_without_a_github_remote_has_no_pull_requests_and_nothing_else(gh: Gh, repo: Path) -> None:
    git(repo, "remote", "set-url", "origin", "/srv/origin.git")
    assert GhGitHub().pull_requests(repo) == []
    with pytest.raises(RuntimeError, match="origin is not a GitHub repository"):
        GhGitHub().reviews(repo, 1)
    assert gh.calls() == []


def test_a_listing_cut_short_raises(gh: Gh, repo: Path) -> None:
    gh.routes([{"args": "api --paginate", "stderr": "HTTP 502: Bad Gateway", "code": 1}])
    with pytest.raises(RuntimeError, match="HTTP 502"):
        GhGitHub().pull_requests(repo)
    gh.routes([{"args": "api --paginate", "stdout": "{not json\n"}])
    with pytest.raises(RuntimeError, match="not JSON"):
        GhGitHub().pull_requests(repo)


def test_pull_request_by_number_or_link(gh: Gh, repo: Path) -> None:
    pr = {
        "number": 7,
        "head": {"ref": "feature/x", "repo": {"full_name": SLUG}},
        "base": {"ref": "develop"},
        "state": "open",
        "user": {"login": "dev"},
    }
    gh.routes([{"args": f"api repos/{SLUG}/pulls/7", "stdout": pr}])
    want = PullRequest(7, "feature/x", "develop", "open", False, SLUG, "dev")
    assert GhGitHub().pull_request(repo, "7") == want
    assert GhGitHub().pull_request(repo, f"https://github.com/{SLUG}/pull/7") == want
    with pytest.raises(RuntimeError, match="not a pull request"):
        GhGitHub().pull_request(repo, "seven")


def test_reviews_every_page_in_githubs_order(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {
                "args": f"api --paginate repos/{SLUG}/pulls/7/reviews?per_page=100",
                "stdout": lines(
                    {
                        "id": 11,
                        "user": {"login": "po"},
                        "state": "APPROVED",
                        "commit_id": "abc",
                        "submitted_at": "2026-12-01T00:00:00Z",
                        "html_url": "https://github.com/acme/web/pull/7#pullrequestreview-11",
                        "body": "Approved",
                    },
                    {"id": 12, "user": None, "state": "COMMENTED"},
                ),
            }
        ]
    )
    assert GhGitHub().reviews(repo, 7) == [
        Review(
            11,
            "po",
            "APPROVED",
            "abc",
            "2026-12-01T00:00:00Z",
            "https://github.com/acme/web/pull/7#pullrequestreview-11",
            "Approved",
        ),
        Review(12, "", "COMMENTED", "", "", "", ""),
    ]


def test_workflow_run_with_its_environment_approvals(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {
                "args": f"api repos/{SLUG}/actions/runs/99",
                "stdout": {
                    "head_sha": "abc",
                    "head_branch": "release/1.0.0",
                    "path": ".github/workflows/deploy.yml",
                    "head_repository": {"full_name": SLUG},
                    "actor": {"login": "rel"},
                },
            },
            {
                "args": f"api repos/{SLUG}/actions/runs/99/approvals",
                "stdout": [
                    {"state": "approved", "user": {"login": "rel"}},
                    {"state": "rejected", "user": {"login": "x"}},
                    {"state": "approved", "user": None},
                ],
            },
        ]
    )
    assert GhGitHub().workflow_run(repo, "99") == WorkflowRun(
        "abc", "release/1.0.0", ".github/workflows/deploy.yml", SLUG, ("rel",), "rel"
    )
    with pytest.raises(RuntimeError, match="not a workflow run"):
        GhGitHub().workflow_run(repo, "../x")


def test_compare_is_githubs_status(gh: Gh, repo: Path) -> None:
    gh.routes([{"args": f"api repos/{SLUG}/compare/develop...feature/x", "stdout": {"status": "ahead"}}])
    assert GhGitHub().compare(repo, "develop", "feature/x") == "ahead"


def test_init_reads_the_repository_its_protection_and_prod_reviewers(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {
                "args": f"api repos/{SLUG}",
                "stdout": {
                    "owner": {"login": "acme", "type": "Organization"},
                    "private": True,
                    "default_branch": "main",
                },
            },
            {"args": f"api repos/{SLUG}/branches/develop/protection", "stdout": {"url": "x"}},
            {
                "args": f"api repos/{SLUG}/branches/main/protection",
                "stderr": "gh: Branch not protected (HTTP 404)",
                "code": 1,
            },
            {"args": f"api repos/{SLUG}/branches/gone/protection", "stderr": "gh: Not Found (HTTP 404)", "code": 1},
            {
                "args": f"api repos/{SLUG}/branches/free/protection",
                "stderr": "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)",
                "code": 1,
            },
            {"args": f"api repos/{SLUG}/branches/odd/protection", "stderr": "gh: HTTP 500", "code": 1},
            {
                "args": f"api repos/{SLUG}/environments/prod",
                "stdout": {"protection_rules": [{"type": "wait_timer"}, {"type": "required_reviewers"}]},
            },
        ]
    )
    hub = GhGitHub()
    r = hub.repository(repo)
    assert (r.owner, r.owner_type, r.private, r.default_branch) == ("acme", "organization", True, "main")
    assert hub.protected(repo, "develop") is True
    assert hub.protected(repo, "main") is False
    assert hub.protected(repo, "gone") is None
    assert hub.protected(repo, "free") is False
    with pytest.raises(RuntimeError, match="HTTP 500"):
        hub.protected(repo, "odd")
    assert hub.prod_reviewers(repo) is True
    gh.routes(
        [
            {"args": f"api repos/{SLUG}/environments/prod", "stderr": "gh: Not Found (HTTP 404)", "code": 1},
            {"args": f"api repos/{SLUG}", "stdout": {"owner": {"login": "dev", "type": "User"}, "private": False}},
        ]
    )
    assert hub.prod_reviewers(repo) is False
    r = hub.repository(repo)
    assert (r.owner_type, r.private, r.default_branch) == ("user", False, "")


def test_answers_of_the_wrong_shape_raise(gh: Gh, repo: Path) -> None:
    gh.routes([{"args": f"api repos/{SLUG}", "stdout": {"owner": "acme"}}])
    with pytest.raises(RuntimeError, match="unexpected answer"):
        GhGitHub().repository(repo)
    gh.routes([{"args": "api user", "stdout": [1]}])
    with pytest.raises(RuntimeError, match="unexpected answer"):
        GhGitHub().login()


# M04 PR 8b (merge_request): the single read of a PR carries what a merge is decided on, GitHub's own mergeable
# included (the listing never computes it)
@pytest.mark.parametrize(("mergeable", "want"), [(None, None), (False, False), (True, True)])
def test_a_pull_request_read_by_number_carries_its_head_commit_draft_and_mergeable(
    gh: Gh, repo: Path, mergeable: bool | None, want: bool | None
) -> None:
    pr = {
        "number": 7,
        "head": {"ref": "feature/x", "sha": "a" * 40, "repo": {"full_name": SLUG}},
        "base": {"ref": "develop"},
        "state": "open",
        "draft": True,
        "mergeable": mergeable,
        "user": {"login": "dev"},
    }
    gh.routes([{"args": f"api repos/{SLUG}/pulls/7", "stdout": pr}])
    got = GhGitHub().pull_request(repo, "7")
    assert (got.head_sha, got.draft, got.mergeable) == ("a" * 40, True, want)


# M04 PR 8b: the merge binds the head merge_request verified (GitHub refuses it when the head moved), with a merge
# commit or squashed, then deletes the head branch, as upstream's gh pr merge --match-head-commit --delete-branch
@pytest.mark.parametrize(("squash", "method"), [(False, "merge"), (True, "squash")])
def test_merge_binds_the_verified_head_and_deletes_the_branch(gh: Gh, repo: Path, squash: bool, method: str) -> None:
    gh.routes(
        [
            {"args": f"api -X PUT repos/{SLUG}/pulls/7/merge", "stdout": {"sha": "m" * 40, "merged": True}},
            {"args": f"api -X DELETE repos/{SLUG}/git/refs/heads/feature/x", "stdout": ""},
        ]
    )
    assert GhGitHub().merge(repo, 7, head="h" * 40, branch="feature/x", squash=squash) == "m" * 40
    put_call, delete_call = gh.calls()
    assert put_call == [
        "api",
        "-X",
        "PUT",
        f"repos/{SLUG}/pulls/7/merge",
        "-f",
        f"sha={'h' * 40}",
        "-f",
        f"merge_method={method}",
    ]
    assert delete_call == ["api", "-X", "DELETE", f"repos/{SLUG}/git/refs/heads/feature/x"]


def test_a_merge_github_refuses_raises_its_message_and_deletes_nothing(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {
                "args": f"api -X PUT repos/{SLUG}/pulls/7/merge",
                "stderr": "gh: Head branch was modified. Review and try the merge again. (HTTP 409)\n",
                "code": 1,
            }
        ]
    )
    with pytest.raises(RuntimeError, match="Head branch was modified"):
        GhGitHub().merge(repo, 7, head="h" * 40, branch="feature/x", squash=False)
    assert len(gh.calls()) == 1


def test_a_head_branch_already_gone_after_the_merge_still_returns_the_merge_commit(gh: Gh, repo: Path) -> None:
    gh.routes(
        [
            {"args": f"api -X PUT repos/{SLUG}/pulls/7/merge", "stdout": {"sha": "m" * 40, "merged": True}},
            {
                "args": f"api -X DELETE repos/{SLUG}/git/refs/heads/feature/x",
                "stderr": "gh: Reference does not exist (HTTP 422)\n",
                "code": 1,
            },
        ]
    )
    assert GhGitHub().merge(repo, 7, head="h" * 40, branch="feature/x", squash=False) == "m" * 40


# merge.ts `checksOf`: the PR's status check rollup, check runs and commit statuses alike, as GitHub's GraphQL gives it
def test_checks_are_the_pull_requests_status_check_rollup_each_success_pending_or_failed(gh: Gh, repo: Path) -> None:
    def run(name: str, status: str, conclusion: str | None = None) -> dict[str, Any]:
        return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}

    def status(context: str, state: str) -> dict[str, Any]:
        return {"__typename": "StatusContext", "context": context, "state": state}

    rollup = [
        run("ci", "COMPLETED", "SUCCESS"),
        run("lint", "COMPLETED", "NEUTRAL"),
        run("docs", "COMPLETED", "SKIPPED"),
        run("build", "IN_PROGRESS"),
        run("queued", "QUEUED"),
        run("unit", "COMPLETED", "FAILURE"),
        run("e2e", "COMPLETED", "CANCELLED"),
        status("deploy", "SUCCESS"),
        status("scan", "PENDING"),
        status("required", "EXPECTED"),
        status("sonar", "ERROR"),
        status("cover", "FAILURE"),
    ]
    gh.routes([{"args": f"pr view 7 --repo {SLUG} --json statusCheckRollup", "stdout": {"statusCheckRollup": rollup}}])
    assert [(c.name, c.state) for c in GhGitHub().checks(repo, 7)] == [
        ("ci", "success"),
        ("lint", "success"),
        ("docs", "success"),
        ("build", "pending"),
        ("queued", "pending"),
        ("unit", "failed"),
        ("e2e", "failed"),
        ("deploy", "success"),
        ("scan", "pending"),
        ("required", "pending"),
        ("sonar", "failed"),
        ("cover", "failed"),
    ]
    assert gh.calls() == [["pr", "view", "7", "--repo", SLUG, "--json", "statusCheckRollup"]]


def test_a_pull_request_no_check_reported_on_has_no_checks_and_an_unreadable_rollup_raises(gh: Gh, repo: Path) -> None:
    gh.routes([{"args": f"pr view 7 --repo {SLUG}", "stdout": {"statusCheckRollup": []}}])
    assert list(GhGitHub().checks(repo, 7)) == []
    gh.routes([{"args": f"pr view 7 --repo {SLUG}", "stdout": {"statusCheckRollup": None}}])
    assert list(GhGitHub().checks(repo, 7)) == []
    gh.routes([{"args": f"pr view 7 --repo {SLUG}", "stdout": {"statusCheckRollup": [{"name": "ci"}, 3]}}])
    with pytest.raises(RuntimeError, match="unexpected answer from GitHub for PR #7's checks"):
        GhGitHub().checks(repo, 7)
    gh.routes([{"args": f"pr view 7 --repo {SLUG}", "stderr": "HTTP 502\n", "code": 1}])
    with pytest.raises(RuntimeError, match="HTTP 502"):
        GhGitHub().checks(repo, 7)
    assert Check("x", "pending") == Check("x", "pending")


# checks-drift.ts `branchRules` and `workflowsOn` (carried D-54): read-level calls only; a branch GitHub does not have
# has no rules, a plan without rulesets has none that apply, and a page or listing at its cap may go on, so it raises
def test_branch_rules_and_workflows_are_read_level_reads_that_never_guess(gh: Gh, repo: Path) -> None:
    rules = f"api repos/{SLUG}/rules/branches"
    gh.routes(
        [
            {
                "args": f"api repos/{SLUG}/branches/develop",
                "stdout": {
                    "name": "develop",
                    "protected": True,
                    "protection": {
                        "required_status_checks": {"contexts": ["ci"], "checks": [{"context": "e2e"}, {"x": 1}]}
                    },
                },
            },
            {
                "args": f"{rules}/develop?per_page=100",
                "stdout": [
                    {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "ci"}]}},
                    {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "lint"}]}},
                    {"type": "pull_request", "parameters": {"required_approving_review_count": 2}},
                    {"type": "pull_request", "parameters": {"required_approving_review_count": 1}},
                ],
            },
            {"args": f"api repos/{SLUG}/branches/gone", "stderr": "gh: Not Found (HTTP 404)", "code": 1},
            {"args": f"api repos/{SLUG}/branches/free", "stdout": {"name": "free", "protected": False}},
            {
                "args": f"{rules}/free?per_page=100",
                "stderr": "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)",
                "code": 1,
            },
            {"args": f"api repos/{SLUG}/branches/ruled", "stdout": {"name": "ruled"}},
            {"args": f"{rules}/ruled?per_page=100", "stdout": [{"type": "deletion"}]},
            {"args": f"api repos/{SLUG}/branches/many", "stdout": {"name": "many"}},
            {"args": f"{rules}/many?per_page=100", "stdout": [{"type": "deletion"}] * 100},
            {"args": f"api repos/{SLUG}/branches/odd", "stdout": {"name": "odd"}},
            {"args": f"{rules}/odd?per_page=100", "stderr": "gh: Server Error (HTTP 500)", "code": 1},
            {
                "args": f"api repos/{SLUG}/contents/.github/workflows?ref=develop",
                "stdout": [
                    {"name": "ci.yml", "type": "file"},
                    {"name": "e2e.yaml", "type": "file"},
                    {"name": "README.md", "type": "file"},
                    {"name": "old.yml", "type": "dir"},
                ],
            },
            {
                "args": f"api repos/{SLUG}/contents/.github/workflows?ref=none",
                "stderr": "gh: Not Found (HTTP 404)",
                "code": 1,
            },
            {
                "args": f"api repos/{SLUG}/contents/.github/workflows?ref=full",
                "stdout": [{"name": f"w{i}.yml", "type": "file"} for i in range(1000)],
            },
            {
                "args": f"api repos/{SLUG}/contents/.github/workflows?ref=odd",
                "stderr": "gh: Server Error (HTTP 500)",
                "code": 1,
            },
        ]
    )
    hub = GhGitHub()
    assert hub.branch_rules(repo, "develop") == BranchRules(True, True, ("ci", "e2e", "lint"), 2)
    assert hub.branch_rules(repo, "gone") == BranchRules(False, False, (), 0)
    assert hub.branch_rules(repo, "free") == BranchRules(True, False, (), 0)
    assert hub.branch_rules(repo, "ruled") == BranchRules(True, True, (), 0)
    with pytest.raises(RuntimeError, match="100 rules, a full page: the list may go on"):
        hub.branch_rules(repo, "many")
    with pytest.raises(RuntimeError, match="HTTP 500"):
        hub.branch_rules(repo, "odd")
    for bad in ("-x", "a..b", "a//b", "a/", "x.lock", ".x"):
        with pytest.raises(RuntimeError, match="is not a branch name it reads"):
            hub.branch_rules(repo, bad)
        with pytest.raises(RuntimeError, match="is not a branch name it reads"):
            hub.workflows(repo, bad)
    assert list(hub.workflows(repo, "develop")) == ["ci.yml", "e2e.yaml"]
    assert list(hub.workflows(repo, "none")) == []
    with pytest.raises(RuntimeError, match="1000 entries, the listing's cap"):
        hub.workflows(repo, "full")
    with pytest.raises(RuntimeError, match="HTTP 500"):
        hub.workflows(repo, "odd")


# checks-drift.ts `driftItems`' regulated read: classic protection's required approving reviews need admin access, so a
# read that fails raises (the drift notes it); protection without required reviews requires none
def test_classic_approvals_read_the_protection_settings_and_never_guess(gh: Gh, repo: Path) -> None:
    protection = f"api repos/{SLUG}/branches"
    gh.routes(
        [
            {
                "args": f"{protection}/develop/protection",
                "stdout": {"required_pull_request_reviews": {"required_approving_review_count": 2}},
            },
            {"args": f"{protection}/loose/protection", "stdout": {"required_status_checks": {"contexts": []}}},
            {
                "args": f"{protection}/odd/protection",
                "stdout": {"required_pull_request_reviews": {"required_approving_review_count": True}},
            },
            {"args": f"{protection}/main/protection", "stderr": "gh: Not Found (HTTP 404)", "code": 1},
        ]
    )
    hub = GhGitHub()
    assert hub.classic_approvals(repo, "develop") == 2
    assert hub.classic_approvals(repo, "loose") == 0
    assert hub.classic_approvals(repo, "odd") == 0
    with pytest.raises(RuntimeError, match="HTTP 404"):
        hub.classic_approvals(repo, "main")
    with pytest.raises(RuntimeError, match="is not a branch name it reads"):
        hub.classic_approvals(repo, "a..b")
