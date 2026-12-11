---
title: SDD 08 — Runtime: Docker, devcontainer and CI
status: Carried from sdlc-harness, where it was frozen; here a draft until the M02 freeze
---

> **Carried from sdlc-harness** (commit `21adf8c`). Binding here as adapted by `docs/requirements/carry-over.md` and `docs/sdd/SDD.md`. Parts that depend on Claude Code, GitHub Copilot, plugins, generated files or hooks are superseded by SDD §6–§9 and ADR-0001, ADR-0005, ADR-0006; `harness <command>` reads `sdlc <command>`. Links to diagrams and other files in the text point into sdlc-harness.


# SDD 08 — Runtime: Docker, devcontainer and CI

![Runtime and deployment](../architecture/png/a07-runtime-deployment.png)

## 1. One runner image everywhere (ADR-0010)

Tool versions are declared once in `docker/versions.env` and installed by
`docker/scripts/install-tools.sh`. The same script builds the images and runs in
`copilot-setup-steps.yml` (which cannot use a container, C-07), so every executor
has the same toolchain.

| Image | Contents |
|-------|----------|
| `runner-core` | Ubuntu 24.04, Node 22 LTS + pnpm, Python 3.12 (also a coder stack from D-46, with `venv` and `pip`), JDK 21 + Maven + Gradle, .NET SDK 8 and 10, Go (pinned `GO_VERSION`) + `gotestsum` (pinned, for JUnit reports; owner decision 108), Ruby + Bundler (from the image's Ubuntu snapshot, moved here from `runner-mobile`), git, `gh`, Claude Code CLI, Copilot CLI, Playwright + browsers, draw.io desktop + `xvfb`, pandoc from the Ubuntu snapshot (renders the solution architecture to DOCX and, through Playwright's Chromium, PDF; a tool, not a runtime language, D-44 (13)), Semgrep, gitleaks, Syft, Grype, cosign (MCP image signatures, SDD 13 §2), scc, universal-ctags, tree-sitter CLI + grammars, sqlglot, the `harness` CLI and MCP servers. Optional CodeQL layer (licence, Q-05). |
| `runner-mobile` | `runner-core` + Android SDK and emulator (needs `/dev/kvm`), Flutter SDK, Maestro, fastlane (on `runner-core`'s Ruby). |
| iOS | No image (C-06). Runs in **host mode** on a Mac or on GitHub macOS runners. |

The runner images and the exchange's image (ADR-0016) are built in the harness repo's CI, scanned, signed (cosign) and pushed to
GHCR with the harness version tag. Pinned versions are recorded in evidence (NFR-011). Go, `gotestsum` and Ruby are
listed with their licences in `docker/tools.json` (BSD-3-Clause, Apache-2.0, BSD-2-Clause/Ruby; NFR-010), installed by
`install-tools.sh` and therefore by `copilot-setup-steps.yml` too; they are tools for the product's stacks, not a
runtime language of the harness (no ADR). So that a product's native extensions build (`bundle install` of `pg`,
`bcrypt`, `puma`; `pip install` of an sdist), `runner-core` keeps `build-essential`, `ruby3.2-dev` and `python3.12-dev`
(today the image purges the first two after fastlane's gems build), at some image size. The stacks run on the image's
Ruby 3.2 and Python 3.12 (Ubuntu's) and its pinned Go; a project that pins another Ruby or Python version is not
supported in the image (residual: Host mode).

## 2. Local Docker stack (`docker/compose.yaml`)

| Service | Port | Purpose |
|---------|------|---------|
| `runner` | — | Shell and headless runs; mounts the workspace repos; reaches the internet only through `egress-proxy` |
| `egress-proxy` | — | Squid with a host allowlist for the runner (package registries, GitHub, the gateway, Snyk). In MCP gateway mode third-party MCP endpoints (Atlassian, Figma) are reached by the gateway, not the runner; in direct mode (before M15, SDD 13 §5) their hosts are on the allowlist |
| `gateway` | 4000 | LiteLLM for models and MCP; config generated from `governance/` (models) and squads; MCP servers reconciled through its admin API from the MCP registry and access policy (SDD 13 §8) |
| `exchange` | 4100 (loopback) | The identity exchange (ADR-0016, SDD 13 §6): sign-in, CI keys, drift's admin calls, identity assertions, and the `atlassian` server's upstream with the Jira write log; holds the scoped admin key, never the master key; never on the runner's `sandbox` network; its cloud-token listeners on `cloud-token-aws` and `cloud-token-azure`, each shared with one wrapper; only the gateway, at a reserved static address on `outbound`, reaches the instance metadata service on the host, by a `DOCKER-USER` rule the bootstrap installs and checks (SDD 13 §6). Also in the self-hosted stack (`docker/selfhost/`), where Caddy publishes its exact paths and `/mcp/atlassian/_writes`; locally `harness up` writes `HARNESS_JIRA_WRITES_URL` for it |
| `mcp-*` | — | Gateway-hosted MCP servers (e.g. `mcp-aws`, `mcp-azure`, internal servers; profile `mcp`), reachable only from the gateway; they reach the exchange for its public keys. `mock-jira-mcp` (reached through the exchange, as the `atlassian` upstream) and Dex in tests (profile `mcp-test`) |
| `gateway-db` | — | Postgres for keys, budgets, spend, request metadata; the exchange's own database (replay cache, poll handles, Jira write log) with its own role |
| `code-intel` | 7410 | `code-intel` MCP over streamable HTTP for host IDEs (inside `runner` it also runs over stdio) |
| `okf-viewer` | 7420 | Serves the OKF graph viewer, UI catalogue and reports |
| `otel-collector` | 4317/4318 | Traces, metrics and logs from CLI, hooks, gateway and the clients `harness run` starts (from D-46 the gateway exports to it, message logging off, and Claude Code's and Copilot CLI's own telemetry carries the change's trace ID, SDD 10 §9.3) |
| profile `observability` | 3000 | Grafana + Tempo + Loki, and MinIO as a local audit store with object lock (optional) |
| profile `app` | per app | The product's own Compose services (its root Compose file, which the change's delivery node writes or keeps working, SDD 02 §3, D-57), for UI capture and characterisation runs |

`harness up` wraps `docker compose up` with the right profiles and writes a
`.env.local` with virtual gateway keys for the developer.

## 3. Ways to run

| Mode | Where the agent runs | Typical use |
|------|----------------------|-------------|
| Host | Claude Code / Copilot in VS Code on the developer's Mac; `harness` CLI on the host (SDD 09 §4); gateway, code-intel, viewer in Compose | Everyday development; iOS work; work that needs a Docker daemon: QA's `docker compose`, the delivery node and, in a plan with one, the security node's image scan (D-57) |
| Devcontainer | VS Code "Reopen in Container" on `runner-core` (or `runner-mobile`); Claude Code and Copilot extensions inside | Consistent toolchains on any laptop |
| Local headless | `docker compose run runner harness run --executor claude-code-headless` (or `copilot-cli`) | Long plans, batch reverse engineering |
| CI | Actions jobs with `container: ghcr.io/alokkulkarni/sdlc-harness-runner:<version>`; macOS runners for iOS | Headless runs, gates, nightly jobs |
| Copilot cloud agent | GitHub's runner, tools installed by `copilot-setup-steps.yml` | Issue-per-node execution |

## 4. Sandbox rules (REQ-SEC-003)

- Non-root user, dropped capabilities, no Docker socket, read-only root filesystem
  where tools allow.
- Only the workspace repos are mounted; no host home directory.
- Egress only through the allowlisting proxy (its allowlist adds the Go module proxy and checksum database, PyPI and
  RubyGems for the Go, Python and Ruby stacks, D-46).
- Secrets come from env files or the CI secret store at runtime; nothing is baked into images.
- Claude Code runs with explicit `--allowedTools` and `acceptEdits`; bypass mode is
  disabled through managed settings, even inside the container.
- No production credentials exist in any runner environment.
- No Docker socket stays the rule (D-57). `harness delivery verify` refuses when no Docker daemon answers, and in the
  runner image and in GitHub Actions whatever answers (detected as for `models.access: bedrock`), saying to run the
  node in Host mode. On the host it runs agent-written or repository-supplied files, so it works on a clean checkout
  of the node's head (a git worktree under `.harness/tmp/`, so untracked and ignored files such as `.env` never reach
  an image) and holds the files to a fail-closed allow-list before any build or start, read from each Compose file as
  written and from the resolved `docker compose config`. Top level: `name`, `services`, and `volumes` and `networks` that are neither `external` nor given
  `driver_opts`. A service: `image`, `build` (`context`, `dockerfile`, `args` and `target` only), `command`,
  `entrypoint`, `environment`, `env_file`, `ports`, `expose`, `depends_on`, `healthcheck`, `volumes`, `networks`,
  `restart`, `working_dir`, `user`, `labels`, `profiles` (supporting services only), `tmpfs`, `read_only`, `init`,
  `stop_grace_period`. Any other key — `privileged`, `cap_add`, `devices`, `device_cgroup_rules`, `security_opt`,
  `sysctls`, `runtime`, `volumes_from`, any `network_mode`, `pid`, `ipc`, `uts`, `userns_mode` or `cgroup`, top-level
  `secrets`, `configs` and `include`, `extends`, build `secrets`, `ssh`, `network`, `additional_contexts` or
  `entitlements` — is refused with a how-to. Every host path among the allowed keys (a build `context` or
  `dockerfile`, an `env_file`, a bind mount's source) must resolve, symlinks followed, inside that checkout to a
  tracked file or a directory holding tracked files (the checkout root included); a remote context (git, https) and
  the Docker socket are refused, and no `env_file` may name a `.env*` file. The refusal names the file, the service and the key. It builds with no `--ssh` or `--secret` forwarding,
  and runs Docker with a scrubbed environment (`PATH`, `HOME` and the `DOCKER_*` settings only) and an empty env
  file, so the person's shell variables do not reach the stack. The same rules hold for `--build-only`. Ports are
  published as the Compose file writes them (a residual: a port on all interfaces is open while the check runs); a
  port already in use is refused, naming it. The Compose project is always taken down. Output kept in the report
  passes the `deny-secrets` patterns first, a match replaced by its SHA-256.

## 5. GitHub Actions

### Workflows in product repos (written by `harness init`)

| Workflow | Trigger | Does |
|----------|---------|------|
| `harness-gates.yml` | `pull_request` to the integration branch (change verify), to `release/*` (change verify of `bugfix/*` PRs) and to `main` (release verify); also `pull_request_review` and `workflow_run` (completion of `harness-release.yml`), so release verify re-runs when approvals and the prod deploy arrive | Required check: `harness gate verify` (spec integrity, verdicts, traceability, security, evidence; from M3 also the chain upstream check, `intent-accepted` and `conformance-accepted`, SDD 02 §13). On a PR whose head is `release/*` it runs `harness gate verify --release <version>`: every included change's verify, evidence and `feature-acceptance`, the release PR's list of accepted divergences, plus `prod-release-approval`; on a merge-back PR (head `main`) it checks the head is the commit tagged `v<version>` with nothing after it (SDD 02 §6). In a multi-repo change, and on a release PR including one, both jobs read the other repos with a read-only GitHub App installation token: in a product repo the PR carries a link record instead of the change's record, and the jobs read the coordination repo's change branch, the other node repos and the platform's `harness-state` and verify this repo's part and the linked change's `evidence-complete`; in the coordination repo they read each node repo's change branch (SDD 02 §5, §9) |
| `harness-run.yml` | issue labelled `harness:run`; `@claude` comment; `workflow_dispatch` | `anthropics/claude-code-action@v1` with `plugin_marketplaces`, `plugins`, `claude_args`; skips forks and actors without write access. For a change with nodes of other repos it runs `harness run` itself instead (every session `claude -p`, those nodes with `harness run --node`), with a GitHub App installation token scoped to the change's repos (SDD 02 §9) |
| `harness-dispatch-copilot.yml` | `workflow_dispatch`; plan update | `harness plan dispatch --executor copilot-cloud` (needs a PAT secret; documented exception, REQ-SEC-004) |
| `harness-docs.yml` | `pull_request` | OKF validation; diagram export staleness; viewer artifact |
| `harness-re-nightly.yml` | schedule | Incremental reverse engineering; opens a docs PR if anything changed |
| `harness-feature-intake.yml` (platform repo) | schedule (15 min); `workflow_dispatch`; optional `repository_dispatch` from Jira | `harness feature intake` and `harness feature sync` with each squad's service identity (SDD 12 §3) |
| `harness-release-train.yml` (platform repo, M16) | schedule from `platform.yaml`; `workflow_dispatch` | `harness release assemble` → candidate list (`releases/<id>.json`) and an issue for the release approvers; never cuts branches or deploys |
| `harness-release.yml` | push to the integration branch; push to `release/*` (and `workflow_dispatch` there to re-run); push to `main` from a release merge | Integration push → deploy to `dev`, `test`. Push to `release/*` (the cut and every merged fix) → deploy to `staging`, then `prod` (environment approval, or the fallback check `harness gate verify --release <version> --gate prod-release-approval` as the prod job's first step, SDD 10 §8). Release merge to `main` → a job (`contents: write`) tags `v<version>` and creates the GitHub release from the release PR's notes. Release runs share `concurrency: release-<version>` with `cancel-in-progress: true`. GitHub environments `dev`, `test`, `staging`, `prod` (prod: required reviewers); AWS via OIDC per environment |
| `copilot-setup-steps.yml` | (cloud agent) | Installs pinned tools; ≤59 minutes |
| The product's CI workflow (default `ci.yml`; not written by `harness init`) | `pull_request` into the integration branch and `release/*` | Written or amended by the change's delivery node (SDD 02 §3, D-57): one job per component, its stack's build, tests and lint; `permissions: contents: read`, no secrets, no `pull_request_target`, actions pinned to a full commit SHA; linted by `actionlint` in `harness delivery verify`. Separate from `harness-gates.yml`, whose check stays the required one. By D-54's rule the change PR adding it waits for its check; in a repository where Actions does not run, that PR and every later one wait on a check that never reports, so the person enables Actions (the delivery node's report and the orchestrator's stop say so). In a repository that set `github.checks: none`, once it is on the base the drift check (SDD 10 §8) names removing that line. Not written when the repository uses another CI system (SDD 05 §2) |

Model access in CI is set by `models.access` in `.harness/config.yaml`:

| `models.access` | How Claude Code jobs reach models | Profiles |
|-----------------|-----------------------------------|----------|
| `gateway` | The gateway, when reachable from runners | lite, regulated |
| `bedrock-oidc` | Bedrock with OIDC (`use_bedrock: true`) and region-pinned inference profiles | lite, regulated |
| `anthropic-api` | Anthropic API key as an Actions secret | lite only (D-29) |
| `claude-subscription` | The action's `claude_code_oauth_token` input (token from `claude setup-token`) | lite only (D-29) |
| `bedrock` | Not in CI: a person's own AWS credentials exist only in their Host-mode session (§3); `harness models access` and `harness run` refuse it in GitHub Actions and in the runner image and say to use `bedrock-oidc` or the gateway, so every workflow that calls it fails closed | lite only (D-42) |

With the exchange deployed (SDD 13 §6, D-43), the templates that use the gateway (`harness-run.yml`,
`harness-re-nightly.yml`, `harness-feature-intake.yml`) get `id-token: write` and run `harness login --squad <id>
--ci --role orchestrator` (node sessions get their own keys from `harness run`), which asks GitHub for an OIDC token with the exchange's `iss` as its audience, instead of reading
the `HARNESS_GATEWAY_KEY` secret, which stays the fallback (B3); intake passes `HARNESS_ATLASSIAN_SERVICE_TOKEN` as
`HARNESS_JIRA_UPSTREAM_TOKEN`.

`anthropic-api` and `claude-subscription` are for personal testing: they bypass the gateway and its
audit, evidence records them (`modelAccess`), and the regulated profile rejects them. `bedrock` is the same
for a person's Host-mode Claude Code sessions on Bedrock with their own AWS credentials (D-42, SDD 04 §4); unlike
`bedrock-oidc` it uses no role the organisation owns.

### Workflows in the harness repo

| Workflow | Does |
|----------|------|
| `ci.yml` | Lint, type-check, unit tests, coverage gate (≥85% for core, generator, cli, hooks-runtime; SDD 11 §1), schema validation |
| `generate-drift.yml` | Regenerate plugins and manifests; fail on diff |
| `evals.yml` | `claude plugin eval` for changed agents/aliases with threshold and cost cap (3 runs per case, pass rate, budgets, trace graders; SDD 11 §2) |
| `evals-scheduled.yml` | Weekly: the shipped models on a rotating sample, a no-plugin baseline arm on part of it, $5 target and $10 cap; the kept summary and trend come back as a PR (SDD 11 §2, REQ-QA-006). While Actions is disabled for this repository, the same script is run locally on the same schedule |
| `images.yml` | Build, scan, sign, push runner images |
| `e2e-nightly.yml` | Fixture repos through the full pipeline in Docker; Copilot CLI parity smoke; two-squad platform fixture with the Jira mock |
| `mcp-governance.yml` | `harness mcp validate` on changes to `governance/` (`--pr <n>` on pull requests); nightly `harness mcp drift` |
| `mcp-governance-rerun.yml` | On a submitted or dismissed review, re-runs the PR's `mcp-governance.yml` check (`actions: write`, no checkout) |
| `release.yml` | Tag, changelog, move `stable` channel, publish images |

## 6. Mobile specifics

- Android: `runner-mobile` with emulator (KVM required; on CI use Linux runners with
  KVM enabled) or Gradle managed devices.
- iOS: macOS host or `macos-*` GitHub runners; `swift-engineer` and `mobile-qa` nodes
  carry `executor: macos-host`. The Copilot cloud agent cannot take these nodes.
- Distribution: fastlane lanes to TestFlight and Play internal track; store credentials
  only in the release environment.
