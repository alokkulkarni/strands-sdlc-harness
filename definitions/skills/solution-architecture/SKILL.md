---
name: solution-architecture
description: Writing or amending a repository's solution architecture document (docs/architecture/solution.md) from template.md — the 11 fixed sections covering application and infrastructure, one subsection per AWS Well-Architected pillar, distributed first with an ADR marker for any non-distributed choice, where each section's facts come from, citations and marked assumptions, as-is first and a marked delta in brownfield, improvement opportunities, and the views it embeds (C4 context, container, deployment at least) linted before export. Use as drawio-architect on a solution-arch node.
---

# Solution architecture

One document per repository: `docs/architecture/solution.md`, with its views in `docs/architecture/drawio/`,
`png/` and `pdf/`. It sits beside the OKF bundle (`docs/knowledge/`), never inside it. The first change with a design
phase writes it from [`template.md`](template.md) (in this skill's folder); every later change amends it. The change's
spec (`sdd.md`, `contracts/`, `adr/`) follows it, and the one freeze approval covers requirements, architecture and
spec together. The document is never frozen: its versions are its git history, its frontmatter and section 11.

## The sections (fixed: keep all eleven, in order)

| # | Section | Where its facts come from |
|---|---|---|
| 1 | Context and scope | the intent, `requirements.md`, the existing document; the C4 context view |
| 2 | Quality goals, principles and non-functional requirements | `requirements.md` (NFRs, acceptance criteria), the intent's "how success is observed" |
| 3 | Containers and components | the requirements; in brownfield `code-intel`, `.harness/re/modules/`, `system.json`; the C4 container view |
| 4 | Integrations, contracts and key flows | the requirements, existing `contracts/`, the code graph's endpoints; each external system and API, synchronous or asynchronous |
| 5 | Data and storage | the stores, the data each service owns, retention; `.harness/re/deps/data.json` in brownfield |
| 6 | Deployment and infrastructure | environments `dev`, `test`, `staging`, `prod`; network, runtime, scaling, cost drivers; the deployment view |
| 7 | Well-Architected | one subsection per pillar: operational excellence (with observability), security (identity, secrets, trust boundaries), reliability, performance efficiency, cost optimisation, sustainability — each with its design choices, risks and how they are met |
| 8 | Decisions | an index of the repository's ADRs (`docs/adr/`) and each change's `docs/specs/<change-id>/adr/`; every non-distributed choice marked **ADR needed** with why |
| 9 | Risks and open questions | what is unknown or assumed, with who decides |
| 10 | Improvement opportunities | only when the document existed before this change (see below) |
| 11 | Changes | per change: what it added, changed and removed, each with its reason |

A section that does not apply says so in one line ("Not applicable: no data is stored."). A claim about existing code
cites it (`path:Lstart-Lend`); an assumption is marked **Assumption:**.

## Distributed first

The primary principle: clear service boundaries, stateless services, independent deployability, asynchronous
integration where it suits, failure isolation, and observability across services (traces, metrics and logs that
follow a request). A non-distributed choice — a modular monolith, a single deployable, a shared database — is allowed
only with an ADR saying why (scale, team size, cost): mark it in section 8 as `ADR needed: <decision>` and say so in
your return; spec-author writes the ADR in the change's `adr/`, and the critic fails the spec without it.

## Brownfield: understand first, then amend

In a plan whose mode is `brownfield`, `migration` or `upgrade`:

1. **As-is first.** Write or refresh the as-is architecture (in sections 1–7, marked "As-is") from the existing
   `docs/architecture/`, the code graph (`code-intel`), the `harness re` outputs (`.harness/re/`) and the as-is bundle
   (`docs/knowledge/as-is/`). Cite every as-is claim; draw only what the code shows. The node carries the `citations`
   gate.
2. **Then the to-be as a marked delta.** Mark each element the change adds, changes or removes: in the text with
   **[new]**, **[changed]** or **[removed]**, and in the views with the legend's new, changed and removed styles
   (`drawio-c4`). List each in section 11 with its reason.

Every later amendment, in any mode, works the same way: re-read the file, change only what this change alters, mark
only this change's delta (clear the previous change's marks) and add its entry to section 11. Never rewrite existing
design without listing it.

## Improvement opportunities (section 10)

Whenever the document existed before the change, list the improvements you find in the existing design — performance,
cost, reliability, security, simplicity. For each: what it is, where (cited), why it matters, its effect on each
Well-Architected pillar, effort (S/M/L), risk, and whether it is in this change's scope. They are proposals for people
(ADR candidates or follow-up intents); never apply one. One in scope enters the change only through its requirements
and the spec freeze. On the first document, write "None yet: this is the first version."

## Views

At least C4 context, C4 container and deployment, plus the SDD 07 views the document needs (component, sequence,
data). Each is `docs/architecture/drawio/<system>-<view>.drawio`, written to `drawio-c4`, then:

```bash
harness docs diagram lint docs/architecture/drawio/<name>.drawio     # fix every finding first
harness docs diagram export docs/architecture/drawio/<name>.drawio   # PNG at 2x and PDF, beside drawio/
```

Embed each PNG where it explains the text: `![<System> — C4 container view](png/<system>-containers.png)`, the
inline form only (no reference images, no brackets in the alt text, no raw HTML): `harness docs render` embeds PNGs
under `docs/architecture/` and refuses any other image. Views the
change needs beyond the document's go to `docs/knowledge/diagrams/<change-id>/`, linted and exported the same way.

## Frontmatter

Keep the frontmatter the orchestrator stamps (`stage: solution-architecture`, `changeId`, `authors`, `upstream`); on
the first version, start the file with a `title:` only. Never write `upstream` hashes yourself.

## Check before handing over

Every section and pillar present and in order; every as-is claim cited; assumptions marked; every non-distributed
choice marked for an ADR; section 11 lists this change's delta; the three views embedded, each passing the lint and
exported; nothing drawn or described that the requirements, the code or an approved ADR does not support.
