"""The freeze, and the re-freeze of a spec no draft changes (REQ-ORC-002, REQ-GOV-006; carried SDD 02 §7, §13; D-45).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`freeze`, `walk`, `isSpecFile`, `covers`,
`freezeRecord`), `gate-binding.ts` (`bindingProblems`, the two-level rules), `solution-arch.ts`
(`freezeArchitectureProblems`, `architectureCovered`) and `workspace.ts` (`dependsOnOf`). The cases:

- `gates.test.ts` 434, 442, 535, 1338, 1452, 1475 (its GitHub half) and 1393 (the binding rule's half);
- `gates-review.test.ts` 254, 260, 269, 280, 477;
- `gates-rereview.test.ts` 166, 184, 224 and 280;
- `gates-edges.test.ts` 112;
- `solution-arch.test.ts` 313, 323 and 346 (the freeze halves; the verify halves: `test_gate_verify_solution_arch.py`);
- `chain.test.ts` 454, 520, 617 (the halves read in this repository: a malformed `dependsOn` and invalid frontmatter)
  and 560 (the freeze half, without the provider repository);
- `regulated.test.ts` 215 and 285 (the freeze halves; GitHub is `FakeGitHub`, D-50; 215's verify half is
  `test_gate_approvals.py`'s).

Upstream's cases that a draft applies are in `test_refreeze_draft.py`; the freeze that reopens phase 3+ nodes is
`test_readiness.py`'s. Halves left out, and where they go:

- the `gate verify` halves: `test_gate_verify.py` (gates 478, 498, gates-review 379, gates-edges 290 are gate verify's
  alone) and `test_refreeze_draft.py`; solution-arch's, with solution-arch 377 and 395, are M04 PR 5a's;
- `dependsOn` resolved on a provider repository (chain 418, 434, 473, 501, 538, 639, 656, 671 and the provider halves
  of 454, 520, 617): multi-repository changes, M16. A spec whose `dependsOn` names another repository's file is refused
  until then;

Messages drop upstream's hints to `harness gate record` and `harness freeze` (D-51 gives them no `sdlc` command).
Beyond upstream: the walk of the spec folder refuses a symbolic link (upstream followed it), and the record and its
archive are never written through a linked folder (CLAUDE.md rules 19, 21). `plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import github_origin
from github_fake import FakeGitHub
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_core.schemas import validate_schema
from sdlc_state.errors import RefusedError
from sdlc_state.freeze import freeze
from sdlc_state.gate_binding import approval_key
from sdlc_state.github import PullRequest, Review
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from test_plan_claim import CATALOGUE, edit, plan
from test_plan_complete import put_verdict

CHG = ".harness/changes/CHG-0001"
SPEC = "docs/specs/CHG-0001"
RECORD = f"{CHG}/spec-freeze.json"
REF = "https://github.com/o/r/pull/1#pullrequestreview-1"
SQS = "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X"
pytestmark = pytest.mark.usefixtures("no_actor")


def sha(repo: Path, path: str) -> str:
    return hashlib.sha256((repo / path).read_bytes()).hexdigest()


def head(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def review(repo: Path, node_id: str, agent: str, run: str = "c1", commit_: str | None = None) -> None:
    """The critic's passing review of `node_id`, whose author is `agent`, at HEAD (or `commit_`)."""
    put_verdict(
        repo,
        node_id,
        "critic-verdict",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {"squadSessionId": SQS, "changeId": "CHG-0001", "agent": "critic", "agentRunId": run},
        },
        authors=[{"squadSessionId": SQS, "changeId": "CHG-0001", "agent": agent, "agentRunId": f"{agent}-1"}],
        reviewedCommit=commit_ or head(repo),
    )


def approve(repo: Path, ref: str = REF, commit_: str | None = None, who: str = "@po", **extra: Any) -> None:
    """A listed approver's approval of HEAD (or `commit_`) on the freeze node, as gate record writes it."""
    put_verdict(
        repo,
        "N04-spec-freeze",
        "spec-freeze-approval",
        reviewer={"kind": "human", "id": who, "reference": ref},
        reviewedCommit=commit_ or head(repo),
        **extra,
    )


def through_spec(repo: Path) -> None:
    """Phases 0-2 complete, the solution architecture reviewed (upstream's `throughSpec`, `solutionArchReviewed`)."""

    def done(p: Any) -> None:
        for n in p["nodes"]:
            if n["kind"] != "human-gate":
                n["status"] = "complete"

    edit(repo, done, "chore: phases 0-2 (fixture)")
    review(repo, "N05-solution-arch", "drawio-architect", "c-arch")
    commit(repo, "chore: the solution architecture's review (fixture)")


def drafted(change: Callable[..., Path], **options: Any) -> Path:
    """A change whose spec (requirements, SDD, a contract) and clarifications are committed (upstream's `change`)."""
    repo = change(**options)
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n\nREQ-X-001\n")
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    put(repo, f"{SPEC}/contracts/api.yaml", "openapi: 3.1.0\n")
    put(repo, f"{CHG}/clarifications.md", "# Clarifications\n\n## Q1. Scope?\n\n**Answer:** As written.\n")
    commit(repo, "docs(spec): draft")
    return repo


def ready(change: Callable[..., Path], **options: Any) -> Path:
    """Phases 0-2 complete, the spec reviewed and approved at HEAD: the freeze is next."""
    repo = drafted(change, **options)
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    return repo


def frz(repo: Path, github: FakeGitHub | None = None, **options: Any) -> list[str]:
    return freeze(repo, catalogue=CATALOGUE, github=github or FakeGitHub(), **options)


def refused(repo: Path, **options: Any) -> str:
    with pytest.raises(RefusedError) as err:
        frz(repo, **options)
    return str(err.value)


# gates.test.ts 434
def test_refuses_without_a_passing_human_approval_on_the_freeze_node(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    assert refused(repo) == "freeze needs a passing human spec-freeze-approval verdict on N04-spec-freeze"
    approve(repo, verdict="changes-required")
    assert refused(repo) == "freeze needs a passing human spec-freeze-approval verdict on N04-spec-freeze"


# gates.test.ts 442
def test_hashes_the_spec_files_like_sha256sum_records_the_approval_and_sets_the_plans_spec_freeze(
    change: Callable[..., Path],
) -> None:
    repo = ready(change)
    assert frz(repo) == [f"{SPEC}/contracts/api.yaml", f"{SPEC}/requirements.md", f"{SPEC}/sdd.md"]
    record = json.loads(read(repo, RECORD))
    assert record["files"] == {
        f"{SPEC}/contracts/api.yaml": sha(repo, f"{SPEC}/contracts/api.yaml"),
        f"{SPEC}/requirements.md": sha(repo, f"{SPEC}/requirements.md"),
        f"{SPEC}/sdd.md": sha(repo, f"{SPEC}/sdd.md"),
    }
    assert {k: record[k] for k in ("changeId", "approvedBy", "approvalReference", "criticVerdict")} == {
        "changeId": "CHG-0001",
        "approvedBy": "@po",
        "approvalReference": REF,
        "criticVerdict": f"{CHG}/verdicts/N03-spec.critic-verdict.json",
    }
    assert record["approvedAt"] == "2026-10-24T12:00:00Z"
    assert "supersedes" not in record
    assert validate_schema("spec-freeze", record).ok
    assert plan(repo)["specFreeze"] == RECORD
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): freeze CHG-0001"
    assert git(repo, "status", "--porcelain") == ""


# gates.test.ts 535
def test_a_first_freeze_refuses_design_phase_3_comes_after_it(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    put(repo, f"{SPEC}/design/ux/ux-design.md", "# UX design\n")
    commit(repo, "docs(design): too early")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    assert refused(repo) == (
        f"{SPEC}/design/ux/ux-design.md is phase 3's design output, written after the freeze: remove it before the "
        "first freeze"
    )
    assert plan(repo)["specFreeze"] is None


# gates.test.ts 1338
def test_the_freeze_record_names_the_requester_recorded_at_plan_create_not_the_changes_feature_json(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    feature = json.loads(read(repo, f"{CHG}/feature.json"))
    put(repo, f"{CHG}/feature.json", json.dumps({**feature, "requestedBy": "@someone"}))
    commit(repo, "chore: someone else asked for it")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    frz(repo)
    assert json.loads(read(repo, RECORD))["requestedBy"] == "@dev"


# gates.test.ts 1452
def test_refuses_an_approval_of_a_commit_at_which_the_freeze_gate_was_not_yet_waiting(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    early = head(repo)  # the spec as frozen, but phases 0-2 still pending
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo, commit_=early)
    assert refused(repo) == (
        f"the approval does not count: at the reviewed commit {early[:7]}, N04-spec-freeze was not yet waiting "
        "(N03-spec not complete): ask for a new review of the current head"
    )
    assert plan(repo)["specFreeze"] is None


# gates.test.ts 1475 (the GitHub half; Jira references are M13's), 1508 and DEV-099's rule A edges: the binding rule's
# halves, which upstream reaches through gate record and gate verify, here through the freeze
def test_an_approval_another_node_cites_or_of_a_commit_outside_the_branch_does_not_count(
    change: Callable[..., Path],
) -> None:
    repo = ready(change)
    hist = f"{CHG}/verdicts/history/N03-spec.critic-verdict.attempt-1.json"
    approval = json.loads(read(repo, f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json"))

    def cited(ref: str) -> str:
        return json.dumps(
            {
                **approval,
                "node": "N03-spec",
                "gate": "critic-verdict",
                "reviewer": {**approval["reviewer"], "reference": ref},
            }
        )

    # another case for owner and repository, a padded PR number and review id: the same review
    put(repo, hist, cited("https://github.com/O/R/pull/01#pullrequestreview-01"))
    assert refused(repo) == (
        f"the approval does not count: the approval {REF} is already recorded for N03-spec: one approval satisfies "
        "one gate node; ask for a new review of the current head"
    )
    # an Actions run the same way
    put(repo, hist, cited("https://github.com/O/r/actions/runs/042"))
    approve(repo, "https://github.com/o/r/actions/runs/42")
    assert "is already recorded for N03-spec" in refused(repo)
    put(repo, hist, "{ broken")
    assert refused(repo) == (
        f"the approval does not count: {hist} cannot be read: one approval, one gate cannot be checked"
    )
    os.remove(repo / hist)
    approve(repo, commit_="0" * 40)
    assert refused(repo) == (
        f"the approval does not count: the reviewed commit {'0' * 7} is not in this branch: fetch the branch (git "
        "fetch origin) if it is there, else ask for a new review of the current head"
    )
    approve(repo, commit_=head(repo)[:12])
    assert refused(repo) == "the approval does not count: the approval names no reviewed commit (a 40-hex commit id)"


def test_an_approvals_key_is_its_review_or_run_whatever_its_case_or_padding_any_other_its_lower_cased_text() -> None:
    assert approval_key("https://github.com/O/R/pull/01#pullrequestreview-01") == approval_key(REF)
    assert approval_key("https://github.com/O/r/actions/runs/042") == "github:o/r:runs:42"
    assert approval_key("https://github.com/o/r/actions/runs/0") == "github:o/r:runs:0"
    assert approval_key(" https://Example.invalid/X ") == "https://example.invalid/x"


# gates-review.test.ts 254
def test_refuses_before_phases_0_to_2_are_complete(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    approve(repo)
    assert refused(repo) == "freeze comes after N03-spec is complete"


# gates-review.test.ts 260
def test_refuses_an_approval_given_before_a_later_spec_edit(change: Callable[..., Path]) -> None:
    repo = ready(change)
    put(repo, f"{SPEC}/sdd.md", "# S, edited after the approval\n")
    commit(repo, "docs(spec): late edit")
    assert "the spec changed after the approval; record a new spec-freeze-approval" in refused(repo)


# gates-review.test.ts 269
def test_refuses_when_the_spec_changed_after_its_critic_review(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    put(repo, f"{SPEC}/sdd.md", "# S v2\n")
    commit(repo, "docs(spec): v2")
    approve(repo)
    assert refused(repo) == "the spec changed after N03-spec's critic review; record a new review"


# gates-review.test.ts 280
def test_re_validates_the_approval_it_freezes_on(change: Callable[..., Path]) -> None:
    repo = ready(change)
    approve(repo, who="@mallory", changeId="CHG-0002")
    found = refused(repo)
    assert found.startswith("the approval does not count: recorded for CHG-0002; ")
    assert "@mallory is not an approver of N04-spec-freeze on develop" in found


# gates-review.test.ts 477
def test_refuses_unknown_files_in_the_spec_folder_and_writes_a_schema_valid_record(
    change: Callable[..., Path],
) -> None:
    repo = ready(change)
    put(repo, f"{SPEC}/notes.md", "scratch\n")
    commit(repo, "docs: notes")
    assert refused(repo) == (
        f"{SPEC}/notes.md is not a spec file (requirements.md, sdd.md, intent.md, contracts/, adr/) nor written after "
        "the freeze (plan.md, plan/, conformance.md, design/)"
    )
    git(repo, "rm", "-q", f"{SPEC}/notes.md")
    commit(repo, "docs: drop notes")
    approve(repo)
    review(repo, "N03-spec", "spec-author", "c9")
    frz(repo)
    assert validate_schema("spec-freeze", json.loads(read(repo, RECORD))).issues == []


# gates-rereview.test.ts 166
def test_an_approval_of_an_earlier_commit_does_not_cover_a_spec_edit_made_after_it(change: Callable[..., Path]) -> None:
    repo = drafted(change)
    through_spec(repo)
    reviewed = head(repo)
    put(repo, f"{SPEC}/sdd.md", "# S, edited\n")
    commit(repo, "docs(spec): edit")
    review(repo, "N03-spec", "spec-author", "c2")
    approve(repo, commit_=reviewed)
    assert refused(repo) == "the spec changed after the approval; record a new spec-freeze-approval"


# gates-rereview.test.ts 184
def test_an_unapproved_spec_edit_pushed_by_another_clone_is_not_frozen(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = ready(change, remote=True)
    commit(repo, "chore: the reviews (fixture)")
    branch = git(repo, "branch", "--show-current")
    git(repo, "push", "-q", "origin", branch)
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", git(repo, "remote", "get-url", "origin"), str(other))
    git(other, "switch", "-q", branch)
    put(other, f"{SPEC}/sdd.md", "# S, unapproved\n")
    git(other, "add", "-A")
    git(other, *IDENTITY, "commit", "-q", "-m", "docs(spec): sneaky edit")
    git(other, "push", "-q", "origin", branch)
    assert "the spec changed after the approval; record a new spec-freeze-approval" in refused(repo)


# gates-rereview.test.ts 224
def test_commits_to_plan_md_after_the_approval_do_not_make_it_stale(change: Callable[..., Path]) -> None:
    repo = ready(change)
    put(repo, f"{SPEC}/plan.md", "# Plan\n")
    commit(repo, "docs: plan index")
    assert frz(repo) == [f"{SPEC}/contracts/api.yaml", f"{SPEC}/requirements.md", f"{SPEC}/sdd.md"]


# gates-rereview.test.ts 280
def test_freeze_refuses_when_the_plan_points_at_a_freeze_record_that_is_gone(change: Callable[..., Path]) -> None:
    from github_fake import FakeGitHub
    from sdlc_state.gate_verify import gate_verify

    repo = ready(change)
    frz(repo)
    # gate verify flags a record of another change
    put(repo, RECORD, json.dumps({**json.loads(read(repo, RECORD)), "changeId": "CHG-0009"}))
    found = gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate="spec-integrity")
    assert any("not a valid freeze record" in f for f in found), found
    git(repo, "rm", "-q", "-f", RECORD)
    commit(repo, "chore: lose the record")
    assert refused(repo, supersede=True) == f"the freeze record {RECORD} is missing; restore it before re-freezing"


# gates-edges.test.ts 112
def test_refuses_an_uncommitted_spec_a_missing_sdd_md_and_a_plan_without_a_freeze_node(
    change: Callable[..., Path], tmp_path: Path
) -> None:
    repo = change()
    put(repo, f"{SPEC}/requirements.md", "# R\n")
    assert refused(repo) == f"commit the spec in {SPEC} before freezing it"
    commit(repo, "docs: r")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    assert refused(repo) == f"{SPEC} needs requirements.md and sdd.md before it can be frozen"
    docs, _ = onboarded(tmp_path / "docs", remote=False)
    plan_create(docs, PlanCreateOptions(title="X", mode="brownfield", template="docs-only"), catalogue=CATALOGUE)
    assert refused(docs) == "CHG-0001 has no freeze node"


def test_a_spec_folder_that_is_not_there_has_neither_requirements_md_nor_sdd_md(change: Callable[..., Path]) -> None:
    repo = change()
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    assert refused(repo) == f"{SPEC} needs requirements.md and sdd.md before it can be frozen"


def test_the_binding_rule_judges_only_a_persons_approval_and_a_plan_past_its_size_is_unreadable(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import sdlc_state.gate_binding as binding

    repo = ready(change)
    a = active_plan(repo)
    approval = json.loads(read(repo, f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json"))
    spec_review = json.loads(read(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json"))
    assert binding.binding_problems(a, by_id(a.plan, "N03-spec"), spec_review) == []
    assert binding.binding_problems(a, None, approval) == []
    assert binding.binding_problems(a, by_id(a.plan, "N04-spec-freeze"), approval) == []
    monkeypatch.setattr(binding, "MAX_PLAN_BYTES", 10)
    assert binding.binding_problems(a, by_id(a.plan, "N04-spec-freeze"), approval) == [
        f"{head(repo)[:7]} has no readable {CHG}/plan.json: ask for a new review of the current head"
    ]


# solution-arch.test.ts 313
def test_refuses_while_docs_architecture_is_uncommitted(change: Callable[..., Path]) -> None:
    repo = ready(change)
    put(repo, "docs/architecture/drawio/new.drawio", "<mxfile/>")
    assert refused(repo) == (
        "commit docs/architecture/ before freezing: the approval covers the solution architecture as committed"
    )


# solution-arch.test.ts 323
def test_refuses_an_architecture_changed_after_the_approval_or_the_reviews_and_without_its_review(
    change: Callable[..., Path],
) -> None:
    repo = ready(change)
    os.remove(repo / f"{CHG}/verdicts/N05-solution-arch.critic-verdict.json")
    commit(repo, "chore: no architecture review (fixture)")
    approve(repo)
    review(repo, "N03-spec", "spec-author")
    assert refused(repo) == "N05-solution-arch's passing critic review is missing"
    review(repo, "N05-solution-arch", "drawio-architect", "c-arch")
    put(repo, "docs/architecture/solution.md", "# Solution\n\nedited after the reviews\n")
    commit(repo, "docs: architecture edit")
    assert refused(repo) == (
        "docs/architecture/ changed after the approval; record a new spec-freeze-approval; docs/architecture/ "
        "changed after N05-solution-arch's critic review; record a new review; docs/architecture/ changed after the "
        "spec's critic review; record a new review of the spec"
    )


# solution-arch.test.ts 346 (the freeze half)
def test_freezes_the_spec_files_only_and_re_freezes_an_unchanged_spec_after_an_architecture_change(
    change: Callable[..., Path],
) -> None:
    repo = drafted(change)
    put(repo, "docs/architecture/solution.md", "# Solution\n")
    commit(repo, "docs: the architecture")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    frz(repo)
    first = sha(repo, RECORD)
    assert sorted(json.loads(read(repo, RECORD))["files"]) == [
        f"{SPEC}/contracts/api.yaml",
        f"{SPEC}/requirements.md",
        f"{SPEC}/sdd.md",
    ]
    put(repo, "docs/architecture/solution.md", "# Solution\n\namended after the freeze\n")
    commit(repo, "docs: amend")
    review(repo, "N05-solution-arch", "drawio-architect", "c-arch2")
    review(repo, "N03-spec", "spec-author", "c2")
    approve(repo, "https://github.com/o/r/pull/1#pullrequestreview-2")
    assert refused(repo) == "CHG-0001 is already frozen; use --supersede for a re-freeze"
    frz(repo, supersede=True)
    record = json.loads(read(repo, RECORD))
    assert record["supersedes"] == f"sha256:{first}"
    assert sha(repo, f"{CHG}/history/spec-freeze-1.json") == first
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): re-freeze CHG-0001"


# chain.test.ts 454, 617 (the halves read here)
@pytest.mark.parametrize(
    "front",
    [
        "dependsOn: contracts/p.yaml",
        'dependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: "" }',
        'dependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: "/etc/passwd" }',
        'dependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: "../x.yaml" }',
        'dependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: "./contracts/payments-v2.yaml" }',
        'dependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: "contracts//payments-v2.yaml" }',
        "dependsOn:\n  - { changeId: CHG-42, repo: payments-api, path: p.yaml }",
        "dependsOn:\n  - { changeId: CHG-0042, path: p.yaml }",
        "dependsOn:\n  - contracts/p.yaml",
    ],
)
def test_refuses_a_malformed_depends_on(change: Callable[..., Path], front: str) -> None:
    repo = ready(change)
    put(repo, f"{SPEC}/requirements.md", f"---\n{front}\n---\n\n# R\n")
    commit(repo, "docs: bad dependsOn")
    assert refused(repo) == f"{SPEC}/requirements.md: dependsOn is a list of {{changeId, repo, path}}"


# chain.test.ts 418's refusal here: another repository's file is not read before multi-repository changes (M16)
def test_refuses_a_depends_on_naming_another_repositorys_file(change: Callable[..., Path]) -> None:
    repo = ready(change)
    put(
        repo,
        f"{SPEC}/intent.md",
        "---\ndependsOn:\n  - { changeId: CHG-0042, repo: payments-api, path: contracts/p.yaml }\n---\n\n# I\n",
    )
    commit(repo, "docs: dependsOn")
    assert refused(repo) == (
        f"{SPEC}'s dependsOn names payments-api's contracts/p.yaml: a file of another repository is not read by this "
        "harness yet (multi-repository changes): remove dependsOn"
    )


# chain.test.ts 520 (the half read here)
def test_refuses_requirements_md_frontmatter_that_is_not_valid_yaml(change: Callable[..., Path]) -> None:
    repo = ready(change)
    put(repo, f"{SPEC}/requirements.md", "---\ndependsOn: [unclosed\n---\n\n# R\n")
    commit(repo, "docs: broken frontmatter")
    assert refused(repo) == (f"{SPEC}/requirements.md has invalid frontmatter: fix the block between the --- lines")
    put(repo, f"{SPEC}/requirements.md", "---\n- a list\n---\n\n# R\n")
    commit(repo, "docs: a list")
    assert refused(repo) == f"{SPEC}/requirements.md has invalid frontmatter: fix the block between the --- lines"


# chain.test.ts 560 (the freeze half)
def test_never_freezes_plan_md_plan_or_conformance_md_also_on_a_re_freeze(change: Callable[..., Path]) -> None:
    repo = ready(change)
    frz(repo)
    put(repo, f"{SPEC}/plan.md", "# Plan\n")
    put(repo, f"{SPEC}/plan/N06-build-web.md", "## Files\n\n- `web/a.ts`\n")
    put(repo, f"{SPEC}/conformance.md", "# Conformance\n")
    commit(repo, "docs: plan and register after the freeze")
    approve(repo, "https://github.com/acme/shop/pull/1#pullrequestreview-2")
    frz(repo, supersede=True)
    assert sorted(json.loads(read(repo, RECORD))["files"]) == [
        f"{SPEC}/contracts/api.yaml",
        f"{SPEC}/requirements.md",
        f"{SPEC}/sdd.md",
    ]


def _shop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A regulated change requested by @dev, its spec reviewed and @po's approval recorded by PR #7's review 101 at
    HEAD; origin is acme/shop on GitHub (upstream's `regulatedChange` and `approve`)."""
    repo, _ = onboarded(tmp_path / "regulated", remote=False, profile="regulated")
    github_origin(repo, "git@github.com:acme/shop.git")
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    plan_create(repo, PlanCreateOptions(title="Statements"), catalogue=CATALOGUE)
    put(repo, f"{SPEC}/requirements.md", "# R\n")
    put(repo, f"{SPEC}/sdd.md", "# S\n")
    commit(repo, "docs(spec): draft")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo, ref=SHOP_REF)
    return repo


SHOP_REF = "https://github.com/acme/shop/pull/7#pullrequestreview-101"


def _github(repo: Path, login: str) -> FakeGitHub:
    """GitHub whose PR #7 is the change's own, with `login`'s approving review 101 of HEAD."""
    a = active_plan(repo, None)
    seven = PullRequest(7, a.plan["branch"], a.plan["baseBranch"], "open", False, head_repo="acme/shop")
    return FakeGitHub(prs=[seven], reviews_of={7: [Review(101, login, "APPROVED", head(repo), "", SHOP_REF)]})


# regulated.test.ts:215 (the freeze half)
def test_a_regulated_freeze_accepts_a_named_approver_whose_approving_review_github_shows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _shop(tmp_path, monkeypatch)
    frz(repo, _github(repo, "PO"))  # logins compare case-insensitively
    assert {k: json.loads(read(repo, RECORD))[k] for k in ("approvedBy", "approvalReference", "requestedBy")} == {
        "approvedBy": "@po",
        "approvalReference": SHOP_REF,
        "requestedBy": "@dev",
    }


# regulated.test.ts:285
def test_freeze_re_reads_the_approval_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _shop(tmp_path, monkeypatch)
    assert "is by @rel, not @po" in refused(repo, github=_github(repo, "rel"))
    assert plan(repo)["specFreeze"] is None


# beyond upstream (CLAUDE.md rules 19, 21): the spec folder is walked without following a link
@pytest.mark.parametrize("linked", [f"{SPEC}/adr", f"{SPEC}/contracts/api.yaml"])
def test_a_symbolic_link_in_the_spec_folder_is_refused_never_followed(change: Callable[..., Path], linked: str) -> None:
    repo = drafted(change)
    put(repo, "elsewhere/ADR-0001-a.md", "# ADR 1\n")
    (repo / linked).unlink(missing_ok=True)
    os.symlink(repo / "elsewhere", repo / linked)
    commit(repo, "docs: a link")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    assert refused(repo) == f"{linked} is a symbolic link: the spec folder holds only regular files and folders"


def test_the_spec_folder_itself_linked_is_refused(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, "elsewhere/requirements.md", "# R\n")
    put(repo, "elsewhere/sdd.md", "# S\n")
    (repo / "docs/specs").mkdir(parents=True)
    os.symlink(repo / "elsewhere", repo / SPEC)
    commit(repo, "docs: a linked spec folder")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    assert refused(repo) == f"{SPEC} is a symbolic link: the spec folder holds only regular files and folders"


def test_the_record_archive_is_never_written_through_a_linked_folder(change: Callable[..., Path]) -> None:
    repo = ready(change)
    frz(repo)
    first = read(repo, RECORD)
    (repo / "elsewhere").mkdir()
    os.symlink(repo / "elsewhere", repo / f"{CHG}/history")
    commit(repo, "chore: a linked history folder")
    approve(repo, "https://github.com/o/r/pull/1#pullrequestreview-2")
    assert refused(repo, supersede=True) == (
        f"{CHG}/history is a symbolic link; the freeze writes only regular files in the repository"
    )
    assert read(repo, RECORD) == first
    assert list((repo / "elsewhere").iterdir()) == []


# gates.test.ts 1393 (the binding rule's half, which upstream reaches through gate record)
def test_a_reviewed_commit_whose_plan_is_not_json_or_lacks_the_node_or_has_no_plan_does_not_count(
    change: Callable[..., Path],
) -> None:
    repo = ready(change)
    plan_file = f"{CHG}/plan.json"
    good = read(repo, plan_file)
    put(repo, plan_file, "{ not json")
    commit(repo, "chore: a broken plan (fixture)")
    broken = head(repo)
    without = json.loads(good)
    without["nodes"] = [n for n in without["nodes"] if n["id"] != "N04-spec-freeze"]
    put(repo, plan_file, json.dumps(without))
    commit(repo, "chore: a plan without the freeze node (fixture)")
    missing = head(repo)
    put(repo, plan_file, good)
    commit(repo, "chore: the plan back (fixture)")
    approve(repo, commit_=broken)
    assert refused(repo).endswith(f"{plan_file} at {broken[:7]} is not JSON: ask for a new review of the current head")
    approve(repo, commit_=missing)
    assert refused(repo).endswith(
        f"N04-spec-freeze did not exist at the reviewed commit {missing[:7]}: the approval predates it; ask for a new "
        "review of the current head"
    )
    before_plan = git(repo, "rev-parse", "develop")
    approve(repo, commit_=before_plan)
    assert refused(repo).endswith(
        f"{before_plan[:7]} has no readable {plan_file}: ask for a new review of the current head"
    )


# beyond upstream: the spec node's review must pass and be of a commit of this branch that covers the spec
def test_the_spec_nodes_review_is_missing_of_no_commit_here_or_names_none(change: Callable[..., Path]) -> None:
    repo = ready(change)
    os.remove(repo / f"{CHG}/verdicts/N03-spec.critic-verdict.json")
    assert refused(repo) == "N03-spec's passing critic review is missing"
    review(repo, "N03-spec", "spec-author", commit_="0" * 40)
    assert refused(repo) == (
        "the spec changed after N03-spec's critic review; record a new review; docs/architecture/ changed after the "
        "spec's critic review; record a new review of the spec"
    )
    verdict = json.loads(read(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json"))
    del verdict["reviewedCommit"]
    put(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json", json.dumps(verdict))
    assert refused(repo) == (
        "the spec changed after N03-spec's critic review; record a new review; docs/architecture/ changed after the "
        "spec's critic review; record a new review of the spec"
    )


# gates-rereview.test.ts 280's other half (a record of another change), read by the re-freeze
def test_a_re_freeze_refuses_a_freeze_record_of_another_change(change: Callable[..., Path]) -> None:
    repo = ready(change)
    frz(repo)
    record = json.loads(read(repo, RECORD))
    put(repo, RECORD, json.dumps({**record, "changeId": "CHG-0009"}))
    commit(repo, "chore: a record of another change (fixture)")
    approve(repo, "https://github.com/o/r/pull/1#pullrequestreview-2")
    assert refused(repo, supersede=True) == f"{RECORD} is not a valid freeze record"
    put(repo, RECORD, json.dumps({**record, "files": {"docs/specs/CHG-0001/adr/../../../../README.md": "0" * 64}}))
    commit(repo, "chore: a record naming a file outside the spec (fixture)")
    assert refused(repo, supersede=True) == f"{RECORD} is not a valid freeze record"
    put(repo, "elsewhere.json", json.dumps(record))
    os.remove(repo / RECORD)
    os.symlink(repo / "elsewhere.json", repo / RECORD)
    commit(repo, "chore: a linked record (fixture)")
    assert refused(repo, supersede=True) == f"{RECORD} is not a valid freeze record"


def test_a_fifo_or_an_oversized_file_in_the_spec_folder_is_refused(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import sdlc_state.freeze as frozen

    repo = ready(change)
    os.mkfifo(repo / f"{SPEC}/adr")
    assert refused(repo) == f"{SPEC}/adr is not a regular file: the spec folder holds only regular files and folders"
    (repo / f"{SPEC}/adr").unlink()
    monkeypatch.setattr(frozen, "MAX_FILE_BYTES", 20)
    assert refused(repo) == f"{SPEC}/requirements.md is over 20 bytes: a spec file is kilobytes"
    put(repo, f"{SPEC}/requirements.md", "# R\n")
    commit(repo, "docs: a short requirements.md")
    review(repo, "N03-spec", "spec-author", "c2")
    approve(repo)
    put(repo, f"{SPEC}/contracts/api.yaml", "openapi: 3.1.0\n" * 3)
    commit(repo, "docs: a longer contract")
    review(repo, "N03-spec", "spec-author", "c3")
    approve(repo)
    assert refused(repo) == f"{SPEC}/contracts/api.yaml is over 20 bytes: a spec file is kilobytes"


def test_a_freeze_whose_commit_fails_leaves_the_plan_the_record_and_its_archive_as_they_were(
    change: Callable[..., Path],
) -> None:
    # upstream fails the commit with a pre-commit hook; the plan write runs no hooks here (PR 1), so a held index lock
    # fails it instead
    repo = ready(change)
    plan_before = read(repo, f"{CHG}/plan.json")
    put(repo, ".git/index.lock", "")
    with pytest.raises(Exception, match=r"index\.lock"):
        frz(repo)
    (repo / ".git/index.lock").unlink()
    assert read(repo, f"{CHG}/plan.json") == plan_before
    assert not (repo / RECORD).exists()
    frz(repo)
    first = read(repo, RECORD)
    approve(repo, "https://github.com/o/r/pull/1#pullrequestreview-2")
    put(repo, ".git/index.lock", "")
    with pytest.raises(Exception, match=r"index\.lock"):
        frz(repo, supersede=True)
    (repo / ".git/index.lock").unlink()
    assert read(repo, RECORD) == first
    assert not (repo / f"{CHG}/history").exists() or list((repo / f"{CHG}/history").iterdir()) == []
    staged = [f for f in git(repo, "diff", "--cached", "--name-only").split("\n") if f]
    assert staged == []


# beyond upstream (a security review): the spec node's and the solution-arch node's reviews pass the verdict rules on
# every freeze, as the approval does; upstream judged them on a re-freeze from a draft only
@pytest.mark.parametrize("node", ["N03-spec", "N05-solution-arch"])
def test_a_critic_review_the_verdict_rules_refuse_does_not_count_on_any_freeze(
    change: Callable[..., Path], node: str
) -> None:
    repo = ready(change)
    review(repo, node, "critic", "c9")
    assert f"{node}'s critic review does not count: reviewer critic is also an author" in refused(repo)
    assert plan(repo)["specFreeze"] is None
