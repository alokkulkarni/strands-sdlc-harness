---
title: Build plan — strands-sdlc-harness
status: Draft v0.1 — not frozen (freeze in M02)
---

# Build plan

Spec first, then a spike, then the freeze; every milestone after that is test-first and lands as one or more
PRs on `feature/Mxx-<slug>` branches. Each PR runs the critic and validator in fresh contexts (CLAUDE.md
rule 24).

## 1. Milestone DAG

![Milestone DAG](../docs/architecture/png/a05-milestone-dag.png)

```text
Layer 0  M00 spec review (this PR)
Layer 1  M01 spike (Strands runtime questions S-01…S-10)
Layer 2  M02 freeze, repository skeleton and CI
Layer 3  M03 core schemas and carried content
Layer 4  M04 state engine and CLI
Layer 5  M05 policy (needs M04's state API for its stateful rules; its Cedar compiler can start after M03)
Layer 6  M06 runtime and typed tools (needs M04, M05)
Layer 7  M07 worker and API (needs M06)
Layer 8  M08 console I (needs M07)         ∥  M10 evals and end-to-end (needs M06, M07)
Layer 9  M09 console II (needs M08)        ∥  M11 brownfield (needs M10)  ∥  M12 governance (needs M10)
         M13 squad, Jira and Actions (needs M07, M10)
Layer 10 M14 pilot 0.1 on Compose (needs M08, M09, M11, M12, M13)
Layer 11 M15 Kubernetes (needs M14)
```

## 2. Milestones

| ID | Delivers | Exit criteria | Mode |
|----|----------|---------------|------|
| M00 | This spec pack: requirements, carry-over, clarifications, SDD, ADRs, diagrams, CLAUDE.md | Owner answers Q-02…Q-08, accepts or changes P-01…P-04, approves the PR | interactive |
| M01 | `docs/spikes/M01.md`: answers to S-01…S-10 with runnable spike code under `spikes/` | Each S-question passes or the SDD and ADRs are corrected in the same PR | interactive |
| M02 | Freeze record (`spec-freeze.json`); uv workspace and console skeleton; lint, type, test, coverage and import-rule gates; Compose skeleton; CODEOWNERS; PR template | CI green on an empty feature; import rules fail a planted violation | unattended |
| M03 | `sdlc_core`: Pydantic schemas from sdlc-harness JSON Schemas, loaders for definitions and governance, profiles, gate catalogue; content copied: agents, 63 skills, profiles, governance (+ `strands` bindings, `build-hosts.yaml`), fixtures, `code-intel`, `model-tasks` | Every sdlc-harness fixture's `.harness/` files validate; every agent and skill loads; ≥85% coverage | unattended |
| M04 | `sdlc_state` and `sdlc_cli`: change IDs, state branch, plan DAG, leases, clarifications, freeze, verdicts, gates, gate verify, evidence, audit chain, run records | sdlc-harness CLI cases ported for these commands pass; three-level branching on a fixture repo | unattended |
| M05 | `sdlc_policy`: Cedar compiler and golden bundles; the plugin; ported rules; fail-closed; interrupts; stop rules (with fake events) | Parity table: every ported hook case passes as a tool-call case; fault injection denies | unattended |
| M06 | `sdlc_runtime` and `sdlc_tools`: agent builder, gateway model, Docker sandbox, sessions, typed tools | One node (spec-author on `sample-java-service`) runs end to end from `sdlc run --node`, through the gateway, in a container, with an audit chain | interactive |
| M07 | `sdlc_worker` and `sdlc_api`: run slots, container lifecycle, worktrees, resume, events, OIDC with Dex, role matrix, REST; identity ADR (replaces sdlc-harness ADR-0016) | Kill-and-resume tests; role matrix test covers every route | unattended |
| M08 | Console I: changes, change, run (live and replay), inbox, clarifications, repositories, start change | Playwright journeys for each page; axe clean; WCAG 2.2 AA keyboard pass | unattended |
| M09 | Console II: registry views and editors for agents, skills, MCP, models, permissions, profiles → PRs; CI for configuration PRs | A skill, an agent and a permission change each go from editor to merged PR to first use | interactive |
| M10 | Eval runner on Strands (runs, pass rate, two-thirds rule, budgets, trace graders); carried cases; greenfield end-to-end on `sample-java-service` and `sample-react-web`; nightly | Every agent meets its threshold; a full greenfield change merges on the fixture repo | interactive |
| M11 | Brownfield: reverse engineering with `code-intel`, as-is docs, rules register, characterisation, migration and upgrade on the legacy fixtures | Carried RE and MIG acceptance on `sample-java-service-legacy`, `sample-monolith-dotnet`, `sample-legacy-cobol` | unattended |
| M12 | Regulated profile: attestation, evidence pack, audit shipping, model-risk checks, trace view | Regulated change cannot merge without approvals; tampered audit detected | unattended |
| M13 | One squad end to end: squad file, Jira features through the Jira MCP server, Actions entry point, budgets and WIP | A Jira feature goes to a merged PR started from a label | interactive |
| M14 | Pilot 0.1: versioned images and packages, release notes, onboarding guide, pilot runbook; decision on sdlc-harness (Q-02) | Pilot squad onboards a repository in under 10 minutes (NFR-005) | interactive |
| M15 | Kubernetes: Helm chart, runs as Jobs, custom sandbox in the Job's pod (own ADR) | The M10 end-to-end passes on a kind cluster | unattended |

## 3. Traceability (requirements → milestones)

| Requirements | Milestones |
|--------------|------------|
| REQ-RUN-001…003 | M01 (spike), M06 |
| REQ-RUN-004, 005 | M01, M06, M07 (lifecycle), M15 (Kubernetes) |
| REQ-RUN-006 | M01, M06 |
| REQ-RUN-007, 008 | M06, M07 |
| REQ-RUN-009…013 | M07, M13 (REQ-RUN-011 Actions entry point) |
| REQ-POL-001…007 | M05, M06 (wired into the runtime) |
| REQ-POL-008 | M09 |
| REQ-STA-001…004 | M03 (schemas), M04 |
| REQ-APR-001…004 | M04 (merge rules), M05 (no agent approval), M07 (identity), M08 (inbox) |
| REQ-CON-001 | M07 |
| REQ-CON-002…006, 011 | M08 |
| REQ-CON-007…009 | M09 |
| REQ-CON-010 | M12 |
| Carried ORC | M04, M06, M07 |
| Carried AGT | M03 (content), M06, M10 |
| Carried MDL, MCP | M03 (registers), M06 (runtime), M07 (gateway keys), M13 (Jira) |
| Carried RE, MIG, DOC | M11 |
| Carried GOV, SEC, OBS | M04, M05, M12 |
| Carried QA | M02 (gates), M10 (evals) |
| Carried DST | M14 |
| Carried SQD | M13 |
| NFR-012…015 | M01, M07, M08, M06 |

## 4. Progress

| Milestone | Status | PR |
|-----------|--------|----|
| M00 | in review | — |
