---
name: drawio-c4
description: Authoring C4 (context, container, component), sequence, deployment, data and screen-flow diagrams as draw.io XML — shapes and colours per element type, labelled relationships, legend and title block, layout limits, and the mxGraph XML patterns. Use when writing or updating a .drawio file.
---

# draw.io C4 conventions

Diagrams live in `docs/knowledge/diagrams/<name>.drawio` (kebab-case, view in the name:
`accounts-containers.drawio`); the solution architecture's views in `docs/architecture/drawio/<name>.drawio`, and a
change's extra views in `docs/knowledge/diagrams/<change-id>/`. One diagram, one purpose; at most 25 shapes besides
the title block and the legend (the diagram lint counts them).

## Elements

| Element | Shape | Fill / stroke | Label |
|---|---|---|---|
| Person | `shape=umlActor` or rounded box | `#08427B` / `#073B6F`, white text | **Name**, role |
| Software system (in scope) | rounded rectangle | `#1168BD` / `#0B4884`, white text | **Name**, purpose |
| Container | rounded rectangle | `#438DD5` / `#3C7FC0`, white text | **Name** [technology], responsibility |
| Component | rounded rectangle | `#85BBF0` / `#78A8D8` | **Name** [technology], responsibility |
| Database / store | `shape=cylinder3` | container colours | **Name** [technology] |
| External system or person | same shape | `#999999` / `#8A8A8A`, white text | **Name**, what it does for us |
| Boundary | dashed rectangle, no fill, `container=1` | `#666666` | system or deployment node name |

**Boundaries are containers.** A C4 boundary (system, deployment node, zone) is a vertex with `container=1`, and the
elements inside it are its children (`parent="<boundary id>"`, geometry relative to the boundary) lying wholly
inside it. Shapes never overlap otherwise: not siblings, not two boundaries, not a shape and a boundary it is not
inside. Leave at least 20 px between shapes.

## Relationships

- Every edge has a label: verb and protocol — `Calls [HTTPS/JSON]`, `Reads and writes [JDBC]`.
- Every edge has both a `source` and a `target` shape. Arrows point in the direction of the call or data flow; one
  edge per relationship, no bidirectional arrows.
- `edgeStyle=orthogonalEdgeStyle;rounded=1` for readability; avoid crossing lines.
- **Route edges in the file.** The lint reads an edge's path as its exit point (the source's centre, or `exitX`/
  `exitY` on its border), its waypoints (`<Array as="points">`) and its entry point (the target's centre, or
  `entryX`/`entryY`). For an orthogonal edge every leg must be horizontal or vertical, so add waypoints at the corners
  (or align the shapes); and no leg may pass through a shape other than the edge's own ends and their boundaries.
  An edge from or to a boundary (a container) starts at its centre unless you set `exitX`/`exitY` (or `entryX`/
  `entryY`) on its border, so set them there, or the leg crosses the boundary's own children.

```xml
<mxCell id="e2" value="Publishes [AMQP]" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;exitX=1;exitY=0.5;entryX=0;entryY=0.5;" edge="1" parent="1" source="api" target="queue">
  <mxGeometry relative="1" as="geometry">
    <Array as="points"><mxPoint x="820" y="345"/><mxPoint x="820" y="520"/></Array>
  </mxGeometry>
</mxCell>
```

## Title block and legend

- **Title block**, top left: a vertex styled `harness=title` (with `whiteSpace=wrap`) whose text holds the view's name
  (`<System> · C4 container view`), a version `v<major>.<minor>` or the change ID `CHG-<n>`, and the date
  `YYYY-MM-DD`.
- **Legend**: a vertex styled `harness=legend` (a container whose children are the sample shapes) listing each
  element style and the edge notation used. The title block, the legend and their children are not counted in the 25.
- **Delta styles** (a brownfield change, and every amendment of the solution architecture): mark what the change adds,
  changes or removes, and show the three styles in the legend: new — `strokeColor=#2E7D32;strokeWidth=3`; changed —
  `strokeColor=#F9A825;strokeWidth=3`; removed — `strokeColor=#C62828;dashed=1;opacity=50`. Only the current change's
  delta is marked: clear the previous change's marks.
- As-is diagrams: a notes element with the citations behind each element (`path:Lstart-Lend`), and only what
  the code shows (old docs' claims are not drawn).

## XML

```xml
<mxfile host="sdlc-harness">
  <diagram id="accounts-containers" name="Containers">
    <mxGraphModel grid="1" gridSize="10" page="1" pageWidth="1600" pageHeight="1000">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
        <mxCell id="title" value="&lt;b&gt;Accounts · C4 container view&lt;/b&gt;&lt;br&gt;CHG-0007 · 2026-11-06" style="text;harness=title;whiteSpace=wrap;html=1;align=left;" vertex="1" parent="1">
          <mxGeometry x="20" y="20" width="320" height="50" as="geometry"/>
        </mxCell>
        <mxCell id="api" value="&lt;b&gt;Accounts API&lt;/b&gt;&lt;br&gt;[Java 21, Spring Boot]" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#438DD5;strokeColor=#3C7FC0;fontColor=#FFFFFF;" vertex="1" parent="1">
          <mxGeometry x="560" y="300" width="220" height="90" as="geometry"/>
        </mxCell>
        <mxCell id="e1" value="Reads and writes [JDBC]" style="edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;" edge="1" parent="1" source="api" target="db">
          <mxGeometry relative="1" as="geometry"/>
        </mxCell>
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
```

- Ids unique and meaningful; every edge has `source` and `target`; labels escaped (`&lt;`, `&amp;`).
- Uncompressed XML, so diffs are reviewable.

## Labels fit their shapes

The lint measures a label at 0.6 × font size per character and 1.2 × font size per line (default 12), with 4 px
padding, wrapped to the shape's width only when the style has `whiteSpace=wrap`. Use `whiteSpace=wrap` on boxes and
size them for their text (a 220 × 90 box holds five lines of 29 characters at 12 px). A label placed outside
its shape on purpose (`verticalLabelPosition=bottom`, as for a person) is not measured.

## Check before export

Every element typed by its style, every edge labelled and connected, legend and title present, no more than 25
shapes, nothing drawn that the spec or code does not have. Then the lint (no overlaps, labels fit, edges routed,
title block and legend: every finding fixed) and the export (`drawio-export`). The lint is not in this runtime yet:
author to the rules above and report that it did not run (contract item 10).

Save the file uncompressed (the lint refuses a compressed page).
