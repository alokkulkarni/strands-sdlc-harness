"""The person's GitHub as `gh` reports it (D-50), for the tests: their login, the repository's pull requests, their
reviews, Actions runs and comparisons. Shared by every test that reaches GitHub through `sdlc_state.github.GitHub`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sdlc_state.github import PullRequest, Review, WorkflowRun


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
