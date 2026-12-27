---
name: as-is-docs
description: Writing the as-is OKF document set of a brownfield repository from the reverse-engineering outputs in .harness/re/ — the documents to produce, citing every factual statement, marking inferred decisions and confidence, and what to do with claims the code does not support. Use in okf-documenter's as-is mode (B5 nodes).
---

# As-is documentation

As-is docs describe what the code does today, from `.harness/re/` (inventory, modules, dependencies, rules,
UI catalogue), never from what old docs claim. They live under `docs/knowledge/as-is/` (folders below are
relative to it). They are OKF concepts (`okf-authoring`) with `sources` on every
one; the as-is docs validation enforces that (not in this runtime yet: report that it did not run, contract item
10).

## The set

| Concept | Folder | From |
|---|---|---|
| System overview, context, glossary, onboarding guide | `system/` | inventory, modules |
| Component catalogue: purpose, responsibilities, interfaces | `components/` | `modules/<module>.json` |
| API catalogue, linking OpenAPI/AsyncAPI generated from code | `apis/` | extracted routes and contracts |
| Data dictionary | `data/` | schema extraction |
| ERD and key-flow sequences | `diagrams/` (drawio-architect's node, not yours) | schema extraction, call graph |
| Inferred decisions | `decisions/ADR-NNNN-*.md` | patterns visible in code |
| Business rules | `rules/BR-*.md` | rule register |
| Screens | `screens/` (ui-reverse-engineer's node; link them) | UI catalogue |
| Coverage | `_meta/coverage.md` | coverage figures |

Your B5 node's outputs are the folders `system/`, `components/`, `apis/`, `data/`, `decisions/`, `rules/` and
`_meta/` (and `.harness/re/coverage.json`); it runs after the diagrams and the UI catalogue (SDD 05: E8 before E9),
so link both; the coverage build comes last (not in this runtime yet: report that `coverage.json` was not rebuilt,
contract item 10, and never write it yourself). Every folder needs at least an `index.md` (the citations sample
refuses an output that does not exist): say "none found" there, with what was searched, when the code has none.

## Citations

- Every factual statement traces to a citation `path/to/file.ext:L120-L148` (SDD 05 §9): list them in the
  concept's `sources`, and keep each claim next to the code it came from (one claim, one citation where you can).
- Cite the narrowest range that shows the claim on its own; a neighbouring function does not support it.
- Numbers (rates, limits, amounts), business rules and security behaviour always carry a citation.

## Inferred content

- Decisions read from the code get `status: inferred` and `confidence`: `high` when a parser derived it,
  `medium` when the code shows it plainly, `low` when it is an interpretation. Say "inferred from" in the body.
- A README, wiki or comment claim the code does not show is not documented as fact. Leave it out, or list it
  under an "Unverified claims" heading with where it came from and that no code supports it.
- Low-confidence content is marked so in the text, not only in frontmatter.

## Done

The as-is docs validation passes, the validator's `citations` gate (the `citation-check` skill) passes on
its sample, and the coverage build has written `.harness/re/coverage.json`, whose figures (code cited, rules
sme-confirmed, screens captured; characterisation not measured until M12) are in `_meta/coverage.md` with the
graph's gaps when it is incomplete. Each of these this runtime cannot run yet is reported as not run (contract item
10). Only `sme-confirmed` rules are stated as confirmed.
