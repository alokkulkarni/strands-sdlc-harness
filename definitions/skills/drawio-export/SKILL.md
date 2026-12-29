---
name: drawio-export
description: Exporting draw.io diagrams to PNG (2x) and cropped PDF with the draw.io CLI under xvfb-run (its settings, when draw.io is not found), the lint, export manifest and stale-export check this runtime does not have yet, and handing the PNG and PDF paths to okf-documenter for embedding. Use after creating or changing any .drawio file.
---

# draw.io export

## Export

Only an agent whose grant has `xvfb-run drawio` exports (drawio-architect); any other agent returns the `.drawio`
paths for drawio-architect's node to export, and reports the export as not run.

The diagram lint (no overlaps, labels fit, edges routed, title block and legend; `drawio-c4`) comes first. It is not
in this runtime yet: author to its rules and report that it did not run (contract item 10).

Export each source with the draw.io desktop CLI under `xvfb-run` (Linux without a display), from the worktree root,
one plain line per format:

- PNG: `xvfb-run drawio --no-sandbox --disable-gpu --disable-dev-shm-usage --export --format png --scale 2 --border 20 --output docs/architecture/png/<name>.png docs/architecture/drawio/<name>.drawio`
- PDF: `xvfb-run drawio --no-sandbox --disable-gpu --disable-dev-shm-usage --export --format pdf --crop --border 20 --output docs/architecture/pdf/<name>.pdf docs/architecture/drawio/<name>.drawio`

- The three flags before `--export` keep draw.io's renderer working in a container; keep them.
- **Not found:** when `xvfb-run` or `drawio` is not found, or draw.io fails, stop and return its message as it is
  (contract item 8): the orchestrator asks the person. Never search the disk for draw.io or install it.
- Write `png/<name>.png` and `pdf/<name>.pdf` beside the source (or beside its `drawio/` directory: a source in
  `docs/knowledge/diagrams/` exports to `docs/knowledge/diagrams/png/` and `pdf/`). The export build also frames
  the diagram so that the margin is the same on every side; it is not in this runtime yet, so `--border` gives the
  margin draw.io draws.
- Settings: `--border 20` (the margin around the diagram), `--scale 2` (the PNG's scale) and `--crop` (one PDF page
  the size of the diagram and its margin; without it the diagram's own page setup, over several pages when it is
  larger). Keep these unless the person asks.
- Only the first page of a `.drawio` is exported (PNG and PDF alike).
- The export manifest (`diagram-exports.json`: the source's sha256 and the export settings) is the diagram export's,
  which this runtime does not have yet: never write `diagram-exports.json` yourself; report that it was not written
  (contract item 10).
- Never edit the PNG or the PDF by hand; export again instead.
- The `.drawio` and both exports go in one commit: yours with `commit` when you are offered it (naming each path),
  otherwise the orchestrator's (return all their paths).

## Stale check

The stale-export check fails when a `.drawio` changed since its export, a PNG or PDF is missing, an export was made
with other settings or by an older harness, a PNG is not a PNG, a cropped PDF is not one page of its PNG's shape, a
recorded source is gone, or a source is not well-formed XML (two attributes with no space between them, a duplicate
attribute, a `<` or a stray `&` in a value). It reads the PNG and PDF itself. It is not in this runtime yet: report
that it did not run (contract item 10). Look at the PNG (`read` shows it as an image) for the layout and margins;
never render the PDF with other tools. CI runs the check where the repository's workflow does (the harness's own CI
checks its diagrams; product repos get the docs workflow with M10), so a diagram edit without a re-export fails the
PR (REQ-DOC-004).

## Hand over

Return the paths; okf-documenter embeds them in the diagram's concept (`diagrams/<name>.md`) and links it from
the concepts it illustrates:

```markdown
![Accounts — C4 container view](png/accounts-containers.png)

[PDF](pdf/accounts-containers.pdf) · [draw.io source](accounts-containers.drawio)
```
