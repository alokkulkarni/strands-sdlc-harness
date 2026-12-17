"""A change's current traceability and its attachment index, as the conformance register reads them (REQ-GOV-009,
REQ-ORC-005; carried SDD 02 §13, DEV-114, DEV-195, DEV-207).

Ported from sdlc-harness `21adf8c`, the read halves at the library level (`evidence build` and `evidence attach`, whose
cases these are upstream, are `test_evidence_build.py` and `test_evidence_attach.py`): `trace-rereview.test.ts` 232 and
244 and `evidence-review.test.ts` 250 (`currentTraceability`), `evidence.test.ts` 265 and `evidence-replaces.test.ts`
247 and 350 (`readIndex`, through `replacedAttachments`). The index and its records are written as `evidence attach`
leaves them. The rest are coverage top-ups of the index's own rules, each marked.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from scratch import IDENTITY, git, put
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.evidence import current_traceability, read_index, replaced_attachments

pytestmark = pytest.mark.usefixtures("no_actor")

CHANGE = "CHG-0001"
CHG = f".harness/changes/{CHANGE}"
NODE = "N02-requirements"
P = f"{CHG}/evidence/test-report"
RED = '<testsuite failures="1"><testcase name="AC-1 lists"><failure/></testcase></testsuite>\n'


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


def traceability(repo: Path, head: str | None = None, **extra: object) -> None:
    t = {
        "schemaVersion": 2,
        "changeId": CHANGE,
        "base": git(repo, "rev-parse", "develop"),
        "head": git(repo, "rev-parse", "HEAD") if head is None else head,
        "requirements": [],
        "unmappedHunks": [],
        **extra,
    }
    put(repo, f"{CHG}/traceability.json", json.dumps(t))


def current(repo: Path, **options: bool) -> object:
    return current_traceability(repo, CHG, **options)


# trace-rereview.test.ts 232 (the traceability half of evidence build)
def test_a_committed_traceability_stays_current_while_only_harness_and_docs_change(change: Callable[..., Path]) -> None:
    repo = change()
    assert current(repo) is None
    traceability(repo)
    commit(repo, "chore: traceability")
    put(repo, "docs/notes.md", "# Notes\n")
    commit(repo, "docs: notes")
    assert isinstance(current(repo), dict)
    put(repo, "src/x.ts", "export const x = 1;\n")
    commit(repo, "feat: more code")
    with pytest.raises(RefusedError, match=r"traceability.json is out of date \(code changed after it was built\)$"):
        current(repo)
    # coverage top-up (carried DEV-114): under a release it is only checked for validity
    assert isinstance(current(repo, under_release=True), dict)


# trace-rereview.test.ts 244 and evidence-review.test.ts 250
def test_refuses_a_traceability_that_is_corrupt_or_not_for_this_branch(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, f"{CHG}/traceability.json", "{ broken")
    with pytest.raises(RefusedError, match=r"traceability.json is not valid$"):
        current(repo)
    traceability(repo, head="", schemaVersion=1, base="a")
    with pytest.raises(RefusedError, match=r"traceability.json is not for this branch \(head missing\)$"):
        current(repo)
    traceability(repo, head="0000000", schemaVersion=1, base="a")
    with pytest.raises(RefusedError, match=r"traceability.json is not for this branch \(head 0000000\)"):
        current(repo)
    # coverage top-up: a well-formed head that is no commit of this branch
    traceability(repo, head="f" * 40)
    with pytest.raises(RefusedError, match=r"is not for this branch \(head f{40}\)"):
        current(repo)


def entry(name: str, **extra: str) -> dict[str, str]:
    return {"kind": "test-report", "path": f"{P}/{name}", **extra}


def index(repo: Path, entries: object) -> None:
    put(repo, f"{CHG}/evidence/attachments.json", json.dumps(entries))


# evidence.test.ts 265 (the read half: never read through a linked index)
def test_never_reads_a_linked_attachments_index(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    outside = tmp_path / "outside-index" / "list.json"
    outside.parent.mkdir()
    outside.write_text("[]\n")
    (repo / f"{CHG}/evidence").mkdir(parents=True)
    (repo / f"{CHG}/evidence/attachments.json").symlink_to(outside)
    with pytest.raises(UsageError, match=r"attachments\.json is a link or not a file"):
        replaced_attachments(repo, CHANGE)
    assert outside.read_text() == "[]\n"
    # coverage top-up: a folder in its place is no file either
    (repo / f"{CHG}/evidence/attachments.json").unlink()
    (repo / f"{CHG}/evidence/attachments.json").mkdir()
    with pytest.raises(UsageError, match=r"is a link or not a file"):
        replaced_attachments(repo, CHANGE)


# evidence-replaces.test.ts 247 (the read half)
def test_a_record_whose_replaces_names_no_attachment_is_refused(change: Callable[..., Path]) -> None:
    repo = change()
    put(repo, f"{P}/{NODE}.report.xml", RED)
    index(repo, [entry(f"{NODE}.report.xml", replaces=f"{P}/{NODE}.gone.xml")])
    with pytest.raises(UsageError, match=r"replaces .*N02-requirements\.gone\.xml, which is not attached"):
        replaced_attachments(repo, CHANGE)


# evidence-replaces.test.ts 350 (the read half)
def test_an_index_that_replaces_one_copy_twice_names_both_one_that_replaces_another_nodes_copy_is_invalid(
    change: Callable[..., Path],
) -> None:
    repo = change()
    for f in ("report", "a", "b"):
        put(repo, f"{P}/{NODE}.{f}.xml", RED.replace("lists", f))
    report = f"{P}/{NODE}.report.xml"
    index(
        repo,
        [entry(f"{NODE}.report.xml"), entry(f"{NODE}.a.xml", replaces=report), entry(f"{NODE}.b.xml", replaces=report)],
    )
    with pytest.raises(
        UsageError,
        match=r"N02-requirements\.report\.xml is replaced twice, by .*N02-requirements\.a\.xml and "
        r".*N02-requirements\.b\.xml: keep the newest round's",
    ):
        replaced_attachments(repo, CHANGE)
    put(repo, f"{P}/N03-spec.other.xml", RED)
    index(
        repo,
        [
            entry(f"{NODE}.report.xml"),
            entry(f"{NODE}.a.xml", replaces=f"{P}/N03-spec.other.xml"),
            entry(f"{NODE}.b.xml"),
            entry("N03-spec.other.xml"),
        ],
    )
    with pytest.raises(UsageError, match=r"not a valid attachment list"):
        replaced_attachments(repo, CHANGE)


# coverage top-up (evidence.ts `readIndex`, `validEntry`): the replaced copies; a node worktree's own records; an entry
# with unknown keys, a description that is not text, a missing copy, a replacement of itself, an unknown kind; and a
# copy attached without --node, which any node's later round may replace
def test_the_index_and_the_worktree_records_their_replacements_and_their_rules(change: Callable[..., Path]) -> None:
    repo = change()
    assert replaced_attachments(repo, CHANGE) == set()
    put(repo, f"{P}/{NODE}.r1.xml", RED)
    put(repo, f"{P}/{NODE}.r2.xml", RED)
    index(repo, [entry(f"{NODE}.r1.xml", description="round 1")])
    record = f"{CHG}/evidence/index/test-report/{NODE}.r2.xml.json"
    put(repo, record, json.dumps(entry(f"{NODE}.r2.xml", replaces=f"{P}/{NODE}.r1.xml")))
    put(repo, f"{CHG}/evidence/index/test-report/README.md", "not a record\n")
    assert replaced_attachments(repo, CHANGE) == {f"{P}/{NODE}.r1.xml"}
    assert [e["path"] for e in read_index(repo, CHANGE)] == [f"{P}/{NODE}.r1.xml", f"{P}/{NODE}.r2.xml"]
    put(repo, record, json.dumps({**entry(f"{NODE}.r2.xml"), "kind": "sbom"}))
    with pytest.raises(
        UsageError, match=r"index/test-report/N02-requirements\.r2\.xml\.json is not a valid attachment"
    ):
        read_index(repo, CHANGE)
    (repo / record).unlink()
    for bad in (
        [{**entry(f"{NODE}.r1.xml"), "extra": 1}],
        [{**entry(f"{NODE}.r1.xml"), "description": 5}],
        [entry(f"{NODE}.missing.xml")],
        [entry(f"{NODE}.r1.xml", replaces=f"{P}/{NODE}.r1.xml")],
        [{**entry(f"{NODE}.r1.xml"), "kind": "photo"}],
        [{"kind": "test-report"}],
        {"not": "a list"},
    ):
        index(repo, bad)
        with pytest.raises(UsageError, match=r"not a valid attachment list"):
            read_index(repo, CHANGE)
    put(repo, f"{P}/report.xml", RED)
    index(repo, [entry("report.xml"), entry(f"{NODE}.r1.xml", replaces=f"{P}/report.xml")])
    assert replaced_attachments(repo, CHANGE) == {f"{P}/report.xml"}
    # with a plan that cannot be read, every copy is some node's: no node replaces another's
    put(repo, f"{CHG}/plan.json", "{ broken")
    with pytest.raises(UsageError, match=r"not a valid attachment list"):
        read_index(repo, CHANGE)
    put(repo, f"{CHG}/plan.json", '{"nodes": 5}')
    with pytest.raises(UsageError, match=r"not a valid attachment list"):
        read_index(repo, CHANGE)


# security review (CLAUDE.md 19 and 21, repository content is data): a traceability or an attachment record reached
# through a committed symbolic link is never read: it is not valid, never taken as the change's own
def test_never_reads_a_traceability_that_is_a_link(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    traceability(repo)
    outside = tmp_path / "traceability.json"
    (repo / f"{CHG}/traceability.json").rename(outside)
    (repo / f"{CHG}/traceability.json").symlink_to(outside)
    commit(repo, "chore: a link (fixture)")
    with pytest.raises(RefusedError, match=r"traceability\.json is not valid$"):
        current(repo)


def test_never_reads_a_record_in_a_linked_index_folder(change: Callable[..., Path], tmp_path: Path) -> None:
    repo = change()
    put(repo, f"{P}/{NODE}.report.xml", RED)
    outside = tmp_path / "outside-records"
    outside.mkdir()
    (outside / f"{NODE}.report.json").write_text(json.dumps(entry(f"{NODE}.report.xml")))
    (repo / f"{CHG}/evidence/index").mkdir(parents=True)
    (repo / f"{CHG}/evidence/index/test-report").symlink_to(outside)
    commit(repo, "chore: a link (fixture)")
    with pytest.raises(
        UsageError, match=rf"index/test-report/{NODE}\.report\.json is not a valid attachment record .*restore it"
    ):
        replaced_attachments(repo, CHANGE)
