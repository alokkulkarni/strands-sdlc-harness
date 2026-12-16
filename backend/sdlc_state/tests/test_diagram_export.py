"""The stale-export check of a diagram's PNG and PDF (carried SDD 07 §6, DEV-171, DEV-285; REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/test/diagram.test.ts`, the `--check` halves at the library level:
198, 291, 442, 535, 558, 589, 639, 1237 and 1297. Upstream makes the exports with `harness docs diagram export` and a
fake draw.io; here `exported` writes what that export writes (a PNG header and a one-page PDF of the frame's size, the
manifest with each source's hash and settings). Upstream's hints "(run harness docs diagram export)", "run harness docs
diagram export --check --adopt on its folder, or" and "(harness plan claim <node>, then its reviewer)" are dropped (not
`sdlc` commands, D-51), and "not exported by harness docs diagram export" reads "no export recorded in its folder's
diagram-exports.json". Not ported: the export itself and its cases (116, 172, 232, 314, 338, 358, 500, 579, 628, 656,
680, 703-980, the export halves of 377, 442, 558, 589 and 639, 1220, 1153-1212), `--check` without paths (254) and
with settings options (377), and `--adopt` (1066-1150, 1321), which come with `harness docs diagram export` if it is
ever an `sdlc` command; 535's `exportSettings` case reads the options. The cases marked "coverage" are this port's own,
and so are those marked "links": a committed file is data (CLAUDE.md rule 19), so a source, an export or a manifest that
is a symbolic link, a FIFO or a device is never read through, and the check says which path it is.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import signal
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from sdlc_state import diagram_export
from sdlc_state.diagram_export import MANIFEST, export_check, pdf_pages, png_size
from sdlc_state.diagram_lint import MAX_BYTES
from sdlc_state.errors import RefusedError, UsageError

ARCH = "docs/architecture"
KNOWLEDGE = "docs/knowledge/diagrams"
SETTINGS = {"border": 20, "scale": 2, "pdf": "crop"}
BACK = "export it again, and when its node is complete record its review again"


def diagram(label: str, more: str = "") -> str:
    """A one-page diagram with one shape at (100, 100), 160 by 80, labelled `label` (upstream's `diagram`)."""
    return (
        f'<mxfile host="test"><diagram id="p1" name="{label}"><mxGraphModel dx="800" dy="600" pageWidth="850" '
        f'pageHeight="1100"><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="v" value="{label}" '
        f'style="rounded=0;whiteSpace=wrap;html=1;" vertex="1" parent="1"><mxGeometry x="100" y="100" width="160" '
        f'height="80" as="geometry"/></mxCell>{more}</root></mxGraphModel></diagram></mxfile>'
    )


MALFORMED = diagram("todo").replace('id="v" value=', 'id="v"value=')


def put(root: Path, path: str, text: str | bytes) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        (root / path).write_bytes(text)
    else:
        (root / path).write_text(text)


def png(width: int, height: int) -> bytes:
    b = bytearray(33)
    b[0:8] = b"\x89PNG\r\n\x1a\n"
    b[8:12] = (13).to_bytes(4, "big")
    b[12:16] = b"IHDR"
    b[16:20] = width.to_bytes(4, "big")
    b[20:24] = height.to_bytes(4, "big")
    return bytes(b)


def pdf(width: float, height: float, pages: int = 1) -> str:
    body = "%PDF-1.7\n"
    for i in range(pages):
        body += f"{i + 3} 0 obj\n<<\n/Type /Page\n/MediaBox [ 0 0 {width:.2f} {height:.2f} ]\n>>\nendobj\n"
    return body + f"1 0 obj\n<<\n/Type /Pages\n/Count {pages}\n>>\nendobj\n%%EOF\n"


def exported(root: Path, base: str, *keys: str, settings: dict[str, Any] | None = SETTINGS) -> None:
    """What the export writes for each source under `base`: the frame (200 by 120 at border 20) as a 2x PNG and a
    one-page PDF in points, and the manifest with the source's hash and its settings."""
    m: dict[str, Any] = {"exports": {}, "exportedWith": {}}
    if settings:
        m["settings"] = settings
    for key in keys:
        name = Path(key).stem
        put(root, f"{base}/png/{name}.png", png(400, 240))
        put(root, f"{base}/pdf/{name}.pdf", pdf(144, 86.4))
        m["exports"][key] = hashlib.sha256((root / base / key).read_bytes()).hexdigest()
        if settings:
            m["exportedWith"][key] = settings
    put(root, f"{base}/{MANIFEST}", json.dumps(m, indent=2))


def stale(root: Path, *paths: str) -> list[dict[str, str]]:
    with pytest.raises(RefusedError) as caught:
        export_check(root, list(paths))
    assert str(caught.value).startswith("stale diagram exports:\n  ")
    result: list[dict[str, str]] = caught.value.details["stale"]
    return result


@contextmanager
def promptly(seconds: float = 5) -> Iterator[None]:
    """Fails the block unless it finishes within `seconds`: a read through a FIFO with no writer would wait forever."""

    def late(signum: int, frame: object) -> None:
        pytest.fail(f"did not finish within {seconds} s: a read blocked")

    previous = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


NOT_REGULAR = "is a symbolic link or not a regular file"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The agent layout (docs/knowledge/diagrams/<name>.drawio) and the harness layout (<dir>/drawio/), exported."""
    put(tmp_path, f"{KNOWLEDGE}/containers.drawio", diagram("containers"))
    put(tmp_path, f"{ARCH}/drawio/a01.drawio", diagram("a01"))
    put(tmp_path, f"{ARCH}/drawio/a02.drawio", diagram("a02"))
    exported(tmp_path, ARCH, "drawio/a01.drawio", "drawio/a02.drawio")
    exported(tmp_path, KNOWLEDGE, "containers.drawio")
    return tmp_path


def test_check_passes_fresh_exports_and_fails_when_a_drawio_changed_after_its_export_or_an_export_is_missing(
    repo: Path,
) -> None:
    # diagram.test.ts:198
    assert export_check(repo, [ARCH]) == 2
    put(repo, f"{ARCH}/drawio/a02.drawio", diagram("a02 edited"))
    assert stale(repo, ARCH) == [{"source": f"{ARCH}/drawio/a02.drawio", "reason": "changed since its export"}]
    put(repo, f"{ARCH}/drawio/a03.drawio", diagram("a03"))
    with pytest.raises(RefusedError) as caught:
        export_check(repo, [ARCH])
    text = str(caught.value)
    assert f"{ARCH}/drawio/a03.drawio: no PNG export" in text
    assert f"{ARCH}/drawio/a03.drawio: no PDF export" in text
    assert f"{ARCH}/drawio/a03.drawio: no export recorded in its folder's diagram-exports.json" in text


def test_check_reports_a_recorded_export_whose_source_is_gone(repo: Path) -> None:
    # diagram.test.ts:291
    os.remove(repo / ARCH / "drawio/a02.drawio")
    assert stale(repo, ARCH) == [
        {"source": f"{ARCH}/drawio/a02.drawio", "reason": "source removed; remove its exports and manifest entry"}
    ]


def test_check_reads_the_png_and_pdf_themselves_and_an_export_without_recorded_settings(repo: Path) -> None:
    # diagram.test.ts:442, the check's half
    exported(repo, ARCH, "drawio/a01.drawio", "drawio/a02.drawio", settings=None)
    assert {
        "source": f"{ARCH}/drawio/a01.drawio",
        "reason": "exported without recorded settings (an older harness, uneven margins): export it again",
    } in stale(repo, ARCH)
    exported(repo, ARCH, "drawio/a01.drawio", "drawio/a02.drawio")
    assert export_check(repo, [ARCH]) == 2
    put(repo, f"{ARCH}/pdf/a02.pdf", pdf(144, 86.4, pages=2))
    put(repo, f"{ARCH}/png/a01.png", "png of a01")
    assert stale(repo, ARCH) == [
        {"source": f"{ARCH}/drawio/a01.drawio", "reason": "the PNG export is not a PNG: export it again"},
        {
            "source": f"{ARCH}/drawio/a02.drawio",
            "reason": "the PDF has 2 pages; a cropped export has 1: export it again",
        },
    ]


def test_reads_only_real_png_and_pdf_headers() -> None:
    # diagram.test.ts:535 (its exportSettings case reads the options, which are not ported)
    assert png_size(b"not a png at all, really not") is None
    header = bytearray(png(0, 0))
    header[12:16] = b"IHDX"
    assert png_size(bytes(header)) is None
    assert png_size(png(0, 0)) is None  # zero by zero
    assert pdf_pages(b"no pdf") is None
    assert pdf_pages(b"%PDF-1.7\n/Type /Pages /Count 0\n") is None
    assert pdf_pages(b"%PDF-1.7\n/Type /Page /MediaBox [ 0 0 0 10 ]\n") is None
    assert pdf_pages(b"%PDF-1.7\n/Type /Page /MediaBox [ -10 -10 90 40 ]\n") == (1, 100, 50)


def test_check_reports_an_unreadable_pdf(repo: Path) -> None:
    # diagram.test.ts:558, the check's half
    put(repo, f"{KNOWLEDGE}/pdf/containers.pdf", "%PDF-1.7\n")
    assert stale(repo, KNOWLEDGE) == [
        {
            "source": f"{KNOWLEDGE}/containers.drawio",
            "reason": "the PDF export has no page that can be read: export it again",
        }
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"border": 1e9, "scale": 2, "pdf": "crop"},
        {"border": 20, "scale": 1e6, "pdf": "crop"},
        {"border": -1, "scale": 2, "pdf": "crop"},
        {"border": 20, "scale": 0, "pdf": "crop"},
        {"border": 20, "scale": 2, "pdf": "fit"},
        {"border": "20", "scale": 2, "pdf": "crop"},  # coverage: a number in a string
        "crop",  # coverage: no object
        None,  # coverage: null is a value, not an absent key
    ],
)
def test_refuses_recorded_settings_out_of_range_naming_the_file(repo: Path, bad: Any) -> None:
    # diagram.test.ts:589: the export reads the folder's settings, --check each export's
    file = f"{ARCH}/{MANIFEST}"
    m = json.loads((repo / file).read_text())
    rule = "is not a border of 0\u2013400, a scale above 0 and at most 8 and a pdf of crop or page"
    put(repo, file, json.dumps({**m, "settings": bad}))
    with pytest.raises(RefusedError, match=f"^{file}: settings {rule}: fix or remove {file}, then export again$"):
        export_check(repo, [ARCH])
    put(repo, file, json.dumps({**m, "exportedWith": {"drawio/a01.drawio": bad}}))
    with pytest.raises(RefusedError, match=f"^{file}: exportedWith drawio/a01.drawio {rule}"):
        export_check(repo, [ARCH])


@pytest.mark.parametrize(
    "text",
    [
        "{ not json",
        "null",
        "[]",
        '{"exports": 7}',
        '{"exports": null}',  # coverage: a key that is there counts, null included
        '{"exportedWith": null}',
        '{"exports": {"drawio/a01.drawio": 7}}',
    ],
)
def test_refuses_a_manifest_that_is_not_json_naming_the_file(repo: Path, text: str) -> None:
    # diagram.test.ts:589
    file = f"{ARCH}/{MANIFEST}"
    put(repo, file, text)
    with pytest.raises(
        RefusedError, match=f"^{file} is not a manifest the export writes: fix or remove it, then export"
    ):
        export_check(repo, [ARCH])


def test_never_reads_an_export_too_large_to_read(repo: Path) -> None:
    # diagram.test.ts:639, the check's half
    os.truncate(repo / KNOWLEDGE / "pdf/containers.pdf", 65 * 1024 * 1024)
    os.truncate(repo / KNOWLEDGE / "png/containers.png", 65 * 1024 * 1024)
    assert [s["reason"] for s in stale(repo, KNOWLEDGE)] == [
        "the PNG export is over 67108864 bytes: export it again",
        "the PDF export is over 67108864 bytes: export it again",
    ]


def recorded(root: Path, source: str) -> None:
    """`source` at docs/knowledge/diagrams/containers.drawio as an older harness recorded it, exports in place."""
    put(root, f"{KNOWLEDGE}/containers.drawio", source)
    exported(root, KNOWLEDGE, "containers.drawio")


def test_check_reports_a_recorded_export_whose_source_is_not_well_formed_with_how_to_fix_it(repo: Path) -> None:
    # diagram.test.ts:1237
    recorded(repo, MALFORMED)
    assert stale(repo, KNOWLEDGE) == [
        {
            "source": f"{KNOWLEDGE}/containers.drawio",
            "reason": "not well-formed XML at line 1, column 179: attributes id and value are not separated by "
            "whitespace: correct it there (or save it again in draw.io and check the diagram is whole), " + BACK,
        }
    ]


def packed(xml: str) -> str:
    deflate = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return base64.b64encode(deflate.compress(quote(xml, safe="").encode()) + deflate.flush()).decode()


def test_check_reports_a_source_over_the_read_limit_and_a_compressed_page_not_well_formed_inside(
    tmp_path: Path,
) -> None:
    # diagram.test.ts:1297
    big, small = tmp_path / "big", tmp_path / "small"
    recorded(big, f"<mxfile>{' ' * (8 * 1024 * 1024)}</mxfile>")
    assert [s["reason"] for s in stale(big, KNOWLEDGE)] == [f"the file is over 8388608 bytes: make it smaller, {BACK}"]
    inner = '<mxGraphModel><root><mxCell id="0"/><mxCell id="1"parent="0"/></root></mxGraphModel>'
    recorded(small, f'<mxfile><diagram id="p" name="model">{packed(inner)}</diagram></mxfile>')
    [reason] = [s["reason"] for s in stale(small, KNOWLEDGE)]
    assert reason.startswith('page "model" (compressed): not well-formed XML at line 1, column ')
    assert ": attributes id and parent are not separated by whitespace: correct it there" in reason


# --- coverage ---------------------------------------------------------------------------------------------------------


def test_compressed_pages_the_export_refuses_are_left_to_it(tmp_path: Path) -> None:
    # coverage: a page that does not unpack (not deflate, cut short, too large) or has no model is the export's to
    # refuse; one that unpacks but is not URI-encoded is read as it is; a long page name is cut in the message
    model = '<mxGraphModel><root><mxCell id="0"/></root></mxGraphModel>'
    deflate = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    whole = deflate.compress(model.encode()) + deflate.flush()
    huge = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    bomb = huge.compress(b" " * (8 * 1024 * 1024 + 1)) + huge.flush()
    for i, page in enumerate(
        [
            "!!!not base64 or deflate!!!",
            base64.b64encode(whole[:5]).decode(),
            base64.b64encode(bomb).decode(),
            packed("<mxfile/>"),
            base64.b64encode(whole).decode().replace("+", "-").replace("/", "_").rstrip("="),
            base64.b64encode(zlib.compress(b"<a>%zz</a>", wbits=-zlib.MAX_WBITS)).decode(),
        ]
    ):
        root = tmp_path / str(i)
        recorded(root, f'<mxfile><diagram id="p" name="p">{page}</diagram></mxfile>')
        assert export_check(root, [KNOWLEDGE]) == 1, i
    bad = '<mxGraphModel><root><mxCell id="0"x="1"/></root></mxGraphModel>%zz'
    raw = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    page = base64.b64encode(raw.compress(bad.encode()) + raw.flush()).decode()
    recorded(tmp_path / "raw", f'<mxfile><diagram id="p" name="{"n" * 100}">{page}</diagram></mxfile>')
    [reason] = [s["reason"] for s in stale(tmp_path / "raw", KNOWLEDGE)]
    assert reason.startswith(f'page "{"n" * 80}\u2026" (compressed): not well-formed XML')
    recorded(tmp_path / "unnamed", f'<mxfile><diagram id="p">{packed(bad)}</diagram></mxfile>')
    [reason] = [s["reason"] for s in stale(tmp_path / "unnamed", KNOWLEDGE)]
    assert reason.startswith('page "1" (compressed): ')


def test_a_pdf_page_not_of_the_pngs_shape_and_a_page_format_export(repo: Path) -> None:
    # coverage: a cropped PDF is one page of the PNG's shape (3% either way); a page-format PDF may be any size
    put(repo, f"{KNOWLEDGE}/pdf/containers.pdf", pdf(144, 60))
    assert [s["reason"] for s in stale(repo, KNOWLEDGE)] == [
        "the PDF page (144 \u00d7 60 pt) is not the PNG's shape (400 \u00d7 240 px): export it again"
    ]
    exported(repo, KNOWLEDGE, "containers.drawio", settings={"border": 20, "scale": 2, "pdf": "page"})
    put(repo, f"{KNOWLEDGE}/pdf/containers.pdf", pdf(144, 60, pages=3))
    assert export_check(repo, [KNOWLEDGE]) == 1
    assert pdf_pages(b"%PDF-1.7\n/Type /Page /MediaBox [ 0 0 1.2.3 4 ]\n") is None
    assert pdf_pages(b"%PDF-1.7\n/Type /Page /MediaBox [ 0 0 " + b"9" * 400 + b" 4 ]\n") == (1, float("inf"), 4)
    assert pdf_pages(b"%PDF-1.7\n/Type /Page /MediaBox [ 0 0 " + b"9" * 30 + b" 4 ]\n") == (1, float("9" * 30), 4)


def test_paths_without_diagrams_are_invalid_usage(repo: Path) -> None:
    # coverage: a path that is not there, a directory without diagrams and a file that is not one
    put(repo, "README.md", "# x\n")
    (repo / "empty").mkdir()
    for path, message in (
        ("nope", "no such path: nope"),
        ("empty", "no .drawio files in empty"),
        ("README.md", "no .drawio files in README.md"),
    ):
        with pytest.raises(UsageError, match=f"^{message}$"):
            export_check(repo, [path])
    assert export_check(repo, [f"{ARCH}/drawio/a01.drawio"]) == 1


# --- links: a committed file is data, never a way to read another -----------------------------------------------------


def test_a_png_export_linked_outside_the_repository_is_stale_and_its_target_is_never_trusted(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    # links: the target is the PNG the export writes, so the check would pass if it read through the link
    outside = tmp_path_factory.mktemp("outside") / "containers.png"
    outside.write_bytes(png(400, 240))
    link = repo / KNOWLEDGE / "png/containers.png"
    link.unlink()
    link.symlink_to(outside)
    with promptly():
        reasons = stale(repo, KNOWLEDGE)
    assert reasons == [
        {
            "source": f"{KNOWLEDGE}/containers.drawio",
            "reason": f"{KNOWLEDGE}/png/containers.png {NOT_REGULAR}: export it again",
        }
    ]


def test_a_source_that_is_a_link_or_a_fifo_is_stale_and_never_read(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    # links: a link to the source as it was exported (its hash recorded), a FIFO and a link to nothing
    source = repo / KNOWLEDGE / "containers.drawio"
    outside = tmp_path_factory.mktemp("outside") / "containers.drawio"
    outside.write_bytes(source.read_bytes())
    source.unlink()
    source.symlink_to(outside)
    fix = "replace it with the diagram file itself, then export it again"
    with promptly():
        reasons = stale(repo, KNOWLEDGE)
    assert reasons == [
        {"source": f"{KNOWLEDGE}/containers.drawio", "reason": f"{KNOWLEDGE}/containers.drawio {NOT_REGULAR}: {fix}"}
    ]
    (repo / ARCH / "drawio/a01.drawio").unlink()
    os.mkfifo(repo / ARCH / "drawio/a01.drawio")
    (repo / ARCH / "drawio/a02.drawio").unlink()
    (repo / ARCH / "drawio/a02.drawio").symlink_to(outside.parent / "gone.drawio")
    with promptly():
        reasons = stale(repo, ARCH)
    assert reasons == [
        {"source": f"{ARCH}/drawio/a01.drawio", "reason": f"{ARCH}/drawio/a01.drawio {NOT_REGULAR}: {fix}"},
        {"source": f"{ARCH}/drawio/a02.drawio", "reason": f"{ARCH}/drawio/a02.drawio {NOT_REGULAR}: {fix}"},
    ]
    # named on its own, a link to nothing is still a diagram to judge, not a path that is not there
    with promptly():
        assert stale(repo, f"{ARCH}/drawio/a02.drawio") == reasons[1:]


@pytest.mark.parametrize("kind", ["fifo", "link to a manifest outside", "link to nothing"])
def test_a_manifest_that_is_a_fifo_or_a_link_is_refused_promptly_naming_it(
    repo: Path, tmp_path_factory: pytest.TempPathFactory, kind: str
) -> None:
    # links: a FIFO with no writer would block a read; the manifest outside is the one the export wrote
    manifest = repo / ARCH / MANIFEST
    outside = tmp_path_factory.mktemp("outside") / MANIFEST
    outside.write_bytes(manifest.read_bytes())
    manifest.unlink()
    if kind == "fifo":
        os.mkfifo(manifest)
    else:
        manifest.symlink_to(outside if kind == "link to a manifest outside" else outside.parent / "gone.json")
    file = f"{ARCH}/{MANIFEST}"
    with promptly(), pytest.raises(RefusedError, match=f"^{file} {NOT_REGULAR}: remove it, then export again$"):
        export_check(repo, [ARCH])


def test_refuses_a_manifest_over_the_read_limit(repo: Path) -> None:
    # coverage: a manifest is read up to the source's limit, never past it
    os.truncate(repo / ARCH / MANIFEST, MAX_BYTES + 1)
    with pytest.raises(RefusedError, match=f"^{ARCH}/{MANIFEST} is not a manifest the export writes"):
        export_check(repo, [ARCH])


def test_refuses_a_manifest_that_cannot_be_opened(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # coverage: a manifest there but not to be opened (permissions, say: monkeypatched, as root reads any file)
    def denied(path: Path, limit: int, *, root: Path | None = None) -> bytes | None:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(diagram_export, "read_regular", denied)
    with pytest.raises(RefusedError, match=f"^{ARCH}/{MANIFEST} is not a manifest the export writes"):
        export_check(repo, [ARCH])


def test_read_regular_reads_a_regular_file_up_to_its_limit_and_nothing_else(tmp_path: Path) -> None:
    # links: the one reader of the check's files
    read_regular, not_regular = diagram_export.read_regular, diagram_export.NotRegularError
    (tmp_path / "file").write_bytes(b"abc")
    assert read_regular(tmp_path / "file", 3) == b"abc"
    assert read_regular(tmp_path / "file", 2) is None
    (tmp_path / "link").symlink_to(tmp_path / "file")
    os.mkfifo(tmp_path / "fifo")
    (tmp_path / "dir").mkdir()
    with promptly():
        for path in (tmp_path / "link", tmp_path / "fifo", tmp_path / "dir", Path("/dev/zero")):
            with pytest.raises(not_regular, match=f"^{path} {NOT_REGULAR}$"):
                read_regular(path, 3)
    assert issubclass(not_regular, OSError)
    with pytest.raises(FileNotFoundError):
        read_regular(tmp_path / "nope", 3)
