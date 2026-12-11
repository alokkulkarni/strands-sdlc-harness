"""The required ``proposer-not-approver`` check (REQ-POL-008, SDD §11.3, D-37).

A *strict* PR needs an approving review from someone who is not a proposer. A PR is strict when it changes
``definitions/`` or ``governance/``, names a proposer in a ``Proposed-by: <login>`` commit trailer (the config App's
PRs), or was opened by a bot. A bot-opened PR that names no proposer is refused. Any other PR fails only when every
approval is a proposer's; a PR with no approval is left to branch protection (D-37).

Proposers are the PR's author, its commit authors and every ``Proposed-by`` login; a strict PR with a commit that
GitHub cannot link to an account is refused, since that author cannot be told apart from an approver. Only approvals
of the PR's head commit count, and each reviewer's latest decisive review wins: a comment changes nothing, a dismissal
or a request for changes withdraws an approval. The repository is public, so only people with a role on it (owner,
member, collaborator) approve, and never a bot. A renamed file counts under its old path too. A PR too large for
GitHub to list whole is refused rather than read in part.

Run in CI with GITHUB_TOKEN, GITHUB_REPOSITORY and PR_NUMBER set; exits 1 when the PR is refused.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

TRAILER = re.compile(r"^proposed-by:[ \t]*([^\s<>]+)", re.IGNORECASE | re.MULTILINE)
DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
ROLES = {"OWNER", "MEMBER", "COLLABORATOR"}  # GitHub's author_association values for people with a role here
STRICT_PATHS = ("definitions/", "governance/")
PAGE = 100
MAX_COMMITS = 250  # GitHub lists at most 250 commits of a PR
MAX_FILES = 3000  # … and at most 3000 files


@dataclass(frozen=True)
class Review:
    login: str
    state: str
    order: int  # submission order (GitHub's review id grows with time)
    commit_id: str  # the commit the review was submitted on
    association: str  # the reviewer's author_association with the repository


def named_proposers(commit_messages: Iterable[str]) -> set[str]:
    """Logins named in ``Proposed-by`` trailers: lines of each message's last paragraph."""
    found: set[str] = set()
    for message in commit_messages:
        last = message.strip().split("\n\n")[-1]
        found |= {login.lower() for login in TRAILER.findall(last)}
    return found


def approvers(reviews: Iterable[Review], head: str) -> set[str]:
    latest: dict[str, Review] = {}
    for review in sorted(reviews, key=lambda r: r.order):
        if review.state in DECISIVE:
            latest[review.login.lower()] = review
    return {
        login
        for login, r in latest.items()
        if r.state == "APPROVED" and r.commit_id == head and r.association in ROLES and not login.endswith("[bot]")
    }


def verdict(
    author: str,
    commit_messages: Sequence[str],
    reviews: Sequence[Review],
    *,
    head: str,
    paths: Sequence[str],
    commit_logins: Sequence[str] = (),
    unlinked_commits: bool = False,
) -> tuple[bool, str]:
    named = named_proposers(commit_messages)
    is_bot = author.lower().endswith("[bot]")
    if is_bot and not named:
        return False, "a PR opened by a bot must name its proposer in a Proposed-by trailer"
    proposers = named | {author.lower()} | {login.lower() for login in commit_logins}
    approved = approvers(reviews, head)
    others = approved - proposers
    strict = bool(named) or is_bot or any(path.startswith(STRICT_PATHS) for path in paths)
    if strict:
        if unlinked_commits:
            return False, "a commit's author is not linked to a GitHub account, so its proposers cannot all be named"
        if others:
            return True, f"approved by {', '.join(sorted(others))}, not a proposer"
        return False, "needs an approving review of the head commit from someone other than its proposers " + (
            f"({', '.join(sorted(proposers))})"
        )
    if approved and not others:
        return False, f"the only approvals are by its proposers ({', '.join(sorted(approved))})"
    return True, "no approval by a proposer alone decides this PR"


def fetch_all(get: Callable[[str], Any], path: str) -> list[Any]:
    items: list[Any] = []
    page = 1
    while True:
        batch = get(f"{path}?per_page={PAGE}&page={page}")
        items += batch
        if len(batch) < PAGE:
            return items
        page += 1


def check(get: Callable[[str], Any], repository: str, number: int) -> tuple[bool, str]:
    base = f"/repos/{repository}/pulls/{number}"
    pull = get(base)
    commits = fetch_all(get, f"{base}/commits")
    files = fetch_all(get, f"{base}/files")
    if len(commits) >= MAX_COMMITS or len(files) >= MAX_FILES:
        return False, f"the PR is too large to read whole ({MAX_COMMITS} commits or {MAX_FILES} files at most)"
    reviews = [
        Review(r["user"]["login"], r["state"], r["id"], r.get("commit_id") or "", r.get("author_association") or "")
        for r in fetch_all(get, f"{base}/reviews")
        if r["user"]
    ]
    return verdict(
        pull["user"]["login"],
        [c["commit"]["message"] for c in commits],
        reviews,
        head=pull["head"]["sha"],
        paths=[path for f in files for path in (f["filename"], f.get("previous_filename")) if path],
        commit_logins=[c["author"]["login"] for c in commits if c.get("author")],
        unlinked_commits=any(not c.get("author") for c in commits),
    )


def github(token: str) -> Callable[[str], Any]:  # pragma: no cover - the network edge, exercised in CI
    def get(path: str) -> Any:
        request = urllib.request.Request(
            "https://api.github.com" + path,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed https host
            return json.load(response)

    return get


def main() -> int:  # pragma: no cover - reads the CI environment
    get = github(os.environ["GITHUB_TOKEN"])
    ok, reason = check(get, os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"]))
    print(("pass: " if ok else "refused: ") + reason)
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
