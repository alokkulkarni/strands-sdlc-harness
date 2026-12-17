"""The solution architecture's render, its record and check halves (carried SDD 02 §13, SDD 07 §5, D-44 (13);
REQ-AGT-010): the render hash over the markdown and the PNGs it embeds, the embeds it refuses, the PDF and DOCX pair
recorded in the change's evidence index, and gate verify's check that the head's pair is there.

Ported from sdlc-harness `21adf8c` `packages/cli/test/solution-arch.test.ts` 609, and the record and check halves of
639, 730 (the embed refusals, through the render hash the render computes first) and 793 (the record's link refusals).
Not here: the render's run (pandoc, the Playwright CLI, their temporary files and tool lookup), which waits with the
draw.io export; this file writes the pair the run would write, then records it. The hints name no command (D-51).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from scratch import IDENTITY, git, onboarded, put, read
from sdlc_state.errors import UsageError
from sdlc_state.evidence import record_solution_render
from sdlc_state.plan_create import PlanCreateOptions, plan_create
from sdlc_state.solution_arch import embedded_pngs, render_hash
from test_gate_verify_solution_arch import verify
from test_plan_claim import CATALOGUE

pytestmark = pytest.mark.usefixtures("no_actor")

DOC = "docs/architecture/solution.md"
PNG = "docs/architecture/png/accounts-containers.png"
CHG = ".harness/changes/CHG-0001"
EV = f"{CHG}/evidence/solution-architecture"
INDEX = f"{CHG}/evidence/attachments.json"
EMBED_RULE = "embed only PNGs under docs/architecture/ (![alt](png/<name>.png))"
FIX = "render docs/architecture/solution.md to PDF and DOCX and commit the change's evidence"


def commit(repo: Path, message: str) -> None:
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", message)


@pytest.fixture
def with_document(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Upstream's `withDocument`: a change whose solution architecture embeds one PNG, committed."""
    repo, _ = onboarded(tmp_path, remote=False)
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    plan_create(repo, PlanCreateOptions(title="X", requested_by="@dev"), catalogue=CATALOGUE)
    put(repo, DOC, "# Accounts\n\n![Containers](png/accounts-containers.png)\n")
    put(repo, PNG, "png bytes")
    commit(repo, "docs: architecture")
    return repo


def worktree(repo: Path) -> Callable[[str], bytes | None]:
    return lambda p: (repo / p).read_bytes() if (repo / p).is_file() else None


def rendered(repo: Path) -> tuple[str, list[str]]:
    """What the render's run leaves: the pair named with the working tree's render hash, the earlier pair removed;
    then recorded."""
    r = render_hash(worktree(repo))
    assert "hash" in r, r
    if (repo / EV).is_dir():
        for f in os.listdir(repo / EV):
            (repo / EV / f).unlink()
    pair = [f"{EV}/solution-{r['hash']}.pdf", f"{EV}/solution-{r['hash']}.docx"]
    for p in pair:
        put(repo, p, f"{p.rsplit('.', 1)[1]} of {read(repo, DOC)}")
    record_solution_render(repo, "CHG-0001", pair)
    return r["hash"], pair


# solution-arch.test.ts:609
def test_hashes_the_markdown_and_the_pngs_it_embeds_in_order_deduplicated() -> None:
    # markdown images only (raw HTML is not rendered), as repository paths, in order of first use, deduplicated
    body = '![a](png/a.png) ![b](<png/b.png> "t") ![a](png/a.png) <img src="x.svg">'
    assert embedded_pngs(body) == {"pngs": ["docs/architecture/png/a.png", "docs/architecture/png/b.png"]}
    assert embedded_pngs("![s](drawio/s.svg)") == {"problem": f"{DOC} embeds drawio/s.svg: {EMBED_RULE}"}
    files = {DOC: b"![a](png/a.png)", "docs/architecture/png/a.png": b"A"}
    h = hashlib.sha256(b"![a](png/a.png)" + b"\0docs/architecture/png/a.png\0" + b"A").hexdigest()[:12]
    assert render_hash(lambda p: files.get(p)) == {"hash": h, "pngs": ["docs/architecture/png/a.png"]}
    files[DOC] = b"![a](../../../x.png)"
    assert render_hash(lambda p: files.get(p)) == {"problem": f"{DOC} embeds ../../../x.png: {EMBED_RULE}"}
    files[DOC] = b"![a](png/missing.png)"
    missing = f"{DOC} embeds docs/architecture/png/missing.png, which is missing"
    assert render_hash(lambda p: files.get(p)) == {"problem": missing}
    assert render_hash(lambda p: None) == {"problem": f"{DOC} is missing"}


# solution-arch.test.ts:730, the embeds the render refuses (its hash comes first)
@pytest.mark.parametrize(
    ("body", "why"),
    [
        ("![x](https://example.com/x.png)", r"embeds https://example\.com/x\.png: embed only PNGs"),
        ("![x](/etc/x.png)", r"embeds /etc/x\.png: embed only PNGs"),
        ("![x](../../x.png)", r"embeds \.\./\.\./x\.png: embed only PNGs"),
        ("![x](drawio/x.svg)", r"embeds drawio/x\.svg: embed only PNGs"),
        ("![x][ref]\n\n[ref]: png/accounts-containers.png", r"an image the render cannot check"),
        ("![a [b] c](png/accounts-containers.png)", r"an image the render cannot check"),
        ("![x](png/%zz.png)", r"embed only PNGs under docs/architecture/"),
        ("![x](png/..%2F..%2Fx.png)", r"embed only PNGs under docs/architecture/"),
        ("![x](png/a.png#frag)", r"embed only PNGs under docs/architecture/"),
        ("![x](png/a.png?v=1)", r"embed only PNGs under docs/architecture/"),
        # brackets or a backslash in the alt text, or a space in the target, make pandoc read another image
        ("![a [b](png/accounts-containers.png)](/etc/passwd)", r"an image the render cannot check"),
        ("![a [b](png/accounts-containers.png)](http://evil.example/x.png)", r"an image the render cannot check"),
        ("![a\\](png/accounts-containers.png)](/etc/passwd)", r"an image the render cannot check"),
        ("![a](png/accounts-containers.png evil.png)", r"an image the render cannot check"),
        ("![a](<png/accounts-containers.png> evil)", r"an image the render cannot check"),
    ],
)
def test_refuses_embeds_it_cannot_check(body: str, why: str) -> None:
    files = {DOC: f"# Accounts\n\n{body}\n".encode(), PNG: b"png bytes"}
    r = render_hash(lambda p: files.get(p))
    assert "problem" in r and re.search(why, r["problem"]), r


# solution-arch.test.ts:730, its frontmatter half: the frontmatter is chain metadata, never read as markdown
def test_the_frontmatter_is_hashed_but_never_read_for_embeds() -> None:
    doc = '---\ntitle: "![x](config.json)"\ncss: config.json\n---\n\n# Accounts\n\n<iframe src="file:///x"></iframe>\n'
    r = render_hash(lambda p: doc.encode() if p == DOC else None)
    assert r == {"hash": hashlib.sha256(doc.encode()).hexdigest()[:12], "pngs": []}


# solution-arch.test.ts:639, the record and check halves
def test_records_the_pdf_and_docx_and_gate_verify_wants_the_heads_pair(with_document: Path) -> None:
    repo = with_document
    h, pair = rendered(repo)
    assert re.fullmatch(r"[0-9a-f]{12}", h)
    index = json.loads(read(repo, INDEX))
    assert [(e["kind"], e["path"]) for e in index] == [("solution-architecture", p) for p in pair]
    assert [e["description"] for e in index] == [
        "the solution architecture rendered by docs render (PDF)",
        "the solution architecture rendered by docs render (DOCX)",
    ]
    commit(repo, "chore: render")
    assert verify(repo, "chain") == []
    # an edit makes the render stale until it is rendered again, which replaces the pair
    put(repo, DOC, "# Accounts v2\n\n![Containers](png/accounts-containers.png)\n")
    commit(repo, "docs: v2")
    stale = render_hash(worktree(repo))
    assert verify(repo, "chain") == [
        f"chain: docs/architecture/ changed in this change but its render solution-{stale['hash']}.pdf and "
        f"solution-{stale['hash']}.docx is not in the evidence: {FIX}"
    ]
    _, again = rendered(repo)
    assert sorted(os.listdir(repo / EV)) == sorted(p.rsplit("/", 1)[1] for p in again)
    assert [e["path"] for e in json.loads(read(repo, INDEX))] == again
    commit(repo, "chore: render again")
    assert verify(repo, "chain") == []


# solution-arch.test.ts:639: a recorded copy that is gone makes the index unreadable, which fails the check (fails
# closed, as upstream's renderProblems returns readIndex's refusal)
def test_a_recorded_copy_that_is_gone_fails_the_render_check(with_document: Path) -> None:
    repo = with_document
    _, pair = rendered(repo)
    (repo / pair[1]).unlink()
    commit(repo, "chore: render, half of it")
    assert verify(repo, "chain") == [
        f"chain: {INDEX} is not a valid attachment list (or a copy is missing); restore it from git"
    ]


# solution-arch.test.ts:793, the record's half: it never writes through a link planted at its record paths
def test_the_record_never_writes_through_a_link(with_document: Path, tmp_path: Path) -> None:
    repo = with_document
    _, pair = rendered(repo)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    records = repo / CHG / "evidence/index/solution-architecture"
    records.parent.mkdir(parents=True, exist_ok=True)
    records.symlink_to(outside)
    with pytest.raises(UsageError, match=r"evidence/index/solution-architecture is a link or not a folder"):
        record_solution_render(repo, "CHG-0001", pair)
    assert sorted(os.listdir(outside)) == ["keep.txt"]
    records.unlink()
    (outside / "list.json").write_text("[]\n")
    (repo / INDEX).unlink()
    (repo / INDEX).symlink_to(outside / "list.json")
    with pytest.raises(UsageError, match=r"evidence/attachments\.json is a link or not a file"):
        record_solution_render(repo, "CHG-0001", pair)
    assert (outside / "list.json").read_text() == "[]\n"


# Beyond upstream (CLAUDE.md rule 19): a link at evidence/index, above the records folder, is refused before anything
# is listed or removed (the security review of this PR)
def test_the_record_never_removes_through_a_linked_index_folder(with_document: Path, tmp_path: Path) -> None:
    repo = with_document
    _, pair = rendered(repo)
    outside = tmp_path / "outside"
    (outside / "solution-architecture").mkdir(parents=True)
    (outside / "solution-architecture" / "keep.json").write_text("keep")
    (repo / CHG / "evidence/index").symlink_to(outside)
    with pytest.raises(UsageError, match=r"evidence/index/solution-architecture is reached through a symbolic link"):
        record_solution_render(repo, "CHG-0001", pair)
    assert (outside / "solution-architecture" / "keep.json").read_text() == "keep"


# recordSolutionRender: every other entry must still be valid, or nothing is written
def test_the_record_refuses_an_index_it_cannot_keep(with_document: Path) -> None:
    repo = with_document
    _, pair = rendered(repo)
    put(repo, INDEX, '[{"kind": "sbom", "path": "nowhere.json"}]\n')
    with pytest.raises(
        UsageError, match=r"is not a valid attachment list \(or a copy is missing\); restore it from git"
    ):
        record_solution_render(repo, "CHG-0001", pair)
    assert read(repo, INDEX) == '[{"kind": "sbom", "path": "nowhere.json"}]\n'
