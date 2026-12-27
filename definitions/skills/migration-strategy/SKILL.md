---
name: migration-strategy
description: "Deciding how each part of a legacy system moves — retire, rehost, replatform, refactor or rewrite — and in what order: the strangler-fig sequence, cutover criteria and rollback per step, data-ownership moves apart from code moves, numeric-semantics risks, what the characterisation suite must cover first, and the language-neutral target-spec inputs. Use as migration-planner."
---

# Migration strategy

Migrate through intent, not line by line (ADR-0009): reverse engineer, characterise, spec the target from confirmed
rules and contracts, build through the normal pipeline, prove equivalence, then cut over (SDD 06 §1). Your plan
(`docs/migration/migration-plan.md`) is what the SMEs approve before any migration node runs (human gate
`sme-plan-approval`). Their GitHub review binds the plan and the target-spec inputs as committed at the reviewed
commit: both are committed before the review (with `commit`; if you are not offered it, list them in your final
report, contract item 11), and an edit after it needs a new review.

## 1. A strategy per component (SDD 06 §2)

| Strategy | Choose when | Evidence to cite |
|---|---|---|
| Retire | no callers and no business value | the graph's callers (`code-graph-queries`), the SME's confirmation |
| Rehost | only the platform moves | build and runtime files; no code change |
| Replatform | a runtime or framework upgrade | versions in the manifests; the upgrade path (`openrewrite-recipes`, `dotnet-upgrade`) |
| Refactor | the structure is the problem | hotspots, coupling (`deps/modules.json`) |
| Rewrite | the language or architecture changes | the confirmed rules and contracts the target is specified from |

For each: rationale, risk, effort band, and the cited facts (`path:Lx-Ly`). Every component in the system view is in
the plan, including the ones you retire.

## 2. The strangler-fig sequence

1. A facade first (routing at the boundary: an API gateway, a batch dispatcher, a message router).
2. Then components in dependency order, leaves before hubs (`dependency-levels`).
3. Code moves and data-ownership moves are separate steps: a shared table moves to an owned store by change data
   capture or dual-write with reconciliation, chosen per case in the target spec (SDD 06 §7).
4. Every step is independently releasable and reversible.

Per step write its **cutover criteria** — the characterisation suite green on both sides, the equivalence diff
equivalent, a parallel run (or shadow traffic) for a named duration with zero unexplained differences — and its
**rollback** (route back through the facade; what happens to data written meanwhile).

## 3. What the characterisation suite covers first (REQ-MIG-002)

List, per component, the behaviour the suite must pin before work starts: each `sme-confirmed` rule (a scenario
tagged `@rule:<id>`), the batch files or API calls at the boundary (snapshots, record/replay), and calculations over
their full range (property tests). Rules that are not yet confirmed are listed as open: they cannot define target
behaviour.

## 4. Numeric-semantics risks (`numeric-semantics`)

Call out, per component: precision and scale (`COMP-3`, `decimal`), rounding modes and where the legacy code
truncates, overflow behaviour (a result too large for its field), collation (EBCDIC vs ASCII), dates and time zones,
fixed-width formats at boundaries. A legacy behaviour that looks like a defect (an overflow that silently drops digits)
is still behaviour: the plan says whether the target keeps it or the SMEs change it, and a change is recorded on the
rule (`numericSemantics`) before the SMEs' review — never fixed silently by the coder.

## 5. Target-spec inputs (`docs/migration/target-spec-inputs.md`)

Language-neutral behaviour per component, from confirmed rules and contracts (REQ-MIG-003): inputs, outputs,
decisions, error handling, performance and volume. Do not carry over legacy structure (paragraphs, copybook
naming, screen-driven flow) unless a boundary requires it. This is spec-author's input; the target spec goes through
the freeze like any other.
