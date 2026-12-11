"""The ``proposer-not-approver`` check (REQ-POL-008, SDD §11.3, D-37).

M02 exit: a PR approved only by its proposer is refused. A *strict* PR (it changes ``definitions/`` or
``governance/``, names a proposer in a ``Proposed-by`` trailer, or was opened by a bot such as the config App) needs an
approving review from someone who is not a proposer. Any other PR fails only when all its approvals are a proposer's;
no approval at all is left to branch protection (D-37). Proposers are the PR's author, its commit authors and every
``Proposed-by`` login. Only approvals of the head commit count, each reviewer's latest decisive review wins, and only
people with a role on the repository (owner, member, collaborator) approve: the repository is public. A renamed file
counts under its old path too, and a strict PR with a commit GitHub cannot link to an account is refused.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from tools.ci.proposer_not_approver import Review, verdict

HEAD = "head-sha"
APP = "config-app[bot]"
CONFIG = ["feat(config): grant jira to critic\n\nProposed-by: alice\nCo-authored-by: alice <a@example.com>"]
PLAIN = ["fix: typo"]


def approve(login: str, order: int = 0, commit: str = HEAD, association: str = "COLLABORATOR") -> Review:
    return Review(login, "APPROVED", order, commit, association)


def decide(
    author: str,
    messages: list[str],
    reviews: list[Review],
    paths: Sequence[str] = ("docs/x.md",),
    commit_logins: Sequence[str] = (),
    unlinked_commits: bool = False,
) -> tuple[bool, str]:
    return verdict(
        author,
        messages,
        reviews,
        head=HEAD,
        paths=paths,
        commit_logins=commit_logins,
        unlinked_commits=unlinked_commits,
    )


# Configuration PRs (a Proposed-by trailer).


def test_a_config_pr_approved_only_by_its_proposer_is_refused() -> None:
    ok, reason = decide(APP, CONFIG, [approve("alice")])
    assert not ok and "alice" in reason


def test_a_config_pr_approved_by_someone_else_passes() -> None:
    assert decide(APP, CONFIG, [approve("alice", 1), approve("bob", 2)])[0]


def test_a_config_pr_with_no_approval_is_refused() -> None:
    assert not decide(APP, CONFIG, [])[0]


def test_a_bot_opened_pr_that_names_no_proposer_is_refused() -> None:
    ok, reason = decide(APP, PLAIN, [approve("bob")])
    assert not ok and "Proposed-by" in reason


def test_a_trailer_with_an_email_names_the_login() -> None:
    commits = ["x\n\nProposed-by: alice <alice@example.com>"]
    assert not decide(APP, commits, [approve("alice")])[0]


def test_every_proposer_named_in_the_commits_counts() -> None:
    commits = [*CONFIG, "chore(config): adjust\n\nProposed-by: carol"]
    assert not decide(APP, commits, [approve("carol")])[0]
    assert not decide(APP, commits, [approve("alice"), approve("carol")])[0]


def test_trailer_and_login_match_without_regard_to_case() -> None:
    assert not decide(APP, ["x\n\nproposed-by: Alice"], [approve("alice")])[0]


def test_a_trailer_quoted_in_the_body_text_does_not_count() -> None:
    commits = ["docs: explain the trailer\n\nWrite Proposed-by: alice in the trailer block."]
    assert decide("someone", commits, [])[0]


# Reviews: the latest decisive review of the head commit counts.


def test_an_approval_of_an_older_commit_does_not_count() -> None:
    assert not decide(APP, CONFIG, [approve("bob", 1, commit="older-sha")])[0]


def test_a_dismissed_approval_does_not_count() -> None:
    reviews = [approve("bob", 1), Review("bob", "DISMISSED", 2, HEAD, "COLLABORATOR"), approve("alice", 3)]
    assert not decide(APP, CONFIG, reviews)[0]


def test_changes_requested_after_an_approval_withdraws_it() -> None:
    assert not decide(APP, CONFIG, [approve("bob", 1), Review("bob", "CHANGES_REQUESTED", 2, HEAD, "COLLABORATOR")])[0]


def test_a_comment_after_an_approval_keeps_it() -> None:
    assert decide(APP, CONFIG, [approve("bob", 1), Review("bob", "COMMENTED", 2, HEAD, "COLLABORATOR")])[0]


def test_reviews_are_ordered_by_submission_not_by_list_position() -> None:
    assert not decide(APP, CONFIG, [Review("bob", "CHANGES_REQUESTED", 2, HEAD, "COLLABORATOR"), approve("bob", 1)])[0]


# PRs that change definitions/ or governance/ (REQ-POL-008, strict by D-37).


def test_a_definitions_change_with_no_approval_is_refused() -> None:
    assert not decide("alokkulkarni", PLAIN, [], paths=["definitions/agents/critic.md"])[0]


def test_a_governance_change_approved_by_someone_else_passes() -> None:
    assert decide("alokkulkarni", PLAIN, [approve("bob")], paths=["governance/models.yaml", "docs/x.md"])[0]


def test_a_commit_author_is_a_proposer() -> None:
    reviews = [approve("carol")]
    assert not decide("alokkulkarni", PLAIN, reviews, paths=["definitions/x.md"], commit_logins=["Carol"])[0]


def test_an_approval_by_someone_without_a_role_on_the_repository_does_not_count() -> None:
    # The repository is public: any account can submit an approving review.
    for association in ("CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "NONE", "MANNEQUIN"):
        assert not decide(APP, CONFIG, [approve("mallory", association=association)])[0], association


def test_owners_members_and_collaborators_approve() -> None:
    for association in ("OWNER", "MEMBER", "COLLABORATOR"):
        assert decide(APP, CONFIG, [approve("bob", association=association)])[0], association


def test_an_approval_by_a_bot_does_not_count() -> None:
    assert not decide(APP, CONFIG, [approve("helper[bot]")])[0]


def test_a_strict_pr_with_a_commit_linked_to_no_account_is_refused() -> None:
    ok, reason = decide("alokkulkarni", PLAIN, [approve("bob")], paths=["definitions/x.md"], unlinked_commits=True)
    assert not ok and "account" in reason


def test_a_plain_pr_with_a_commit_linked_to_no_account_is_left_to_branch_protection() -> None:
    assert decide("alokkulkarni", PLAIN, [], unlinked_commits=True)[0]


def test_a_path_that_only_starts_like_definitions_is_not_strict() -> None:
    assert decide("alokkulkarni", PLAIN, [], paths=["definitions-old/x.md", "docs/governance/x.md"])[0]


# Other PRs (D-37: no approval required while there is one maintainer).


def test_a_plain_pr_with_no_approval_is_left_to_branch_protection() -> None:
    assert decide("alokkulkarni", PLAIN, [])[0]


def test_a_plain_pr_approved_by_another_person_passes() -> None:
    assert decide("alokkulkarni", PLAIN, [approve("bob")])[0]


def test_a_plain_pr_approved_only_by_its_author_is_refused() -> None:
    assert not decide("alokkulkarni", PLAIN, [approve("AlokKulkarni")])[0]


# The GitHub side, with a fake API.


def fake_api(  # type: ignore[no-untyped-def]
    author: str,
    messages: list[str],
    reviews: Sequence[tuple[int, str | None, str, str]],
    files: Sequence[str | dict[str, str]] = ("docs/x.md",),
    unlinked: bool = False,
):
    commits: list[dict[str, Any]] = [{"commit": {"message": m}, "author": {"login": "dev"}} for m in messages]
    if unlinked:
        commits.append({"commit": {"message": "fix: x"}, "author": None})
    review_items: list[dict[str, Any]] = [
        {
            "id": i,
            "user": {"login": u} if u else None,
            "state": s,
            "commit_id": c,
            "author_association": "NONE" if u == "mallory" else "COLLABORATOR",
        }
        for i, u, s, c in reviews
    ]
    file_items: list[dict[str, Any]] = [f if isinstance(f, dict) else {"filename": f} for f in files]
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
        elif base.endswith("/files"):
            items = file_items
        else:
            return {"user": {"login": author}, "head": {"sha": HEAD}}
        page, size = int(params["page"]), int(params["per_page"])
        return items[(page - 1) * size : page * size]

    return get, calls


def test_check_reads_every_page_of_commits_files_and_reviews() -> None:
    from tools.ci.proposer_not_approver import check

    messages = ["chore: filler"] * 150 + ["feat(config): x\n\nProposed-by: alice"]
    reviews = [(n, "alice", "COMMENTED", HEAD) for n in range(1, 120)] + [(500, "alice", "APPROVED", HEAD)]
    get, calls = fake_api(APP, messages, reviews, files=[f"docs/{n}.md" for n in range(120)])
    ok, reason = check(get, "o/r", 7)
    assert not ok and "alice" in reason
    for kind in ("commits", "reviews", "files"):
        assert f"/repos/o/r/pulls/7/{kind}?per_page=100&page=2" in calls


def test_check_finds_a_definitions_file_on_a_later_page() -> None:
    from tools.ci.proposer_not_approver import check

    files = [f"docs/{n}.md" for n in range(100)] + ["definitions/agents/critic.md"]
    get, _ = fake_api("alokkulkarni", PLAIN, [], files=files)
    assert not check(get, "o/r", 1)[0]


def test_check_passes_with_another_reviewer_of_the_head_and_skips_deleted_accounts() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api(APP, CONFIG, [(1, None, "APPROVED", HEAD), (2, "bob", "APPROVED", HEAD)])
    assert check(get, "o/r", 1)[0]


def test_check_ignores_an_approval_of_an_older_head() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api(APP, CONFIG, [(2, "bob", "APPROVED", "older")])
    assert not check(get, "o/r", 1)[0]


def test_check_counts_commit_authors_as_proposers() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api("alokkulkarni", PLAIN, [(2, "dev", "APPROVED", HEAD)], files=["governance/models.yaml"])
    assert not check(get, "o/r", 1)[0]


def test_check_orders_reviews_by_id() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api(APP, CONFIG, [(9, "bob", "CHANGES_REQUESTED", HEAD), (3, "bob", "APPROVED", HEAD)])
    assert not check(get, "o/r", 1)[0]


def test_check_refuses_a_pr_too_large_to_read_whole() -> None:
    # GitHub lists at most 250 commits (and 3000 files) of a PR; past that the check cannot see every proposer.
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api("alokkulkarni", ["chore: x"] * 250, [(1, "bob", "APPROVED", HEAD)])
    ok, reason = check(get, "o/r", 1)
    assert not ok and "250" in reason


def test_check_reads_a_renamed_file_under_its_old_path() -> None:
    from tools.ci.proposer_not_approver import check

    renamed = {"filename": "docs/models.yaml", "previous_filename": "governance/models.yaml", "status": "renamed"}
    get, _ = fake_api("alokkulkarni", PLAIN, [], files=[renamed])
    assert not check(get, "o/r", 1)[0]


def test_check_refuses_a_strict_pr_with_a_commit_linked_to_no_account() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api(APP, CONFIG, [(2, "bob", "APPROVED", HEAD)], unlinked=True)
    ok, reason = check(get, "o/r", 1)
    assert not ok and "account" in reason


def test_check_reads_the_reviewer_association() -> None:
    from tools.ci.proposer_not_approver import check

    get, _ = fake_api(APP, CONFIG, [(2, "mallory", "APPROVED", HEAD)])
    assert not check(get, "o/r", 1)[0]
