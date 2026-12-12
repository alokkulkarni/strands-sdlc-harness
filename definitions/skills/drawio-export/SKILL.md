---
name: drawio-export
description: Exporting draw.io diagrams to PNG (2x) and cropped PDF with harness docs diagram export (an even margin, its settings, finding draw.io), the stale-export check CI runs, and handing the PNG and PDF paths to okf-documenter for embedding. Use after creating or changing any .drawio file.
---

# draw.io export

## Export

```bash
harness docs diagram lint docs/knowledge/diagrams/accounts-containers.drawio     # first: fix every finding
harness docs diagram export docs/knowledge/diagrams/accounts-containers.drawio   # one file
harness docs diagram export docs/architecture                                    # a folder (and its drawio/)
```

- Runs the draw.io desktop CLI under `xvfb-run` on Linux without a display; the runner image has both. It looks
  for draw.io in `DRAWIO`, then `env.DRAWIO` in `.claude/settings.local.json` (this project's own settings,
  git-ignored), then `drawio` or `draw.io` on PATH, then the usual install places (the macOS app in
  `/Applications` or `~/Applications`, the Linux packages, snap, flatpak, Windows' installers).
- **Not found:** the export refuses, listing what it tried and how to record a path. Stop and return that message:
  the orchestrator asks the person, who records it once for the project (they add `"DRAWIO": "/path/to/drawio"` under `"env"` in `.claude/settings.local.json`, keeping what the file already has; no agent edits that file or sets `DRAWIO`),
  installs draw.io, or runs the node where it is. Never search the disk for it or install it. The file is read only
  while git does not track it, and a recorded program is never one inside the repository.
- Writes `png/<name>.png` and `pdf/<name>.pdf` beside the source (or beside its `drawio/` directory), with the
  same margin on every side, and records the source's sha256 and the export settings in `diagram-exports.json`.
- Settings: `--border <px>` (default 20, the margin around the diagram), `--scale <n>` (default 2, the PNG's
  scale) and `--pdf crop|page` (default `crop`: one page the size of the diagram and its margin; `page`: the
  diagram's own page setup, over several pages when it is larger). A folder keeps the last settings it was
  exported with; later exports and `--check` use them unless told otherwise. Keep the defaults unless the person
  asks.
- Only the first page of a `.drawio` is exported (PNG and PDF alike).
- Never edit the PNG, the PDF or `diagram-exports.json` by hand; re-export instead.
- The `.drawio`, both exports and the manifest go in one commit: yours when `git commit` is on your command list,
  otherwise the orchestrator's (return all their paths).

## Stale check

```bash
harness docs diagram export --check docs/knowledge/diagrams
harness docs diagram export --check        # docs/architecture, docs/knowledge/diagrams and each per-change folder
```

Fails when a `.drawio` changed since its export, a PNG or PDF is missing, an export was made with other settings
or by an older harness, a PNG is not a PNG, a cropped PDF is not one page of its PNG's shape, a recorded source
is gone, or a source is not well-formed XML (two attributes with no space between them, a duplicate attribute, a
`<` or a stray `&` in a value): correct the line and column it names, then export again. It reads the PNG and PDF itself, so checking a PDF needs no other tool: look at the PNG for the layout and
margins, and let `--check` vouch for the PDF. Run it
before handing over; CI runs it where the repository's workflow does (the harness's own CI checks its diagrams;
product repos get the docs workflow with M10), so a diagram edit without a re-export fails the PR (REQ-DOC-004).

## Hand over

Return the paths; okf-documenter embeds them in the diagram's concept (`diagrams/<name>.md`) and links it from
the concepts it illustrates:

```markdown
![Accounts — C4 container view](png/accounts-containers.png)

[PDF](pdf/accounts-containers.pdf) · [draw.io source](accounts-containers.drawio)
```
