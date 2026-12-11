---
title: SDD 01 — Agents catalogue
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 01 — Agents catalogue

![Agent topology](../architecture/png/a03-agent-topology.png)

31 agents in 12 plugins (11 with agents, plus the `sdlc-governance` overlay: hooks, skills and
commands, no agents). Each agent's full prompt and canonical definition is in
[`definitions/agents/`](../../definitions/agents/); the format is defined in
[`packages/core/schemas/agent-definition.schema.json`](../../packages/core/schemas/agent-definition.schema.json).

## 1. Roster

Tool names use the Claude Code names, which Copilot accepts as aliases
(`Bash`→execute, `Read`, `Edit`/`Write`→edit, `Grep`/`Glob`→search, `Task`→agent,
`WebFetch`→web, `TodoWrite`→todo). `Bash*` means shell access restricted by the
`bash-allowlist` hook to the commands listed in the agent definition.

| Agent | Plugin | Model alias | Tools | MCP | Produces | Gate role |
|-------|--------|-------------|-------|-----|----------|-----------|
| orchestrator | sdlc-core | `harness/orchestrator` | Read, Grep, Glob, Write, Bash*, Task, TodoWrite | github, code-intel, atlassian (opt.) | `.harness/plan.json`, `plan.md` (`harness plan md`), PRs | Runs gates |
| requirements-analyst | sdlc-core | `harness/analyst` | Read, Grep, Glob, Write, WebFetch | atlassian (opt.) | `docs/specs/<change-id>/requirements.md` with ACs; in intent mode `intent/<slug>.md` (SDD 02 §13) | — |
| spec-author | sdlc-core | `harness/spec` | Read, Grep, Glob, Write, Edit | code-intel | `docs/specs/<change-id>/sdd.md`, `contracts/` (OpenAPI/AsyncAPI), `adr/` | — |
| critic | sdlc-core | `harness/critic` | Read, Grep, Glob, Bash* (`harness gate record`; read-only `git diff`, `git log`, `git show`) | code-intel | `verdicts/<node>.critic-verdict.json` | Every phase; plan pass (departures in the node plan files) in phases 5–6 |
| validator | sdlc-core | `harness/validator` | Read, Grep, Glob, Bash* (`harness gate record`, `harness trace build --out`, `harness conformance build`) | code-intel, atlassian (opt.) | `traceability.json`, conformance register (`conformance.json`, `conformance.md`), verdict | Spec conformance, divergence and debt, citations |
| security-reviewer | sdlc-core | `harness/security` | Read, Grep, Glob, Bash* (scanners; `harness gate record`, `harness evidence attach`; `harness delivery verify --build-only`, D-57) | snyk | findings, SBOM, verdict; in a plan with a delivery node, a `trivy image` scan (Trivy JSON) of every image its report names, in Host mode | Security |
| ux-designer | sdlc-design | `harness/designer` | Read, Grep, Glob, Write, Edit | figma | design spec, tokens, Figma frames | — |
| drawio-architect | sdlc-design | `harness/designer` | Read, Grep, Glob, Write, Edit, Bash* | code-intel | `.drawio` + PNG + PDF; as the solution architect, the repository's `docs/architecture/solution.md` with its views, written or amended right after the requirements of every change with a design phase (SDD 02 §13) | — |
| java-engineer | sdlc-backend | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel | code, commits; its component's `Dockerfile` and `.dockerignore` (D-57) | — |
| dotnet-engineer | sdlc-backend | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel | code, commits; its component's `Dockerfile` and `.dockerignore` (D-57) | — |
| go-engineer | sdlc-backend | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel | code, commits (Go modules; D-46); a service's `Dockerfile` and `.dockerignore` (D-57) | — |
| python-engineer | sdlc-backend | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel | code, commits (Python packages and services; D-46); a service's `Dockerfile` and `.dockerignore` (D-57) | — |
| ruby-engineer | sdlc-backend | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel | code, commits (Ruby gems and services; D-46); a service's `Dockerfile` and `.dockerignore` (D-57) | — |
| react-engineer | sdlc-web | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel, figma (opt.) | code, commits; the web app's `Dockerfile` and `.dockerignore` (D-57) | — |
| swift-engineer | sdlc-mobile | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel, figma (opt.) | code, commits | — |
| kotlin-engineer | sdlc-mobile | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel, figma (opt.) | code, commits | — |
| react-native-engineer | sdlc-mobile | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel, figma (opt.) | code, commits | — |
| flutter-engineer | sdlc-mobile | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash*, Task | code-intel, figma (opt.) | code, commits | — |
| backend-qa | sdlc-quality | `harness/tester` | Read, Grep, Glob, Edit, Write, Bash* | code-intel | failing tests first, reports (Java, .NET, Go, Python, Ruby; JUnit XML reports) | Tests |
| web-qa | sdlc-quality | `harness/tester` | Read, Grep, Glob, Edit, Write, Bash* | playwright | Playwright suites, a11y, reports | Tests |
| mobile-qa | sdlc-quality | `harness/tester` | Read, Grep, Glob, Edit, Write, Bash* | — | XCUITest/Espresso/Flutter/Maestro suites | Tests |
| release-manager | sdlc-release | `harness/release` | Read, Grep, Glob, Edit, Write, Bash* | github, atlassian (opt.), aws (opt.), azure (opt.) | workflows, deploy records (`.harness/evidence/deploy-record/…`); in a change's phase-5 delivery node (D-57) the root Compose file, the product's CI workflow and the delivery report (Bash* adds `harness delivery verify`, which runs Docker and `actionlint` itself, and `harness gate record`; no raw `docker` grant) | `gates.produces: [delivery-valid]`, kept to its phase-5 delivery node by the phase filter, where `plan extend` also adds `critic-verdict` (SDD 02 §3); its phase-7 node's gates stay `[]` (watches the push-triggered deploy of a change and records it; opens the release PR at the cut and the merge-back PR; never cuts, approves, merges or tags — deploys run in `harness-release.yml`, SDD 02 §6) |
| okf-documenter | sdlc-docs | `harness/documenter` | Read, Grep, Glob, Edit, Write, Bash* | code-intel, model-tasks (opt.) | OKF bundle, graph view | Docs |
| repo-cartographer | sdlc-reverse | `harness/re-mapper` | Read, Grep, Glob, Write, Bash*, Task | code-intel, model-tasks | inventory, code graph, module summaries | — |
| dependency-analyst | sdlc-reverse | `harness/re-mapper` | Read, Grep, Glob, Write, Bash* | code-intel, snyk | dependency graphs, coupling metrics | — |
| rules-extractor | sdlc-reverse | `harness/re-rules` | Read, Grep, Glob, Write, Bash* | code-intel, model-tasks | rule register, DMN, Gherkin | SME review |
| ui-reverse-engineer | sdlc-reverse | `harness/designer` | Read, Grep, Glob, Write, Bash* | playwright, figma (opt.), code-intel | screen catalogue, Figma frames, flows | — |
| migration-planner | sdlc-modernise | `harness/migration` | Read, Grep, Glob, Write | code-intel | migration plan, target spec input | Critic + SME |
| characterisation-tester | sdlc-modernise | `harness/tester` | Read, Grep, Glob, Edit, Write, Bash* | code-intel | golden-master and equivalence suites | Equivalence |
| upgrade-engineer | sdlc-modernise | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash* | code-intel | recipe runs, upgrade commits; as an upgrade's Java or .NET build node, its component's `Dockerfile` (the base image's runtime version, D-57) | — |
| mcp-engineer | sdlc-platform | `harness/coder` | Read, Grep, Glob, Edit, Write, Bash* | github, code-intel, atlassian (opt.) | MCP servers, registry PRs | — |

As-is documentation in brownfield mode is produced by `okf-documenter` in its
`as-is` mode (no separate agent). Likewise intents are captured by `requirements-analyst` in its
`intent` mode, with the originator, before any change exists (D-30, SDD 02 §13).
The solution architecture document (application and infrastructure, distributed first, one section per AWS
Well-Architected pillar) is written by `drawio-architect` as the solution architect (no separate architect agent, D-44):
right after the requirements and before the spec, written by the first change and amended by each later one, as-is
first in brownfield (SDD 02 §13).

Go, Python and Ruby (owner decision 101, D-46) follow the Java and .NET rule of DEV-196: for a module with no build
file yet, backend-qa's tests node owns the module's build files and failing stubs and writes the red run's JUnit XML
report; the coder's build node owns and extends them (SDD 02 §3, SDD 11 §3 fixtures):

| Stack | Coder | Build files the tests node owns | Code / tests | Failing stub | Red run (JUnit XML report) | Test tied to its acceptance criterion |
|-------|-------|---------------------------------|--------------|--------------|----------------------------|---------------------------------------|
| Go | go-engineer | `go.mod`, `go.sum`, `go.work` | `internal/` / `*_test.go` beside the code | the function with its signature, returning zero values and `errors.New("not implemented")` or `panic("not implemented")` | `gotestsum --junitfile <report> -- ./...` | `// REQ-ACC-010 AC-2` directly above `func Test_REQ_ACC_010_AC_2_Nickname(t *testing.T)` |
| Python | python-engineer | `pyproject.toml`, `setup.py`, `setup.cfg`, `requirements*.txt`, `poetry.lock`, `uv.lock`, `Pipfile`, `Pipfile.lock`, `tox.ini`, `pytest.ini` | `src/` / `tests/` | the function or class with `raise NotImplementedError` | `python -m pytest --junitxml=<report>` | `# REQ-ACC-010 AC-2` directly above `def test_REQ_ACC_010_AC_2_nickname():` |
| Ruby | ruby-engineer | `Gemfile`, `Gemfile.lock`, `*.gemspec`, `Rakefile`, `.rspec` | `lib/` / `spec/` (RSpec) or `test/` (minitest) | the method with `raise NotImplementedError` | `bundle exec rspec --format RspecJunitFormatter --out <report>` (gem `rspec_junit_formatter` in the test group), or minitest with `minitest-reporters`' JUnit reporter | `it "REQ-ACC-010 AC-2 …" do` (RSpec); `# REQ-ACC-010 AC-2` above `def test_REQ_ACC_010_AC_2_nickname` (minitest) |

The comment (or RSpec's description) is what `harness trace build` reads in the source (`REQ-<area>-<nnn>` and
`AC-<n>`, SDD 02 §13); the test's own name carries the same IDs for the red and green reports (`tddCommits`), since Go,
Python and minitest names cannot hold a hyphen (an RSpec description carries them as written). `harness trace build` reads Go and Python test files today; M19c teaches it
Ruby's (`*_spec.rb`, `*_test.rb`, `test_*.rb`) and RSpec's `it "…" do`.

Coders have `Task` only to call their own QA agent (`invokes`). `figma (opt.)` means `mcpOptional`:
figma is not used headless, and ux-designer runs interactively only (SDD 13 §6).

The MCP column lists registry IDs the agent may use; the tools within each server come from
the access policy, narrowed by the squad (SDD 13 §3). Squads are made from these agents —
see the roster mapping in SDD 12 §2.

## 2. Invocation rules

- Only the **orchestrator**, **repo-cartographer** (for module fan-out) and the **coders** (their
  own QA agent only, listed in `invokes`) may call other agents (`Task`). A coder calls its QA agent
  for the red→green loop when the platform allows nesting (Claude Code: depth ≤3; VS Code: opt-in
  setting); where it doesn't (Copilot cloud agent), the coder runs the existing tests itself.
- Reviewers (critic, validator, security-reviewer) never edit files. They write only through the
  harness CLI: `harness gate record` (all reviewers), `harness trace build --out` and
  `harness conformance build` (validator) and
  `harness evidence attach` (security-reviewer: scan reports, SBOM). The orchestrator may also run
  `harness evidence attach --kind test-report|scan-report`, only for a report a person ran outside every agent's
  worktree or one no agent can reach (a file git ignores in its checkout), with `--node` and a description of who ran
  it (D-47, owner decision 116). The `bash-allowlist` hook
  allows `harness gate record --gate X` only when X is in the agent's own `gates.produces` (the
  orchestrator also for `clarified` and `--human`), and `harness merge` only for the orchestrator.
- For phase 6 the orchestrator passes the commit range (`base...head`) as input, and the critic
  reads the PR delta with read-only `git diff`, `git log` and `git show` (on every executor,
  including copilot-cloud).
- Reviewing agents (critic, validator, security-reviewer) always run in a new
  context and never as the same agent run as any author (P7). A review verdict records the
  reviewer's agent session and every author's (`authors[]`; each
  `{squadSessionId, changeId, agent, agentRunId}`); a gate an agent records on its own node is an
  attestation, re-checked mechanically instead (SDD 02 §5).
- Every agent receives its inputs as **file paths** in `.harness/` or the repo, never as
  pasted content, and returns a short summary plus the paths it wrote.

## 3. Skills catalogue (summary)

An agent's `skills` list is what it **preloads**. Every installed skill is also discoverable
on demand by its description on both platforms, which is how legacy readers and the
governance skills reach agents that don't preload them.

Full list with acceptance criteria: [`specs/skills/skills-catalogue.md`](../../specs/skills/skills-catalogue.md).

| Group | Skills |
|-------|--------|
| Process | `intent-capture`, `clarify-requirements`, `acceptance-criteria`, `spec-freeze`, `task-dag`, `implementation-plan`, `git-pr-lifecycle`, `evidence-pack`, `code-graph-queries`, `numeric-semantics` |
| Review | `critique-rubric`, `spec-traceability`, `conformance-register`, `citation-check`, `security-gates` |
| Design | `figma-design-context`, `figma-write-frames`, `design-tokens`, `wcag-review`, `drawio-c4`, `drawio-export`, `solution-architecture` |
| Stacks | `stack-java-spring`, `stack-dotnet`, `stack-go`, `stack-python`, `stack-ruby`, `stack-swift`, `stack-kotlin-android`, `stack-react`, `stack-react-native`, `stack-flutter`, `coding-standards` |
| Testing | `tdd-loop`, `contract-testing`, `playwright-e2e`, `mobile-ui-testing` |
| Release | `gh-actions-release`, `aws-oidc-deploy`, `fastlane-mobile` |
| Docs | `okf-authoring`, `okf-graph`, `as-is-docs` |
| Reverse | `dependency-levels`, `business-rule-extraction`, `ui-inventory`, `screen-capture`, `legacy-cobol-reader`, `legacy-vb6-reader`, `legacy-dotnetfx-reader`, `legacy-angularjs-reader` |
| Modernise | `migration-strategy`, `openrewrite-recipes`, `dotnet-upgrade`, `frontend-codemods`, `strangler-decomposition`, `characterisation-testing` |
| Governance | `attestation`, `audit-log`, `model-risk` |
| Squads | `jira-feature-sync`, `squad-coordination`, `release-train` |
| Platform | `mcp-server-authoring`, `mcp-security-review`, `mcp-registry-entry` |

## 4. Gate matrix

| Gate | Enforced by | Applies to | Lite | Regulated |
|------|-------------|-----------|------|-----------|
| `clarified` | orchestrator | Phase 0 node | ✓ | ✓ |
| `spec-integrity` | CLI + hook + CI | all nodes after freeze | ✓ | ✓ |
| `spec-freeze-approval` | human-gate node (GitHub review, or Jira transition per SDD 12 §3) | freeze | squad `productOwners` ∪ `techLeads` | same; approver ≠ requester |
| `tests-red-first` | QA verdict | test-first nodes (coders depend on them) | ✓ | ✓ |
| `critic-verdict` | `harness plan complete` + CI | every node that lists it | ✓ | ✓ |
| `validator` | validator + CI | PR | ✓ | ✓ |
| `intent-accepted` | squad `productOwners`: approving review on the intent PR, checked and recorded by `harness intent accept` on `harness-state`, re-checked by `harness gate verify` (no plan node) | changes created `--from-intent` (SDD 02 §13) | ✓ | ✓ (approver ≠ PR author) |
| `conformance-accepted` | `harness gate verify` + `harness merge` + CI, from `conformance.json` and the change PR's reviews (no plan node, no recorded verdict) | PR (plans with a validator node; not `docs-only`): passes when every register row is `met`, otherwise needs approving reviews on the current register (SDD 02 §13) | a product owner | a product owner and a tech lead, two people, neither the requester |
| `security` | security-reviewer + CI | PR; upgrade nodes | ✓ | ✓ (stricter thresholds) |
| `citations` | validator | reverse-engineering outputs (B5, and a brownfield `solution-arch` node: as a node gate) | ✓ | ✓ |
| `sme-rule-confirmation` | human-gate node (GitHub review by squad `smes`) | B4, before migration nodes | optional | ✓ |
| `sme-plan-approval` | human-gate node (GitHub review by squad `smes`) | after B6 | optional | ✓ |
| `pr-approval` | human-gate node (GitHub review by squad `techLeads`) + branch protection | phase 7 | — | ✓ |
| `characterisation-green` | characterisation-tester | B7: characterisation suite green on legacy, before migration nodes | ✓ | ✓ |
| `equivalence` | characterisation-tester | cutover | ✓ | ✓ |
| `parallel-run-approval` | human-gate node (GitHub review by squad `smes`) | parallel-run / shadow-traffic plan, before cutover (REQ-MIG-006) | ✓ | ✓ |
| `prod-release-approval` | platform release approvers (GitHub environment approval, or the fallback in SDD 10 §8) | each release, after verification in `staging` and before `prod`; repo/platform-level, not a node in a change's plan (SDD 02 §6) | ✓ | named approver |
| `evidence-complete` | CI | PR | — | ✓ |
| `docs-valid` | okf-documenter + CI | docs phase | ✓ | ✓ |
| `delivery-valid` | release-manager (attestation from `harness delivery verify`'s report) + `harness gate verify` + CI | the delivery node (phase 5) of a plan with a deployable component (SDD 02 §3, D-57) | ✓ | ✓ |
| `model-register` | CI | harness repo | ✓ | ✓ (review dates) |
| `cross-squad-approval` | human-gate node (owning or consuming squad's tech lead; GitHub review or Jira transition; regulated: GitHub review only) | before build nodes that overlap another squad (SDD 12 §5) | ✓ | ✓ |
| `feature-acceptance` | squad `productOwners`: lite with Jira, the Jira "Accepted" transition (recorded on `harness-state`); without Jira, and in the regulated profile, an approving review on the release PR, read directly from the release PR by `harness gate verify --release` (no recorded verdict; regulated: on the release PR of each repository the feature ships in, each read from its current head, the URLs copied into `releases/<id>.json` as a trace at the production record) | in `test`; checked for each included change by `harness gate verify --release` (SDD 02 §6, SDD 12 §6) | ✓ | ✓ |

Human-gate approvers come from the squad's `gateOwners` and the platform's release approvers (table
in SDD 02 §3); in single-team mode `harness init` seeds them from `.harness/config.yaml` `approvers.*`.
