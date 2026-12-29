---
name: okf-graph
description: Exporting the OKF bundle's link graph (the docs graph export, as DOT, SVG or JSON) and packaging the OKF static HTML viewer for the okf-viewer container and the CI artifact (the viewer packaging), neither in this runtime yet. Use after updating docs/knowledge, or when someone wants to browse the bundle as a graph.
---

# OKF graph and viewer

The graph's nodes are the bundle's concepts; its edges are the markdown links from one concept to another
(directed, untyped — the prose says what the relationship is). Links to index files, frozen design files,
images and external URLs are not edges.

## Export the graph

The docs graph export writes the graph as JSON (on standard output), DOT or SVG (into a file such as
`docs/knowledge/_meta/graph.svg`). It is not in this runtime yet: report that it did not run (contract item 10), and
never draw or write the graph yourself.

- `json`: `{ name, nodes: [{ id, type, title, summary, status }], edges: [{ source, target }] }`, sorted, stable.
- `dot`: Graphviz, one box per concept coloured by type.
- `svg`: a ready picture (concepts on a circle, grouped by type); no Graphviz needed.
- Output is deterministic: an unchanged bundle exports byte-identical files, so diffs show real changes.

## Package the viewer

The viewer packaging writes the viewer into the local stack (`http://127.0.0.1:7420`) or into a directory to upload
as the CI artifact (`okf-viewer`). It is not in this runtime yet either: report that it did not run.

- The viewer is OKF's own static visualiser (search, type filter, layouts, concept detail with backlinks).
  It writes `index.html`, `graph.json`, `graph.dot`, `graph.svg` and `healthz`.
- Starting the local stack packages `docs/knowledge` into it, and the `okf-viewer` container serves it on
  `127.0.0.1:${HARNESS_OKF_VIEWER_PORT:-7420}`; packaging the viewer again refreshes it after changes.
- The page loads its two libraries (cytoscape, marked) from jsdelivr, pinned with Subresource Integrity; viewing
  it needs internet access.

## Hand back

Report the graph's counts (concepts, links) when the export ran, the viewer location (URL or artifact directory),
and any concept with no links in or out — usually a missing link in the traceability chain — or that neither ran.
