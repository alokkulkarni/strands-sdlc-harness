---
title: SDD 07 — Documentation with OKF
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 07 — Documentation with OKF

## 1. Why OKF (ADR-0007)

The Open Knowledge Format (OKF) v0.1, published by Google Cloud in June 2026, packages
knowledge as a directory of markdown files with YAML frontmatter; ordinary markdown links
between files form a knowledge graph. It needs no platform, diffs cleanly in PRs,
and the same bundle serves people (rendered docs, graph view) and agents (context).
Spec and reference tooling: `github.com/GoogleCloudPlatform/knowledge-catalog` (`okf/SPEC.md`).

## 2. Bundle layout in a product repo

```text
docs/knowledge/
├── index.md                    # entry point, links to section indexes
├── system/                     # overview, context, glossary
├── components/<component>.md
├── apis/<api>.md               # links to OpenAPI/AsyncAPI files
├── data/<entity-or-table>.md
├── decisions/ADR-NNNN-*.md     # real and inferred (marked) decisions
├── requirements/REQ-*.md
├── rules/BR-*.md               # business rules (SDD 05)
├── screens/<screen>.md         # UI catalogue entries
├── tests/<suite>.md
├── diagrams/                   # .drawio + png + pdf
└── _meta/coverage.md           # coverage figures (REQ-RE-009)

docs/architecture/              # beside the bundle, not in it (D-44)
├── solution.md                 # the solution architecture document (SDD 02 §13), chain frontmatter
├── drawio/<name>.drawio        # its views
├── png/ · pdf/                 # their exports
```

`docs/architecture/` follows this repository's own layout. It is outside the bundle because phase 8's okf-documenter
writes `docs/knowledge/` and a file carries either chain or OKF frontmatter, not both; when the document exists, the system overview
concept in `system/` links to `../../architecture/solution.md` (index files are generated).

Each change's specs live in `docs/specs/<change-id>/` on its feature branch (SDD 02 §2); in phase 8
okf-documenter folds the accepted content into this bundle.

## 3. Concept frontmatter (harness profile of OKF)

Every concept carries the OKF-required fields plus these harness fields:

| Field | Example | Notes |
|-------|---------|-------|
| `type` | `component` | one of: system, component, api, data, decision, requirement, rule, screen, test-suite, diagram |
| `title` | `Accounts service` | |
| `summary` | one sentence | used by agents for progressive disclosure |
| `owners` | `[team-payments]` | |
| `sources` | `[src/accounts/Service.java:L10-L80]` | citations (as-is mode: mandatory) |
| `status` | `current` / `inferred` / `deprecated` | `inferred` for reverse-engineered decisions |
| `changeId` | `CHG-0142` | last change that touched it |
| `confidence` | `high` | reverse-engineered content only |

Exact required fields and link rules are taken from OKF `SPEC.md` during M8; the
harness profile only adds fields and never removes OKF ones.

## 4. Linking conventions

- Requirement → spec section → component → test suite → rule: each concept links to
  its neighbours with relative markdown links, so the traceability chain is walkable.
- Every folder has an `index.md` listing its concepts with one-line summaries.
- Diagrams are linked from the concepts they illustrate; the PNG is embedded.

## 5. Tooling (`packages/okf-tools`; the diagram and render commands are the CLI's)

| Command | Function |
|---------|----------|
| `harness docs validate` | OKF conformance + harness profile + broken links + citation format |
| `harness docs diagram lint <file or directory>` | Layout check of a `.drawio` from its XML geometry (§6), run by drawio-architect before export and by `harness plan complete` on its nodes |
| `harness docs render <file> --pdf --docx` | Render a markdown document (the solution architecture) with pandoc into the change's evidence (SDD 02 §13) |
| `harness docs index` | Regenerate `index.md` files |
| `harness docs graph --format dot\|svg\|json` | Export the link graph |
| `harness docs viewer` | Package the OKF static HTML visualiser with the bundle (served by the `okf-viewer` container; uploaded as a CI artifact) |

CI runs `validate` on every PR (REQ-DOC-002) and publishes the viewer artifact
(REQ-DOC-003).

## 6. Diagrams

- Authored in draw.io (`.drawio`); exported to **PNG and PDF** with the draw.io desktop
  CLI (`drawio -x -f png|pdf`) under `xvfb` in the runner image.
- PNGs are embedded in markdown; PDFs sit alongside for sharing.
- CI re-exports diagrams and fails when committed exports are stale (REQ-DOC-004).
- C4 views (context, container, component), sequence, deployment, data (ERD), screen
  flows and dependency graphs are the standard set; drawio-architect owns them.
- The solution architecture's views (at least C4 context, C4 container and deployment) live in
  `docs/architecture/drawio/` with their exports in `png/` and `pdf/`; every other diagram stays in
  `docs/knowledge/diagrams/`. The stale-export check covers both (REQ-DOC-004).
- **Layout lint (D-44 (12)).** `harness docs diagram lint <file or directory>` reads each uncompressed `<diagram>`
  page of a `.drawio` (a compressed page is refused, with how to save it uncompressed), deterministically and with no
  model, with each cell's geometry made absolute through its parents. Vertices are cells with `vertex="1"` whose
  parent is not an edge (edge labels are not vertices); a container is a vertex that other cells have as parent, or
  has `container=1`. It fails on:
  - two vertices whose boxes overlap, unless one is a container and the other its descendant lying wholly inside it
    (sibling containers may not overlap; C4 boundaries are containers, with their elements as children);
  - a label that overflows its shape: HTML stripped, `<br>` and newlines as breaks, 0.6 × font size per character and
    1.2 × font size per line (default font size 12), 4 px padding, wrapped to the shape's width when the style has
    `whiteSpace=wrap`; labels placed outside the shape on purpose (`verticalLabelPosition` or `labelPosition` not the
    centre, as for a person) are not measured;
  - an edge without both `source` and `target`; an edge whose path (its exit point, its waypoints, its entry point)
    enters the interior of a vertex that is not its source, its target or a container of either; an orthogonal edge
    with two consecutive route points (exit, waypoints, entry) not aligned on one axis (its drawn route is not in the file);
  - more than 25 vertices, not counting the title block, the legend and their descendants;
  - no title block (a vertex styled `harness=title` whose text has a version `v<major>.<minor>` or a change ID
    `CHG-<n>`, and a date `YYYY-MM-DD`) or no legend (a vertex styled `harness=legend`).

  drawio-architect runs it and fixes every finding before export, and `harness plan complete` refuses a drawio-architect
  node while a `.drawio` under its outputs that is uncommitted or differs from the merge-base with the base branch
  fails it. Generated diagrams (`harness re deps --export`, screen flows)
  and the harness repository's own are not linted.

## 7. Agents as readers

Agents load `docs/knowledge/index.md` first and follow links as needed, instead of
reading whole trees. The OKF bundle doubles as long-lived context for later changes.

## 8. The harness's own documentation

The harness repo's OKF bundle **links to** its frozen design files (requirements, SDD, ADRs) and
leaves them byte-identical; only unfrozen docs move into the bundle.
