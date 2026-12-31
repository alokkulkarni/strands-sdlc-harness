"""The person's GitHub as `gh` reports it (D-50), for the tests: their login, the repository's pull requests, their
reviews, Actions runs and comparisons, and its merges, made on the fixture's bare origin as GitHub makes them. Shared
by every test that reaches GitHub through `sdlc_state.github.GitHub`."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from scratch import GIT
from sdlc_state.github import BranchRules, Check, PullRequest, Review, WorkflowRun


@dataclass
class FakeGitHub:
    user: str | None = "dev"
    prs: list[PullRequest] = field(default_factory=list)
    unreadable: bool = False
    # pull request number → its reviews, in GitHub's order
    reviews_of: dict[int, list[Review]] = field(default_factory=dict)
    runs: dict[str, WorkflowRun] = field(default_factory=dict)
    # (base, head) → GitHub's status; a pair not here is `diverged`
    compares: dict[tuple[str, str], str] = field(default_factory=dict)
    unreadable_compare: bool = False
    # the bare repository GitHub serves (`github_origin`'s): merges are made there
    origin: Path | None = None
    # what the merge call refuses with, as GitHub's message, when set
    refuse_merge: str | None = None
    merges: list[int] = field(default_factory=list)
    # pull request number → its status check rollup; a PR not here has none reported
    checks_of: dict[int, list[Check]] = field(default_factory=dict)
    # branch → its protection as read-level calls show it; a branch not here is on GitHub, unprotected, no rules
    rules_of: dict[str, BranchRules] = field(default_factory=dict)
    # ref → the names in its .github/workflows directory (every entry, a file of any kind); a ref not here has none
    workflows_of: dict[str, list[str]] = field(default_factory=dict)
    # GitHub's message when branch rules, or the workflows directory, cannot be read
    unreadable_rules: str | None = None
    unreadable_workflows: str | None = None
    # branch → GitHub's message when that branch's rules cannot be read
    unreadable_rules_of: dict[str, str] = field(default_factory=dict)
    # branch → classic protection's required approving reviews (an admin-level read); a branch not here cannot be read
    approvals_of: dict[str, int] = field(default_factory=dict)
    # every protection, workflow and approvals read, as `rules <b>`, `workflows <ref>` or `approvals <b>`
    drift_reads: list[str] = field(default_factory=list)
    # owner/repo the PRs it opens are from (the worker's App, M07); what the open call refuses with, when set
    repo: str = ""
    refuse_open: str | None = None
    # every PR it opened, as (head, base, title, body, draft)
    opened: list[tuple[str, str, str, str, bool]] = field(default_factory=list)

    def login(self) -> str:
        if self.user is None:
            raise RuntimeError("You are not logged into any GitHub hosts")
        return self.user

    def pull_requests(self, root: Path) -> Sequence[PullRequest]:
        if self.unreadable:
            raise RuntimeError("HTTP 502: the listing could not be read")
        return list(self.prs)

    def pull_request(self, root: Path, ref: str) -> PullRequest:
        if self.unreadable:
            raise RuntimeError("HTTP 502: the pull request could not be read")
        found = [p for p in self.prs if str(p.number) == ref.rsplit("/", 1)[-1]]
        if not found:
            raise RuntimeError(f"HTTP 404: no pull request {ref}")
        return found[0]

    def reviews(self, root: Path, number: int) -> Sequence[Review]:
        if self.unreadable:
            raise RuntimeError("HTTP 502: the reviews could not be read")
        return list(self.reviews_of.get(number, []))

    def workflow_run(self, root: Path, run_id: str) -> WorkflowRun:
        if self.unreadable or run_id not in self.runs:
            raise RuntimeError(f"HTTP 404: no run {run_id}")
        return self.runs[run_id]

    def compare(self, root: Path, base: str, head: str) -> str:
        if self.unreadable or self.unreadable_compare:
            raise RuntimeError("HTTP 502: Bad Gateway")
        return self.compares.get((base, head), "diverged")

    def checks(self, root: Path, number: int) -> Sequence[Check]:
        if self.unreadable:
            raise RuntimeError("HTTP 502: the checks could not be read")
        return list(self.checks_of.get(number, []))

    def branch_rules(self, root: Path, branch: str) -> BranchRules:
        self.drift_reads.append(f"rules {branch}")
        if self.unreadable or self.unreadable_rules is not None:
            raise RuntimeError(self.unreadable_rules or "HTTP 502: Bad Gateway")
        if branch in self.unreadable_rules_of:
            raise RuntimeError(self.unreadable_rules_of[branch])
        return self.rules_of.get(branch, BranchRules(True, False, (), 0))

    def classic_approvals(self, root: Path, branch: str) -> int:
        self.drift_reads.append(f"approvals {branch}")
        if self.unreadable or branch not in self.approvals_of:
            raise RuntimeError("HTTP 403: Resource not accessible by integration")
        return self.approvals_of[branch]

    def workflows(self, root: Path, ref: str) -> Sequence[str]:
        self.drift_reads.append(f"workflows {ref}")
        if self.unreadable or self.unreadable_workflows is not None:
            raise RuntimeError(self.unreadable_workflows or "HTTP 502: Bad Gateway")
        return [w for w in self.workflows_of.get(ref, []) if w.endswith((".yml", ".yaml"))]

    def open_pull_request(self, root: Path, *, head: str, base: str, title: str, body: str, draft: bool) -> PullRequest:
        """GitHub's PR create: refused (422) when the head branch is not on the bare origin; else the next number, open,
        from `repo`, at the head branch's tip."""
        if self.unreadable:
            raise RuntimeError("HTTP 502: the pull request could not be created")
        if self.refuse_open is not None:
            raise RuntimeError(self.refuse_open)
        assert self.origin is not None, "FakeGitHub.origin names the bare repository PRs are opened on"
        tip = subprocess.run(
            [GIT, "rev-parse", "--verify", "-q", f"refs/heads/{head}"], cwd=self.origin, capture_output=True, text=True
        )
        if tip.returncode != 0:
            raise RuntimeError(f"Validation Failed (HTTP 422): head {head} is not on {self.repo}")
        number = max((p.number for p in self.prs), default=0) + 1
        pr = PullRequest(
            number,
            head,
            base,
            "open",
            False,
            head_repo=self.repo,
            author="app/squad",
            head_sha=tip.stdout.strip(),
            draft=draft,
        )
        self.prs.append(pr)
        self.opened.append((head, base, title, body, draft))
        return pr

    def merge(self, root: Path, number: int, *, head: str, branch: str, squash: bool) -> str:
        """GitHub's merge on the bare origin: refused when the branch's head is not `head` (409) or does not merge
        cleanly (405); else a merge commit of the base and `head` (or a squash: `head`'s tree on the base alone), the
        base moved to it, the head branch deleted and the PR merged."""
        if self.unreadable:
            raise RuntimeError("HTTP 502: the merge could not be made")
        if self.refuse_merge is not None:
            raise RuntimeError(self.refuse_merge)
        assert self.origin is not None, "FakeGitHub.origin names the bare repository merges are made on"
        pr = next(p for p in self.prs if p.number == number)
        if pr.state != "open":
            raise RuntimeError(f"Pull Request is not mergeable (HTTP 405): #{number} is {pr.state}")
        if _git(self.origin, "rev-parse", f"refs/heads/{branch}") != head:
            raise RuntimeError("Head branch was modified. Review and try the merge again. (HTTP 409)")
        base = _git(self.origin, "rev-parse", f"refs/heads/{pr.base}")
        tree = subprocess.run(
            [GIT, "merge-tree", "--write-tree", base, head], cwd=self.origin, capture_output=True, text=True
        )
        if tree.returncode != 0:
            raise RuntimeError("Merge conflict (HTTP 405)")
        parents = ["-p", base] if squash else ["-p", base, "-p", head]
        message = f"Merge pull request #{number} from {pr.head_repo}/{branch}"
        made = _git(
            self.origin,
            *("-c", "user.name=GitHub", "-c", "user.email=noreply@github.com"),
            "commit-tree",
            tree.stdout.split("\n", 1)[0],
            *parents,
            "-m",
            message,
        )
        _git(self.origin, "update-ref", f"refs/heads/{pr.base}", made, base)
        _git(self.origin, "update-ref", "-d", f"refs/heads/{branch}")
        self.prs[self.prs.index(pr)] = replace(pr, state="merged", merge_commit=made, head_sha=head)
        self.merges.append(number)
        return made


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
