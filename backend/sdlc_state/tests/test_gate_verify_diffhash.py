"""gate verify: a review is stale after a merge-in that changed its node's paths (carried SDD 12 §5, SDD 02 §5; fix pack
A1, U5; REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/test/gates-diffhash.test.ts` 103 (gate verify's half), 138, 144, 153,
160, 168 and 190. gate verify recomputes a review's `diffHash` from the current fork point and calls the review stale
when a merge-in of the integration branch changed one of the node's inputs or outputs; a review without a hash gets the
same comparison. 200 (under a release the hash is not judged) comes with gate verify under a release (M13).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from gate_hooks import AUTHOR, CATALOGUE, CHG, drafted, record, review
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.gate_verify import gate_verify

SPEC = "docs/specs/CHG-0001"
VERDICT = f"{CHG}/verdicts/N03-spec.critic-verdict.json"
pytestmark = pytest.mark.usefixtures("no_actor")


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def reviewed(tmp_path: Path, **extra: object) -> Path:
    """CHG-0001 with its spec written (N03's outputs: sdd.md, contracts/, adr/) and N03 reviewed, committed."""
    repo = drafted(tmp_path)
    record(repo, "N03-spec", "critic-verdict", review(authors=[{**AUTHOR, "agent": "spec-author"}], **extra))
    commit(repo, "chore(harness): the critic's review of N03")
    return repo


def merge_in(repo: Path, files: dict[str, str]) -> None:
    """A commit on the integration branch (develop), merged into the change's branch: SDD 12 §5's merge-in."""
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    for path, text in files.items():
        put(repo, path, text)
    commit(repo, "feat: another feature merged")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-ff", "--no-edit", "develop")


def verify(repo: Path) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="critic-verdict")


def stale(failures: list[str]) -> list[str]:
    return [f for f in failures if "stale" in f]


# gates-diffhash.test.ts:103 (gate verify's half)
def test_the_recorded_hash_is_current(tmp_path: Path) -> None:
    assert stale(verify(reviewed(tmp_path, diffHash="0" * 64))) == []


# gates-diffhash.test.ts:138
def test_an_unrelated_merge_in_leaves_the_review_standing(tmp_path: Path) -> None:
    repo = reviewed(tmp_path)
    merge_in(repo, {"src/other/Thing.java": "class Thing {}\n"})
    assert stale(verify(repo)) == []


# gates-diffhash.test.ts:144
def test_a_merge_in_that_changes_one_of_the_nodes_outputs_makes_its_review_stale_naming_the_path(
    tmp_path: Path,
) -> None:
    repo = reviewed(tmp_path)
    merge_in(repo, {f"{SPEC}/contracts/events.yaml": "asyncapi: 3.0.0\n"})
    assert stale(verify(repo)) == [
        f"N03-spec.critic-verdict is stale: the integration branch changed {SPEC}/contracts/events.yaml since the "
        "review (a merge-in): record the review again"
    ]


# gates-diffhash.test.ts:153
def test_a_merge_in_that_changes_one_of_the_nodes_inputs_makes_its_review_stale_too(tmp_path: Path) -> None:
    repo = reviewed(tmp_path)
    # N03's inputs are N02's outputs: the requirements, added on develop as the change has them (the fork point moves)
    merge_in(repo, {f"{SPEC}/requirements.md": read(repo, f"{SPEC}/requirements.md")})
    assert [f for f in stale(verify(repo)) if f.startswith("N03-spec.critic-verdict is stale")], verify(repo)


# gates-diffhash.test.ts:160
def test_the_features_own_later_commit_to_the_nodes_paths_is_not_a_merge_in(tmp_path: Path) -> None:
    repo = reviewed(tmp_path)
    put(repo, f"{SPEC}/adr/0001-x.md", "# ADR\n")
    commit(repo, "docs: a later commit")
    assert stale(verify(repo)) == []


# gates-diffhash.test.ts:168
def test_a_hash_edited_by_hand_is_flagged_and_a_review_without_one_gets_the_same_comparison(tmp_path: Path) -> None:
    repo = reviewed(tmp_path)
    v = json.loads(read(repo, VERDICT))
    put(repo, VERDICT, json.dumps({**v, "diffHash": "a" * 64}))
    commit(repo, "chore: edited")
    assert stale(verify(repo)) == [
        "N03-spec.critic-verdict is stale: its diffHash does not match the reviewed diff: record the review again"
    ]
    put(repo, VERDICT, json.dumps({k: x for k, x in v.items() if k != "diffHash"}))
    commit(repo, "chore: a review from before diffHash")
    assert stale(verify(repo)) == []
    merge_in(repo, {f"{SPEC}/adr/0002-y.md": "# ADR from develop\n"})
    assert stale(verify(repo)) == [
        f"N03-spec.critic-verdict is stale: the integration branch changed {SPEC}/adr/0002-y.md since the review (a "
        "merge-in): record the review again"
    ]


# gates-diffhash.test.ts:190
def test_fails_closed_when_the_base_branch_cannot_be_read(tmp_path: Path) -> None:
    repo = reviewed(tmp_path)
    git(repo, "branch", "-q", "-D", "develop")
    assert (
        "N03-spec.critic-verdict: cannot recompute its diff hash: the base branch develop is not here; fetch it"
    ) in verify(repo)
