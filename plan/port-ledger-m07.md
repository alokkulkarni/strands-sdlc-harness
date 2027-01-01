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
| `packages/gateway-config/test/mcp.test.ts` | :40, :51, :60, :70, :94, :104, :157, :166, :174 | `backend/sdlc_worker/tests/test_gateway_mcp.py`, golden file `tests/golden/gateway-mcp.json` | :120 and :132 are replaced (see **Keys** below). |
| `packages/gateway-config/test/mcp.test.ts`, the CLI's | :185, :259, :283, :301 | `backend/sdlc_worker/tests/test_gateway_cli.py` | |
| `packages/gateway-config/test/reconcile.test.ts` | all 15 (:110 to :312) | `backend/sdlc_worker/tests/test_gateway_admin.py` | Run against a stateful stand-in for LiteLLM v1.104.3's `/v1/mcp/server`. |
| `packages/gateway-config/test/cli.test.ts` | :25, :51, :72, :90 | `backend/sdlc_worker/tests/test_gateway_cli.py` | |
| `packages/cli/test/up.test.ts` | :763, :812, :836, :876, :903 | `test_gateway_cli.py`, `test_gateway_admin.py` (:812, :836: the broker's scoped key) | :763's three keys per team are replaced by the broker's run keys (ADR-0015). See **up.sh** below. |
| `packages/gateway-config/test/mcp.docker.test.ts` | :296, :306, :342, :364, :414, :478 | `backend/sdlc_worker/tests/test_gateway_docker.py` | Marked `docker`; run locally against the pinned image. :325, :378, :395 and :436: see **Docker cases** below. |
| `packages/gateway-config/test/controls.docker.test.ts` | :128 (a model outside the key's list), :135 (a revoked key; a model taken from a team) | `test_gateway_docker.py` | :121 is replaced, and :128's class bound and :135's disabled alias wait: see **Docker cases** below. |
| `packages/gateway-config/test/index.test.ts` | 1 | not ported | It checks a package's exported name; `sdlc_worker` has no such export. |
| `packages/exchange/test/admin-key.test.ts` | all 9 (:25 to :141) | `backend/sdlc_worker/tests/test_broker.py` | The scoped key's three routes (ADR-0015 decision 7) where upstream had four. |
| `packages/exchange/test/http.test.ts`, `main.test.ts` | :92, :109, :142; :75, :101 | `test_broker.py` | The rest of `exchange` (JWT, JWKS, bundles, the cloud-token and JWKS listeners, rate limits, its database) has no counterpart: ADR-0015 has no person keys. |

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
- **Probes of v1.104.3 the Docker cases found** (2027-01-01; each stand-in now answers as the pinned image does):
  - `/key/delete` of a hash the gateway does not hold answers 404. After `docker compose down -v` the broker's saved
    key is unknown to the new database; its renewal stopped `up.sh` before the broker started (up.test.ts:812).
  - `GET /team/list` answers a team's `object_permission` as null beside its ID; only `GET /team/info?team_id=`
    answers it whole. A provisioned team is read back by its info.
  - `/key/generate` answers the key's `object_permission` as null; `/key/info?key=` answers it whole, every field not
    sent empty. The broker compared the mint's answer, so it deleted every key it minted; it now reads the grant back
    from the key's info and fails closed when it cannot.
  - An MCP server POST answers 201. An MCP session's calls need no `tools/list` first.
- **Docker cases** (`test_gateway_docker.py`, the render served unmodified, a stub on the signer's alias):
  - Ported beyond upstream's: a second provisioning changes no server and keeps the broker's key; a worker-composed
    key answers on its models and is refused another model and every admin route; the broker mints only in the
    squad's team, within its ceiling and grants; the broker runs as compose starts it (capabilities dropped, file
    secrets) and mints a working key.
  - :395 is replaced by what our flow can meet. The broker mints only for servers the reconcile registered first, so
    upstream's key minted before its server existed does not arise. What can: a server killed and registered again.
    A key minted before keeps its own narrow grant by the server's name, pinned so an upgrade that changes it is seen.
  - Waiting: :325 (the forwarded identity and attribution headers) and :378 (the spend log of an MCP call) come with
    the first run that calls a gateway MCP server; every registry server is still `proposed`, and no runtime code
    calls one yet. :436 is `mcp drift`, the drift half of carried `mcp-governance.ts` (M09).
  - controls :121 is replaced: there are no person keys, and a run key gets the `squadNode` class when the register
    sets one (owner 2027-01-01: carried, none set). :128's class bound waits for a class with values. :135's disabled
    alias is a config change that needs a gateway restart; the render's model list is tested by the render's cases.
- **up.sh** (owner 2027-01-01: the squads of `SDLC_PLATFORM_DIR`, the signer's cached probe): `up.sh` renders the
  config into `docker/gateway/rendered` (git-ignored, mounted read-only), starts the gateway once the signer's probe is
  healthy, provisions the servers, teams and the broker's scoped key with the master key in that call's environment
  only, then starts the key broker on the internal `keys` network (`test_local_stack.py`).
- **Security reviews of the broker and its seam** (2027-01-01):
  - The broker's body read is strict: a Content-Length that is not 1 to 10 digits is a 400, one over its limit a
    413, and a stalled body times out.
  - A run's spend so far comes off its key's budget, so a key minted at a resume does not reset the limit.
  - A failed revoke is caught by type, named in the run's result and by `sdlc run` (exit 1), and retried by the
    client. No audit-chain record is written for it (the spec is silent).
  - The client refuses a broker URL that is not https, loopback http or a service name, in any address spelling.
  - The signer's probe has a 10 s timeout of its own.
- **Security review of the batch's tail** (2027-01-01, `33d69a2..08501a2`: the signer's health, the run key's team,
  `sdlc run`'s unrevoked key, `up.sh` and the broker's service, the 404 and `/team/info` read-backs, `/key/info`):
  - Fixed (`3084944`, `45b71b3`): `up.sh` stops the key broker before the render. The broker holds the teams it read at
    its start, so a failed provisioning left the old broker minting for squads, models or tools the new render removed.
  - Unconfirmed, for the PR: whether v1.104.3's `/key/delete` can answer 404 for a live key (the old broker key then
    stays valid, unreported); the broker's scoped key crosses the `keys` network in plain HTTP, so the worker that
    joins it in batch 5 should drop `NET_RAW` (or every capability); on a Linux host, 0600 secrets owned by the host
    user may not be readable by a root container with every capability dropped (the owner runs Docker Desktop).
