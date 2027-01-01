# M07 port ledger

What M07's build (PR #44, on the spec PR #43) ports, and where each ported case now lives (CLAUDE.md rule 11). The
upstream sources are sdlc-harness `21adf8c`. M07 is built in batches (owner 2026-12-31), and this ledger grows with
them. Batch 1 (SSH and build hosts) has no upstream code; its prior cases are M06's own container tests.

## Batch 2: operation keys, `pr_open`, `merge_request`, the App's GitHub client

| Source | Cases | Destination | Notes |
|--------|-------|-------------|-------|
| `packages/cli/src/pr-open.ts` (`harness pr open`), through `pr-levels-edges.test.ts` | :34, :116 | `backend/sdlc_state/tests/test_pr_open.py` (4), `backend/sdlc_worker/tests/test_pulls.py` (9), `backend/sdlc_tools/tests/test_tools.py` (3) | The M04 ledger (row 1215) left :34 to `pr_open`. See **`pr_open`** below. |

- **`pr_open`** (owner 2026-12-31: a title and body from the agent, the base from the plan, opened as a draft; D-90
  names only the three tools):
  - :34's level rule is ported: a node PR opens into its open phase cut, and the change PR only once a phase merged.
    See `test_a_running_node_opens_its_node_pr_into_its_phase_cut_and_the_plan_records_its_number`,
    `test_a_node_pr_needs_its_node_running_under_the_run_and_its_phase_cut_not_merged`,
    `test_a_run_on_the_change_branch_opens_the_change_pr_once_a_phase_merged_recorded_as_the_plans` and
    `test_a_two_level_change_pr_goes_into_the_base_and_the_plan_records_none`.
  - Replaced: :34's `--node`/`--change` and `--author` usage errors, because the tool takes no level (the run's
    branch names it) and the App opens the PR. Its "updated node PR" second call is replaced by the operation key:
    one PR per run, found again after a kill (`test_a_kill_after_githubs_open_is_found_on_resume_recorded_and_never_opened_again`
    and the other kill cases in `test_pulls.py`). Its "marked ready once awaiting-merge" goes to `merge_request`,
    which is where a PR leaves draft.
  - Also replaced: its uncommitted-paths warning. A run's outputs are committed by the `commit` tool before the push,
    and `complete` reads the node branch (M04 row 781).
  - :116 (`pr open --node` rendering the architecture from a node worktree) waits with the draw.io export's run, as in
    the M04 ledger.

## Batch 3: the gateway

| Source | Cases | Destination | Notes |
|--------|-------|-------------|-------|
| `packages/gateway-config/test/render.test.ts` | :217, :242, :260, :279 | `backend/sdlc_worker/tests/test_gateway_config.py` | The other 16 were M06's (port-ledger-m06, **Gateway config, the model half**). |
| `packages/gateway-config/test/mcp.test.ts` | :40, :51, :60, :70, :94, :104, :157, :166, :174 | `backend/sdlc_worker/tests/test_gateway_mcp.py`, golden file `tests/golden/gateway-mcp.json` | :120 and :132 are replaced (see **Keys** below). The CLI cases :185, :259, :283 and :301 go with the CLI (pending). |
| `packages/gateway-config/test/reconcile.test.ts` | all 15 (:110 to :312) | `backend/sdlc_worker/tests/test_gateway_admin.py` | Run against a stateful stand-in for LiteLLM v1.104.3's `/v1/mcp/server`. |
| `packages/gateway-config/test/cli.test.ts` | 4 | pending | |
| `packages/gateway-config/test/mcp.docker.test.ts`, `controls.docker.test.ts` | 10, 3 | pending | Marked `docker`; run locally against the pinned image. |
| `packages/gateway-config/test/index.test.ts` | 1 | not ported | It checks a package's exported name; `sdlc_worker` has no such export. |
| `packages/exchange/src/admin-key.ts` | 9 | pending (the broker's `/health`) | The rest of `exchange` (JWT, JWKS, bundles) has no counterpart: ADR-0015 has no person keys. |

- **Keys** (ADR-0015 decision 7: no person keys; the broker mints one key per run):
  - `mcp.test.ts:120` is replaced. There are no person keys, so no person class. A run key gets the `squadNode`
    class when the register sets one (owner 2027-01-01). The person class stays every key's default, and the largest
    class is the upper bound, as :217 renders them.
  - `mcp.test.ts:132` is replaced by the broker's check: a run's MCP grant must fit inside its squad team's grant.
    Probed on v1.104.3 (2027-01-01):
    - a key whose servers go beyond its team's is refused at `/key/generate` (403);
    - a key's tool list is cut down to its team's at call time;
    - a key with no `object_permission`, or with a server but no tool list, inherits its team's tools;
    - the `no-mcp-servers` sentinel answers 403 at `initialize`;
    - a tool outside the server's `allowed_tools` is refused for every key.

    So the broker always sends an explicit tool list for each server, or the sentinel.
- **Security review of the render** (2027-01-01): `validate_mcp_registry` accepts one tool name twice, once `read` and
  once `destructive`. The render now drops by name: a name marked destructive anywhere is never allowed. A team's
  grant is also limited to its server's allowed tools. Follow-up for the PR: the policy compiler's `{name: risk}`
  (the last one wins) and duplicate names in the registry validator, both pre-existing (`sdlc_policy`, `sdlc_core`).
- **Security review of the reconcile** (2027-01-01):
  - The client ignores proxies from the environment.
  - It asks for no encoding, refuses an encoded answer, and cuts an answer off at 4 MiB as it arrives.
  - The confirming list is judged whole.
  - A server carrying a field the render never sets is deleted and POSTed again. Probed: PUT keeps an access group
    and env it is sent empty, and a null is a 500.
- **Second security review of the reconcile** (2027-01-01):
  - A row is foreign unless every field holds what a clean row does. The allowlist is checked against the row the
    pinned image lists after one POST: the golden file `tests/golden/litellm-mcp-server-row.json`.
  - The deadline is checked after every read from the network; one stalled read is bounded by the timeout itself.
