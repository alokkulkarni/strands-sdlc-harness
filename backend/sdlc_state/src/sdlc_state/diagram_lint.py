"""The draw.io layout lint (carried SDD 07 §6, D-44 (12); REQ-AGT-010, REQ-DOC-004).

Ported from sdlc-harness `21adf8c` `packages/cli/src/diagram-lint.ts`, with `lintLine` from `solution-arch.ts`.

The layout of a `.drawio` is read from its XML geometry, deterministically, with no model. Each uncompressed
`<diagram>` page is read; a compressed page is a finding that says how to save it uncompressed. Geometry is made
absolute through the parents. The rules: no overlapping vertices except a container and a descendant wholly inside it;
no label overflowing its shape; every edge has a source and a target, and its path (exit point, waypoints, entry point)
enters no vertex but its ends and their containers; an orthogonal edge's consecutive route points are aligned on one
axis; at most 25 vertices besides the title block, the legend and their descendants; a title block (`harness=title`,
with `v<major>.<minor>` or `CHG-<n>` and a `YYYY-MM-DD` date) and a legend (`harness=legend`). The XML reader is
hand-written, linear and one pass, with no backtracking: a file from a repository is outsider-writable text.

Upstream runs this as `harness docs diagram lint` and from `harness plan complete`. That command is not in D-51's
`sdlc` command list, so here the lint is a library function; `drawioFiles` and `diagramLint`, the command's directory
walk and refusal, are not ported.

Lengths, columns and cut names count UTF-16 code units, numbers are read as JavaScript's `Number` reads them and
printed as JavaScript prints them, and whitespace is JavaScript's, so findings and messages are upstream's own
(but for `&toString;` and `&valueOf;`: see `_ENTITIES`).
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from sdlc_state.errors import UsageError

MAX_VERTICES = 25
# Past this many vertices only the linear rules run: the pairwise ones would be quadratic (rule (a)).
MAX_LAYOUT = 200
# The largest file read (a draw.io diagram is a few hundred KB at most).
MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class LintFinding:
    """One finding: the rule, what to do, the cells it names, and the page's name (or position) when there are more."""

    rule: str
    message: str
    cells: tuple[str, ...]
    page: str | None = None


@dataclass(frozen=True)
class Element:
    name: str
    attrs: dict[str, str]
    children: tuple[Element, ...]
    text: str


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Point:
    x: float
    y: float


# ---- JavaScript's strings and numbers ----

# JavaScript's whitespace (String.prototype.trim, \s): wider than XML's, and not Python's str.isspace
_JS_SPACE = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029"
    "\u202f\u205f\u3000\ufeff"
)
_JS_SPACE_CLASS = (
    "["
    + _JS_SPACE.replace("\t", "\\t").replace("\n", "\\n").replace("\v", "\\v").replace("\f", "\\f").replace("\r", "\\r")
    + "]"
)


def _trim(s: str) -> str:
    return s.strip(_JS_SPACE)


def _units(s: str) -> int:
    """A string's length as JavaScript counts it: in UTF-16 code units."""
    return len(s) if s.isascii() else len(s.encode("utf-16-le", "surrogatepass")) // 2


def _head(s: str, units: int) -> str:
    """The first `units` UTF-16 code units (JavaScript's slice: it may end on half a pair)."""
    if s.isascii():
        return s[:units]
    return s.encode("utf-16-le", "surrogatepass")[: 2 * units].decode("utf-16-le", "surrogatepass")


_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def _json_string(s: str) -> str:
    """JSON.stringify of a string: control characters, quote and backslash escaped, a lone surrogate as \\uXXXX."""
    return _LONE_SURROGATE.sub(lambda m: f"\\u{ord(m.group()):04x}", json.dumps(s, ensure_ascii=False))


# a decimal literal; the digits after a point only after a literal point, so no two quantifiers share a character
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_RADIX = re.compile(r"0([xXoObB])([0-9a-fA-F]+)")
_BASES = {"x": 16, "o": 8, "b": 2}


def _js_number(s: str) -> float:
    """JavaScript's Number(s): trimmed; empty is 0; decimal, Infinity, 0x, 0o and 0b literals; anything else NaN."""
    t = _trim(s)
    if not t:
        return 0.0
    if _DECIMAL.fullmatch(t):
        return float(t)
    if t in ("Infinity", "+Infinity"):
        return math.inf
    if t == "-Infinity":
        return -math.inf
    radix = _RADIX.fullmatch(t)
    if radix is None:
        return math.nan
    try:
        value = int(radix.group(2), _BASES[radix.group(1).lower()])
    except ValueError:
        return math.nan
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _num(v: str | None, d: float = 0) -> float:
    x = math.nan if v is None else _js_number(v)
    return x if math.isfinite(x) else d


def _or(a: float, b: float) -> float:
    """JavaScript's `a || b` for numbers: 0, -0 and NaN are false."""
    return a if a == a and a != 0 else b


def _ceil(x: float) -> float:
    return float(math.ceil(x)) if math.isfinite(x) else x


def _floor(x: float) -> float:
    return float(math.floor(x)) if math.isfinite(x) else x


def _js_str(value: float) -> str:
    """A number as JavaScript prints it (Number.prototype.toString): 120, 14.4, 1e+21, 1e-7, Infinity."""
    x = float(value)
    if x != x:
        return "NaN"
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    if x == 0:
        return "0"
    sign = "-" if x < 0 else ""
    # repr gives the shortest digits that read back as x, as JavaScript does; only the layout differs
    mantissa, _, exponent = repr(abs(x)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    raw = whole + fraction
    digits = raw.lstrip("0")
    n = len(whole) + (int(exponent) if exponent else 0) - (len(raw) - len(digits))
    digits = digits.rstrip("0")
    k = len(digits)
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * -n + digits
    e = n - 1
    shown = digits if k == 1 else digits[0] + "." + digits[1:]
    return f"{sign}{shown}e{'+' if e >= 0 else '-'}{abs(e)}"


# ---- a small XML reader: linear, one pass, no backtracking ----

# The one departure from upstream: it looks a name up in a plain object, so `&toString;` and `&valueOf;` decode to the
# source text of Object.prototype's functions; here they are kept as written, like any other unknown name.
_ENTITIES = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}
_ENTITY = re.compile(r"&(#x[0-9a-fA-F]{1,6}|#[0-9]{1,7}|[a-zA-Z]{2,8});")


def _entity(m: re.Match[str]) -> str:
    e = m.group(1)
    if e.startswith("#x"):
        code = int(e[2:], 16)
    elif e.startswith("#"):
        code = int(e[1:], 10)
    else:
        return _ENTITIES.get(e, m.group(0))
    return chr(code) if code <= 0x10FFFF else m.group(0)


def decode_xml(s: str) -> str:
    """XML entities (named, decimal, hex) in one pass."""
    return _ENTITY.sub(_entity, s)


# An `&` in an attribute value that starts no entity reference XML knows without a DTD (linear: no nesting).
_STRAY_AMP = re.compile(r"&(?!(?:lt|gt|amp|quot|apos|#[0-9]+|#x[0-9a-fA-F]+);)")

# The most of a name from the file a message shows.
_NAME_SHOWN = 80

# Runs of one character class each, matched from a position: a single class repeated never backtracks.
_NAME_RUN = re.compile(r"[A-Za-z0-9_:.\-]*")
# DEV-284: XML's whitespace in a start tag (space, tab, CR, LF; never NBSP or another Unicode space)
_SPACE_RUN = re.compile(r"[ \t\r\n]*")


class _Open:
    """An element whose end tag is not read yet: its children so far and its text in pieces."""

    __slots__ = ("attrs", "children", "name", "text")

    def __init__(self, name: str, attrs: dict[str, str]) -> None:
        self.name = name
        self.attrs = attrs
        self.children: list[Element] = []
        self.text: list[str] = []

    def close(self) -> Element:
        return Element(name=self.name, attrs=self.attrs, children=tuple(self.children), text="".join(self.text))


def _cut(name: str) -> str:
    # a name from the file, cut in a message (rule (b): outsider-writable text)
    return f"{_head(name, _NAME_SHOWN)}…" if _units(name) > _NAME_SHOWN else name


def parse_xml(text: str) -> Element:
    """Parses XML into elements; raises a UsageError on malformed input, naming the line and column.

    DEV-284: strict where a start tag is: attributes separated by XML whitespace, each given once, quoted, a value with
    no `<` and no `&` but an entity reference. Text content, names, end tags, comments and what follows the root are
    read as before. An element is built when its end tag is read, so a deep file needs no recursion.
    """
    root = _Open("#root", {})
    stack = [root]
    i = 0
    n = len(text)

    def bad(why: str) -> NoReturn:
        # the line and column are counted once, when the reader stops (rule (a): one pass)
        before = text[:i]
        line = before.count("\n") + 1
        column = _units(before[before.rfind("\n") + 1 :]) + 1
        raise UsageError(f"not well-formed XML at line {line}, column {column}: {why}")

    while i < n:
        lt = text.find("<", i)
        top = stack[-1]
        if lt < 0:
            top.text.append(text[i:])
            break
        top.text.append(text[i:lt])
        i = lt
        if text.startswith("<!--", i):
            end = text.find("-->", i + 4)
            if end < 0:
                bad("unterminated comment")
            i = end + 3
            continue
        if text.startswith("<?", i):
            end = text.find("?>", i + 2)
            if end < 0:
                bad("unterminated declaration")
            i = end + 2
            continue
        if text.startswith("<![CDATA[", i):
            end = text.find("]]>", i + 9)
            if end < 0:
                bad("unterminated CDATA")
            top.text.append(text[i + 9 : end])
            i = end + 3
            continue
        if text.startswith("<!", i):
            end = text.find(">", i + 2)
            if end < 0:
                bad("unterminated declaration")
            i = end + 1
            continue
        if text.startswith("/", i + 1):
            end = text.find(">", i + 2)
            if end < 0:
                bad("unterminated end tag")
            name = _trim(text[i + 2 : end])
            if len(stack) < 2 or top.name != name:
                bad(f"unexpected </{_json_string(_cut(name))}>")
            stack.pop()
            stack[-1].children.append(top.close())
            i = end + 1
            continue
        # a start tag: name, then attributes, then > or />
        i += 1
        j = _NAME_RUN.match(text, i).end()  # type: ignore[union-attr]  # a starred class always matches
        if j == i:
            bad("a tag without a name")
        element = _Open(text[i:j], {})
        i = j
        closed = False
        previous: str | None = None  # DEV-284: the attribute before, which whitespace must separate
        while True:
            start = i
            i = _SPACE_RUN.match(text, i).end()  # type: ignore[union-attr]
            separated = i > start
            if i >= n:
                bad("unterminated start tag")
            if text[i] == ">":
                i += 1
                break
            if text.startswith("/>", i):
                i += 2
                closed = True
                break
            k = _NAME_RUN.match(text, i).end()  # type: ignore[union-attr]
            if k == i:
                bad("an attribute without a name")
            key = text[i:k]
            if previous is not None and not separated:
                bad(f"attributes {_cut(previous)} and {_cut(key)} are not separated by whitespace")
            if key in element.attrs:
                bad(f"attribute {_cut(key)} is given twice")
            i = _SPACE_RUN.match(text, k).end()  # type: ignore[union-attr]
            if not text.startswith("=", i):
                bad(f"attribute {_cut(key)} without a value")
            i = _SPACE_RUN.match(text, i + 1).end()  # type: ignore[union-attr]
            quote = text[i : i + 1]
            if quote not in ('"', "'"):
                bad(f"attribute {_cut(key)}'s value is not quoted")
            end = text.find(quote, i + 1)
            if end < 0:
                bad(f"attribute {_cut(key)}'s value is not closed")
            raw = text[i + 1 : end]
            if "<" in raw:
                bad(f"attribute {_cut(key)}'s value holds a < (write &lt;)")
            if _STRAY_AMP.search(raw):
                bad(f"attribute {_cut(key)}'s value holds a & that is no entity reference (write &amp;)")
            element.attrs[key] = decode_xml(raw)
            previous = key
            i = end + 1
        if closed:
            top.children.append(element.close())
        else:
            stack.append(element)
    if len(stack) != 1:
        bad(f"<{stack[-1].name}> is not closed")
    return root.close()


def find(el: Element, name: str) -> list[Element]:
    """Every descendant named `name`, in document order (iterative: a deeply nested file never overflows the stack)."""
    out: list[Element] = []
    stack = list(reversed(el.children))
    while stack:
        c = stack.pop()
        if c.name == name:
            out.append(c)
        stack.extend(reversed(c.children))
    return out


# ---- the model ----


@dataclass(frozen=True)
class _Geometry:
    x: float
    y: float
    w: float
    h: float
    relative: bool


@dataclass(frozen=True)
class _End:
    """An edge's end point (`sourcePoint`, `targetPoint`); draw.io keeps them, stale, on connected ends too."""

    x: float
    y: float
    side: str


@dataclass(frozen=True)
class _Cell:
    id: str
    parent: str
    vertex: bool
    edge: bool
    value: str
    style: dict[str, str]
    source: str | None
    target: str | None
    geometry: _Geometry
    points: tuple[Point, ...]
    ends: tuple[_End, ...]


def parse_style(style: str) -> dict[str, str]:
    """`key=value;flag;…` into a map (a bare word is a shape name, kept under its own key)."""
    out: dict[str, str] = {}
    for part in style.split(";"):
        t = _trim(part)
        if not t:
            continue
        eq = t.find("=")
        key, value = (t, "1") if eq < 0 else (_trim(t[:eq]), _trim(t[eq + 1 :]))
        # upstream's map is a plain object: a string set as its __proto__ is dropped
        if key != "__proto__":
            out[key] = value
    return out


def _first(*values: str | None) -> str:
    """JavaScript's `a ?? b ?? ""`: the first that is given, an empty string included."""
    return next((v for v in values if v is not None), "")


def _child(el: Element | None, test: Callable[[Element], bool]) -> Element | None:
    return next((c for c in el.children if test(c)), None) if el is not None else None


def _cells_of(model: Element) -> list[_Cell]:
    cells: list[_Cell] = []
    root_el = _child(model, lambda c: c.name == "root")
    for raw in root_el.children if root_el is not None else ():
        # a cell inside <UserObject> or <object> carries the id and label on the wrapper (draw.io's metadata form)
        wrapper = raw if raw.name in ("UserObject", "object") else None
        c = _child(wrapper, lambda x: x.name == "mxCell") if wrapper is not None else raw
        if c is None or c.name != "mxCell":
            continue
        geo = _child(c, lambda x: x.name == "mxGeometry")
        pts = _child(geo, lambda x: x.name == "Array" and x.attrs.get("as") == "points")
        geo_attrs = geo.attrs if geo is not None else {}
        cells.append(
            _Cell(
                id=_first(wrapper.attrs.get("id") if wrapper is not None else None, c.attrs.get("id")),
                parent=_first(c.attrs.get("parent")),
                vertex=c.attrs.get("vertex") == "1",
                edge=c.attrs.get("edge") == "1",
                value=_first(wrapper.attrs.get("label") if wrapper is not None else None, c.attrs.get("value")),
                style=parse_style(_first(c.attrs.get("style"))),
                source=c.attrs.get("source") or None,
                target=c.attrs.get("target") or None,
                geometry=_Geometry(
                    x=_num(geo_attrs.get("x")),
                    y=_num(geo_attrs.get("y")),
                    w=_num(geo_attrs.get("width")),
                    h=_num(geo_attrs.get("height")),
                    relative=geo_attrs.get("relative") == "1",
                ),
                points=tuple(
                    Point(_num(p.attrs.get("x")), _num(p.attrs.get("y")))
                    for p in (pts.children if pts is not None else ())
                    if p.name == "mxPoint"
                ),
                ends=tuple(
                    _End(
                        _num(p.attrs.get("x")),
                        _num(p.attrs.get("y")),
                        "source" if p.attrs.get("as") == "sourcePoint" else "target",
                    )
                    for p in (geo.children if geo is not None else ())
                    if p.name == "mxPoint" and p.attrs.get("as") in ("sourcePoint", "targetPoint")
                ),
            )
        )
    return cells


# `<br>` in any case, with JavaScript's whitespace before an optional `/`
_BR = re.compile("<[bB][rR]" + _JS_SPACE_CLASS + "*/?>")
_LINE_BREAK = re.compile(r"\r?\n")
_WORD_BREAK = re.compile(_JS_SPACE_CLASS + "+")


def label_lines(value: str, html: bool) -> list[str]:
    """The label's text: HTML stripped when the style says html=1, `<br>` and newlines as breaks."""
    t = value
    if html:
        # tags out in one pass: each "<" looks for its ">" once, and one without stops the scan (linear)
        out: list[str] = []
        at = 0
        while True:
            lt = t.find("<", at)
            if lt < 0:
                out.append(t[at:])
                break
            out.append(t[at:lt])
            gt = t.find(">", lt + 1)
            if gt < 0:
                out.append(t[lt:])
                break
            if _BR.fullmatch(t, lt, gt + 1):
                out.append("\n")
            at = gt + 1
        t = decode_xml("".join(out).replace("&nbsp;", " "))
    return _LINE_BREAK.split(t)


def _wrapped(line: str, per_line: float) -> float:
    """How many lines a label takes in `width` px with words wrapped (a word longer than a line is split)."""
    if per_line < 1:
        return math.inf if line else 1
    lines: float = 1
    used: float = 0
    for word in _WORD_BREAK.split(line):
        if not word:
            continue
        length = _units(word)
        if used == 0:
            lines += _ceil(length / per_line) - 1
            used = _or(length % per_line, per_line)
        elif used + 1 + length <= per_line:
            used += 1 + length
        else:
            lines += _ceil(length / per_line)
            used = _or(length % per_line, per_line)
    return lines


_PADDING = 4


def _inside(inner: Box, outer: Box) -> bool:
    return (
        inner.x >= outer.x
        and inner.y >= outer.y
        and inner.x + inner.w <= outer.x + outer.w
        and inner.y + inner.h <= outer.y + outer.h
    )


def _overlap(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def segment_enters(p: Point, q: Point, b: Box) -> bool:
    """Whether the segment p→q passes through the open interior of the box (Liang-Barsky, the box shrunk by 0.5 px)."""
    e = 0.5
    x0, x1, y0, y1 = b.x + e, b.x + b.w - e, b.y + e, b.y + b.h - e
    if x0 >= x1 or y0 >= y1:
        return False
    dx = q.x - p.x
    dy = q.y - p.y
    t0 = 0.0
    t1 = 1.0

    def clip(den: float, numr: float) -> bool:
        nonlocal t0, t1
        if den == 0:
            return numr >= 0  # parallel to this side: inside its half-plane or not
        t = numr / den
        if den < 0:
            if t > t1:
                return False
            if t > t0:
                t0 = t
        else:
            if t < t0:
                return False
            if t < t1:
                t1 = t
        return True

    return clip(-dx, p.x - x0) and clip(dx, x1 - p.x) and clip(-dy, p.y - y0) and clip(dy, y1 - p.y) and t1 - t0 > 1e-9


def _js_min(a: float, b: float) -> float:
    return math.nan if a != a or b != b else min(a, b)


def _js_max(a: float, b: float) -> float:
    return math.nan if a != a or b != b else max(a, b)


def content_bounds(model: Element) -> Box | None:
    """The bounds of what a page draws (DEV-192, the export's frame).

    Every shape's box made absolute through its parents, a label placed outside its shape (above, below, left or right;
    estimated as the lint measures labels), and every edge's waypoints and loose ends. Edge labels and anything else
    outside these bounds only make draw.io's own crop larger, so nothing is ever cut off; the margin is then smaller on
    that side. None for an empty page.
    """
    cells = _cells_of(model)
    by_id = {c.id: c for c in cells}
    origins: dict[str, Point] = {}

    # a vertex parent's absolute corner (a layer or the root adds nothing; a cycle or a deep chain stops at 64 levels)
    def origin(id_: str, depth: int = 0) -> Point:
        known = origins.get(id_)
        if known is not None:
            return known
        c = by_id.get(id_)
        if c is None or not c.vertex or c.geometry.relative or depth > 64:
            return Point(0, 0)
        o = origin(c.parent, depth + 1)
        at = Point(o.x + c.geometry.x, o.y + c.geometry.y)
        origins[id_] = at
        return at

    x0 = math.inf
    y0 = math.inf
    x1 = -math.inf
    y1 = -math.inf

    def add(b: Box) -> None:
        nonlocal x0, y0, x1, y1
        x0 = _js_min(x0, b.x)
        y0 = _js_min(y0, b.y)
        x1 = _js_max(x1, b.x + b.w)
        y1 = _js_max(y1, b.y + b.h)

    for c in cells:
        parent = by_id.get(c.parent)
        if c.vertex and not (parent is not None and parent.edge) and not c.geometry.relative:
            o = origin(c.parent)
            b = Box(o.x + c.geometry.x, o.y + c.geometry.y, c.geometry.w, c.geometry.h)
            add(b)
            vertical = c.style.get("verticalLabelPosition")
            horizontal = c.style.get("labelPosition")
            lines = [line for line in label_lines(c.value, c.style.get("html") == "1") if _trim(line) != ""]
            if not lines:
                continue
            font = _num(c.style.get("fontSize"), 12)
            w = max(_units(line) for line in lines) * 0.6 * font + 2 * _PADDING
            h = len(lines) * 1.2 * font + _PADDING
            cx = b.x + b.w / 2
            cy = b.y + b.h / 2
            if vertical == "bottom":
                add(Box(cx - w / 2, b.y + b.h, w, h))
            elif vertical == "top":
                add(Box(cx - w / 2, b.y - h, w, h))
            if horizontal == "right":
                add(Box(b.x + b.w, cy - h / 2, w, h))
            elif horizontal == "left":
                add(Box(b.x - w, cy - h / 2, w, h))
        elif c.edge:
            o = origin(c.parent)
            # an end point counts only where the edge has no shape at that end (a loose end)
            loose = [p for p in c.ends if not (c.source if p.side == "source" else c.target)]
            ends: list[Point | _End] = [*c.points, *loose]
            for p in ends:
                add(Box(o.x + p.x, o.y + p.y, 0, 0))
    return Box(x0, y0, x1 - x0, y1 - y0) if math.isfinite(x0) else None


_VERSION = re.compile(r"\b(v\d+\.\d+|CHG-\d+)\b", re.ASCII)
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b", re.ASCII)


def _lint_page(model: Element, page: str | None) -> list[LintFinding]:
    findings: list[LintFinding] = []

    def add(rule: str, message: str, cells: list[str]) -> None:
        findings.append(LintFinding(rule=rule, message=message, cells=tuple(cells), page=page))

    cells = _cells_of(model)
    by_id = {c.id: c for c in cells}

    def is_edge(id_: str) -> bool:
        c = by_id.get(id_)
        return c is not None and c.edge

    # vertices: vertex="1" whose parent is not an edge (edge labels are not vertices)
    vertices = [c for c in cells if c.vertex and not is_edge(c.parent)]
    vertex_ids = {v.id for v in vertices}
    children_of: dict[str, list[str]] = {}
    for c in cells:
        children_of.setdefault(c.parent, []).append(c.id)

    def is_container(v: _Cell) -> bool:
        return v.style.get("container") == "1" or any(i in vertex_ids for i in children_of.get(v.id, []))

    # absolute geometry through vertex parents (a cycle or a deep chain stops at 64 levels)
    absolute: dict[str, Box] = {}

    def offset(id_: str, depth: int = 0) -> Point:
        c = by_id.get(id_)
        if c is None or not c.vertex or depth > 64:
            return Point(0, 0)
        b = box_of(c, depth)
        return Point(b.x, b.y)

    def box_of(c: _Cell, depth: int = 0) -> Box:
        known = absolute.get(c.id)
        if known is not None:
            return known
        o = offset(c.parent, depth + 1)
        b = Box(o.x + c.geometry.x, o.y + c.geometry.y, c.geometry.w, c.geometry.h)
        absolute[c.id] = b
        return b

    def ancestors(id_: str) -> list[str]:
        out: list[str] = []
        start = by_id.get(id_)
        cur = start.parent if start is not None else None
        while cur is not None and cur in vertex_ids and cur not in out and len(out) < 64:
            out.append(cur)
            above = by_id.get(cur)
            cur = above.parent if above is not None else None
        return out

    def is_descendant(child: str, of: str) -> bool:
        return of in ancestors(child)

    # the title block, the legend and their descendants
    def marked(key: str) -> list[_Cell]:
        return [v for v in vertices if v.style.get("harness") == key]

    titles = marked("title")
    legends = marked("legend")
    # one pass, memoised along each parent chain (linear in the vertices)
    furniture_of: dict[str, bool] = {}

    def is_furniture(id_: str) -> bool:
        chain: list[str] = []
        cur: str | None = id_
        found: bool | None = None
        while cur is not None and cur in vertex_ids and len(chain) <= 64:
            known = furniture_of.get(cur)
            if known is not None:
                found = known
                break
            here = by_id.get(cur)
            mark = here.style.get("harness") if here is not None else None
            if mark in ("title", "legend"):
                found = True
                break
            chain.append(cur)
            cur = here.parent if here is not None else None
        result = found is True
        for c in chain:
            furniture_of[c] = result
        return result

    furniture = {v.id for v in vertices if is_furniture(v.id)}

    counted = [v for v in vertices if v.id not in furniture]
    pairwise = len(vertices) <= MAX_LAYOUT

    # overlaps
    for i in range(len(vertices) if pairwise else 0):
        for j in range(i + 1, len(vertices)):
            a = vertices[i]
            b = vertices[j]
            ba = box_of(a)
            bb = box_of(b)
            if not _overlap(ba, bb):
                continue
            nested = (is_container(a) and is_descendant(b.id, a.id) and _inside(bb, ba)) or (
                is_container(b) and is_descendant(a.id, b.id) and _inside(ba, bb)
            )
            if not nested:
                add(
                    "overlap",
                    f"{a.id} and {b.id} overlap: move them apart, or make one a container holding the other wholly "
                    "inside it",
                    [a.id, b.id],
                )

    # labels
    for v in vertices:
        lp = v.style.get("labelPosition")
        vlp = v.style.get("verticalLabelPosition")
        if (lp and lp != "center") or (vlp and vlp != "middle"):
            continue
        lines = label_lines(v.value, v.style.get("html") == "1")
        if all(_trim(line) == "" for line in lines):
            continue
        size = _or(_num(v.style.get("fontSize"), 12), 12)
        char_w = 0.6 * size
        line_h = 1.2 * size
        shape = box_of(v)
        width = shape.w - 2 * _PADDING
        height = shape.h - 2 * _PADDING
        wrap = v.style.get("whiteSpace") == "wrap"
        per_line = _floor(width / char_w)  # char_w is never 0: 0.6 x the least size left of 0 rounds away from 0
        count: float = 0
        if wrap:
            for line in lines:
                count = count + _wrapped(line, per_line)
        else:
            count = len(lines)
        longest = 0
        for line in lines:
            length = _units(line)
            if length > longest:
                longest = length
        widest = longest * char_w
        if (not wrap and widest > width) or count * line_h > height:
            needs = f"{_js_str(count)} lines" if wrap else f"{_js_str(_ceil(widest))} px"
            add(
                "label-overflow",
                f"{v.id}'s label needs {needs} at font size {_js_str(size)} but the shape is "
                f"{_js_str(shape.w)}\u00d7{_js_str(shape.h)}: enlarge the shape, shorten the label"
                f"{'' if wrap else ' or add whiteSpace=wrap'}",
                [v.id],
            )

    # edges
    def centre(b: Box) -> Point:
        return Point(b.x + b.w / 2, b.y + b.h / 2)

    def port(c: _Cell, style: dict[str, str], which: str) -> Point:
        b = box_of(c)
        fx = style.get(f"{which}X")
        fy = style.get(f"{which}Y")
        if fx is None or fy is None:
            return centre(b)
        return Point(
            b.x + _num(fx) * b.w + _num(style.get(f"{which}Dx")),
            b.y + _num(fy) * b.h + _num(style.get(f"{which}Dy")),
        )

    for e in [c for c in cells if c.edge]:
        src = by_id.get(e.source) if e.source else None
        dst = by_id.get(e.target) if e.target else None
        if src is None or dst is None or src.id not in vertex_ids or dst.id not in vertex_ids:
            add(
                "edge-ends",
                f"edge {e.id} needs both a source and a target vertex: connect each end to a shape",
                [e.id],
            )
            continue
        o = offset(e.parent)
        route = [
            port(src, e.style, "exit"),
            *(Point(p.x + o.x, p.y + o.y) for p in e.points),
            port(dst, e.style, "entry"),
        ]
        allowed = {src.id, dst.id, *ancestors(src.id), *ancestors(dst.id)}
        through: dict[str, None] = {}  # in the order the route meets them, as JavaScript's Set keeps it
        for k in range(len(route) - 1 if pairwise else 0):
            for v in vertices:
                if v.id not in allowed and segment_enters(route[k], route[k + 1], box_of(v)):
                    through[v.id] = None
        if through:
            add(
                "edge-through",
                f"edge {e.id} ({src.id} \u2192 {dst.id}) passes through {', '.join(through)}: add waypoints that "
                "route it around them",
                [e.id, *through],
            )
        if e.style.get("edgeStyle") == "orthogonalEdgeStyle":
            for k in range(len(route) - 1):
                p = route[k]
                q = route[k + 1]
                if abs(p.x - q.x) > 0.5 and abs(p.y - q.y) > 0.5:
                    add(
                        "edge-route",
                        f"orthogonal edge {e.id} ({src.id} \u2192 {dst.id}) has a diagonal leg from "
                        f"({_js_str(p.x)}, {_js_str(p.y)}) to ({_js_str(q.x)}, {_js_str(q.y)}): add waypoints "
                        "(or exitX/exitY, entryX/entryY) so every leg is horizontal or vertical",
                        [e.id],
                    )
                    break

    # size, title and legend
    if len(counted) > MAX_VERTICES:
        add(
            "too-many",
            f"{len(counted)} vertices besides the title block and legend (at most {MAX_VERTICES}): split the view"
            f"{'' if pairwise else f'; the layout rules run up to {MAX_LAYOUT}'}",
            [],
        )

    def title_text(v: _Cell) -> str:
        return " ".join(label_lines(v.value, v.style.get("html") == "1"))

    if not any(_VERSION.search(title_text(t)) and _DATE.search(title_text(t)) for t in titles):
        add(
            "title",
            "the title block (harness=title) needs a version v<major>.<minor> or a change ID CHG-<n>, and a date "
            "YYYY-MM-DD"
            if titles
            else "no title block: add a vertex styled harness=title with the view's name, a version or change ID and a "
            "date",
            [t.id for t in titles],
        )
    if not legends:
        add("legend", "no legend: add a vertex styled harness=legend listing the styles used", [])
    return findings


def _safe_page(model: Element, page: str | None) -> list[LintFinding]:
    """A page's findings; input the rules cannot read is a finding, never a crash (rule (d))."""
    try:
        return _lint_page(model, page)
    except Exception as err:  # upstream catches whatever the rules throw
        return [LintFinding(rule="xml", message=f"the page cannot be read: {err}", cells=(), page=page)]


def lint_drawio(text: str) -> list[LintFinding]:
    """Lints a `.drawio` file's text: every page."""
    if _units(text) > MAX_BYTES:
        return [LintFinding(rule="file", message=f"the file is over {MAX_BYTES} bytes", cells=())]
    try:
        doc = parse_xml(text)
    except Exception as err:  # upstream catches whatever the reader throws
        return [LintFinding(rule="xml", message=str(err), cells=())]
    pages = find(doc, "diagram")
    models = [] if pages else find(doc, "mxGraphModel")
    if not pages and not models:
        return [LintFinding(rule="xml", message="no <diagram> page and no <mxGraphModel>", cells=())]
    findings: list[LintFinding] = []
    if not pages:
        return _safe_page(models[0], None)
    for i, p in enumerate(pages):
        name = _first(p.attrs.get("name"), str(i + 1)) if len(pages) > 1 else None
        model = _child(p, lambda c: c.name == "mxGraphModel")
        if model is None:
            findings.append(
                LintFinding(
                    rule="compressed",
                    message="the page is compressed: save it uncompressed (draw.io: File \u203a Properties \u203a "
                    "untick Compressed) so it can be linted and diffed",
                    cells=(),
                    page=name,
                )
            )
            continue
        findings.extend(_safe_page(model, name))
    return findings


def lint_drawio_file(path: str | os.PathLike[str]) -> list[LintFinding]:
    """Lints a `.drawio` file, its size checked before it is read (as UTF-8, a bad byte replaced, as Node reads it)."""
    file = Path(path)
    if file.stat().st_size > MAX_BYTES:
        return [LintFinding(rule="file", message=f"the file is over {MAX_BYTES} bytes", cells=())]
    return lint_drawio(file.read_bytes().decode("utf-8", "replace"))


def lint_line(f: LintFinding) -> str:
    """A finding on one line, as sdlc-harness's `lintLine` (`solution-arch.ts`) prints it."""
    return f"{f'page {f.page}: ' if f.page else ''}{f.rule}: {f.message}"
