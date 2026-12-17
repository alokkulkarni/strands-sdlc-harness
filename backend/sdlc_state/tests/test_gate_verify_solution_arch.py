"""gate verify's solution-architecture checks (carried SDD 02 §13, D-44 (5), (7), (13); REQ-GOV-010).

Ported from sdlc-harness `21adf8c` `packages/cli/test/solution-arch.test.ts`: the gate verify halves of 192, 346, 377,
395 and 820 (513's is `test_solution_arch.py`'s, beside its plan complete half). Upstream's `underRelease` assertions
are left out: gate verify under a release comes with releases (M13).

The render check (`renderProblems`) reads the PDF and DOCX that `docs render` records in the change's evidence index
(`test_solution_render.py` records them); here a change that touched docs/architecture/ with no render fails, and its
refusal of a change with no solution.md (820) is ported.
Upstream's hint "then harness freeze --supersede" names the re-freeze, a typed tool from M06 (D-51), as "the re-freeze
(--supersede)".
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from github_fake import FakeGitHub
from scratch import IDENTITY, git, put, read
from sdlc_state.chain import chain_stamp
from sdlc_state.gate_verify import gate_verify
from test_freeze import RECORD, SPEC, approve, commit, drafted, frz, head, review, through_spec
from test_plan_claim import CATALOGUE

DOC = "docs/architecture/solution.md"
POST_FREEZE = (
    "changes docs/architecture/ after the freeze: the approval covered the architecture as frozen; re-freeze: new "
    "critic reviews of the solution-arch and spec nodes, a new spec-freeze-approval, then the re-freeze (--supersede)"
)
RENDER = re.compile(
    r"chain: docs/architecture/ changed in this change but its render solution-[0-9a-f]{12}\.pdf and "
    r"solution-[0-9a-f]{12}\.docx is not in the evidence: render docs/architecture/solution\.md to PDF and DOCX and "
    r"commit the change's evidence"
)
pytestmark = pytest.mark.usefixtures("no_actor")
_refs = iter(range(2, 1_000_000))


def verify(repo: Path, gate: str) -> list[str]:
    return gate_verify(repo, None, catalogue=CATALOGUE, github=FakeGitHub(), gate=gate)


def commits(failures: list[str]) -> list[str]:
    """The commit each post-freeze failure names (upstream's `x.slice(16, 28)`)."""
    return sorted(f[16:28] for f in failures)


def designed(change: Callable[..., Path]) -> Path:
    """A change whose spec and solution architecture are committed, reviewed, approved and frozen."""
    repo = drafted(change)
    put(repo, DOC, "# Solution\n")
    commit(repo, "docs: the architecture")
    through_spec(repo)
    review(repo, "N03-spec", "spec-author")
    approve(repo)
    frz(repo)
    return repo


def amend(repo: Path, text: str, message: str) -> str:
    put(repo, DOC, text)
    commit(repo, message)
    return head(repo)[:12]


def merge(repo: Path, other: str, *extra: str) -> None:
    git(repo, *IDENTITY, "merge", "-q", "--no-edit", *extra, other)


# solution-arch.test.ts 346 (gate verify's half)
def test_a_later_commit_changing_the_architecture_fails_verify_until_a_re_freeze(change: Callable[..., Path]) -> None:
    repo = designed(change)
    assert verify(repo, "spec-integrity") == []
    amended = amend(repo, "# Solution\n\namended after the freeze\n", "docs: amend")
    assert verify(repo, "spec-integrity") == [f"spec-integrity: {amended} {POST_FREEZE}"]
    # the re-freeze: new reviews and a new approval of the amended commit
    review(repo, "N05-solution-arch", "drawio-architect", "c-arch2")
    review(repo, "N03-spec", "spec-author", "c2")
    approve(repo, f"https://github.com/o/r/pull/1#pullrequestreview-{next(_refs)}")
    frz(repo, supersede=True)
    assert verify(repo, "spec-integrity") == []


# solution-arch.test.ts 377
def test_the_anchor_is_the_commit_that_wrote_the_current_freeze_record(change: Callable[..., Path]) -> None:
    repo = designed(change)
    amended = amend(repo, "# Solution\n\namended after the freeze\n", "docs: amend")
    record = read(repo, RECORD)
    put(repo, RECORD, f"{record} ")
    commit(repo, "chore: touch the record (fixture)")
    put(repo, RECORD, record)
    commit(repo, "chore: restore the record (fixture)")
    assert commits(verify(repo, "spec-integrity")) == [amended]


# solution-arch.test.ts 395
def test_a_clean_merge_of_the_base_does_not_count_a_conflict_resolved_in_the_merge_does(
    change: Callable[..., Path],
) -> None:
    repo = designed(change)
    branch = git(repo, "branch", "--show-current")
    # another change lands a view on develop: merging it cleanly takes develop's tree for docs/architecture/
    git(repo, "switch", "-q", "develop")
    put(repo, "docs/architecture/drawio/payments.drawio", "<mxfile/>\n")
    commit(repo, "docs: another change's view")
    git(repo, "switch", "-q", branch)
    merge(repo, "develop")
    assert verify(repo, "spec-integrity") == []
    # another change amends the same document in another place: git merges the file cleanly, which does not count
    longer = amend(repo, "# Solution\n\n1\n2\n3\n4\n5\n6\n7\n8\n", "docs: longer document (fixture)")
    git(repo, "switch", "-q", "develop")
    merge(repo, branch)
    amend(repo, "# Solution\n\n1\n2\n3\n4\n5\n6\n7\n8\n\n## 11. Changes\n- another change\n", "docs: section 11")
    git(repo, "switch", "-q", branch)
    section_one = amend(repo, "# Solution v2\n\n1\n2\n3\n4\n5\n6\n7\n8\n", "docs: this change's section 1")
    merge(repo, "develop")
    assert read(repo, DOC).startswith("# Solution v2") and "another change" in read(repo, DOC)
    # develop merged this branch at `longer`, so that commit is the base's now; this change's own edit counts
    assert commits(verify(repo, "spec-integrity")) == [section_one]
    assert longer != section_one
    # a hand edit folded into a clean merge (an evil merge) counts
    git(repo, "switch", "-q", "develop")
    put(repo, "docs/architecture/drawio/cards.drawio", "<mxfile/>\n")
    commit(repo, "docs: a third view")
    git(repo, "switch", "-q", branch)
    git(repo, *IDENTITY, "merge", "-q", "--no-commit", "develop")
    put(repo, "docs/architecture/drawio/cards.drawio", "<mxfile>edited in the merge</mxfile>\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "--no-edit")
    evil = head(repo)[:12]
    assert commits(verify(repo, "spec-integrity")) == sorted([evil, section_one])
    # develop and this change both edit the document: the person resolves the conflict in the merge
    git(repo, "switch", "-q", "develop")
    amend(repo, "# Solution (develop)\n", "docs: develop's amendment")
    git(repo, "switch", "-q", branch)
    put(repo, "README.md", "# product\n\nfeature work\n")
    commit(repo, "feat: work")
    own = amend(repo, "# Solution\n\nthis change\n", "docs: this change's edit")
    with pytest.raises(Exception):  # noqa: B017 - the conflict
        merge(repo, "develop")
    put(repo, DOC, "# Solution (develop)\n\nthis change\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "--no-edit")
    resolved = head(repo)[:12]
    assert commits(verify(repo, "spec-integrity")) == sorted([resolved, own, evil, section_one])


# solution-arch.test.ts 192 (gate verify's half; chain stamp's is test_chain.py's)
def test_a_changed_requirements_file_makes_the_stamped_architecture_stale(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, f"{SPEC}/requirements.md", "# Requirements\n")
    put(repo, DOC, "---\ntitle: Accounts — solution architecture\n---\n\n# Accounts\n")
    chain_stamp(repo, None, repo, DOC, catalogue=CATALOGUE, author=["@arch"])
    commit(repo, "docs: architecture")

    def named() -> list[str]:
        return [f for f in verify(repo, "chain") if f.startswith(f"chain: {DOC} names")]

    assert named() == []
    put(repo, f"{SPEC}/requirements.md", "# Requirements v2\n")
    stale = named()
    assert len(stale) == 1, stale
    assert stale[0].startswith(f"chain: {DOC} names {SPEC}/requirements.md at ")
    assert ", which has changed" in stale[0]


# solution-arch.test.ts 820
def test_a_change_that_touches_docs_architecture_without_a_solution_md_cannot_be_checked(
    change: Callable[..., Path],
) -> None:
    repo = change()
    put(repo, "docs/architecture/drawio/x.drawio", "<mxfile/>")
    commit(repo, "docs: a view")
    assert verify(repo, "chain") == [
        f"chain: {DOC} is missing, so its render cannot be checked: write the solution architecture there "
        "(drawio-architect), or keep other files out of docs/architecture/"
    ]


# solution-arch.test.ts:639, its first gate verify: a change that touches docs/architecture/ needs the head's render
def test_a_change_that_touches_docs_architecture_fails_its_render_check_until_it_is_rendered(
    change: Callable[..., Path],
) -> None:
    repo = change()
    assert verify(repo, "chain") == []
    put(repo, DOC, "# Accounts\n")
    commit(repo, "docs: architecture")
    [failure] = verify(repo, "chain")
    assert RENDER.fullmatch(failure)
    assert not any(RENDER.fullmatch(f) for f in verify(repo, "spec-integrity"))


# solution-arch.test.ts 490, gate verify's reading: a base that is not here fails each check that compares with it
def test_the_architecture_checks_fail_when_the_base_is_not_here(change: Callable[..., Path]) -> None:
    from test_plan_claim import edit

    repo = designed(change)
    edit(repo, lambda p: p.update(baseBranch="gone"), "chore: base gone (fixture)")
    missing = (
        "gone is not here: fetch it (git fetch origin gone) so the solution architecture's checks can compare this "
        "change with it"
    )
    assert f"spec-integrity: {missing}" in verify(repo, "spec-integrity")
    assert f"chain: {missing}" in verify(repo, "chain")


# not upstream's (CLAUDE.md rule 21): a merge git cannot recompute is reported, never read as unchanged
def test_a_merge_git_cannot_recompute_fails_the_post_freeze_check(
    change: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    import sdlc_state.solution_arch as solution_arch

    repo = designed(change)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    put(repo, "README.md", "# product\n\nanother change\n")
    commit(repo, "docs: another change")
    git(repo, "switch", "-q", branch)
    merge(repo, "develop")
    merged = head(repo)[:12]
    monkeypatch.setattr(solution_arch, "_merge_tree", lambda root, parents: None)
    assert verify(repo, "spec-integrity") == [
        f"spec-integrity: git cannot recompute merge {merged} to judge whether it changes docs/architecture/: fetch "
        "the full history (git fetch --unshallow) and use git 2.40 or later"
    ]


# not upstream's (CLAUDE.md rule 21): the post-freeze check is judged from the commit that wrote the record
def test_a_freeze_record_that_is_not_in_head_fails_the_post_freeze_check(change: Callable[..., Path]) -> None:
    repo = designed(change)
    git(repo, "rm", "-q", "-f", RECORD)
    commit(repo, "chore: lose the record (fixture)")
    found = verify(repo, "spec-integrity")
    assert (
        f"spec-integrity: {RECORD} is not in HEAD: restore the freeze record (the post-freeze check is judged from "
        "the commit that wrote it)"
    ) in found, found


# not upstream's (CLAUDE.md rule 19): recomputing a merge never runs a merge driver the change's .gitattributes names
def test_recomputing_a_merge_never_runs_a_merge_driver_the_change_names(change: Callable[..., Path]) -> None:
    repo = designed(change)
    branch = git(repo, "branch", "--show-current")
    git(repo, "switch", "-q", "develop")
    put(repo, "notes.md", "1\n2\n3\n4\n5\n6\n")
    commit(repo, "docs: notes")
    git(repo, "switch", "-q", branch)
    merge(repo, "develop")
    put(repo, ".gitattributes", "notes.md merge=planted\n")
    put(repo, "notes.md", "1\n2\n3\n4\n5\nsix\n")
    commit(repo, "docs: this change's notes")
    git(repo, "switch", "-q", "develop")
    put(repo, "notes.md", "one\n2\n3\n4\n5\n6\n")
    commit(repo, "docs: another change's notes")
    git(repo, "switch", "-q", branch)
    merge(repo, "develop")
    ran = repo.parent / "driver-ran"
    git(repo, "config", "merge.planted.driver", f"touch {ran}")
    assert verify(repo, "spec-integrity") == []
    assert not ran.exists()
