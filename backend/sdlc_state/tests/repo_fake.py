"""The repository as the person's `gh` reports it to `sdlc init` (D-49, D-50), for the tests: its visibility and owner,
the branch protection of a branch and the prod environment's reviewers. `FakeHub` is that and `FakeGitHub` in one, the
GitHub the `sdlc` command's tests hand it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from github_fake import FakeGitHub
from sdlc_state.init import Repository


@dataclass
class FakeRepo:
    owner: str = "acme"
    owner_type: str = "organization"
    private: bool = True
    default_branch: str = "main"
    # branch → protected (True), not protected (False); a branch not here is not on GitHub (None)
    protection: dict[str, bool] = field(default_factory=dict)
    # branches whose protection cannot be read (an error other than "not protected" or "not found")
    unreadable_protection: set[str] = field(default_factory=set)
    prod_reviewers_set: bool = True
    unreadable_repo: bool = False
    unreadable_prod: bool = False
    # every read, as (what, argument)
    reads: list[tuple[str, str]] = field(default_factory=list)

    def repository(self, root: Path) -> Repository:
        self.reads.append(("repository", ""))
        if self.unreadable_repo:
            raise RuntimeError("HTTP 502: the repository could not be read")
        return Repository(self.owner, self.owner_type, self.private, self.default_branch)  # type: ignore[arg-type]

    def protected(self, root: Path, branch: str) -> bool | None:
        self.reads.append(("protected", branch))
        if branch in self.unreadable_protection:
            raise RuntimeError("HTTP 500: protection could not be read")
        return self.protection.get(branch)

    def prod_reviewers(self, root: Path) -> bool:
        self.reads.append(("prod_reviewers", ""))
        if self.unreadable_prod:
            raise RuntimeError("HTTP 502: the environment could not be read")
        return self.prod_reviewers_set


@dataclass
class FakeHub(FakeGitHub, FakeRepo):
    """GitHub as the `sdlc` command reaches it: the state library's reads and init's."""
