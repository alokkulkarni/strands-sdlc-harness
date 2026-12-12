---
name: okf-authoring
description: Writing the repo's Open Knowledge Format (OKF v0.1) bundle in docs/knowledge with the harness profile — concept types and frontmatter, one concept per component, API, entity, decision, requirement, rule, screen and test suite, relative links, index files, and what harness docs validate checks. Use when creating or changing OKF concepts.
---

# OKF authoring

The bundle is a directory of markdown files with YAML frontmatter (OKF v0.1, pinned by ADR-0007; the spec is
vendored in `packages/okf-tools/vendor/okf/SPEC.md`). Links between files make the knowledge graph.

## Layout

```text
docs/knowledge/
├── index.md            # generated; the only file allowed frontmatter besides concepts: okf_version
├── log.md              # optional history, ## YYYY-MM-DD headings, newest first
├── system/ components/ apis/ data/ decisions/ requirements/ rules/ screens/ tests/
├── diagrams/           # <name>.md concepts embedding png/<name>.png; .drawio, png/, pdf/
└── _meta/coverage.md   # as-is coverage figures
```

`index.md` and `log.md` are reserved at every level: never use them for a concept.

## Frontmatter (every concept)

| Field | Value |
|---|---|
| `type` | one of `system`, `component`, `api`, `data`, `decision`, `requirement`, `rule`, `screen`, `test-suite`, `diagram` |
| `title` | display name |
| `summary` | one sentence; agents and index files use it |
| `owners` | list of teams or people, e.g. `[team-payments]` |
| `status` | `current`, `inferred` (reverse-engineered) or `deprecated` |
| `changeId` | the last change that touched it, e.g. `CHG-0142` |
| `sources` | citations, `path/to/file.ext:L120-L148` (or a path, or an http(s) URL); required when `status: inferred` and in as-is mode |
| `confidence` | `high`, `medium` or `low`; required when `status: inferred` |

OKF's own optional fields (`description`, `resource`, `tags`, `timestamp`) may be added; never remove fields.

## Body

- Structural markdown: headings, lists, tables, fenced code. Conventional headings: `# Schema`, `# Examples`.
- External sources backing claims go under `# Citations` at the bottom, numbered from 1:
  `[1] [Title](https://…)`.
- Link neighbours with **relative** links (`../components/accounts.md`), so they work on GitHub; bundle-absolute
  links (`/components/accounts.md`) are valid OKF but break in GitHub's file view.
- The traceability chain must be walkable: requirement ↔ spec section ↔ component ↔ test suite ↔ rule.
- Link frozen design files where they live (`../requirements/requirements.md#…`); never copy, move or edit them.

## Rules

- One concept per thing; update the existing concept instead of adding a near-duplicate.
- Deprecate (`status: deprecated`, a line saying what replaced it) rather than delete when history matters.
- Keep `summary` to one sentence; detail goes in the body.
- Document only what the code and the accepted spec say.
- After editing: `harness docs index` (regenerates every `index.md`; never hand-edit them), then
  `harness docs validate`.

## What `harness docs validate` fails on

| Rule | Meaning |
|---|---|
| `okf/frontmatter`, `okf/type` | a concept without a parseable frontmatter mapping or a non-empty `type` |
| `okf/index-frontmatter`, `okf/index-structure` | an index with frontmatter (beyond the root's `okf_version`), no heading, or an entry that is not `* [Title](url) - description` |
| `okf/log-date`, `okf/log-order` | a log heading that is not `## YYYY-MM-DD`, or dates not newest first |
| `harness/type`, `harness/field`, `harness/status`, `harness/owners`, `harness/confidence` | the profile fields above |
| `harness/sources`, `harness/citation` | missing sources on an inferred (or as-is) concept; a citation not in the format above |
| `harness/citations-section` | a `# Citations` line that is not `[n] [title](link)` in order |
| `link/broken` | a relative or bundle-absolute link (or image) to a file that does not exist |

`--profile okf` checks plain OKF conformance only; `--as-is` requires `sources` on every concept.

## Recording docs-valid

Once `harness docs validate` passes, record the attestation on your own node:
`harness gate record --node <id> --gate docs-valid`. `reviewer.kind` is `tool` (the check is the tool's) and
`reviewer.id` is `okf-documenter`: you, the recording agent, never the tool's name (`harness docs validate`).
The hooks record which agent called `harness gate record`, and the CLI refuses an id that is not that agent.
`harness gate verify` runs `harness docs validate` again on the recorded attestation.

## The verdict's shape

Generated from the gate-verdict schema; `harness gate record` refuses anything else and names every problem at once:

- Top level: only verdict, reviewer, authors, reviewedCommit, summary and findings; the CLI fills the change, node, gate, time and hashes, and `reviewedCommit` with HEAD (leave it out: only a tests-red-first attestation names its red commit, and a person's approval the commit reviewed).
- `verdict`: pass, changes-required or fail.
- `reviewer`: `kind` (agent or tool; a person's approval is recorded with --human) and `id` (your agent id); no other key but session, modelAlias, model and reference.
- `findings`: a list; each has id, severity and message, and may have requirement, location and suggestion; `severity` is blocker, major, minor or info.
- `summary`: at most 1000 characters.

A ready-to-fill docs-valid attestation on your own node; put the counts `harness docs validate` printed in place of `<n>` and `<m>`:

<!-- verdict-example -->
```json
{
  "verdict": "pass",
  "reviewer": {
    "kind": "tool",
    "id": "okf-documenter"
  },
  "summary": "harness docs validate passed: <n> concepts, <m> links, no finding.",
  "findings": []
}
```

Write it with your Write tool to `.harness/tmp/<node>-record-input.json` (a file in the checkout named without
"verdict" or "attestation"; a file so named is a record's, which agents never write), then pass it on stdin:
`harness gate record --node <id> --gate docs-valid < .harness/tmp/<node>-record-input.json`. Record once, the real
attestation, never one to test the form; if the line is refused, report the refusal as it is and stop.
