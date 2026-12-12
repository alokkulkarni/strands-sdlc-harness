---
name: okf-graph
description: Exporting the OKF bundle's link graph (harness docs graph as DOT, SVG or JSON) and packaging the OKF static HTML viewer for the okf-viewer container and the CI artifact (harness docs viewer). Use after updating docs/knowledge, or when someone wants to browse the bundle as a graph.
---

# OKF graph and viewer

The graph's nodes are the bundle's concepts; its edges are the markdown links from one concept to another
(directed, untyped — the prose says what the relationship is). Links to index files, frozen design files,
images and external URLs are not edges.

## Export the graph

```bash
harness docs graph --format json            # stdout; also dot and svg
harness docs graph --format svg --out docs/knowledge/_meta/graph.svg
```

- `json`: `{ name, nodes: [{ id, type, title, summary, status }], edges: [{ source, target }] }`, sorted, stable.
- `dot`: Graphviz, one box per concept coloured by type.
- `svg`: a ready picture (concepts on a circle, grouped by type); no Graphviz needed.
- Output is deterministic: an unchanged bundle exports byte-identical files, so diffs show real changes.

## Package the viewer

```bash
harness docs viewer                         # into the local stack: http://127.0.0.1:7420
harness docs viewer --out okf-viewer        # a directory to upload as the CI artifact
```

- The viewer is OKF's own static visualiser (search, type filter, layouts, concept detail with backlinks).
  It writes `index.html`, `graph.json`, `graph.dot`, `graph.svg` and `healthz`.
- `harness up` packages `docs/knowledge` into the stack, and the `okf-viewer` container serves it on
  `127.0.0.1:${HARNESS_OKF_VIEWER_PORT:-7420}`; rerun `harness docs viewer` to refresh it after changes.
- The page loads its two libraries (cytoscape, marked) from jsdelivr, pinned with Subresource Integrity; viewing
  it needs internet access.

## Hand back

Report the graph's counts (concepts, links), the viewer location (URL or artifact directory), and any concept
with no links in or out — usually a missing link in the traceability chain.
