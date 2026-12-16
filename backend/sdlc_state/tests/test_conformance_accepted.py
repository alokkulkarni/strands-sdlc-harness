"""The `conformance-accepted` gate in gate verify (REQ-GOV-009; carried SDD 02 §13, DEV-268, D-35).

Ported from sdlc-harness `21adf8c` `packages/cli/test/conformance.test.ts` 383, 392, 417, 517, 535, 557, 633, 646, 659,
744, 770, 1641 and the `conformance-accepted` halves of 323, 569, 1098 and 1804, at the library level: upstream's `gh
pr view <branch>` is the change's open pull request on `FakeGitHub` (D-50), found by its head branch, or the one `pr`
names. Not carried: 464 (the lite PR author's "Approved" Comment review; ADR-0004 withdraws it, so only an APPROVED
review counts) and 569's `harness merge` half (the `sdlc` command, PR 8). Upstream's hints "harness plan reopen" and
"(harness conformance build)" are `sdlc plan reopen` (a D-51 command) and dropped (the validator's typed tool, M06).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import git, put, read
from sdlc_core.load import parse_yaml
from sdlc_state.conformance import register_hash
from sdlc_state.gate_verify import gate_verify
from sdlc_state.github import PullRequest, Review
from test_conformance import (
    ALL_MET,
    CHANGE_ROW,
    CHG,
    DEFERRED,
    INSPECTED,
    PARTIAL_ROWS,
    PLAN,
    VAL,
    build,
    commit,
    readied,
)
from test_plan_claim import CATALOGUE, plan

REGISTER = f"{CHG}/conformance.json"
pytestmark = pytest.mark.usefixtures("person_env", "no_actor")


@pytest.fixture
def person_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """`test_conformance.person_env`: no agent run, CI or Claude Code session in the environment."""
    for k in ("HARNESS_RUN_AGENT", "CI", "GITHUB_ACTIONS", "CLAUDECODE", "HARNESS_SQUAD_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def ready(tmp_path: Path) -> Callable[..., Path]:
    return readied(tmp_path)


V2 = [*PARTIAL_ROWS[:3], DEFERRED("REQ-STM-002"), {**DEFERRED("REQ-STM-002/AC-1"), "divergence": "Dropped CSV."}]


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def github(
    repo: Path, *reviews: tuple[str, str] | tuple[str, str, str] | tuple[str, str, str, str], author: str = "dev"
) -> FakeGitHub:
    """The change's open PR #7 and its reviews, each (login, commit[, state[, body]]), in GitHub's order."""
    pr = PullRequest(7, git(repo, "branch", "--show-current"), plan(repo)["baseBranch"], "open", False, "", author)
    listed = [
        Review(
            i + 1,
            r[0],
            r[2] if len(r) > 2 else "APPROVED",
            r[1],
            f"2026-12-0{1 + i % 9}T00:00:00Z",
            f"https://github.com/o/r/pull/7#pullrequestreview-{i + 1}",
            r[3] if len(r) > 3 else "",
        )
        for i, r in enumerate(reviews)
    ]
    return FakeGitHub(prs=[pr], reviews_of={7: listed})


def accepted(repo: Path, gh: FakeGitHub, **options: Any) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=gh, gate="conformance-accepted", **options)


def needs_po(failures: list[str]) -> bool:
    return any("needs an approving review by a product owner (@po)" in f for f in failures)


ASKED = FakeGitHub(unreadable=True)  # any call to it fails: a check that asks GitHub reports it


# conformance.test.ts 323 (the conformance-accepted half)
def test_a_plan_without_a_validator_node_has_no_register_to_accept(ready: Callable[..., Path]) -> None:
    assert accepted(ready(validator=False), ASKED) == []


# conformance.test.ts 383
def test_passes_without_reviews_when_every_row_is_met_and_never_asks_github(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, ALL_MET)
    commit(repo, "docs: register")
    assert accepted(repo, ASKED) == []


# conformance.test.ts 392
def test_lite_a_non_met_row_needs_a_product_owners_approving_review_of_the_current_register(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    first = head(repo)
    found = accepted(repo, github(repo))
    assert any(
        f.startswith("conformance-accepted: PR #7 needs an approving review by a product owner (@po)") for f in found
    ), found
    assert accepted(repo, github(repo, ("po", first))) == []
    build(repo, V2)
    commit(repo, "docs: register v2")
    assert needs_po(accepted(repo, github(repo, ("po", first))))


# conformance.test.ts 417 (carried DEV-268: an acceptance binds to the register's content)
def test_an_approval_holds_across_a_rebuild_with_the_same_rows_changed_rows_need_a_new_one(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    first = head(repo)
    before = read(repo, REGISTER)
    time.sleep(0.005)
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register rebuilt, same rows")
    after = read(repo, REGISTER)
    assert after != before
    assert register_hash(after) == register_hash(before)
    assert accepted(repo, github(repo, ("po", first))) == []
    # an acceptance of the register written with other spacing and key order is judged by the same content
    reordered = json.loads(before)
    put(repo, REGISTER, json.dumps({"rows": reordered["rows"], **reordered}, indent=4))
    commit(repo, "chore: the register as an older harness wrote it (fixture)")
    older = head(repo)
    put(repo, REGISTER, after)
    commit(repo, "docs: register back as built")
    assert accepted(repo, github(repo, ("po", older))) == []
    # a review of a commit whose register is not JSON accepts nothing
    put(repo, REGISTER, "not json\n")
    commit(repo, "chore: a broken register (fixture)")
    broken = head(repo)
    put(repo, REGISTER, after)
    commit(repo, "docs: register back as built, again")
    assert needs_po(accepted(repo, github(repo, ("po", broken))))
    # other rows: the approval of the earlier register does not carry over, and the failure names the new hash
    build(repo, V2)
    commit(repo, "docs: register v2")
    failures = accepted(repo, github(repo, ("po", first)))
    assert needs_po(failures)
    v2 = register_hash(read(repo, REGISTER))
    assert v2 is not None
    assert f"of the current register (content sha256 {v2[:12]})" in "\n".join(failures)


# conformance.test.ts 517 (a Comment review never accepts, whatever its text: ADR-0004)
def test_regulated_the_pr_authors_approved_comment_review_never_accepts(ready: Callable[..., Path]) -> None:
    repo = ready(profile="regulated")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    gh = github(
        repo, ("po", head(repo), "COMMENTED", "Approved"), ("tl", head(repo), "COMMENTED", "Approved"), author="po"
    )
    found = accepted(repo, gh)
    assert any("needs approving reviews by a product owner and a tech lead" in f for f in found), found


# conformance.test.ts 535
def test_regulated_a_product_owner_and_a_tech_lead_two_people_neither_the_requester(ready: Callable[..., Path]) -> None:
    repo = ready(profile="regulated")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    at = head(repo)
    for reviews in ([("po", at)], [("tl", at)], [("dev", at), ("tl", at)]):
        found = accepted(repo, github(repo, *reviews))
        assert any(
            "needs approving reviews by a product owner and a tech lead, two people, neither the requester @dev" in f
            for f in found
        ), (reviews, found)
    assert accepted(repo, github(repo, ("po", at), ("TL", at))) == []


# conformance.test.ts 557 and 1641
def test_the_gate_fails_when_the_validator_node_is_complete_without_a_register_and_names_the_step(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    p = plan(repo)
    p["nodes"][-1]["status"] = "complete"
    put(repo, PLAN, json.dumps(p, indent=2))
    commit(repo, "chore: validator done")
    assert accepted(repo, ASKED) == [
        f"conformance-accepted: no conformance register: {VAL} is complete, so a person runs sdlc plan reopen {VAL} "
        '--reason "…", then the validator builds the register on it'
    ]


# conformance.test.ts 569 (gate verify's half): a PR it cannot read is reported
def test_reports_a_change_pr_it_cannot_read(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    branch = git(repo, "branch", "--show-current")
    assert accepted(repo, FakeGitHub()) == [
        f"conformance-accepted: cannot read the change PR: no open pull request has head {branch}"
    ]
    assert accepted(repo, FakeGitHub(unreadable=True)) == [
        "conformance-accepted: cannot read the change PR: HTTP 502: the listing could not be read"
    ]
    # `pr` names the PR; one that cannot be read is reported the same way
    assert accepted(repo, FakeGitHub(), pr=8) == [
        "conformance-accepted: cannot read the change PR: HTTP 404: no pull request 8"
    ]
    assert accepted(repo, github(repo, ("po", head(repo))), pr=7) == []


# not upstream's (CLAUDE.md rule 21): two open PRs from the change's branch are not guessed between
def test_two_open_prs_from_the_change_branch_are_reported(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    gh = github(repo, ("po", head(repo)))
    gh.prs.append(PullRequest(8, gh.prs[0].head, gh.prs[0].base, "open", False, "", "dev"))
    assert accepted(repo, gh) == [
        f"conformance-accepted: cannot read the change PR: 2 open pull requests have head {gh.prs[0].head}: name it "
        "(pr)"
    ]


# not upstream's: a PR into another base than the change's is not the change PR (upstream's baseRefName check)
def test_a_pr_into_another_base_is_refused(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    gh = github(repo, ("po", head(repo)))
    gh.prs[0] = PullRequest(7, gh.prs[0].head, "main", "open", False, "", "dev")
    assert accepted(repo, gh, pr=7) == [
        f"conformance-accepted: the PR targets main, but CHG-0001's base is {plan(repo)['baseBranch']}"
    ]


# conformance.test.ts 633
def test_regulated_the_requesters_approval_never_counts_even_as_product_owner(ready: Callable[..., Path]) -> None:
    repo = ready(profile="regulated", requester="@po")
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    found = accepted(repo, github(repo, ("po", head(repo)), ("tl", head(repo))))
    assert any("neither the requester @po" in f for f in found), found


# conformance.test.ts 646
def test_a_later_request_for_changes_overrides_an_approval_a_review_not_in_the_checkout_is_explained(
    ready: Callable[..., Path],
) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    at = head(repo)
    assert needs_po(accepted(repo, github(repo, ("po", at), ("po", at, "CHANGES_REQUESTED"))))
    found = accepted(repo, github(repo, ("po", "f" * 40)))
    assert any(
        "@po's review is on ffffffffffff, which is not in this checkout (fetch the PR's commits)" in f for f in found
    ), found


# conformance.test.ts 659 (smoke defect 11)
def test_only_reviews_of_todays_register_count_whatever_order_github_lists_them_in(ready: Callable[..., Path]) -> None:
    repo = ready()
    before = head(repo)
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    at = head(repo)
    assert accepted(repo, github(repo, ("po", at), ("po", before))) == []
    # a request for changes of today's register still wins, listed before or after the approval
    assert accepted(repo, github(repo, ("po", at, "CHANGES_REQUESTED"), ("po", at))) == []
    assert needs_po(accepted(repo, github(repo, ("po", at), ("po", at, "CHANGES_REQUESTED"))))
    # a request for changes of an earlier register does not block an approval of today's
    build(repo, V2)
    commit(repo, "docs: register v2")
    v2 = head(repo)
    assert accepted(repo, github(repo, ("po", v2), ("po", at, "CHANGES_REQUESTED"))) == []
    # a review of a commit that is here but has no register is not "not in this checkout"
    failures = accepted(repo, github(repo, ("po", before)))
    assert "not in this checkout" not in "\n".join(failures)
    assert needs_po(failures)


# conformance.test.ts 744
def test_acceptance_compares_the_committed_register_an_uncommitted_edit_fails(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    at = head(repo)
    build(repo, [*PARTIAL_ROWS[:4], {**DEFERRED("REQ-STM-002/AC-1"), "divergence": "Later."}])
    found = accepted(repo, github(repo, ("po", at)))
    assert (
        f"conformance-accepted: {REGISTER} has uncommitted changes: commit the register before it is reviewed" in found
    )


# conformance.test.ts 770 (carried D-35: product owners from the base branch)
def test_a_product_owner_added_on_the_change_branch_does_not_accept_the_register(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    squad = ".harness/squads/default.yaml"
    data = parse_yaml(read(repo, squad))
    data["gateOwners"]["productOwners"] = [*data["gateOwners"]["productOwners"], "@mallory"]
    put(repo, squad, json.dumps(data))
    commit(repo, "chore: @mallory approves (on this branch only)")
    assert needs_po(accepted(repo, github(repo, ("mallory", head(repo)))))


# conformance.test.ts 1098 (the conformance-accepted half)
def test_inspected_rows_need_the_product_owners_acceptance(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, [*PARTIAL_ROWS[:3], INSPECTED("REQ-STM-002"), INSPECTED("REQ-STM-002/AC-1")])
    commit(repo, "docs: register")
    assert needs_po(accepted(repo, github(repo)))


# conformance.test.ts 1804 (the acceptance half)
def test_change_rows_are_accepted_like_any_divergence(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, [*ALL_MET, CHANGE_ROW("jdk-23-release-21"), CHANGE_ROW("firefox-macos-27", projects=["firefox"])])
    commit(repo, "docs: register")
    found = accepted(repo, github(repo))
    assert any(f.startswith("conformance-accepted: ") and "product owner" in f for f in found), found


class _NoReviews(FakeGitHub):
    def reviews(self, root: Path, number: int) -> list[Review]:
        raise RuntimeError("HTTP 502: the reviews could not be read")


# conformance.test.ts 569 (upstream reads the PR and its reviews in one call): reviews it cannot read are reported alike
def test_reports_the_change_prs_reviews_it_cannot_read(ready: Callable[..., Path]) -> None:
    repo = ready()
    build(repo, PARTIAL_ROWS)
    commit(repo, "docs: register")
    assert accepted(repo, _NoReviews(prs=github(repo).prs)) == [
        "conformance-accepted: cannot read the change PR: HTTP 502: the reviews could not be read"
    ]


# not upstream's: a register any JSON parser reads has a content hash, a lone surrogate in a string included
def test_register_hash_is_none_only_for_a_file_that_is_not_a_json_object() -> None:
    assert register_hash('{"a": "\\ud800"}') is not None
    assert register_hash('{"a": 1, "generatedAt": "x"}') == register_hash('{"generatedAt": "y", "a": 1}')
    assert register_hash("[1]") is None
    assert register_hash(b"\xff") is None
