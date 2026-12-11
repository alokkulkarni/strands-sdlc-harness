"""The ``proposer-not-approver`` check (REQ-POL-008, SDD §11.3).

M02 exit: a PR approved only by its proposer is refused.

A configuration PR names its proposer in ``Proposed-by: <login>`` commit trailers (the config App is the PR's author).
Such a PR needs an approving review from someone who is not a proposer. Any other PR's proposer is its author; it
fails only when its approvals are all the author's. No approval at all is left to branch protection (D-37).
Each reviewer's latest decisive review counts: a comment changes nothing, a dismissal removes the approval.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from tools.ci.proposer_not_approver import Review, verdict

CONFIG = ["feat(config): grant jira to critic\n\nProposed-by: alice\nCo-authored-by: alice <a@example.com>"]
PLAIN = ["fix: typo"]


def approve(login: str, order: int = 0) -> Review:
    return Review(login, "APPROVED", order)


def test_a_config_pr_approved_only_by_its_proposer_is_refused() -> None:
    ok, reason = verdict("config-app[bot]", CONFIG, [approve("alice")])
    assert not ok and "alice" in reason


def test_a_config_pr_approved_by_someone_else_passes() -> None:
    assert verdict("config-app[bot]", CONFIG, [approve("alice", 1), approve("bob", 2)])[0]


def test_a_config_pr_with_no_approval_is_refused() -> None:
    # REQ-POL-008: configuration changes only through a reviewed PR.
    assert not verdict("config-app[bot]", CONFIG, [])[0]


def test_a_dismissed_approval_does_not_count() -> None:
    reviews = [approve("bob", 1), Review("bob", "DISMISSED", 2), approve("alice", 3)]
    assert not verdict("config-app[bot]", CONFIG, reviews)[0]


def test_changes_requested_after_an_approval_withdraws_it() -> None:
    reviews = [approve("bob", 1), Review("bob", "CHANGES_REQUESTED", 2)]
    assert not verdict("config-app[bot]", CONFIG, reviews)[0]


def test_a_comment_after_an_approval_keeps_it() -> None:
    reviews = [approve("bob", 1), Review("bob", "COMMENTED", 2)]
    assert verdict("config-app[bot]", CONFIG, reviews)[0]


def test_reviews_are_ordered_by_submission_not_by_list_position() -> None:
    reviews = [Review("bob", "CHANGES_REQUESTED", 2), approve("bob", 1)]
    assert not verdict("config-app[bot]", CONFIG, reviews)[0]


def test_every_proposer_named_in_the_commits_counts() -> None:
    commits = [*CONFIG, "chore(config): adjust\n\nProposed-by: carol"]
    assert not verdict("config-app[bot]", commits, [approve("carol")])[0]
    assert not verdict("config-app[bot]", commits, [approve("alice"), approve("carol")])[0]


def test_trailer_and_login_match_without_regard_to_case() -> None:
    commits = ["x\n\nproposed-by: Alice"]
    assert not verdict("config-app[bot]", commits, [approve("alice")])[0]


def test_a_trailer_quoted_in_the_body_text_does_not_count() -> None:
    # Only a trailer line counts, not the words inside a sentence.
    commits = ["docs: explain the trailer\n\nWrite Proposed-by: alice in the trailer block."]
    assert verdict("someone", commits, [])[0]


def test_a_plain_pr_with_no_approval_is_left_to_branch_protection() -> None:
    assert verdict("alokkulkarni", PLAIN, [])[0]


def test_a_plain_pr_approved_by_another_person_passes() -> None:
    assert verdict("alokkulkarni", PLAIN, [approve("bob")])[0]


def test_a_plain_pr_approved_only_by_its_author_is_refused() -> None:
    assert not verdict("alokkulkarni", PLAIN, [approve("AlokKulkarni")])[0]


# The GitHub side, with a fake API.


def fake_api(author: str, messages: list[str], reviews: Sequence[tuple[int, str | None, str]]):  # type: ignore[no-untyped-def]
    commits: list[dict[str, Any]] = [{"commit": {"message": m}} for m in messages]
    review_items: list[dict[str, Any]] = [
        {"id": i, "user": {"login": u} if u else None, "state": s} for i, u, s in reviews
    ]
    calls: list[str] = []

    def get(path: str):  # type: ignore[no-untyped-def]
        calls.append(path)
        base, _, query = path.partition("?")
        params = dict(p.split("=") for p in query.split("&")) if query else {}
        items: list[dict[str, Any]]
        if base.endswith("/commits"):
            items = commits
        elif base.endswith("/reviews"):
            items = review_items
        else:
            return {"user": {"login": author}}
        page, size = int(params["page"]), int(params["per_page"])
        return items[(page - 1) * size : page * size]

    return get, calls


def test_check_reads_every_page_of_commits_and_reviews() -> None:
    from tools.ci.proposer_not_approver import check

    messages = ["chore: filler"] * 150 + ["feat(config): x\n\nProposed-by: alice"]
    reviews = [(n, "alice", "COMMENTED") for n in range(1, 120)] + [(500, "alice", "APPROVED")]
    get, calls = fake_api("config-app[bot]", messages, reviews)
    ok, reason = check(get, "o/r", 7)
    assert not ok and "alice" in reason  # the trailer on page 2 and the approval on page 2 were both read
    assert "/repos/o/r/pulls/7/commits?per_page=100&page=2" in calls
    assert "/repos/o/r/pulls/7/reviews?per_page=100&page=2" in calls


def test_check_passes_with_another_reviewer_and_skips_deleted_accounts() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api("config-app[bot]", CONFIG, [(1, None, "APPROVED"), (2, "bob", "APPROVED")])
    assert check(get, "o/r", 1)[0]


def test_check_orders_reviews_by_id() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api("config-app[bot]", CONFIG, [(9, "bob", "CHANGES_REQUESTED"), (3, "bob", "APPROVED")])
    assert not check(get, "o/r", 1)[0]
