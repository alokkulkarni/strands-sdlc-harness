---
title: Command map — sdlc-harness agent shell commands and their replacements
status: Draft v0.1 — not frozen (freeze in M02)
source: sdlc-harness definitions/agents at commit 21adf8c (`bashAllow`)
generator: tools/spec/command_map.py
---

# Command map

Every shell command an sdlc-harness agent may run, and what an agent here uses instead (ADR-0006, SDD §7).

- **typed tool**: run by the worker outside the sandbox, with credentials only the worker holds.
- **sandbox shell**: allowed in the run sandbox by the agent's Cedar command grant; no credentials there.
- **delivery sandbox (P-06)**: container work, in a separate per-check sandbox.
- **macOS SSH sandbox**: Swift and iOS tools, on a registered build host (later, Q-05).
- **withdrawn**: the worker does it, or it has no use without a person's host.

Carried agent prompts are rewritten to use these (REQ-RUN-014).

| sdlc-harness command | Kind | Here | Agents |
|----------------------|------|------|--------|
| `./gradlew` | sandbox shell | `./gradlew` (Cedar command grant per agent) | backend-qa, dependency-analyst, java-engineer, kotlin-engineer, mobile-qa, react-native-engineer |
| `./mvnw` | sandbox shell | `./mvnw` (Cedar command grant per agent) | backend-qa, dependency-analyst, java-engineer |
| `adb` | sandbox shell | `adb` (Cedar command grant per agent) | kotlin-engineer, mobile-qa, ui-reverse-engineer |
| `dart` | sandbox shell | `dart` (Cedar command grant per agent) | flutter-engineer |
| `docker` | delivery sandbox (P-06) | container work runs in the delivery sandbox; no Docker socket in the run sandbox | backend-qa, mcp-engineer, web-qa |
| `dotnet` | sandbox shell | `dotnet` (Cedar command grant per agent) | backend-qa, characterisation-tester, dependency-analyst, dotnet-engineer, upgrade-engineer |
| `drawio` | sandbox shell | `drawio` (Cedar command grant per agent) | drawio-architect |
| `flutter` | sandbox shell | `flutter` (Cedar command grant per agent) | dependency-analyst, flutter-engineer, mobile-qa |
| `gh auth status` | withdrawn | no credential in the sandbox | orchestrator |
| `gh issue comment` | typed tool | `issue_comment` | orchestrator |
| `gh issue create` | typed tool | `issue_create` | orchestrator |
| `gh issue view` | typed tool | `issue_view` | orchestrator |
| `gh pr checks` | typed tool | `pr_status` | orchestrator |
| `gh pr comment` | typed tool | `pr_comment` | orchestrator |
| `gh pr create` | typed tool | `pr_open` | mcp-engineer, orchestrator, release-manager |
| `gh pr edit` | typed tool | `pr_edit` | orchestrator, release-manager |
| `gh pr list` | typed tool | `pr_status` | orchestrator |
| `gh pr ready` | typed tool | `pr_ready` | orchestrator |
| `gh pr view` | typed tool | `pr_status` | orchestrator, release-manager |
| `gh release view` | typed tool | `release_status` | release-manager |
| `gh run list` | typed tool | `ci_status` | release-manager |
| `gh run view` | typed tool | `ci_status` | orchestrator, release-manager |
| `gh run watch` | typed tool | `ci_status` (waits) | orchestrator, release-manager |
| `gh workflow run` | typed tool | `ci_dispatch` (release-manager only) | release-manager |
| `git (other)` | typed tool | reads in the sandbox; `commit` and `push` typed tools for writes | backend-qa, characterisation-tester, dotnet-engineer, flutter-engineer, java-engineer, kotlin-engineer, mcp-engineer, mobile-qa, okf-documenter, orchestrator, react-engineer, react-native-engineer, release-manager, swift-engineer, upgrade-engineer, web-qa |
| `git diff` | sandbox shell (read-only git) | `git diff` | critic, security-reviewer, validator |
| `git log` | sandbox shell (read-only git) | `git log` | critic, repo-cartographer, rules-extractor, security-reviewer, validator |
| `git ls-files` | sandbox shell (read-only git) | `git ls-files` | repo-cartographer |
| `git shortlog` | sandbox shell (read-only git) | `git shortlog` | repo-cartographer |
| `git show` | sandbox shell (read-only git) | `git show` | critic, validator |
| `gitleaks` | sandbox shell | `gitleaks` (Cedar command grant per agent) | security-reviewer |
| `gradle` | sandbox shell | `gradle` (Cedar command grant per agent) | backend-qa, dependency-analyst, java-engineer, kotlin-engineer, mobile-qa, upgrade-engineer |
| `grype` | sandbox shell | `grype` (Cedar command grant per agent) | security-reviewer |
| `harness chain stamp` | typed tool | `chain_stamp` | orchestrator |
| `harness characterise diff` | sandbox shell | `sdlc characterise diff` | characterisation-tester |
| `harness characterise run` | sandbox shell | `sdlc characterise run` | characterisation-tester |
| `harness conformance build` | typed tool | `conformance_build` | validator |
| `harness conformance verify` | sandbox shell | `sdlc conformance verify` (read-only) | orchestrator, validator |
| `harness delivery verify` | delivery sandbox (P-06) | `delivery_verify` | release-manager, security-reviewer |
| `harness docs` | sandbox shell | `sdlc docs …` (writes only in the worktree) | okf-documenter |
| `harness docs diagram` | sandbox shell | `sdlc docs diagram …` | critic, dependency-analyst, drawio-architect, orchestrator, ui-reverse-engineer |
| `harness docs render` | typed tool | `docs_render` | orchestrator |
| `harness doctor` | withdrawn | the worker checks its own health | orchestrator |
| `harness evidence attach` | typed tool | `evidence_attach` | backend-qa, characterisation-tester, dotnet-engineer, flutter-engineer, java-engineer, kotlin-engineer, mcp-engineer, mobile-qa, orchestrator, react-engineer, react-native-engineer, release-manager, security-reviewer, swift-engineer, upgrade-engineer, web-qa |
| `harness evidence build` | typed tool | `evidence_build` | orchestrator |
| `harness feature overlaps` | typed tool | `feature_overlaps` | orchestrator |
| `harness feature start` | typed tool | `feature_start` (Jira through the gateway) | orchestrator |
| `harness feature status` | typed tool | `feature_status` | orchestrator |
| `harness feature sync` | typed tool | `feature_sync` (Jira through the gateway) | orchestrator |
| `harness freeze` | typed tool | `freeze` | orchestrator |
| `harness gate record` | typed tool | `record_gate` / `record_verdict` | backend-qa, characterisation-tester, critic, mcp-engineer, mobile-qa, okf-documenter, orchestrator, release-manager, security-reviewer, validator, web-qa |
| `harness gate verify` | typed tool | `gate_verify` | orchestrator, release-manager, security-reviewer, validator |
| `harness mcp` | typed tool | `mcp_*` registry tools (platform-admin approval on GitHub) | mcp-engineer |
| `harness merge` | typed tool | `merge_request` | orchestrator |
| `harness plan claim` | withdrawn | the worker claims the node (SDD §6.1) | orchestrator |
| `harness plan complete` | typed tool | `node_complete` | orchestrator |
| `harness plan create` | typed tool | `plan_create` | orchestrator |
| `harness plan dispatch` | typed tool | `dispatch_node` | orchestrator |
| `harness plan extend` | typed tool | `plan_extend` | orchestrator |
| `harness plan heartbeat` | withdrawn | the worker renews the lease | orchestrator |
| `harness plan md` | typed tool | `plan_md` | orchestrator |
| `harness plan next` | typed tool | `plan_next` | orchestrator |
| `harness plan release` | withdrawn | the worker releases the lease | orchestrator |
| `harness plan reopen` | typed tool | `plan_reopen` (person-only rules carried) | orchestrator |
| `harness plan status` | typed tool | `plan_status` | backend-qa, characterisation-tester, dotnet-engineer, flutter-engineer, java-engineer, kotlin-engineer, mobile-qa, orchestrator, react-engineer, react-native-engineer, swift-engineer, upgrade-engineer, web-qa |
| `harness plan validate` | typed tool | `plan_validate` | orchestrator |
| `harness plan worktree` | withdrawn | the worker prepares the worktree | orchestrator |
| `harness pr open` | typed tool | `pr_open` | orchestrator |
| `harness re citations` | sandbox shell | `sdlc re citations` | validator |
| `harness re cite` | sandbox shell | `sdlc re cite` | dependency-analyst, okf-documenter, repo-cartographer, rules-extractor, ui-reverse-engineer, validator |
| `harness re coverage` | sandbox shell | `sdlc re coverage` | okf-documenter |
| `harness re deps` | sandbox shell | `sdlc re deps` | dependency-analyst |
| `harness re extract` | sandbox shell | `sdlc re extract` | repo-cartographer |
| `harness re history` | sandbox shell | `sdlc re history` | repo-cartographer |
| `harness re inventory` | sandbox shell | `sdlc re inventory` | repo-cartographer |
| `harness re rules` | typed tool | `rules_register` (register is shared state) | orchestrator, rules-extractor |
| `harness re ui` | sandbox shell | `sdlc re ui` | ui-reverse-engineer |
| `harness re update` | sandbox shell | `sdlc re update` | repo-cartographer |
| `harness release assemble` | typed tool | `release_assemble` | release-manager |
| `harness release record` | typed tool | `release_record` | release-manager |
| `harness release status` | typed tool | `release_status` | release-manager |
| `harness squad status` | typed tool | `squad_status` | orchestrator |
| `harness state commit` | withdrawn | the state library commits; the worker pushes | orchestrator |
| `harness trace build` | typed tool | `trace_build` | validator |
| `harness upgrade recipe` | sandbox shell | `sdlc upgrade recipe` | upgrade-engineer |
| `java` | sandbox shell | `java` (Cedar command grant per agent) | java-engineer |
| `maestro` | sandbox shell | `maestro` (Cedar command grant per agent) | flutter-engineer, mobile-qa, react-native-engineer, ui-reverse-engineer |
| `mvn` | sandbox shell | `mvn` (Cedar command grant per agent) | backend-qa, characterisation-tester, dependency-analyst, java-engineer, upgrade-engineer |
| `node` | sandbox shell | `node` (Cedar command grant per agent) | mcp-engineer, react-engineer, react-native-engineer, web-qa |
| `npm` | sandbox shell | `npm` (Cedar command grant per agent) | backend-qa, mcp-engineer, mobile-qa, react-engineer, react-native-engineer, web-qa |
| `npx` | sandbox shell | `npx` (Cedar command grant per agent) | backend-qa, dependency-analyst, mcp-engineer, mobile-qa, react-engineer, react-native-engineer, web-qa |
| `pnpm` | sandbox shell | `pnpm` (Cedar command grant per agent) | backend-qa, mcp-engineer, react-engineer, react-native-engineer, web-qa |
| `pod` | macOS SSH sandbox (later, Q-05) | `pod` | react-native-engineer |
| `scc` | sandbox shell | `scc` (Cedar command grant per agent) | repo-cartographer |
| `semgrep` | sandbox shell | `semgrep` (Cedar command grant per agent) | security-reviewer |
| `swift` | macOS SSH sandbox (later, Q-05) | `swift` | dependency-analyst, mobile-qa, swift-engineer |
| `syft` | sandbox shell | `syft` (Cedar command grant per agent) | security-reviewer |
| `trivy` | sandbox shell | `trivy` (Cedar command grant per agent) | security-reviewer |
| `upgrade-assistant` | sandbox shell | `upgrade-assistant` (Cedar command grant per agent) | upgrade-engineer |
| `xcodebuild` | macOS SSH sandbox (later, Q-05) | `xcodebuild` | mobile-qa, react-native-engineer, swift-engineer |
| `xcrun` | macOS SSH sandbox (later, Q-05) | `xcrun` | mobile-qa, swift-engineer, ui-reverse-engineer |
| `xvfb-run` | sandbox shell | `xvfb-run` (Cedar command grant per agent) | drawio-architect |
