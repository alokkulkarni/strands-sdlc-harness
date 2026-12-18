---
title: Build plan — strands-sdlc-harness
status: Living plan — not frozen (D-40)
---

# Build plan

Spec first, then a spike, then the freeze; every milestone after that is test-first and lands as one or more
PRs on `feature/Mxx-<slug>` branches. Each PR runs the critic and validator in fresh contexts (CLAUDE.md
rule 24).

## 1. Milestone DAG

![Milestone DAG](../docs/architecture/png/a05-milestone-dag.png)

```text
Layer 0  M00 spec review (done: #1, #2)
Layer 1  M01 spike (Strands runtime questions S-01…S-19)
Layer 2  M02 freeze, repository skeleton and CI
Layer 3  M03 core schemas and carried content
Layer 4  M04 state engine and CLI
Layer 5  M05 policy (needs M04's state API for its stateful rules; its Cedar compiler can start after M03)
Layer 6  M06 runtime and typed tools (needs M04, M05)
Layer 7  M07 worker and API (needs M06)
Layer 8  M08 console I (needs M07)         ∥  M10 evals and end-to-end (needs M06, M07)
Layer 9  M09 console II (needs M08)        ∥  M11 brownfield (needs M10)  ∥  M12 governance (needs M10)
         M13 squad, Jira and Actions (needs M07, M10)
Layer 10 M16 multi-repository changes (needs M10, M13)
Layer 11 M14 pilot 0.1 on Compose (needs M08, M09, M11, M12, M13, M16)
Layer 12 M15 Kubernetes (needs M14)
```

## 2. Milestones

| ID | Delivers | Exit criteria | Mode |
|----|----------|---------------|------|
| M00 | This spec pack: requirements, carry-over, command map, clarifications, SDD, ADRs, diagrams, CLAUDE.md; the owner's decisions D-12…D-22 applied to all of them | Owner answers Q-01…Q-09 and decides P-01…P-07 (D-11…D-22); the decisions are applied everywhere; owner approves the PRs | interactive |
| M01 | `docs/spikes/M01.md`: answers to S-01…S-19 with runnable spike code under `spikes/` | Each S-question passes or the SDD and ADRs are corrected in the same PR; S-01's SSH half and S-12 become entry spikes of M07 and M10 (D-34) | interactive |
| M02 | Freeze record F-001 (`spec-freeze.json`, D-40); uv workspace and console skeleton; lint, type, test, coverage and import-rule gates (the `strands` rule; D-39); Compose skeleton; CODEOWNERS, branch protection on `main` (D-37) and the config App, created by the owner from a checklist (D-38); the `proposer-not-approver` check | CI green on an empty feature; the `strands` import rule fails a planted violation; a PR approved only by its proposer is refused | unattended, with the owner creating the config App |
| M03 | `sdlc_core`: Pydantic schemas from sdlc-harness JSON Schemas (YAML read as YAML 1.2, as sdlc-harness does; REQ-STA-004), loaders for definitions and governance, profiles (with `smart`, ADR-0011), gate catalogue; content copied: agents verbatim (D-42), 63 skills, templates, profiles, governance (+ `strands` bindings, each role alias naming one router task route (D-32, D-41), register version 2 (D-45), `build-hosts.yaml`), fixtures, `code-intel` (core helpers vendored, D-43) and `model-tasks`, both built and tested in CI. Carried core modules ported later, with the code that uses them (SDD §16, `packages/core`): `plan.ts` in M04, `mcp-governance.ts` in M07 and M09, `delivery.ts` in M10 | Every sdlc-harness fixture's `.harness/` files validate; `governance/models.yaml` version 2 validates and version 1 is refused, and `smart` validates where the profile enum gains it: evidence-pack, harness-config, harness-plan, platform, profile, run-record, squad and workspace-manifest (REQ-STA-004); every agent and skill loads; ≥85% coverage; both MCP servers build and pass their carried tests in CI | unattended |
| M04 | `sdlc_state` and `sdlc_cli` (D-48…D-52: library first, the `sdlc` commands of D-51, GitHub through the person's `gh` login until M07): change IDs, state branch, plan DAG, leases, clarifications, freeze, verdicts, gates, gate verify, evidence, audit chain, run records; enforcement mode detected by `sdlc init` and harness-enforced merges through `merge_request` for repositories without branch protection (D-21); the memory audit log; the check that only `sdlc_state` writes `.harness/` (D-39); the plan checks of carried core `plan.ts` | sdlc-harness CLI cases ported for these commands pass; three-level branching on a fixture repo; on a private fixture repository `merge_request` merges only after gates and a listed approver's review, never the requester's; `sdlc init` refuses a public repository without branch protection | unattended |
| M05 | `sdlc_policy`: Cedar compiler and golden bundles; the plugin; ported rules; fail-closed; interrupts; stop rules; step 4 by profile, with the smart profile's classifier behind an interface (a fake classifier in tests); every tool result marked as untrusted data in `AfterToolCallEvent` (all with fake events) | Parity table: every ported hook case passes as a tool-call case; fault injection denies; in smart a Cedar or stateful-rule deny is never overridden and a classifier error or timeout denies; every result reaches the model inside the untrusted-data envelope; a web call or memory write holding a planted secret is denied | unattended |
| M06 | `sdlc_runtime` and `sdlc_tools`: agent builder with the harness defaults on (D-13), adapters, gateway model, hardened run sandbox, git boundary, sessions, the memory store per repository and agent role, web tools through the egress proxy, untrusted-content rule in the harness contract, typed tools, budgets; prompts rewritten to the command map, with the Claude Code and Copilot-only agent fields removed and a marker for macOS nodes, an ADR and an agent schema version bump (D-42, D-45) | One node (spec-author on `sample-java-service`) runs end to end in local mode (`sdlc run --node --local`), through the gateway, in a hardened container, with an audit chain; sandbox and git-boundary tests green; the defaults are on and calls from the generalist, programmatic tool calling and a background task are each decided by the plugin; a second run of the same repository and role sees the first run's memory, another repository or role does not; no memory file in a worktree; a fetch of an internal address is refused; the shell cannot reach a host off the allowlist that `web_fetch` can; `web_fetch` sends GET only and every destination and memory write is audited | interactive |
| M07 | `sdlc_worker` and `sdlc_api`: run slots, derived queue, container lifecycle, SSH sandbox on the macOS build host (D-17), per-run gateway keys, secret store, idempotent typed tools, resume, run-state retention (D-16), the memory volume, events, OIDC with Dex and placeholder groups (D-18), CLI device flow, role matrix, REST; identity ADR (replaces sdlc-harness ADR-0016); entry spike: the SSH half of S-01 (D-34); the import rule that keeps credentials in `sdlc_worker` and `sdlc_api` (D-39); the config App's key in the secret store (D-38); the gateway grant checks of carried core `mcp-governance.ts` | Kill-and-resume tests (no repeated push, PR or merge); role matrix test covers every route; out-of-grant gateway call refused; two runs on one macOS host cannot read each other's folders; merging or abandoning a fixture change deletes its run state | unattended |
| M08 | Console I: changes, change, run (live and replay), inbox, clarifications, repositories, start change | Playwright journeys for each page; axe clean; WCAG 2.2 AA keyboard pass | unattended |
| M09 | Console II: registry views and editors for agents, skills, MCP grants and registry, models, permissions, profiles and the squad file → PRs; CI for configuration PRs; the Memory page (maintainers view and delete entries, REQ-STA-006); the registry and access checks of carried core `mcp-governance.ts` in that CI | A skill, an agent and a permission change each go from editor to merged PR to first use; a maintainer deletes a memory entry, the deletion is in the memory audit log and the next run no longer sees it; a non-maintainer cannot see the page | interactive |
| M10 | Entry spike: S-12, the delivery sandbox (D-34); eval runner on Strands (runs, pass rate, two-thirds rule, budgets, trace graders); carried cases; injection cases for web content, MCP results, files and memory (REQ-POL-009); delivery sandbox; greenfield end-to-end on `sample-java-service` and `sample-react-web`; a Swift fixture node on the macOS build host; nightly; carried core `delivery.ts` | Every rewritten agent meets its carried threshold, injection and exfiltration cases included; a full greenfield change, delivery check included, merges on the fixture repo; the Swift fixture node builds on the host | interactive |
| M11 | Brownfield: reverse engineering with `code-intel`, as-is docs, rules register, characterisation, migration and upgrade on the legacy fixtures | Carried RE and MIG acceptance on `sample-java-service-legacy`, `sample-monolith-dotnet`, `sample-legacy-cobol` | unattended |
| M12 | Governance profiles: regulated (attestation, evidence pack, audit shipping, model-risk checks, trace view) and smart (profile file; `harness/policy-classifier` alias with its `strands` binding, evals including injection cases aimed at the classifier, and register entry; the classifier through the gateway with the run's key); regulated refuses repositories without branch protection | Regulated change cannot merge without approvals; tampered audit detected; regulated on an unprotected fixture repository fails `gate_verify`; in a smart-profile fixture a risky call the classifier does not flag runs with no person and one it flags waits for an approver (D-24), and the audit names the classifier and its model; the classifier's injection cases pass | unattended |
| M13 | One squad end to end: squad file, intents, Jira features through the Jira MCP server, Actions entry point on a self-hosted runner, budgets and WIP; the deploy workflow's gate-verify job for repositories without branch protection (REQ-APR-005); from M04 (owner, 2026-12-15 and 16): the lease on harness-state and role slots (REQ-SQD-005), the claim's overlap and budget checks, Jira approval references at plan complete, and platform mode, plan extend across the platform's repositories included (a delivery node per repository stays with M16) | A Jira feature goes to a merged PR started from a label; a fork's label is refused; on a private fixture repository the deploy waits for a passing gate-verify job | interactive |
| M16 | Multi-repository changes (D-19, carried REQ-ORC-009, SDD §6.10): workspace manifest in the coordination repository, link records, `repo` on nodes, runs in each node's repository, linked change PRs, merge and release order, a delivery node per repository | The carried REQ-ORC-009 acceptance on this runtime. A manifest lists 3 fixture repositories and a change touches 2: the change has 2 linked PRs carrying the same `change-id` label, and each repository's `gate_verify` checks its commits against the coordination repository's record. `merge_request` merges the provider first and the coordination PR last; releases deploy provider before consumer. A repository missing from the manifest, or outside the squad App's installation, is refused | interactive |
| M14 | Pilot 0.1: versioned images and packages, release notes, onboarding guide, pilot runbook | Pilot squad onboards a repository in under 10 minutes (NFR-005) | interactive |
| M15 | Kubernetes: Helm chart, runs as Jobs, custom sandbox in the Job's pod (own ADR) | The M10 end-to-end passes on a kind cluster | unattended |

## 3. Traceability (requirements → milestones)

| Requirements | Milestones |
|--------------|------------|
| REQ-RUN-001 | M01 (spike), M02 (import rule), M06 |
| REQ-RUN-002, 006, 008 | M01 (spike), M06 |
| REQ-RUN-003 | M01 (S-01, S-02, S-15…S-17), M06, M10 (injection evals) |
| REQ-RUN-004, 007 | M01, M06, M07 (lifecycle), M15 (Kubernetes) |
| REQ-RUN-005 | M06 (a marker replaces the `macos-host` executor, D-42), M07 (S-01's SSH half, carried from M01; SSH sandbox on the macOS build host), M10 (Swift fixture) |
| REQ-RUN-009, 010, 012, 015 | M07 |
| REQ-RUN-011 | M07 (console, CLI), M13 (Actions) |
| REQ-RUN-013 | M01 (S-14 budgets, S-19 pricing), M06 (policy), M07 (gateway key) |
| REQ-RUN-014 | M06 (rewrite), M10 (eval parity) |
| REQ-RUN-016 | M10 (S-12, carried from M01) |
| REQ-POL-001…007 | M05, M06 (wired into the runtime) |
| REQ-POL-008 | M02 (check), M09 (editors) |
| REQ-POL-009 | M01 (S-15…S-17), M05 (marking), M06 (contract, web tools through the proxy), M10 (injection evals) |
| REQ-POL-010 | M01 (S-18), M05 (step 4 with a fake classifier), M12 (smart profile, classifier through the gateway) |
| REQ-STA-001, 003, 004 | M03 (schemas), M04 (REQ-STA-003: only `sdlc_state` writes `.harness/`, D-39), M06 (agent schema version, D-42) |
| REQ-STA-002 | M06 (run volume), M07 (retention, D-16) |
| REQ-STA-005 | M07 |
| REQ-STA-006 | M01 (S-15), M04 (memory audit log), M06 (memory store), M07 (memory volume), M09 (Memory page) |
| REQ-APR-001…004 | M02 (branch protection), M04 (merge rules), M05 (no agent approval), M07 (identity), M08 (inbox) |
| REQ-APR-005 | M04 (mode in `sdlc init`, `merge_request`), M05 (`deny-direct-merge`), M12 (regulated refuses), M13 (deploy gate-verify job) |
| REQ-SEC-007, 008 | M07 |
| REQ-CON-001 | M07 |
| REQ-CON-002, 003, 005, 006, 011 | M08 |
| REQ-CON-004 | M08 (onboard, start from a request or feature, steer runs), M13 (intents, assignment) |
| REQ-CON-007…009 | M09 |
| REQ-CON-010 | M12 (trace), M13 (squad) |
| NFR-012 | M01, every Strands upgrade |
| NFR-013 | M07 |
| NFR-014 | M08 |
| NFR-015 | M06 (incl. memory scope), M07 |
| NFR-016 | M15 |
| Carried ORC | M04, M06, M07; ORC-009 in M16 |
| Carried AGT | M03 (content), M06, M10 (AGT-008 Swift on the macOS host) |
| Carried PLT-007 | M02 (Compose skeleton), M07 |
| Carried MDL, MCP | M01 (S-19 model router, D-27…D-31), M03 (registers), M06 (runtime), M07 (gateway keys), M13 (Jira) |
| Carried RE, MIG, DOC | M11 |
| Carried GOV, SEC, OBS | M04, M05, M12 (GOV-001 profiles, GOV-008 private repositories); SEC-006 in M05, M06, M10 |
| Carried QA | M02 (gates), M10 (evals) |
| Carried DST | M04 (DST-004 enforcement mode), M14 |
| Carried SQD | M13 |
| Carried NFR-001…011 | M02 (007), M06 (006), M07 (004, 008, 011), M08 (009), M11 (003), M12 (002, 010), M14 (001, 005) |

## 4. Progress

| Milestone | Status | PR |
|-----------|--------|----|
| M00 | done: spec pack (#1); owner decisions D-12…D-22 applied to the SDD, ADRs (0003–0007, new 0010 and 0011), this plan and diagrams A01–A05 (#2) | #1, #2 |
| M01 | done: S-01…S-19 answered in `docs/spikes/M01.md` (S-12 and S-01's SSH half not run, carried to M10 and M07 by D-34); owner decisions D-24…D-36; SDD, ADRs 0005 and 0009–0011, requirements and diagrams A03–A04 corrected | #4 |
| M02 | done: owner decisions D-37…D-40 and freeze record F-001 (#5); uv workspace with eight empty packages, console shell, Compose skeleton, CI gates (lint, types, the `strands` import rule, tests, coverage per package), `proposer-not-approver`, CODEOWNERS, the config App checklist (#7, replacing #6, closed when its base branch was deleted); branch protection on `main` applied as in `docs/setup/branch-protection.md`. Open: the owner creates the config App; a live refusal of a self-approved PR needs the App or a second account | #5, #7 |
| M03 | done: owner decisions D-41…D-46 and freeze record F-002 (#9); `sdlc_core` schemas: YAML and JSON read as sdlc-harness reads them (`yaml` 2.9.1, YAML 1.2 core schema), the ajv-formats formats (checked against 5,584 recorded ajv-formats results), Pydantic models of the 21 carried schemas checked against the carried schemas by a differential oracle (jsonschema with Ajv's regex and format semantics; its 195,613 variants were checked once under Ajv on this branch, by hand, with the same verdicts), model register version 2 and build hosts (shapes the owner chose on 2026-12-11, logged as D-53), every fixture `.harness/` file validating (#10); content carried from sdlc-harness 21adf8c (agents verbatim, 63 skills, templates, profiles, governance; not commands, hooks or plugins), register version 2 with one Strands route per alias, `smart` as lite, profiles without plugins, `build-hosts.yaml` with no hosts; loaders for agents, skills (frontmatter name and description, every skill an agent names exists) and profiles, the governance validators (register rules 4 and 5, alias, placeholders; MCP registry and access, with `unpinned` from `mcp-governance.ts`, which `validateMcpRegistry` calls), and the gate catalogue (gate IDs, `gate verify` names, each profile's required gates). (#11); `mcp/code-intel` and `mcp/model-tasks` carried verbatim from 21adf8c, each a standalone pnpm package, code-intel's five core helpers vendored in `src/core.ts` (D-43), both typechecked, built and tested in CI (`mcp` job); three findings of a security review of the carry fixed test-first: graph files reached through a dangling link, a `[bracketed]` SQL identifier's backtracking, a promisor remote's lazy fetch (#12) | #9, #10, #11, #12 |
| M04 | in progress: owner decisions D-47…D-51 and D-53, the author's reading D-52, and freeze record F-003 (D-54, #13). Done: git, state branch, change IDs and the `.harness/` write rule (an import-linter contract keeps `sdlc_state.git` in `sdlc_state`; a source check refuses `.harness/` writes elsewhere), with the port ledger `plan/port-ledger-m04.md` (ported test, or the PR or milestone it waits for) (#15); the plan checks of carried core `plan.ts` in `sdlc_core/plan.py` (#16); plan create in `sdlc_state` (D-51 library function), with its templates, the single team's platform and squad load (platform mode and the checks across squads are M13's) and `abandon_change` for its rollback (#18); plan validate, next and status, with the active change from the branch or `--change` and `governance()` reading approvers, roster and profile from the base (#19); leases (the plan's claim; the harness-state lease and role slots are M13's), plan complete with the verdict rules, coverage, the conformance register (REQ-GOV-009), the drawio lint and the outputs and export check (D-44), plan reopen, plan extend with the module finder (`--root`, `--replan`, root files, the delivery node; platform and multi-repository extend are M13's), plan md, and plan abandon with ADR-0012's `abandonment` on the index entry (#20); verdicts, gate record (agent reviews from the hook's session records, the diff hash, approvals read through a `GitHub` Protocol, the binding rule), freeze, re-freeze from an approved draft, clarifications and the clarified re-check, and a node a re-freeze reopened reading as pending (PR 4); gate verify as a library function (D-51) with every verdict re-checked, DEV-208's output-stale and the merge-in diff hash, the binding rule, the regulated re-read from GitHub, `chain_stamp` and the chain check, the solution-architecture checks after a freeze, conformance-accepted, the pending-gate note, `requester_gap` in plan validate, and an abandoned change failing (PR 5a; checks of later milestones fail where upstream's run, naming where they come, D-52); the evidence pack as library functions (evidence attach and build with SARIF scans, `securityBlockOn` and `tddCommits`; evidence-complete for regulated; tests-red-first and security read their attached reports) and docs render's record with gate verify's render check (PR 5b; the render's run waits with the draw.io export); trace build as a library function: criteria to tests and code from the diff, every unmapped hunk classified, results from the runners' JUnit reports with template titles matched as patterns, per-project outcomes, its warnings and counts (PR 5c); the audit chain as library functions (`audit verify`'s local half, checked against chains sdlc-harness's audit-log hook wrote; the CLI's own chains) and the memory audit log, one chain per repository on its state branch (PR 6a; owner 2026-12-17: the per-run writer and evidence's MCP list come with M06's policy plugin, shipping and its watermarks with M13); run records at run-record version 2 (owner 2026-12-17: the node run's fields; M06 adds agent runs, models, tokens and cost), written in the plan write's commit by claim, complete, release, the claim after an expired lease and a blocked last attempt (PR 6b); three-level branching, opt in through plan create's `branching` (owner 2026-12-18: three PRs, branches only, a node's worktree the worker's in M07): the plan model, the claim's phase and node branches with fork notes, phase waits, awaiting-merge read on the pushed node branch, the per-checkout write lock, plan md and abandon (PR 7a); plan reopen's three-level forms (`-r<k>` after a merge, `--conflict` on the open cut, `--refreeze`'s `-s<n>` draft run), node history and the draft run's release, with their run records (PR 7b); gate record on node and phase PRs (a writer node's review at its node branch's head, a phase-PR gate from the PR the plan records, bound to its recorded head by rule A), gate verify's `branching` check (the change branch's and each phase's history re-read against the plan and GitHub, fail closed) and the state library's own commit of a three-level change's state (gate record's verdict, plan md's files, evidence attach's copy), the Copilot cloud claim path dropped (PR 7c, owner 2026-12-18). Next, each test-first, adding to the ledger: the `sdlc` command over D-51's commands and `sdlc init` (PR 8a); `merge_request` at each level, `gate verify --node`/`--phase`, the post-merge rules and three-level the greenfield default (PR 8b; the exit fixture change uses only gates M04 ports, since an unported gate fails `gate verify`, D-52) | #13, #15, #16, #18, #19, #20 |
