# M06 port ledger

What M06 (`sdlc_runtime`, `sdlc_tools`, `sdlc_worker`, the `sdlc run --local` command, the runner image and the
prompt rewrite) ports and where (CLAUDE.md rule 11). Most of M06 has no upstream code: its prior cases are the M01
spike tests in `spikes/tests/` (about 140 in 18 files), whose prototypes are in `spikes/m01/`. The upstream
sources are sdlc-harness `21adf8c`.

M06 is one PR (owner 2026-12-23), stacked on the spec PR #41 (ADR-0013, D-61…D-69, F-006).

## Owner decisions for the build (2026-12-23)

- **Typed tools: the exit-run minimum.** `commit` and `push` through the git boundary, the state tools over
  `sdlc_state`, and the read tools the rules need. GitHub tools stay behind a Protocol with a fake.
- **Gateway:** CI uses a fake model behind LiteLLM's interface. The one paid exit run uses Compose LiteLLM in front
  of M01's AgentCore router, after the owner's OK.
- **Route chains and prices:** `spikes/gateway/router_rules.json` becomes `governance/router-rules.json`, with the
  economy rule added. Prices come from LiteLLM's built-in price map at an exact pin (`litellm==1.106.12`, as the
  spike): a route's price is the dearest model of its chain (D-33 a), and the tally prices the served model (D-33 b).
- **Hook records in the worker:** the worker writes the hook records to the run volume's `changes/<id>/` folder,
  which is never mounted in a container. `sdlc_state`'s session readers take a root parameter and, when given it,
  read only that folder.
- **Plan spend:** at a run's end the worker adds its tally to `plan.spentUsd`, in the same plan write as the run
  record.
- **Gateway config:** only the model half of upstream `gateway-config` is ported (LiteLLM's model list from the
  register's routes). Teams, keys and the MCP reconcile go to M07.
- **Prompt tests:** the upstream prompt-text cases are ported with the same rule in the rewritten wording. A case
  that is only a shell command is replaced by the command map. A new test checks that no prompt or skill names a
  `harness` or `gh` command.
- **Docker tests run locally only.** They are marked `docker`, CI skips them, and the PR body reports the local run.

## Ledger

| Source | Cases | Destination | Notes |
|--------|-------|-------------|-------|
| `spikes/tests/test_s13_git_boundary.py` | 25 | `backend/sdlc_worker/tests/test_git_boundary.py` | No Docker. In CI. |
| `spikes/tests/test_s06_docker_sandbox.py` | 9 | `backend/sdlc_worker/tests/test_container.py` | Argument building in CI; the daemon cases are `docker`. |
| `spikes/tests/test_s01_factory.py` | 8 | `backend/sdlc_runtime/tests/test_builder.py` | |
| `spikes/tests/test_s02_hook_coverage.py` | 11 | `backend/sdlc_runtime/tests/test_builder.py` | Generalist, programmatic tool calling, background task. |
| `spikes/tests/test_s03_s04_resume.py` | 3 | `backend/sdlc_runtime/tests/test_sessions.py` | |
| `spikes/tests/test_s05_s14_gateway.py`, `test_gateway_model.py` | 16 | `backend/sdlc_runtime/tests/test_gateway_model.py` | Fake model; live cases are the exit run. |
| `spikes/tests/test_s15_memory.py` | 7 | `backend/sdlc_runtime/tests/test_memory.py` | |
| `spikes/tests/test_s16_web_tools.py` | 7 | `backend/sdlc_runtime/tests/test_web_fetch.py` | |
| `spikes/tests/test_s17_result_envelope.py` | 10 | — | Already ported in M05 (`sdlc_runtime` envelope). |
| `spikes/tests/test_s18_classifier.py` | 8 | — | Already ported in M05. |
| `spikes/tests/test_s07_cedar_timing.py` | 4 | — | Already ported in M05 (`sdlc_policy`). |
| `spikes/tests/test_s08_skills.py`, `test_s09_streaming.py` | 3 | `backend/sdlc_runtime/tests/test_builder.py` | |
| `spikes/tests/test_s11_code_intel.py` | 8 | `backend/sdlc_worker/tests/test_container.py` | `docker`. |
| `spikes/tests/test_router_rules.py` | 8 | `backend/sdlc_core/tests/test_router_rules.py` | Reads `governance/router-rules.json`. |
| `spikes/tests/test_real_models.py`, `test_signer.py` | 20 | — | Live AWS; stay in the spike (the exit run covers the path). |
| upstream `packages/cli/test/run.test.ts` | 35 | `backend/sdlc_worker/tests/test_local_run.py` | Case-by-case below. |
| upstream `packages/cli/test/spend.test.ts` | 21 | `backend/sdlc_runtime/tests/test_tally.py` | The gateway-pull cases are replaced by D-33. |
| upstream `docker/test/docker.test.mjs` | 39 | `docker/tests/` (`docker`) | |
| upstream `docker/test/compose.test.mjs` | 17 | `docker/tests/` (`docker`) | Only the egress proxy and the gateway services. |
| upstream `packages/gateway-config/test/render.test.ts` | 20 | `backend/sdlc_core/tests/test_gateway_render.py` | Model list only; teams and keys go to M07. |
| upstream prompt-text cases (generator, hooks-runtime) | ~96 | `backend/sdlc_core/tests/test_prompts.py` | The rewritten wording. |

## Additions to the ported cases

- **Git boundary** (security review of the port, 2026-12-23): a declared submodule's path that holds a symlink, inside
  the worktree or not, is refused (`test_a_declared_submodule_whose_path_holds_a_symlink_is_refused`,
  `test_a_submodule_path_through_a_symlinked_parent_is_refused`). The checks read the worktree before git runs, so the
  worker freezes the run's container (`docker pause`) during each git write; the commit tool's tests cover that.

The case-by-case rows are filled in as each unit lands.
