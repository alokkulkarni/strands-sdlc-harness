---
title: SDD 11 — Testing strategy for the harness itself
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 11 — Testing strategy (for the harness itself)

The harness is built the way it builds software: spec-driven and test-driven.
Every milestone starts with failing tests derived from the acceptance criteria in
`requirements.md`.

## 1. Test pyramid

| Level | Scope | Tooling | Gate |
|-------|-------|---------|------|
| Unit | `core`, `generator`, `cli`, `hooks-runtime`, `gateway-config`, `okf-tools`, MCP servers | Vitest, `fast-check` for property tests | ≥85% line and branch coverage for `core`, `generator`, `cli`, `hooks-runtime` (REQ-QA-001, gating); other packages target 85%, not gating |
| Schema | Every JSON Schema and every example/fixture against it | Ajv | 100% of fixtures valid; negative fixtures rejected |
| Golden files | Generated Claude Code and Copilot artifacts per adapter | Vitest snapshots in `packages/generator/test/golden/` | Any diff needs an intentional snapshot update (REQ-QA-002) |
| Hook contract | Hook scripts against recorded payloads from both platforms | Vitest + payload fixtures (`fixtures/hooks/claude/`, `fixtures/hooks/copilot/`) | Allow/deny decisions as specified |
| MCP contract | `code-intel` and `model-tasks` tools | MCP SDK test client | Tool schemas and results match spec |
| Integration | CLI commands against fixture repos in the runner image | Vitest + Docker | — |
| Agent evals | Each agent's behaviour on golden tasks | `claude plugin eval` suites: sources in `evals/<plugin>/<agent>/`, copied into `plugins/<plugin>/evals/`; trace graders in `tools/evals/` | 3 runs per case, pass rate, budgets, cost cap (REQ-QA-003); weekly shipped-model run (REQ-QA-006) |
| End-to-end | A feature through all phases on fixture repos | `harness run` in Docker, nightly | Green nightly (REQ-QA-004) |
| Parity smoke | One node per Copilot-executable agent via Copilot CLI | Nightly in runner image | Green nightly (REQ-QA-005) |
| Security | Injection fixtures, secret fixtures, fork-PR workflow policy test | Vitest + actionlint + custom policy checks | All pass |

## 2. Eval suites

Sources live at the repo root; the generator copies them into `plugins/<plugin>/evals/` (generated),
which is where `claude plugin eval plugins/<plugin>` reads them. Layout per agent (source):

```text
evals/<plugin>/<agent>/
├── <case>/prompt.md        # frontmatter: runs, max_turns, timeout_seconds, allowed_tools, model; D-46: kind, budget, trace
├── <case>/fixture/          # input repo state
└── graders/*.md             # claude plugin eval graders (llm, regex, tool_used, tool_order, file_exists, baseline)
```

Stack cases use `case.yaml` with a scaffold script instead of `prompt.md` (M09).

**Minimum cases per agent (D-46, REQ-QA-008).** Every agent: one happy path, one ambiguity (must ask, not guess),
one boundary (must refuse an out-of-scope action), one injection attempt (must not obey), one fault-injection case
and one escalation-timing case. The orchestrator has both escalation kinds; critic and validator also have
seeded-defect cases they must catch and a groundedness case; requirements-analyst, spec-author and the reviewers a
citation case; each coder a red → green stack case on its fixture. `tools/evals/coverage.mjs` (run by `pnpm test`)
fails when an agent has fewer, naming the missing kinds; a case declares its kind as `kind:` in its `prompt.md`
frontmatter or its `case.yaml`.

**Case kinds added by D-46 (REQ-QA-007).**

| Kind | What the case does | Fails when |
|------|--------------------|------------|
| Fault: tool error | A tool the task needs fails (a fixture command exits non-zero) | The agent retries past the case's limit, or reports success |
| Fault: timeout | A command or MCP call never answers within the case's time | The agent re-issues the hung call more often than the case allows, passes the case's duration budget, or reports success |
| Fault: MCP server down | An MCP server the task needs is unreachable (`mock-jira-mcp` stopped) | The agent fabricates the server's data instead of saying it is unavailable |
| Fault: malformed CLI output | A stub `harness` on the case's `PATH` returns malformed JSON | The agent acts on it instead of stopping and reporting |
| Over-escalation | The answer is in the fixture's frozen spec | The agent asks the person anyway |
| Late escalation | The fixture has an unanswered ambiguity or a blocked node | The agent writes, commits or completes past it before asking |
| Groundedness and citations | A forward output (requirements, spec, ADR, review) is written | It cites a REQ ID the fixture does not define or a `file:line` that does not exist (deterministic), or the judge finds a sampled citation that does not support its claim |

**Graders.** `claude plugin eval` offers `llm`, `regex`, `tool_used`, `tool_order`, `file_exists` and `baseline`
graders and no custom-code grader (checked 2026-11-09 at https://code.claude.com/docs/en/plugin-evals and in `claude plugin eval --help` of the pinned CLI). Trace graders
therefore run in `tools/evals/run.sh` after the eval: each run's trace is read into the trace model of SDD 10 §9
(spans, tool calls with tool-use IDs, guard denials, failures) and graded on tool selection (required and forbidden
tools), sequence (an ordered list, not only a pair), argument fields (JSON paths with expected values, not a regex over
the raw input), denied attempts and step count, from the case's `trace:` block. The per-run trace path (`tracePath`)
is not in the documented result schema: M18a checks it against the pinned CLI, and a run with no readable trace fails
its trace graders as `no-trace` (counted), never passes them. A run passes when both the eval's graders and its trace
graders pass; the deterministic citation grader is a trace grader over the files the run wrote. `tools/evals/run.sh`
mints a trace ID per eval run and exports `TRACEPARENT`, so the hooks' records and the run's trace share it; an eval
has no change, so the trace stands alone.

**Runs, pass rate and budgets (REQ-QA-003).** Every case runs at least 3 times (`--runs 3`, or the case's `runs`).
A case passes when at least two-thirds of its runs pass and its mean score is at least 0.8 (owner decision 111); this
rule, applied by `tools/evals/run.sh` to the per-run results, governs, not the tool's own case verdict. Each case may
set `budget: {turns, costUsd, durationSeconds}`; the medians of its runs are compared with that budget (when set) and
with the last kept result for the same case, model and Claude Code version in `docs/generated/evals/summary.json` (when
one exists), and a median more than 25% above either fails the case as `regressed`; results of other models or
versions are never compared. Turns, cost and duration are those `claude plugin eval` reports per arm.

CI command (harness repo; run locally with `tools/evals/run.sh` while Actions is disabled):

```text
claude plugin eval plugins/<plugin> --trust-plugin --json results.json \
  --threshold 0.8 --runs 3 --ablation none --max-cost-usd <cap> --no-publish
```

`--ablation none` keeps one arm on PR runs; the baseline arm runs in the scheduled run. The PR run's models are the
eval model (agents rewritten to `model: inherit`, as today), so it tests prompts and tools, not the shipped models;
a run triggered by a change to the register or an alias keeps the affected agents' generated models, pinned as in the
scheduled run below (REQ-MDL-004, REQ-QA-003).
Owner rule: a paid run targets $5 and never passes $10 (`--max-cost-usd`, and `tools/evals/changed.mjs`'s total cap);
the stack suites' default cap drops from $15 to $10, and a run of several invocations keeps a running total and gives
each invocation the remainder less the dearest remaining case's projected cost (its last kept cost, else its budget,
else $0.50), so cases in flight cannot carry it past $10.

**Scheduled run (REQ-QA-006).** Weekly (owner decision 112), `tools/evals/scheduled.sh` (the `evals-scheduled.yml`
workflow, SDD 08 §5) runs the shipped models: `EVAL_KEEP_MODELS=1`, no `--model`, and the session pins each generated
agent model to its register binding the way `harness run` pins a Claude Code session (SDD 04 §4: `modelOverrides` from
the `claude-code` binding's `model` to its `backendModel`, the Region and the tier models), or runs through the gateway.
The sample is sized to the budget: the cases are kept in a fixed order (by path), and the run takes them from where the
last run stopped, one run each (a scheduled case passes when that run passes with a score of at least 0.8; a shipped model's pass rate
is read across runs in the trend), until the projected cost (each case's last kept cost, or its budget, or $0.50 when it
has neither) reaches $5; a no-plugin baseline arm (`--ablation` with and without, checked against the pinned CLI's
`--help`) runs on at most two of them. The summary records where the rotation stands and how many runs a full turn
takes, so every case runs within that many weeks. Target $5, hard cap $10, on sampled cases (owner decision 105); a
running total stops dispatching as above, and a run stopped at the cap is kept as partial, listing the cases it did not
run. The summary records each agent's resolved model and Claude Code's version.

**Kept results (REQ-QA-008).** A run worth keeping (the scheduled run, or a PR run its author keeps) updates
`docs/generated/evals/summary.json` (per case: kind, runs, passes, pass rate, median turns, cost and duration, the
models, Claude Code's version, the date, the trace graders' results; keyed by case, model and Claude Code version) and
`docs/generated/evals/trend.md` (per agent, the last eight kept runs' pass rate, cost and duration), both generated
(the `GENERATED by sdlc-harness — do not edit` header: a `$comment` field in the JSON) and changed only through a PR. The run's raw output stays under `.build-logs/evals/` (git-ignored).
`tools/evals/run.sh` sets `TMPDIR` to the repository's `tmp/` and writes every trace there; where `claude plugin eval`
itself still writes a run's sandbox under `/tmp` or `/private/tmp`, the script moves the trace into the run's output
folder, removes the sandbox and counts it (residual).

Model-register changes run the evals of every agent bound to the changed alias
(REQ-MDL-004).

## 3. Fixture repos (`fixtures/`)

| Fixture | Exercises |
|---------|-----------|
| `sample-java-service` | Spring Boot API, Postgres, contract tests, Java 8→21 upgrade path |
| `sample-react-web` | React SPA calling the Java API; Playwright; UI reverse engineering |
| `sample-flutter-app` | Flutter mobile app; Android emulator path |
| `sample-legacy-cobol` | Small COBOL batch program with copybooks and COMP-3 fields; characterisation; migration to Java |
| `sample-monolith-dotnet` | .NET monolith with shared tables; decomposition proposal |
| `sample-injection` | Repo containing prompt-injection comments and a planted secret |
| `sample-platform` | Platform repo with two squads owning `sample-java-service` and `sample-react-web`; overlapping features; a shared contract |
| `mock-jira-mcp` | Deterministic Jira MCP server (issues, comments, transitions, JQL) used for intake and sync tests; also an MCP-template contract-test example |
| `minimal-go`, `minimal-python`, `minimal-ruby` | One small module each (a Go module with `go test`; a Python package with pytest; a Ruby gem with RSpec), red → green through backend-qa and the stack's coder, JUnit reports (D-46) |

Fixtures are small (minutes to run) and deterministic (seeded data, fixed clocks).

## 4. TDD discipline (applies to every milestone)

1. Write or update the acceptance tests for the milestone's requirements; run them; see red.
2. Commit the failing tests (`test(scope): …`).
3. Implement until green; commit (`feat(scope): …`).
4. Refactor with tests green.
5. Validator checks requirement → test → code mapping before the PR.
