"""Tiny helper for writing draw.io (mxGraph) diagrams from Python.

Used to generate docs/architecture/drawio/*.drawio and docs/business/drawio/*.drawio.
The generated .drawio files are the editable sources; edit them in draw.io afterwards
if you prefer, but re-running the generator overwrites them.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

# (fill, stroke) per element kind — keep in sync with the legend.
PALETTE: dict[str, tuple[str, str]] = {
    "human": ("#FFF2CC", "#D6B656"),
    "harness": ("#DAE8FC", "#6C8EBF"),
    "core": ("#DAE8FC", "#6C8EBF"),
    "design": ("#E1D5E7", "#9673A6"),
    "coder": ("#D5E8D4", "#82B366"),
    "quality": ("#FFE6CC", "#D79B00"),
    "release": ("#B1DDF0", "#10739E"),
    "docs": ("#F5F5F5", "#666666"),
    "reverse": ("#F8CECC", "#B85450"),
    "modernise": ("#E6D0DE", "#996185"),
    "governance": ("#D0CEE2", "#56517E"),
    "external": ("#F5F5F5", "#7F7F7F"),
    "claude": ("#F9E3D1", "#C15F3C"),
    "copilot": ("#E7ECF0", "#24292F"),
    "gateway": ("#D4F1F4", "#0E7C86"),
    "state": ("#FFFFFF", "#6C8EBF"),
    "gate": ("#F8CECC", "#B85450"),
    "note": ("#FFFBE6", "#D6B656"),
    "data": ("#EEEEEE", "#555555"),
    "white": ("#FFFFFF", "#999999"),
    "ok": ("#D5E8D4", "#82B366"),
    "warn": ("#FFE6CC", "#D79B00"),
}

GROUP_FILL = {
    "human": "#FFFCF2", "harness": "#F5F8FD", "core": "#F5F8FD", "design": "#FAF6FC",
    "coder": "#F6FBF5", "quality": "#FFFAF4", "release": "#F2F9FC", "docs": "#FAFAFA",
    "reverse": "#FDF6F6", "modernise": "#FBF6F9", "governance": "#F6F5FA", "external": "#FAFAFA",
    "claude": "#FDF7F2", "copilot": "#F7F9FA", "gateway": "#F2FBFC", "white": "#FFFFFF",
    "data": "#FAFAFA", "gate": "#FDF6F6", "note": "#FFFDF5", "ok": "#F6FBF5", "warn": "#FFFAF4",
    "state": "#FFFFFF",
}

FONT = "Helvetica"


@dataclass
class Diagram:
    name: str
    title: str
    subtitle: str = ""
    width: int = 1600
    height: int = 1000
    _cells: list[ET.Element] = field(default_factory=list)
    _edge_n: int = 0
    _ids: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.text("title", f"<b>{self.title}</b>", 30, 20, self.width - 60, 34, size=22)
        if self.subtitle:
            self.text("subtitle", self.subtitle, 30, 56, self.width - 60, 24, size=13, color="#555555")

    # ---- primitives -------------------------------------------------------
    def _cell(self, cid: str, value: str, style: str, x: float, y: float, w: float, h: float) -> None:
        if cid in self._ids:
            raise ValueError(f"duplicate id {cid} in {self.name}")
        self._ids.add(cid)
        c = ET.Element("mxCell", id=cid, value=value, style=style, vertex="1", parent="1")
        g = ET.SubElement(c, "mxGeometry", x=str(x), y=str(y), width=str(w), height=str(h))
        g.set("as", "geometry")
        self._cells.append(c)

    def node(self, cid: str, label: str, x: float, y: float, w: float = 180, h: float = 60,
             kind: str = "harness", size: int = 12, bold: bool = False, extra: str = "") -> str:
        fill, stroke = PALETTE[kind]
        style = (f"rounded=1;whiteSpace=wrap;html=1;arcSize=10;fillColor={fill};strokeColor={stroke};"
                 f"fontFamily={FONT};fontSize={size};{'fontStyle=1;' if bold else ''}{extra}")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def gate(self, cid: str, label: str, x: float, y: float, w: float = 110, h: float = 70, size: int = 10) -> str:
        fill, stroke = PALETTE["gate"]
        style = (f"rhombus;whiteSpace=wrap;html=1;fillColor={fill};strokeColor={stroke};"
                 f"fontFamily={FONT};fontSize={size};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def db(self, cid: str, label: str, x: float, y: float, w: float = 140, h: float = 80,
           kind: str = "data", size: int = 11) -> str:
        fill, stroke = PALETTE[kind]
        style = (f"shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;backgroundOutline=1;size=10;"
                 f"fillColor={fill};strokeColor={stroke};fontFamily={FONT};fontSize={size};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def doc(self, cid: str, label: str, x: float, y: float, w: float = 150, h: float = 60,
            kind: str = "white", size: int = 11) -> str:
        fill, stroke = PALETTE[kind]
        style = (f"shape=document;whiteSpace=wrap;html=1;boundedLbl=1;size=0.18;fillColor={fill};"
                 f"strokeColor={stroke};fontFamily={FONT};fontSize={size};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def actor(self, cid: str, label: str, x: float, y: float, w: float = 180, h: float = 60, size: int = 12) -> str:
        return self.node(cid, label, x, y, w, h, kind="human", size=size)

    def note(self, cid: str, label: str, x: float, y: float, w: float = 220, h: float = 80, size: int = 11) -> str:
        fill, stroke = PALETTE["note"]
        style = (f"shape=note;whiteSpace=wrap;html=1;size=14;align=left;spacingLeft=8;spacingRight=6;"
                 f"fillColor={fill};strokeColor={stroke};fontFamily={FONT};fontSize={size};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def group(self, cid: str, label: str, x: float, y: float, w: float, h: float,
              kind: str = "harness", size: int = 13, dashed: bool = True) -> str:
        _, stroke = PALETTE[kind]
        fill = GROUP_FILL.get(kind, "#FFFFFF")
        style = (f"rounded=1;whiteSpace=wrap;html=1;arcSize=2;fillColor={fill};strokeColor={stroke};"
                 f"{'dashed=1;' if dashed else ''}verticalAlign=top;align=left;spacingLeft=10;spacingTop=4;"
                 f"fontStyle=1;fontFamily={FONT};fontSize={size};fontColor={stroke};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def text(self, cid: str, label: str, x: float, y: float, w: float, h: float,
             size: int = 12, color: str = "#222222", align: str = "left") -> str:
        style = (f"text;html=1;whiteSpace=wrap;align={align};verticalAlign=top;fontFamily={FONT};"
                 f"fontSize={size};fontColor={color};")
        self._cell(cid, label, style, x, y, w, h)
        return cid

    def edge(self, src: str, tgt: str, label: str = "", dashed: bool = False, color: str = "#555555",
             exit: tuple[float, float] | None = None, entry: tuple[float, float] | None = None,
             straight: bool = False, both: bool = False, width: float = 1.2, size: int = 10,
             points: list[tuple[float, float]] | None = None) -> str:
        self._edge_n += 1
        eid = f"e{self._edge_n}"
        style = ("html=1;rounded=1;endArrow=block;endFill=1;"
                 f"strokeColor={color};strokeWidth={width};fontFamily={FONT};fontSize={size};"
                 "labelBackgroundColor=#FFFFFF;fontColor=#333333;")
        if not straight:
            style += "edgeStyle=orthogonalEdgeStyle;orthogonalLoop=1;jettySize=auto;"
        if dashed:
            style += "dashed=1;"
        if both:
            style += "startArrow=block;startFill=1;"
        if exit:
            style += f"exitX={exit[0]};exitY={exit[1]};exitDx=0;exitDy=0;"
        if entry:
            style += f"entryX={entry[0]};entryY={entry[1]};entryDx=0;entryDy=0;"
        c = ET.Element("mxCell", id=eid, value=label, style=style, edge="1", parent="1",
                       source=src, target=tgt)
        g = ET.SubElement(c, "mxGeometry", relative="1")
        g.set("as", "geometry")
        if points:
            arr = ET.SubElement(g, "Array")
            arr.set("as", "points")
            for px, py in points:
                ET.SubElement(arr, "mxPoint", x=str(px), y=str(py))
        self._cells.append(c)
        return eid

    # ---- composites -------------------------------------------------------
    def legend(self, x: float, y: float, items: list[tuple[str, str]], w: float = 170) -> None:
        h = 30 + 26 * len(items)
        self.group(f"legend", "Legend", x, y, w, h, kind="white", size=11, dashed=False)
        for i, (kind, label) in enumerate(items):
            if kind == "gate":
                self.gate(f"lg{i}", "", x + 10, y + 28 + 26 * i, 22, 18)
            elif kind == "edge-dashed":
                self.text(f"lg{i}", "- - &#8594;", x + 8, y + 26 + 26 * i, 34, 20, size=11, color="#555555")
            else:
                self.node(f"lg{i}", "", x + 10, y + 28 + 26 * i, 22, 18, kind=kind)
            self.text(f"lgt{i}", label, x + 40, y + 26 + 26 * i, w - 45, 22, size=10)

    def grid(self, prefix: str, x: float, y: float, col_w: list[float], row_h: float,
             rows: list[list[str]], header_kind: str = "core", fills: dict[str, str] | None = None,
             first_col_kind: str = "white", size: int = 11) -> None:
        """Simple table: rows[0] is the header. fills maps cell text → palette kind."""
        cy = y
        for r, row in enumerate(rows):
            cx = x
            for c, val in enumerate(row):
                if r == 0:
                    kind, bold = header_kind, True
                elif c == 0:
                    kind, bold = first_col_kind, False
                else:
                    kind, bold = (fills or {}).get(val, "white"), False
                fill, stroke = PALETTE[kind]
                align = "left;spacingLeft=6" if c == 0 else "center"
                style = (f"rounded=0;whiteSpace=wrap;html=1;fillColor={fill};strokeColor=#BBBBBB;"
                         f"fontFamily={FONT};fontSize={size};align={align};{'fontStyle=1;' if bold else ''}")
                self._cell(f"{prefix}_{r}_{c}", val, style, cx, cy, col_w[c], row_h)
                cx += col_w[c]
            cy += row_h

    # ---- output -----------------------------------------------------------
    def to_xml(self) -> str:
        mxfile = ET.Element("mxfile", host="sdlc-harness-generator", version="1.0")
        diagram = ET.SubElement(mxfile, "diagram", name=self.name, id=self.name)
        model = ET.SubElement(diagram, "mxGraphModel", dx="1600", dy="1000", grid="1", gridSize="10",
                              guides="1", tooltips="1", connect="1", arrows="1", fold="1", page="1",
                              pageScale="1", pageWidth=str(self.width), pageHeight=str(self.height),
                              math="0", shadow="0", background="#FFFFFF")
        root = ET.SubElement(model, "root")
        ET.SubElement(root, "mxCell", id="0")
        ET.SubElement(root, "mxCell", id="1", parent="0")
        # groups first so they render behind
        groups = [c for c in self._cells if "verticalAlign=top;align=left;spacingLeft=10" in c.get("style", "")]
        others = [c for c in self._cells if c not in groups]
        for c in groups + others:
            root.append(c)
        ET.indent(mxfile, space="  ")
        return ET.tostring(mxfile, encoding="unicode")

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.to_xml())
