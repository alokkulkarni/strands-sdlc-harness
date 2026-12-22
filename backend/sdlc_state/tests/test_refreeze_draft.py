"""A re-freeze from a draft (carried D-45, SDD 02 §7, §13; REQ-ORC-002, REQ-GOV-010).

Ported from sdlc-harness `21adf8c` `packages/cli/test/refreeze-draft.test.ts`, with the re-freeze cases of
`gates.test.ts` 510, 569, `gates-review.test.ts` 297 and `gates-rereview.test.ts` 235. The authors write the new
version of the frozen files they change in `docs/proposals/<id>/supersede-<n>/`; a fresh critic reviews the commit that
holds it, a listed approver approves that commit, and `freeze(..., supersede=True)` copies it byte for byte into
`docs/specs/<id>/`, removes the draft and commits the new record with it.

Halves left out, and where they go:

- `chain stamp` is the `chain_stamp` library function (M04 PR 5a; the orchestrator's typed tool in M06, no `sdlc`
  command under D-51): refreeze-draft 207's stamp half, 244, 553, 687 and 696 call it at the end of this file; the
  other cases write the chain metadata it would with a fixture (`front`);
- refreeze-draft 726's `gate verify` half: `test_gate_verify.py` (with gates-edges 290).

The `gate verify` halves of refreeze-draft 154, 207, 378, 603, gates 510, 569, 970, gates-review 297 and 324 (on
gates-rereview 235's set-up) are here (`verified`).

Messages drop upstream's `harness chain stamp …` hints (D-51 gives `chain stamp` no `sdlc` command) and keep the rest;
upstream's pre-commit hook that fails the commit (583) is a held index lock here: the plan write runs no hooks.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from github_fake import FakeGitHub
from scratch import git, put, read
from sdlc_state.gate_verify import gate_verify
from sdlc_state.plan_claim import claim
from sdlc_state.plan_complete import complete
from sdlc_state.refreeze_draft import link_on_path
from test_freeze import CHG, RECORD, SPEC, approve, commit, frz, head, review, sha, through_spec
from test_plan_claim import CATALOGUE, edit, plan
from test_plan_complete import put_verdict

DRAFT = "docs/proposals/CHG-0001/supersede-1"
REF = "https://github.com/o/r/pull/1#pullrequestreview-"
DOC = "docs/architecture/solution.md"
# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("no_actor", "earlier_model")
_refs = iter(range(1, 1_000_000))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def front(stage: str, body: str, *upstream: tuple[str, str]) -> str:
    """A chain artifact as `chain stamp` writes it: its stage, change, author and the upstream (path, sha256)."""
    ups = "".join(f"  - path: {p}\n    sha256: {h}\n" for p, h in upstream)
    return (
        f"---\nstage: {stage}\nchangeId: CHG-0001\nauthors:\n  - login: '@x'\n"
        f"upstream:{' []' if not upstream else ''}\n{ups}---\n\n{body}"
    )


def frozen(change: Callable[..., Path], *, stamped: bool = False) -> Path:
    """A change frozen once, its spec node and freeze node complete (upstream's `frozen`, the owner's CHG-0001)."""
    repo = change()
    requirements = "# Requirements\n\nREQ-X-001\n"
    sdd = "# SDD\n"
    if stamped:
        requirements = front("requirements", requirements)
        sdd = front("sdd", sdd, (f"{SPEC}/requirements.md", digest(requirements)))
    put(repo, f"{SPEC}/requirements.md", requirements)
    put(repo, f"{SPEC}/sdd.md", sdd)
    put(repo, f"{SPEC}/adr/ADR-0001-a.md", "# ADR 1\n")
    put(repo, f"{CHG}/clarifications.md", "## Q1. Scope?\n\n**Answer:** As written.\n")
    commit(repo, "docs(spec): draft")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author", "c0")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo)
    complete(repo, "N04-spec-freeze", catalogue=CATALOGUE)
    return repo


def verified(repo: Path, gate: str | None = None) -> list[str]:
    """gate verify's failures (upstream's `gate verify [--gate <gate>]`)."""
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate=gate)


def phase_0_2_verdicts(repo: Path) -> None:
    """The verdicts of the nodes `through_spec` marks complete (upstream's `throughSpec` records them)."""
    put_verdict(repo, "N01-clarify", "clarified")
    review(repo, "N02-requirements", "requirements-analyst", "r0")


def draft(repo: Path, files: dict[str, str], folder: str = DRAFT) -> None:
    """The draft, committed with the spec node's line, as the orchestrator commits the author's files."""
    for path, text in files.items():
        put(repo, f"{folder}/{path}", text)
    commit(repo, "docs(spec): CHG-0001 re-freeze draft\n\nHarness-Node: N03-spec")


def review_and_approve(repo: Path, run: str = "c1") -> None:
    """The fresh critic's review of the draft commit and the approver's approval of that commit."""
    review(repo, "N03-spec", "spec-author", run)
    approve(repo, f"{REF}{next(_refs)}")


def refused(repo: Path) -> str:
    """The re-freeze's refusal; nothing applied, nothing archived, no commit."""
    from sdlc_state.errors import RefusedError

    history = repo / f"{CHG}/history"
    archived = sorted(os.listdir(history)) if history.exists() else []
    sdd, record, before = read(repo, f"{SPEC}/sdd.md"), read(repo, RECORD), head(repo)
    with pytest.raises(RefusedError) as err:
        frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == sdd
    assert read(repo, RECORD) == record
    assert (sorted(os.listdir(history)) if history.exists() else []) == archived
    assert head(repo) == before
    return str(err.value)


# refreeze-draft.test.ts 154
def test_copies_the_draft_byte_for_byte_removes_it_archives_the_old_record_and_commits_it_all_once(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    first = sha(repo, RECORD)
    sdd = "# SDD v2\r\n\nAnswer folded in.\n"
    draft(repo, {"sdd.md": sdd, "adr/ADR-0002-b.md": "# ADR 2\n"})
    draft_commit = head(repo)
    review_and_approve(repo)
    ref = json.loads(read(repo, f"{CHG}/verdicts/N04-spec-freeze.spec-freeze-approval.json"))["reviewer"]["reference"]
    before = head(repo)
    assert frz(repo, supersede=True) == [
        f"{SPEC}/adr/ADR-0001-a.md",
        f"{SPEC}/adr/ADR-0002-b.md",
        f"{SPEC}/requirements.md",
        f"{SPEC}/sdd.md",
    ]
    assert (repo / f"{SPEC}/sdd.md").read_bytes() == sdd.encode()
    assert read(repo, f"{SPEC}/adr/ADR-0002-b.md") == "# ADR 2\n"
    assert read(repo, f"{SPEC}/requirements.md") == "# Requirements\n\nREQ-X-001\n"
    assert not (repo / DRAFT).exists()
    assert not (repo / "docs/proposals/CHG-0001").exists()
    record = json.loads(read(repo, RECORD))
    assert record["supersedes"] == f"sha256:{first}"
    assert record["files"][f"{SPEC}/sdd.md"] == sha(repo, f"{SPEC}/sdd.md")
    assert record["files"][f"{SPEC}/adr/ADR-0002-b.md"] == sha(repo, f"{SPEC}/adr/ADR-0002-b.md")
    assert sha(repo, f"{CHG}/history/spec-freeze-1.json") == first
    assert git(repo, "rev-list", "--count", f"{before}..HEAD") == "1"
    assert git(repo, "log", "-1", "--format=%s") == f"chore(harness): re-freeze CHG-0001 from {DRAFT}"
    assert git(repo, "log", "-1", "--format=%B").split("\n", 2)[2].strip() == (
        f"The draft as approved at {draft_commit} (@po, {ref}), copied byte for byte (carried D-45)."
    )
    assert git(repo, "status", "--porcelain") == ""
    phase_0_2_verdicts(repo)
    for gate in ("spec-integrity", "chain", "critic-verdict", "spec-freeze-approval"):
        assert verified(repo, gate) == [], gate


# refreeze-draft.test.ts 190
def test_a_complete_spec_node_and_freeze_node_block_neither_the_second_review_the_approval_nor_the_re_freeze(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    assert {n["id"] for n in plan(repo)["nodes"] if n["status"] == "complete"} >= {
        "N01-clarify",
        "N02-requirements",
        "N03-spec",
        "N04-spec-freeze",
    }
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD v2\n"


# refreeze-draft.test.ts 207 (the freeze half: the fixture stamps the draft as chain stamp would)
def test_a_draft_stamped_with_the_upstream_it_will_have_once_applied_holds_the_chain_after_the_copy(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change, stamped=True)
    requirements = front("requirements", "# Requirements\n\nREQ-X-001\nREQ-X-002\n")
    sdd = front("sdd", "# SDD v2\n", (f"{SPEC}/requirements.md", digest(requirements)))
    draft(repo, {"requirements.md": requirements, "sdd.md": sdd})
    review_and_approve(repo)
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == sdd
    assert read(repo, f"{SPEC}/requirements.md") == requirements


# refreeze-draft.test.ts 269
def test_refuses_a_draft_whose_requirements_md_would_leave_the_frozen_sdd_mds_upstream_stale(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change, stamped=True)
    draft(repo, {"requirements.md": front("requirements", "# Requirements\n\nREQ-X-002\n")})
    review_and_approve(repo)
    assert refused(repo) == (
        f"once the draft is applied, {SPEC}/sdd.md would name {SPEC}/requirements.md at a stale upstream hash: put "
        "sdd.md in the draft and stamp it there, then have the draft reviewed and approved again"
    )
    assert "REQ-X-002" not in read(repo, f"{SPEC}/requirements.md")


# refreeze-draft.test.ts 294
def test_refuses_a_draft_changed_and_committed_after_the_approval(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    draft(repo, {"sdd.md": "# SDD v2, changed after the approval\n"})
    assert "the draft or the spec changed after the approval: ask for it again on the head" in refused(repo)


# refreeze-draft.test.ts 302
def test_refuses_a_draft_changed_and_not_committed(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    put(repo, f"{DRAFT}/sdd.md", "# SDD v3\n")
    assert refused(repo) == f"commit docs/proposals/CHG-0001/ (the draft {DRAFT}/) before freezing it"


# refreeze-draft.test.ts 310
def test_refuses_an_approval_of_another_commit_one_without_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    before = head(repo)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review(repo, "N03-spec", "spec-author", "c1")
    approve(repo, f"{REF}{next(_refs)}", before)
    assert refused(repo) == (
        f"the approval (commit {before[:7]}) does not hold the draft {DRAFT}/: ask for it again on the head that "
        "holds it"
    )


# refreeze-draft.test.ts 325
def test_refuses_a_critic_review_of_another_commit_or_none_at_all(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    first = json.loads(read(repo, f"{CHG}/verdicts/N03-spec.critic-verdict.json"))["reviewedCommit"]
    draft(repo, {"sdd.md": "# SDD v2\n"})
    approve(repo, f"{REF}{next(_refs)}")
    assert refused(repo) == (
        f"N03-spec's critic review (commit {first[:7]}) does not hold the draft {DRAFT}/: ask for it again on the head "
        "that holds it"
    )
    (repo / f"{CHG}/verdicts/N03-spec.critic-verdict.json").unlink()
    commit(repo, "chore: no review")
    assert refused(repo) == "N03-spec's passing critic review is missing"


# refreeze-draft.test.ts 341
@pytest.mark.parametrize(
    ("files", "folder", "why"),
    [
        ({"notes.md": "# N\n"}, DRAFT, "notes.md is not a spec file"),
        ({"plan.md": "# P\n"}, DRAFT, "plan.md is not a spec file"),
        ({"design/ux.md": "# U\n"}, DRAFT, "design/ux.md is not a spec file"),
        ({"intent.md": "# I\n"}, DRAFT, "intent.md is accepted on its own PR"),
        (
            {"sdd.md": "# S\n"},
            "docs/proposals/CHG-0001/supersede-2",
            f"this re-freeze's draft is {DRAFT}/; docs/proposals/CHG-0001/ holds supersede-2: keep only that folder",
        ),
    ],
)
def test_refuses_a_path_outside_the_spec_set_intent_md_or_another_draft_folder(
    change: Callable[..., Path], files: dict[str, str], folder: str, why: str
) -> None:
    repo = frozen(change)
    draft(repo, files, folder)
    review_and_approve(repo)
    assert why in refused(repo)


# refreeze-draft.test.ts 356
def test_refuses_a_symbolic_link_in_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    os.symlink("../../../../README.md", repo / f"{DRAFT}/requirements.md")
    commit(repo, "docs(spec): link")
    review_and_approve(repo)
    assert refused(repo) == f"the draft {DRAFT}/: requirements.md is a symbolic link: a draft holds regular files"


# refreeze-draft.test.ts 365
def test_refuses_a_frozen_file_edited_beside_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    put(repo, f"{SPEC}/requirements.md", "# Requirements, edited\n")
    commit(repo, "docs(spec): a person's own edit")
    review_and_approve(repo)
    assert refused(repo) == (
        f"{SPEC}/requirements.md was changed in place since the freeze: restore it as frozen and put the new version "
        f"in the draft {DRAFT}/requirements.md, which the re-freeze (--supersede) applies once it is reviewed and "
        "approved"
    )


# refreeze-draft.test.ts 378
def test_an_empty_draft_folder_is_no_draft_and_an_edit_in_place_is_never_re_frozen(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    (repo / DRAFT).mkdir(parents=True)
    put(repo, f"{SPEC}/sdd.md", "# SDD, a person's own edit\n")
    put(repo, f"{SPEC}/adr/ADR-0002-b.md", "# added in place\n")
    commit(repo, "docs(spec): own edit")
    review_and_approve(repo)
    sdd = f"{SPEC}/sdd.md was changed in place since the freeze: restore it as frozen and put the new version in"
    with pytest.raises(Exception, match="changed in place") as err:
        frz(repo, supersede=True)
    assert str(err.value) == (
        f"{sdd} the draft {DRAFT}/sdd.md, which the re-freeze (--supersede) applies once it is reviewed and approved; "
        f"{SPEC}/adr/ADR-0002-b.md is not in the freeze record: a spec file added in place; move it into the draft "
        f"{DRAFT}/adr/ADR-0002-b.md"
    )
    assert "ADR-0002-b" not in read(repo, RECORD)
    found = verified(repo, "spec-integrity")
    assert (
        f"spec-integrity: {SPEC}/sdd.md changed since the freeze: restore it and write the new version as a draft in "
        f"{DRAFT}/sdd.md, which a re-freeze applies once it is reviewed and approved"
    ) in found, found
    assert (
        f"spec-integrity: {SPEC}/adr/ADR-0002-b.md is not in the freeze: move it into the draft "
        f"{DRAFT}/adr/ADR-0002-b.md"
    ) in found, found


# refreeze-draft.test.ts 403
def test_refuses_an_executable_file_in_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    os.chmod(repo / f"{DRAFT}/sdd.md", 0o755)  # noqa: S103 - the executable bit is the case
    commit(repo, "docs(spec): executable")
    review_and_approve(repo)
    assert (
        refused(repo) == f"the draft {DRAFT}/: sdd.md is not a regular file (mode 100755): a draft holds regular files"
    )


# refreeze-draft.test.ts 403
def test_refuses_a_draft_path_that_is_a_file(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    put(repo, DRAFT, "not a folder\n")
    commit(repo, "docs(spec): a file named as the draft")
    review_and_approve(repo)
    assert refused(repo) == f"{DRAFT} is not a folder"


# refreeze-draft.test.ts 403, 740
def test_refuses_a_draft_that_changes_depends_on(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    deps = "---\ndependsOn:\n  - changeId: CHG-0009\n    repo: o/other\n    path: docs/x.md\n---\n\n# R\n"
    draft(repo, {"requirements.md": deps, "sdd.md": "# S\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        "the draft changes requirements.md's dependsOn, which the freeze resolves before it applies a draft: a "
        "changed dependsOn is a new change"
    )


# refreeze-draft.test.ts 403
def test_refuses_a_draft_whose_frontmatter_is_invalid(change: Callable[..., Path]) -> None:
    repo = frozen(change, stamped=True)
    draft(repo, {"sdd.md": "---\n: [\n---\n\n# S\n"})
    review_and_approve(repo)
    assert refused(repo) == f"{SPEC}/sdd.md has invalid frontmatter once the draft is applied"


# refreeze-draft.test.ts 435
def test_a_frozen_folder_that_is_a_link_the_draft_is_not_copied_through_it(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    git(repo, "rm", "-q", "-r", f"{SPEC}/adr")
    put(repo, "elsewhere/ADR-0001-a.md", "# ADR 1\n")
    os.symlink("../../../elsewhere", repo / f"{SPEC}/adr")
    draft(repo, {"adr/ADR-0002-b.md": "# ADR 2\n"})
    review_and_approve(repo)
    assert refused(repo) == (f"the draft {DRAFT}/: {SPEC}/adr is a symbolic link: the draft is not copied through it")
    assert not (repo / "elsewhere/ADR-0002-b.md").exists()


def test_the_path_check_names_a_file_in_place_of_a_folder_and_a_folder_in_place_of_a_file(tmp_path: Path) -> None:
    put(tmp_path, "docs/specs", "a file\n")
    put(tmp_path, "docs/x/a.md/b", "a folder\n")
    assert link_on_path(tmp_path, "docs/specs/CHG-0001/sdd.md") == "docs/specs is not a folder"
    assert link_on_path(tmp_path, "docs/x/a.md") == "docs/x/a.md is not a regular file"
    assert link_on_path(tmp_path, "docs/y/a.md") is None


# refreeze-draft.test.ts 449
@pytest.mark.parametrize(
    ("edit_review", "why"),
    [
        (
            lambda v: {**v, "reviewedCommit": "0" * 40},
            f"N03-spec's critic review names no commit of this branch that holds the draft {DRAFT}/",
        ),
        (
            lambda v: {**v, "authors": [{**v["authors"][0], "agent": "critic"}]},
            "N03-spec's critic review does not count: reviewer critic is also an author",
        ),
    ],
)
def test_refuses_a_hand_edited_critic_review(
    change: Callable[..., Path], edit_review: Callable[[dict[str, object]], dict[str, object]], why: str
) -> None:
    repo = frozen(change)
    path = f"{CHG}/verdicts/N03-spec.critic-verdict.json"
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    put(repo, path, json.dumps(edit_review(json.loads(read(repo, path)))))
    commit(repo, "chore: edited by hand")
    assert why in refused(repo)


# refreeze-draft.test.ts 472
def test_a_second_re_freeze_takes_supersede_2_and_archives_the_first_re_freezes_record_as_history_2(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo, "c1")
    frz(repo, supersede=True)
    draft(repo, {"sdd.md": "# SDD v3\n"})
    assert "this re-freeze's draft is docs/proposals/CHG-0001/supersede-2/" in refused(repo)
    git(repo, "mv", DRAFT, "docs/proposals/CHG-0001/supersede-2")
    commit(repo, "docs(spec): the second draft\n\nHarness-Node: N03-spec")
    review_and_approve(repo, "c2")
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD v3\n"
    assert (repo / f"{CHG}/history/spec-freeze-2.json").is_file()


# refreeze-draft.test.ts 500
def test_a_spec_file_added_beside_the_draft_outside_it_is_refused(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    put(repo, f"{SPEC}/adr/ADR-0099-x.md", "# added by hand\n")
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        f"{SPEC}/adr/ADR-0099-x.md is not in the freeze record: a spec file added in place; move it into the draft "
        f"{DRAFT}/adr/ADR-0099-x.md"
    )


# refreeze-draft.test.ts 511
def test_refuses_a_draft_name_that_differs_from_a_spec_files_only_in_case(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"adr/adr-0001-a.md": "# ADR 1 v2\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        f"the draft {DRAFT}/: adr/adr-0001-a.md differs from adr/ADR-0001-a.md only in case: name the draft file as "
        "the spec file is named"
    )


# refreeze-draft.test.ts 518
@pytest.mark.parametrize(
    ("sdd", "why"),
    [
        (
            "# SDD v2, unstamped\n",
            f"{SPEC}/sdd.md carries no valid chain metadata in the draft, while the frozen file does: stamp it in the "
            "draft",
        ),
        (
            "---\nstage: sdd\nchangeId: CHG-0001\nauthors: [{login: '@x'}]\nupstream: nope\n---\n\n# S\n",
            f"{SPEC}/sdd.md carries no valid chain metadata in the draft",
        ),
    ],
)
def test_refuses_a_drafted_file_that_drops_the_chain_metadata_the_frozen_one_carries(
    change: Callable[..., Path], sdd: str, why: str
) -> None:
    repo = frozen(change, stamped=True)
    draft(repo, {"sdd.md": sdd})
    review_and_approve(repo)
    assert refused(repo).startswith(why)


def test_refuses_an_upstream_that_is_not_a_list_of_path_and_hash_once_applied(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "---\nupstream: nope\n---\n\n# S\n"})
    review_and_approve(repo)
    assert refused(repo) == f"{SPEC}/sdd.md has an invalid upstream once the draft is applied: stamp it"


# refreeze-draft.test.ts 533
def test_a_draft_changed_after_the_approval_and_changed_back_is_still_refused(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    draft(repo, {"sdd.md": "# SDD v3\n"})
    draft(repo, {"sdd.md": "# SDD v2\n"})
    assert "the draft or the spec changed after the approval" in refused(repo)


# refreeze-draft.test.ts 542
def test_an_untracked_file_elsewhere_in_docs_proposals_is_no_draft_a_persons_own_draft_re_freezes(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD, the person's draft\n"})
    put(repo, "docs/proposals/CHG-0001/notes.txt", "scratch\n")
    review_and_approve(repo)
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD, the person's draft\n"
    assert read(repo, "docs/proposals/CHG-0001/notes.txt") == "scratch\n"


# refreeze-draft.test.ts 583
def test_a_commit_that_fails_after_the_copy_puts_the_spec_the_draft_and_the_record_back(
    change: Callable[..., Path],
) -> None:
    # upstream fails the commit with a pre-commit hook; the plan write runs no hooks, so a held index lock fails it
    repo = frozen(change)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    put(repo, ".git/index.lock", "")
    with pytest.raises(Exception, match=r"index\.lock"):
        frz(repo, supersede=True)
    (repo / ".git/index.lock").unlink()
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD\n"
    assert read(repo, f"{DRAFT}/sdd.md") == "# SDD v2\n"
    assert not (repo / f"{CHG}/history/spec-freeze-1.json").exists()
    assert (repo / RECORD).is_file()
    assert git(repo, "status", "--porcelain", "--", "docs/") == ""
    assert [f for f in git(repo, "diff", "--cached", "--name-only").split("\n") if f] == []


# refreeze-draft.test.ts 603
def test_a_draft_that_changes_requirements_waits_for_the_solution_architecture_stamped_against_it(
    change: Callable[..., Path],
) -> None:
    repo = change()
    requirements = "# Requirements\n\nREQ-X-001\n"
    put(repo, f"{SPEC}/requirements.md", requirements)
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    put(repo, DOC, front("solution-architecture", "# Solution\n", (f"{SPEC}/requirements.md", digest(requirements))))
    put(repo, f"{CHG}/clarifications.md", "## Q1. Scope?\n\n**Answer:** As written.\n")
    commit(repo, "docs(spec): spec and architecture")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author", "c0")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo)

    changed = "# Requirements\n\nREQ-X-002\n"
    draft(repo, {"requirements.md": changed, "sdd.md": "# SDD v2\n"})
    review_and_approve(repo, "c1")
    assert refused(repo) == (
        f"once the draft is applied, {DOC} would name {SPEC}/requirements.md at a stale upstream hash: stamp it with "
        "the draft in place, commit it, have the solution-arch node reviewed again, then have the draft reviewed and "
        "approved again"
    )
    put(repo, DOC, front("solution-architecture", "# Solution\n", (f"{SPEC}/requirements.md", digest(changed))))
    commit(repo, "docs(architecture): follows the draft's requirements")
    review(repo, "N05-solution-arch", "drawio-architect", "ca1")
    review_and_approve(repo, "c2")
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/requirements.md") == changed
    # the upstreams hold (the render evidence the chain gate also asks for is D-44's, not the re-freeze's)
    assert [f for f in verified(repo, "chain") if " names " in f] == []
    assert verified(repo, "spec-integrity") == []


# refreeze-draft.test.ts 666
def test_refuses_a_draft_of_more_than_1000_files(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {f"adr/ADR-{1000 + i}-x.md": f"# {i}\n" for i in range(1001)})
    review_and_approve(repo)
    assert refused(repo) == f"the draft {DRAFT}/ holds more than 1000 entries"


# refreeze-draft.test.ts 666
def test_refuses_a_draft_file_over_16_mb(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": f"# SDD\n{'x' * (17 * 1024 * 1024)}\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        f"{DRAFT}/sdd.md is larger than 16 MB: a draft file is a spec file, kilobytes; keep large material out of the "
        "spec"
    )


# refreeze-draft.test.ts 726 (the freeze half; gate verify's is `test_gate_verify.py`'s, with gates-edges 290)
def test_a_frozen_file_removed_in_place_is_refused_with_the_how_to(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    git(repo, "rm", "-q", f"{SPEC}/adr/ADR-0001-a.md")
    commit(repo, "docs(spec): remove an ADR in place")
    review_and_approve(repo)
    assert refused(repo) == (
        f"{SPEC}/adr/ADR-0001-a.md was removed in place: restore it; a re-freeze never removes a frozen file "
        "(supersede an ADR with a new one in the draft); removing one is a new change"
    )


# refreeze-draft.test.ts 740
def test_the_refusal_of_an_intent_md_in_a_draft_says_it_is_a_new_change(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"intent.md": "# I\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        f"the draft {DRAFT}/: intent.md is accepted on its own PR (intent-accepted): a draft never holds it; a changed "
        "intent is a new intent and change"
    )


def test_a_changed_intent_in_place_is_a_new_intent_and_change(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, f"{SPEC}/intent.md", "# Intent\n")
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n")
    put(repo, f"{SPEC}/sdd.md", "# SDD\n")
    commit(repo, "docs(spec): draft")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author", "c0")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo)
    put(repo, f"{SPEC}/intent.md", "# Intent, changed\n")
    commit(repo, "docs(spec): intent in place")
    review_and_approve(repo)
    assert refused(repo) == (
        f"{SPEC}/intent.md was changed in place: restore it; the intent is accepted on its own PR, and a changed "
        "intent is a new intent and change"
    )


# gates.test.ts 510
def test_re_freezing_needs_supersede_a_re_review_and_a_new_approval_the_old_record_is_kept(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    first = sha(repo, RECORD)
    put(repo, f"{SPEC}/sdd.md", "# SDD v2\n")
    commit(repo, "docs(spec): v2 in place")
    assert refused(repo).startswith(f"{SPEC}/sdd.md was changed in place since the freeze")
    git(repo, "revert", "--no-edit", "HEAD")
    draft(repo, {"sdd.md": "# SDD v2\n"})
    with pytest.raises(Exception, match="already frozen; use --supersede"):
        frz(repo)
    assert "does not hold the draft" in refused(repo)
    review_and_approve(repo, "c2")
    frz(repo, supersede=True)
    record = json.loads(read(repo, RECORD))
    assert record["supersedes"] == f"sha256:{first}"
    assert record["files"][f"{SPEC}/sdd.md"] == sha(repo, f"{SPEC}/sdd.md")
    assert sha(repo, f"{CHG}/history/spec-freeze-1.json") == first
    assert verified(repo, "spec-integrity") == []


# gates.test.ts 970
def test_phase_0_2_reviews_are_not_stale_after_a_re_freeze(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    phase_0_2_verdicts(repo)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo, "c2")
    frz(repo, supersede=True)
    assert verified(repo, "critic-verdict") == []


# gates.test.ts 569
def test_phase_3_design_outputs_never_block_a_re_freeze_and_are_never_frozen(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    put(repo, f"{SPEC}/design/ux/ux-design.md", "# UX design\n")
    put(repo, f"{SPEC}/design/architecture/context.drawio", "<mxfile/>\n")
    put(repo, f"{SPEC}/design/ux/tokens.json", '{"color":{}}\n')
    commit(repo, "docs(design): design outputs")
    assert verified(repo, "spec-integrity") == []
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    frz(repo, supersede=True)
    files = list(json.loads(read(repo, RECORD))["files"])
    assert [f for f in files if "/design" in f] == []
    assert f"{SPEC}/sdd.md" in files
    assert verified(repo, "spec-integrity") == []
    # design/ only: a look-alike beside it is still not in the freeze
    put(repo, f"{SPEC}/design-notes.md", "# Notes\n")
    put(repo, f"{SPEC}/designs/x.md", "# X\n")
    assert verified(repo, "spec-integrity") == [
        f"spec-integrity: {SPEC}/design-notes.md is not in the freeze",
        f"spec-integrity: {SPEC}/designs/x.md is not in the freeze",
    ]


# gates-review.test.ts 297
def test_a_re_freeze_needs_a_re_review_and_an_approval_of_the_new_text_not_a_later_clock(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    draft(repo, {"sdd.md": "# S v2\n"})
    assert "N03-spec's critic review (commit " in refused(repo)
    review(repo, "N03-spec", "spec-author", "c2")
    assert refused(repo).startswith("the approval (commit ")
    approve(repo, f"{REF}{next(_refs)}")
    frz(repo, supersede=True)
    phase_0_2_verdicts(repo)
    assert verified(repo) == []


# gates-rereview.test.ts 235, and gates-review.test.ts 324's gate verify half on its set-up
def test_plan_complete_refuses_a_phase_3_verdict_recorded_against_an_earlier_freeze(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)

    def design(p: dict[str, list[dict[str, object]]]) -> None:
        p["nodes"].append(
            {
                "id": "N06-design",
                "kind": "agent",
                "agent": "spec-author",
                "phase": "3",
                "inputs": [],
                "outputs": [],
                "dependsOn": ["N04-spec-freeze"],
                "gates": ["critic-verdict"],
                "status": "pending",
            }
        )

    edit(repo, design, "chore: design node (fixture)")
    claim(repo, "N06-design", catalogue=CATALOGUE, run_id="d")
    put_verdict(
        repo,
        "N06-design",
        "critic-verdict",
        reviewer={
            "kind": "agent",
            "id": "critic",
            "modelAlias": "harness/critic",
            "session": {
                "squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
                "changeId": "CHG-0001",
                "agent": "critic",
                "agentRunId": "c5",
            },
        },
        authors=[
            {
                "squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X",
                "changeId": "CHG-0001",
                "agent": "spec-author",
                "agentRunId": "d",
            }
        ],
        reviewedCommit=head(repo),
    )
    draft(repo, {"sdd.md": "# S v2\n"})
    review_and_approve(repo, "c6")
    frz(repo, supersede=True)
    with pytest.raises(Exception, match="stale"):
        complete(repo, "N06-design", catalogue=CATALOGUE, run_id="d")
    found = " | ".join(verified(repo))
    assert "N06-design.critic-verdict is stale" in found
    assert "N03-spec.critic-verdict is stale" not in found


# beyond upstream: the edges of the draft flow
def test_the_solution_architecture_read_as_data_a_link_or_an_oversized_file_is_refused(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import sdlc_state.refreeze_draft as refreeze

    repo = frozen(change)
    put(repo, "elsewhere.md", "# Solution\n")
    (repo / DOC).parent.mkdir(parents=True)
    os.symlink("../../elsewhere.md", repo / DOC)
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    assert refused(repo) == f"{DOC} is a symbolic link or not a regular file"
    (repo / DOC).unlink()
    put(repo, DOC, f"# Solution\n\n{'x' * 200}\n")
    commit(repo, "docs: a long architecture")
    review_and_approve(repo, "c2")
    monkeypatch.setattr(refreeze, "MAX_FILE_BYTES", 100)
    assert refused(repo) == f"{DOC} is over 100 bytes: a spec file is kilobytes"


def test_a_critic_review_that_names_no_commit_does_not_bind_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    path = f"{CHG}/verdicts/N03-spec.critic-verdict.json"
    draft(repo, {"sdd.md": "# SDD v2\n"})
    review_and_approve(repo)
    put(repo, path, json.dumps({k: v for k, v in json.loads(read(repo, path)).items() if k != "reviewedCommit"}))
    commit(repo, "chore: edited by hand")
    assert refused(repo) == f"N03-spec's critic review names no commit of this branch that holds the draft {DRAFT}/"


def test_a_draft_path_with_a_backslash_is_not_a_plain_path(change: Callable[..., Path]) -> None:
    repo = frozen(change)
    draft(repo, {"adr/a\\b.md": "# A\n"})
    review_and_approve(repo)
    assert refused(repo) == (
        f"the draft {DRAFT}/: adr/a\\b.md is not a plain path: a draft path has no empty, ., .. or .git segment"
    )


def test_a_draft_that_leaves_the_stamped_files_alone_keeps_their_chain(change: Callable[..., Path]) -> None:
    repo = frozen(change, stamped=True)
    draft(repo, {"adr/ADR-0002-b.md": "# ADR 2\n"})
    review_and_approve(repo)
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/adr/ADR-0002-b.md") == "# ADR 2\n"


def test_a_drafted_file_whose_own_upstream_is_stale_is_stamped_again_in_the_draft(change: Callable[..., Path]) -> None:
    repo = frozen(change, stamped=True)
    draft(repo, {"sdd.md": front("sdd", "# SDD v2\n", (f"{SPEC}/requirements.md", "a" * 64))})
    review_and_approve(repo)
    assert refused(repo) == (
        f"once the draft is applied, {SPEC}/sdd.md would name {SPEC}/requirements.md at a stale upstream hash: stamp "
        "it again in the draft, then have the draft reviewed and approved again"
    )


def test_a_failed_commit_removes_a_file_the_draft_added_and_puts_it_back_in_the_draft(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    draft(repo, {"adr/ADR-0002-b.md": "# ADR 2\n"})
    review_and_approve(repo)
    put(repo, ".git/index.lock", "")
    with pytest.raises(Exception, match=r"index\.lock"):
        frz(repo, supersede=True)
    (repo / ".git/index.lock").unlink()
    assert not (repo / f"{SPEC}/adr/ADR-0002-b.md").exists()
    assert read(repo, f"{DRAFT}/adr/ADR-0002-b.md") == "# ADR 2\n"


def test_a_blob_read_that_git_refuses_raises(change: Callable[..., Path]) -> None:
    from sdlc_state.git import GitError, safe_git_bytes

    with pytest.raises(GitError, match="cat-file"):
        safe_git_bytes(change(), ["cat-file", "blob", "nope"])


# --- chain stamp on a re-freeze draft (chain.ts `chainStamp`, D-45) --------------------------------------------------


def stamp(repo: Path, file: str, **who: Any) -> dict[str, Any]:
    from sdlc_state.chain import chain_stamp

    return chain_stamp(repo, None, repo, file, catalogue=CATALOGUE, **(who or {"agent": "spec-author", "run_id": "s9"}))


# refreeze-draft.test.ts 207 (the stamp half, and gate verify's chain check after the copy)
def test_chain_stamp_stamps_a_draft_with_the_upstream_it_will_have_once_applied(change: Callable[..., Path]) -> None:
    from sdlc_state.chain import stale_upstreams

    repo = frozen(change, stamped=True)
    draft(repo, {"requirements.md": "# Requirements\n\nREQ-X-001\nREQ-X-002\n", "sdd.md": "# SDD v2\n"})
    for f, agent in (("requirements.md", "requirements-analyst"), ("sdd.md", "spec-author")):
        stamp(repo, f"{DRAFT}/{f}", agent=agent, run_id=f"{agent}-2")
    stamped = read(repo, f"{DRAFT}/sdd.md")
    # the spec folder's path, hashed from the draft's own requirements.md
    assert f"path: {SPEC}/requirements.md" in stamped
    assert sha(repo, f"{DRAFT}/requirements.md") in stamped
    assert "stage: sdd" in stamped and "agentRunId: spec-author-2" in stamped
    commit(repo, "docs(spec): stamp the draft\n\nHarness-Node: N03-spec")
    review_and_approve(repo)
    frz(repo, supersede=True)
    assert read(repo, f"{SPEC}/sdd.md") == stamped
    assert stale_upstreams(repo, "CHG-0001") == []
    assert verified(repo, "chain") == []


# refreeze-draft.test.ts 244
@pytest.mark.parametrize(
    ("file", "why"),
    [
        (f"{DRAFT}/intent.md", "is not a chain artifact of CHG-0001 in a re-freeze draft"),
        (f"{DRAFT}/adr/ADR-0002-b.md", "is not a chain artifact of CHG-0001 in a re-freeze draft"),
        ("docs/proposals/CHG-0001/notes/sdd.md", "is not a chain artifact of CHG-0001 (requirements.md"),
        ("docs/proposals/CHG-0002/supersede-1/sdd.md", "is not a chain artifact of CHG-0001 (requirements.md"),
    ],
)
def test_chain_stamp_refuses_a_draft_file_not_requirements_or_sdd_or_a_folder_not_a_draft(
    change: Callable[..., Path], file: str, why: str
) -> None:
    from sdlc_state.errors import RefusedError

    repo = frozen(change)
    draft(repo, {"intent.md": "# I\n", "adr/ADR-0002-b.md": "# ADR 2\n", "sdd.md": "# S\n"})
    put(repo, "docs/proposals/CHG-0001/notes/sdd.md", "# S\n")
    with pytest.raises(RefusedError) as err:
        stamp(repo, file)
    assert why in str(err.value)


# refreeze-draft.test.ts 553
def test_chain_stamp_refuses_a_frozen_spec_file_also_through_a_draft_folder_linked_to_the_spec(
    change: Callable[..., Path],
) -> None:
    from sdlc_state.errors import RefusedError

    repo = frozen(change)
    with pytest.raises(RefusedError, match=r"sdd\.md is frozen.*docs/proposals/CHG-0001/supersede-1/sdd\.md"):
        stamp(repo, f"{SPEC}/sdd.md")
    (repo / "docs/proposals/CHG-0001").mkdir(parents=True)
    (repo / DRAFT).symlink_to("../../specs/CHG-0001")
    with pytest.raises(RefusedError):
        stamp(repo, f"{DRAFT}/sdd.md")
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD\n"


# refreeze-draft.test.ts 687
def test_chain_stamp_refuses_a_spec_file_while_the_plan_names_a_freeze_record_that_is_missing(
    change: Callable[..., Path],
) -> None:
    from sdlc_state.errors import RefusedError

    repo = frozen(change)
    os.remove(repo / RECORD)
    with pytest.raises(RefusedError, match=r"cannot be read.*restore it"):
        stamp(repo, f"{SPEC}/sdd.md", author=["@po"])
    assert read(repo, f"{SPEC}/sdd.md") == "# SDD\n"


# refreeze-draft.test.ts 696
def test_the_solution_architecture_follows_a_draft_only_once_the_spec_is_frozen(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n")
    put(repo, f"{DRAFT}/requirements.md", "# A stray draft\n")
    put(repo, DOC, "# Solution\n")
    stamp(repo, DOC, author=["@arch"])
    doc = read(repo, DOC)
    assert sha(repo, f"{SPEC}/requirements.md") in doc
    assert sha(repo, f"{DRAFT}/requirements.md") not in doc


# D-45 (1), chain.ts: once frozen, the solution architecture follows the next draft's requirements.md
def test_the_solution_architecture_follows_the_drafts_requirements_once_the_spec_is_frozen(
    change: Callable[..., Path],
) -> None:
    repo = frozen(change)
    draft(repo, {"requirements.md": "# Requirements\n\nREQ-X-002\n"})
    put(repo, DOC, "# Solution\n")
    stamp(repo, DOC, author=["@arch"])
    assert sha(repo, f"{DRAFT}/requirements.md") in read(repo, DOC)
