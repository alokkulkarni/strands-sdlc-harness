# Carried schema test data

Copied verbatim from sdlc-harness at commit `21adf8c` (SDD §16, REQ-STA-004):

| Here | From |
|------|------|
| `schemas/` | `packages/core/schemas/` (the JSON Schemas; the reference the Pydantic models are checked against) |
| `examples/` | `specs/examples/` (one valid file per schema) |
| `negative/` | `packages/core/test/fixtures/negative/` (invalid files, at least two per schema) |

Changes to these files are deliberate deviations, each named by a decision in its commit.

`extra/` is not carried: documents written here, one folder per schema, that reach the parts of a
schema the carried files do not, so the oracle in `core_oracle.py` sees every constraint.

`governance/` is not carried either: examples of the schemas that are new here, model register
version 2 (D-41, D-45) and build hosts (SDD §6.5).

`runs/` holds the run record at version 2 (D-52; owner, 2026-12-17), which replaces the carried version 1.

`golden/ajv-formats.json` is recorded, not carried: 5,584 strings and, for each of the `date`,
`date-time` and `uri` formats, whether ajv-formats 3.0.1 (as installed in sdlc-harness `21adf8c`)
accepts each one. `test_formats.py` checks `sdlc_core.formats` against it, so the formats the oracle
uses are tied to Ajv's rather than to themselves.
