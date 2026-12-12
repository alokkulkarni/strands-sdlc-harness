---
title: <System> — solution architecture
---

# <System> — solution architecture

> One document per repository, written by the first change with a design phase and amended by each later one.
> Follows this template's eleven sections in order; a section that does not apply says so in one line. Claims about
> existing code cite `path:Lstart-Lend`; assumptions are marked **Assumption:**. In brownfield, as-is content comes
> first and this change's delta is marked **[new]**, **[changed]** or **[removed]**.

## 1. Context and scope

What the system is for, who uses it, which systems it talks to, and what is out of scope.

![<System> — C4 context view](png/<system>-context.png)

## 2. Quality goals, principles and non-functional requirements

- **Quality goals** (from `requirements.md` and the intent's "how success is observed"), most important first.
- **Principles.** Distributed first: clear service boundaries, stateless services, independent deployability,
  asynchronous integration where it suits, failure isolation, observability across services. Any departure is
  marked in section 8 with its ADR.
- **Non-functional requirements**, each with its requirement ID and how it is measured.

## 3. Containers and components

Each container (deployable or store): its responsibility, technology, the data it owns and what it calls. The
component breakdown the spec follows.

![<System> — C4 container view](png/<system>-containers.png)

## 4. Integrations, contracts and key flows

Each external system and API: direction, synchronous or asynchronous, protocol, the contract (`contracts/…`), and
what happens when it fails. The key flows, step by step (a sequence view when one helps).

## 5. Data and storage

Each store: what it holds, which service owns it (one owner per store), consistency, retention, backup and
restore, and personal or sensitive data.

## 6. Deployment and infrastructure

The environments (`dev`, `test`, `staging`, `prod`) and how a change moves through them; network (zones, ingress,
egress); runtime (compute, containers, managed services); scaling; the cost drivers.

![<System> — deployment view](png/<system>-deployment.png)

## 7. Well-Architected

Per pillar: the design choices, the risks, and how each risk is met.

### 7.1 Operational excellence

Observability (traces, metrics, logs across services), deployment and rollback, runbooks.

### 7.2 Security

Identity and access, secrets, trust boundaries, data protection, threat model highlights.

### 7.3 Reliability

Failure isolation, retries and timeouts, redundancy, recovery objectives.

### 7.4 Performance efficiency

Load expectations, latency budgets, caching, how the design scales.

### 7.5 Cost optimisation

The main costs, how they scale with use, what keeps them down.

### 7.6 Sustainability

Right-sizing, idle capacity, data kept only as long as needed.

## 8. Decisions

| Decision | ADR | Status |
|---|---|---|
| <decision> | `docs/adr/…` or `docs/specs/<change-id>/adr/…` | accepted |

A non-distributed choice is listed as **ADR needed: <decision> — why (scale, team size, cost)** until its ADR exists.

## 9. Risks and open questions

| Risk or question | Impact | Who decides | Status |
|---|---|---|---|

## 10. Improvement opportunities

Only when the document existed before this change; otherwise "None yet: this is the first version."

| Improvement | Where | Why it matters | Pillars affected | Effort | Risk | In this change's scope |
|---|---|---|---|---|---|---|

Proposals for people (ADR candidates or follow-up intents), never applied without approval.

## 11. Changes

### <CHG-n> — <title>

- **Added:** …, because …
- **Changed:** …, because …
- **Removed:** …, because …
