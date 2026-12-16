"""The stale-export check of a diagram's PNG and PDF (carried SDD 07 §6, DEV-171, DEV-285; REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/src/diagram.ts`: `diagramExport`'s read-only `check` path with the
readers it reaches (`diagram`, `diagramsIn`, `readManifest`, `isSettings`, `notWellFormed`, `unpack`, `pngSize`,
`pdfPages`, `outputProblems`). `plan complete` runs it through `node_outputs.export_problems` on the `.drawio` files a
node's change touched, always with paths and never with settings options. Not ported: the export itself (draw.io, the
framed copy, the manifest write), `--adopt`, the settings options (so an export is held to the settings it was made
with, and upstream's "exported with …; expected …" reason cannot arise), and the default paths of a check without
paths. Upstream runs this as `harness docs diagram export --check`, which is not in D-51's `sdlc` command list.

A committed file is data (CLAUDE.md rule 19): every source, export and manifest is read by `read_regular`, which never
follows a symbolic link, never waits on a FIFO or device and never reads past its limit. A file that is not a regular
file is stale or refused, naming its path. Upstream follows links; here they are never read through. A source over the
read limit, or not a regular file, has no hash to compare, so its one reason stands without "changed since its export".
"""

from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import math
import os
import posixpath
import re
import stat
import zlib
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, TypeGuard
from urllib.parse import unquote_to_bytes

from sdlc_core.load import DataError, parse_json

from sdlc_state.diagram_lint import MAX_BYTES, Element, _head, _js_str, _json_string, _trim, _units, find, parse_xml
from sdlc_state.errors import RefusedError, UsageError

# Per export directory: the sha256 of each source at its last export, for the stale check.
MANIFEST = "diagram-exports.json"
MAX_BORDER = 400
MAX_SCALE = 8
# Exports above this are not read (a committed file is anyone's to make huge).
MAX_EXPORT_BYTES = 64 * 1024 * 1024
# A manifest is a hash and the settings per diagram: the source's limit is ample.
MAX_MANIFEST_BYTES = MAX_BYTES
NOT_REGULAR = "is a symbolic link or not a regular file"


class NotRegularError(OSError):
    """A path that is a symbolic link, or a FIFO, device, directory or socket: never read through."""


def read_regular(path: Path, limit: int) -> bytes | None:
    """A regular file's bytes, or None when it holds more than `limit`. Never follows a link in its last part, never
    waits on a FIFO or device, never reads more than `limit + 1` bytes; NotRegularError (naming the path) for anything
    that is not a regular file, and the OSError of a path that is not there or cannot be opened."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as err:
        if err.errno == errno.ELOOP:  # O_NOFOLLOW's answer to a link
            raise NotRegularError(f"{path} {NOT_REGULAR}") from err
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):  # checked before fdopen, which refuses a directory on its own terms
        os.close(fd)
        raise NotRegularError(f"{path} {NOT_REGULAR}")
    with os.fdopen(fd, "rb") as f:
        data = None if st.st_size > limit else f.read(limit + 1)
    return None if data is None or len(data) > limit else data


_OUT_OF_RANGE = (
    f"is not a border of 0\u2013{MAX_BORDER}, a scale above 0 and at most {MAX_SCALE} and a pdf of crop or page"
)


@dataclass(frozen=True)
class ExportSettings:
    """How an export is made (carried DEV-192): the margin in diagram pixels, the PNG's scale, and the PDF's page."""

    border: float
    scale: float
    pdf: str  # crop or page


DEFAULT_EXPORT = ExportSettings(border=20, scale=2, pdf="crop")


@dataclass
class _Manifest:
    settings: ExportSettings | None = None
    exports: dict[str, str] = field(default_factory=dict)
    exported_with: dict[str, ExportSettings] = field(default_factory=dict)


@dataclass(frozen=True)
class _Diagram:
    source: Path  # the .drawio
    base: Path  # the directory holding png/, pdf/ and the manifest
    png: Path
    pdf: Path


def _diagram(source: Path) -> _Diagram:
    """A .drawio's exports: png/ and pdf/ beside it, or beside its drawio/ directory (docs/architecture/drawio/)."""
    base = source.parent.parent if source.parent.name == "drawio" else source.parent
    name = source.name.removesuffix(".drawio")
    return _Diagram(source, base, base / "png" / f"{name}.png", base / "pdf" / f"{name}.pdf")


def _diagrams_in(root: Path, path: str) -> list[_Diagram]:
    """The .drawio files a path names: the file itself, or those in a directory and its drawio/ subdirectory."""
    at = Path(os.path.normpath(root / path))
    if not os.path.lexists(at):
        raise UsageError(f"no such path: {path}")
    # a link is a file to judge (and refuse), never a directory to list
    if at.is_dir() and not at.is_symlink():

        def listed(d: Path) -> list[Path]:
            return [d / f for f in os.listdir(d) if f.endswith(".drawio")] if d.is_dir() else []

        files = [*listed(at), *listed(at / "drawio")]
    else:
        files = [at] if at.name.endswith(".drawio") else []
    if not files:
        raise UsageError(f"no .drawio files in {path}")
    return [_diagram(f) for f in sorted(files, key=str)]


def _number(v: Any) -> TypeGuard[float]:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _is_settings(v: Any) -> bool:
    """Settings within the options' ranges (a committed manifest is anyone's to edit: never trusted beyond them)."""
    if not isinstance(v, dict):
        return False
    border, scale = v.get("border"), v.get("scale")
    if not _number(border) or not _number(scale):
        return False
    return (
        float(border).is_integer()
        and 0 <= border <= MAX_BORDER
        and 0 < scale <= MAX_SCALE
        and v.get("pdf") in ("crop", "page")
    )


def _settings(v: dict[str, Any]) -> ExportSettings:
    return ExportSettings(border=v["border"], scale=v["scale"], pdf=v["pdf"])


def _read_manifest(base: Path, rel: str) -> _Manifest:
    """A folder's manifest; refused (naming it, and that fixing or removing it is the way on) when it is not the JSON
    object the export writes or records settings out of range."""
    unreadable = RefusedError(f"{rel} is not a manifest the export writes: fix or remove it, then export again")
    try:
        data = read_regular(base / MANIFEST, MAX_MANIFEST_BYTES)
    except FileNotFoundError:
        return _Manifest()
    except NotRegularError as err:
        raise RefusedError(f"{rel} {NOT_REGULAR}: remove it, then export again") from err
    except OSError as err:
        raise unreadable from err
    if data is None:
        raise unreadable
    try:
        m = parse_json(data.decode("utf-8", "replace"))
    except DataError as err:
        raise unreadable from err
    if not isinstance(m, dict):
        raise unreadable
    # a key that is there counts, null included (upstream's `!== undefined`)
    settings, exports, exported_with = m.get("settings"), m.get("exports", {}), m.get("exportedWith", {})
    if (
        not isinstance(exports, dict)
        or any(not isinstance(x, str) for x in exports.values())
        or not isinstance(exported_with, dict)
    ):
        raise unreadable
    fix = f": fix or remove {rel}, then export again"
    if "settings" in m and not _is_settings(settings):
        raise RefusedError(f"{rel}: settings {_OUT_OF_RANGE}{fix}")
    withs: dict[str, Any] = exported_with
    for k, w in withs.items():
        if not _is_settings(w):
            raise RefusedError(f"{rel}: exportedWith {k} {_OUT_OF_RANGE}{fix}")
    return _Manifest(
        settings=_settings(settings) if settings is not None else None,
        exports=dict(exports),
        exported_with={k: _settings(w) for k, w in withs.items()},
    )


class _UnframableError(Exception):
    """A compressed page that cannot be unpacked, or has no model: the export's to refuse, not the check's."""


_BASE64 = re.compile(r"[^A-Za-z0-9+/]")


def _base64(text: str) -> bytes:
    """Node's lenient base64 (`Buffer.from(…, "base64")`): the URL-safe alphabet too, other characters skipped, read
    up to the first `=`."""
    s = _BASE64.sub("", text.replace("-", "+").replace("_", "/").split("=", 1)[0])
    s = s[: len(s) - len(s) % 4] if len(s) % 4 == 1 else s
    return base64.b64decode(s + "=" * (-len(s) % 4))


_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _decode_uri_component(s: str) -> str:
    """JavaScript's decodeURIComponent: a `%` not followed by two hex digits, or escapes that are not UTF-8, raise."""
    if _PERCENT.search(s):
        raise ValueError("malformed URI sequence")
    return unquote_to_bytes(s).decode("utf-8")


def _unpack(packed: str) -> Element:
    """A compressed page's model: base64, raw deflate, URI-encoded XML (draw.io's format)."""
    try:
        inflater = zlib.decompressobj(-zlib.MAX_WBITS)
        data = inflater.decompress(_base64(packed), MAX_BYTES + 1)
        if len(data) > MAX_BYTES or inflater.unconsumed_tail or not inflater.eof:
            raise _UnframableError("the first page is compressed and cannot be unpacked")
    except (binascii.Error, zlib.error) as err:
        raise _UnframableError("the first page is compressed and cannot be unpacked") from err
    raw = data.decode("utf-8", "replace")
    try:
        xml = _decode_uri_component(raw)
    except ValueError:
        xml = raw
    models = find(parse_xml(xml), "mxGraphModel")
    if not models:
        raise _UnframableError("the first page has no <mxGraphModel>")
    return models[0]


def _not_well_formed(data: bytes | None) -> str | None:
    """Carried DEV-285: why a source (its bytes, None over the read limit) cannot be exported again as it is (over the
    read limit, or not well-formed XML, also inside a compressed page), with how to fix it; None when it reads. A
    compressed page that cannot be unpacked at all is the export's to refuse."""
    back = "export it again, and when its node is complete record its review again"
    if data is None:
        return f"the file is over {MAX_BYTES} bytes: make it smaller, {back}"
    fix = f"correct it there (or save it again in draw.io and check the diagram is whole), {back}"
    try:
        doc = parse_xml(data.decode("utf-8", "replace"))
    except UsageError as err:
        return f"{err}: {fix}"
    for i, page in enumerate(find(doc, "diagram")):
        if any(c.name == "mxGraphModel" for c in page.children) or not _trim(page.text):
            continue
        try:
            _unpack(_trim(page.text))
        except _UnframableError:
            continue
        except UsageError as err:
            name = page.attrs.get("name", str(i + 1))
            shown = f"{_head(name, 80)}…" if _units(name) > 80 else name
            return f"page {_json_string(shown)} (compressed): {err}: {fix}"
    return None


def png_size(buf: bytes) -> tuple[int, int] | None:
    """A PNG's width and height from its header, or None when the bytes are not a PNG."""
    if len(buf) < 24 or buf[:8] != b"\x89PNG\r\n\x1a\n" or buf[12:16] != b"IHDR":
        return None
    width, height = int.from_bytes(buf[16:20], "big"), int.from_bytes(buf[20:24], "big")
    return (width, height) if width > 0 and height > 0 else None


# JavaScript's \s over Latin-1 text
_S = "[\t\n\v\f\r \u00a0]"
_PAGE = re.compile(f"/Type{_S}*/Page(?![A-Za-z])")
_BOX = re.compile(f"/MediaBox{_S}*\\[{_S}*(-?[0-9.]+){_S}+(-?[0-9.]+){_S}+(-?[0-9.]+){_S}+(-?[0-9.]+){_S}*\\]")


def _round(n: float) -> float:
    """JavaScript's Number(n.toFixed(2)): a tie rounds up; from 1e21 on, and for infinities and NaN, the number as it
    is (toFixed's own rule)."""
    if not math.isfinite(n) or abs(n) >= 1e21:
        return n
    return float(Decimal(n).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def pdf_pages(buf: bytes) -> tuple[int, float, float] | None:
    """A PDF's page count and its first page's width and height in points, from its page objects (draw.io writes them
    uncompressed), or None when none is found."""
    s = buf.decode("latin-1")
    if not s.startswith("%PDF-"):
        return None
    count = len(_PAGE.findall(s))
    box = _BOX.search(s)
    if not count or not box:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in box.groups())
    except ValueError:  # JavaScript's Number reads "1.2.3" as NaN: no page that can be read
        return None
    width, height = _round(x1 - x0), _round(y1 - y0)
    return (count, width, height) if width > 0 and height > 0 else None


def _read_export(file: Path, kind: str, name: str) -> bytes | str:
    """An export's bytes, or why they are not read (`name` is its path from the root)."""
    try:
        data = read_regular(file, MAX_EXPORT_BYTES)
    except NotRegularError:
        return f"{name} {NOT_REGULAR}"
    return data if data is not None else f"the {kind} export is over {MAX_EXPORT_BYTES} bytes"


def _output_problems(png: bytes | str, pdf: bytes | str, s: ExportSettings) -> list[str]:
    """What is wrong with an export's PNG and PDF (their bytes, or why they are not read) for its settings: a cropped
    PDF is one page of the PNG's shape."""
    out: list[str] = []
    size = png_size(png) if isinstance(png, bytes) else None
    if isinstance(png, str):
        out.append(png)
    elif size is None:
        out.append("the PNG export is not a PNG")
    pages = pdf_pages(pdf) if isinstance(pdf, bytes) else None
    if isinstance(pdf, str):
        out.append(pdf)
    elif pages is None:
        out.append("the PDF export has no page that can be read")
    elif s.pdf == "crop":
        count, width, height = pages
        if count != 1:
            out.append(f"the PDF has {count} pages; a cropped export has 1")
        elif size and abs(width / height / (size[0] / size[1]) - 1) > 0.03:
            out.append(
                f"the PDF page ({_js_str(_round(width))} \u00d7 {_js_str(_round(height))} pt) is not the PNG's shape "
                f"({size[0]} \u00d7 {size[1]} px)"
            )
    return out


def export_check(root: Path | str, paths: list[str]) -> int:
    """`diagramExport`'s check: export nothing; refuse when a source changed since its export, an export is missing or
    is not what its settings make, a source cannot be exported again as it is (carried DEV-285), or a recorded source is
    gone. Returns the number of diagrams checked. The refusal's `stale` detail lists each source and reason."""
    root = Path(root)
    diagrams = [d for p in paths for d in _diagrams_in(root, p)]

    def rel(p: Path) -> str:
        return Path(os.path.relpath(p, root)).as_posix()

    manifests: dict[Path, _Manifest] = {}

    def manifest_of(base: Path) -> _Manifest:
        if base not in manifests:
            manifests[base] = _read_manifest(base, rel(base / MANIFEST))
        return manifests[base]

    stale: list[dict[str, str]] = []
    for d in diagrams:
        source = rel(d.source)
        key = Path(os.path.relpath(d.source, d.base)).as_posix()
        m = manifest_of(d.base)
        # read once, for the well-formed check and the hash
        problem: str | None
        try:
            data = read_regular(d.source, MAX_BYTES)
        except NotRegularError:
            data = None
            problem = f"{source} {NOT_REGULAR}: replace it with the diagram file itself, then export it again"
        else:
            problem = _not_well_formed(data)
        if problem:
            stale.append({"source": source, "reason": problem})
        png, pdf = os.path.lexists(d.png), os.path.lexists(d.pdf)
        if not png:
            stale.append({"source": source, "reason": "no PNG export"})
        if not pdf:
            stale.append({"source": source, "reason": "no PDF export"})
        recorded = m.exports.get(key)
        if recorded is None:
            stale.append({"source": source, "reason": "no export recorded in its folder's diagram-exports.json"})
        else:
            if data is not None and recorded != hashlib.sha256(data).hexdigest():
                stale.append({"source": source, "reason": "changed since its export"})
            if key not in m.exported_with:
                stale.append(
                    {
                        "source": source,
                        "reason": "exported without recorded settings (an older harness, uneven margins): export it "
                        "again",
                    }
                )
        if png and pdf:
            settings = m.exported_with.get(key) or m.settings or DEFAULT_EXPORT
            outputs = _read_export(d.png, "PNG", rel(d.png)), _read_export(d.pdf, "PDF", rel(d.pdf))
            stale += [
                {"source": source, "reason": f"{p}: export it again"} for p in _output_problems(*outputs, settings)
            ]
    for base in dict.fromkeys(d.base for d in diagrams):
        for k in manifest_of(base).exports:
            # Node's join: a key is always under the folder, however it starts
            recorded_source = Path(posixpath.normpath(f"{base.as_posix()}/{k}"))
            if not os.path.lexists(recorded_source):
                stale.append(
                    {"source": rel(recorded_source), "reason": "source removed; remove its exports and manifest entry"}
                )
    if stale:
        lines = "".join(f"\n  {s['source']}: {s['reason']}" for s in stale)
        raise RefusedError(f"stale diagram exports:{lines}", {"stale": stale})
    return len(diagrams)
