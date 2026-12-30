# Architecture decision records

New decisions for this repository, then decisions carried from sdlc-harness.

The ADRs were accepted by the first freeze record, F-001 (M02, D-40). Changing one needs a new ADR or a re-freeze
(CLAUDE.md rule 5). Carried ADRs are Accepted here whatever their own status line says: it is
sdlc-harness's record.

| ADR | Decision | Status |
|-----|----------|--------|
| [ADR-0001](ADR-0001-strands-native-runtime.md) | A Strands-native runtime replaces Claude Code and GitHub Copilot | Accepted |
| [ADR-0002](ADR-0002-python-backend-typescript-console.md) | Python backend, TypeScript console | Accepted |
| [ADR-0003](ADR-0003-files-as-state-run-local-state.md) | Files under .harness/ stay the change state; run-local state lives on the run volume; memory has its own store | Accepted |
| [ADR-0004](ADR-0004-github-reviews-are-approvals-of-record.md) | GitHub reviews are the approvals of record; the console mirrors them | Accepted |
| [ADR-0005](ADR-0005-one-policy-plugin.md) | One policy plugin — Cedar for static permissions, Python rules for stateful ones | Accepted |
| [ADR-0006](ADR-0006-typed-tools-credentials-outside-sandbox.md) | Typed harness tools; credentials stay outside the sandbox | Accepted |
| [ADR-0007](ADR-0007-one-container-per-run.md) | One container per run, from the runner image | Accepted |
| [ADR-0008](ADR-0008-definitions-at-runtime-edits-as-prs.md) | Definitions are loaded at runtime; console edits are pull requests | Accepted |
| [ADR-0009](ADR-0009-model-aliases-through-gateway.md) | Model aliases through the central gateway | Accepted |
| [ADR-0010](ADR-0010-harness-defaults-kept-content-as-data.md) | The Strands harness defaults stay on; web content and memory are data | Accepted |
| [ADR-0011](ADR-0011-lite-regulated-and-smart-profiles.md) | Lite, regulated and smart profiles, as configuration (extends SH-ADR-0011) | Accepted |
| [ADR-0012](ADR-0012-abandonment-on-the-index-entry.md) | An abandoned change's index entry records who abandoned it, why and when | Proposed (M04) |
| [ADR-0013](ADR-0013-m06-run-schemas.md) | The schemas of M06's Strands run: agent schema version 2, the `strands` executor, the agent run's record | Proposed (M06) |
| [ADR-0014](ADR-0014-m07-worker-schemas.md) | The schemas of M07's worker: operation keys, the run request, `paused-ask`, the role map | Proposed (M07) |
| [ADR-0015](ADR-0015-identity.md) | Identity: OIDC sign-in, roles from groups, the squad App for agents and people's tokens, a key broker for run keys | Proposed (M07) |

## Carried from sdlc-harness

| ADR | Decision |
|-----|----------|
| [SH-ADR-0005](carried/SH-ADR-0005-critic-as-gate.md) | Critic as a gate subagent, enforced by hooks and CI |
| [SH-ADR-0007](carried/SH-ADR-0007-okf-documentation.md) | Open Knowledge Format (OKF) v0.1 for documentation |
| [SH-ADR-0008](carried/SH-ADR-0008-deterministic-first-reverse-engineering.md) | Deterministic-first reverse engineering with citations |
| [SH-ADR-0009](carried/SH-ADR-0009-migrate-through-intent.md) | Migrate through intent, protected by characterisation tests |
| [SH-ADR-0010](carried/SH-ADR-0010-docker-single-runner-image.md) | One runner image for local, devcontainer and CI |
| [SH-ADR-0011](carried/SH-ADR-0011-lite-and-regulated-profiles.md) | Lite and regulated profiles via an overlay plugin (extended by ADR-0011: a smart profile; profiles as configuration) |
| [SH-ADR-0013](carried/SH-ADR-0013-all-agent-squads-and-jira-features.md) | All-agent squads on a platform; Jira features as the unit of work |
| [SH-ADR-0014](carried/SH-ADR-0014-mcp-registry-and-gateway-access.md) | MCP registry and role-based access enforced at the central gateway |
| [SH-ADR-0015](carried/SH-ADR-0015-artifact-chain-and-conformance-register.md) | Committed artifact chain from intent to conformance register |
| [SH-ADR-0017](carried/SH-ADR-0017-one-trace-per-change-and-content-policy.md) | One trace per change in the existing records; hashes and pointers, never content |
| [SH-ADR-0018](carried/SH-ADR-0018-three-level-branching.md) | Three-level branching — node, phase and change branches, each merged by PR after a person's approval |

Not carried: sdlc-harness ADR-0001 (generated platform adapters), ADR-0002 (TypeScript tooling, replaced by ADR-0002 here), ADR-0006 (plugin marketplace), ADR-0012 (Copilot cloud-agent fallback) and ADR-0016 (identity exchange: re-decided in M07 by ADR-0015, where console sign-in and the squad service identity replace per-person gateway keys for agents). ADR-0003 and ADR-0004 are carried in changed form as ADR-0003 and ADR-0009 here. SH-ADR-0010's devcontainer and `copilot-setup-steps.yml` parts are superseded (REQ-PLT-007 in `carry-over.md`). SH-ADR-0011 is extended by ADR-0011, which adds the smart profile (D-20) and replaces its overlay plugin with profile configuration (REQ-GOV-001 in `carry-over.md`).
