"""The required ``proposer-not-approver`` check (REQ-POL-008, SDD §11.3).

A configuration PR is opened by the config App and names the person who proposed it in ``Proposed-by: <login>``
commit trailers; it passes only with an approving review from someone who is not a proposer. Any other PR's proposer
is its author: it fails only when every approval is the author's, and a PR with no approval is left to branch
protection (D-37). Each reviewer's latest decisive review counts: a comment changes nothing, and a dismissed or
changes-requested review withdraws an approval.

Run in CI with GITHUB_TOKEN, GITHUB_REPOSITORY and PR_NUMBER set; exits 1 when the PR is refused.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

TRAILER = re.compile(r"^proposed-by:\s*(\S+)\s*$", re.IGNORECASE | re.MULTILINE)
DECISIVE = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
PAGE = 100


@dataclass(frozen=True)
class Review:
    login: str
    state: str
    order: int  # submission order (GitHub's review id grows with time)


def proposers(commit_messages: list[str]) -> set[str]:
    """Logins named in ``Proposed-by`` trailers: lines of each message's last paragraph."""
    found: set[str] = set()
    for message in commit_messages:
        last = message.strip().split("\n\n")[-1]
        found |= {login.lower() for login in TRAILER.findall(last)}
    return found


def approvers(reviews: list[Review]) -> set[str]:
    latest: dict[str, str] = {}
    for review in sorted(reviews, key=lambda r: r.order):
        if review.state in DECISIVE:
            latest[review.login.lower()] = review.state
    return {login for login, state in latest.items() if state == "APPROVED"}


def verdict(author: str, commit_messages: list[str], reviews: list[Review]) -> tuple[bool, str]:
    named = proposers(commit_messages)
    approved = approvers(reviews)
    if named:
        others = approved - named
        if others:
            return True, f"approved by {', '.join(sorted(others))}, not a proposer"
        return False, f"needs an approving review from someone other than the proposer ({', '.join(sorted(named))})"
    author = author.lower()
    if approved and approved <= {author}:
        return False, f"the only approval is by the PR's author ({author})"
    return True, "no proposer approval decides this PR"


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
    author = get(base)["user"]["login"]
    messages = [c["commit"]["message"] for c in fetch_all(get, f"{base}/commits")]
    reviews = [Review(r["user"]["login"], r["state"], r["id"]) for r in fetch_all(get, f"{base}/reviews") if r["user"]]
    return verdict(author, messages, reviews)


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
