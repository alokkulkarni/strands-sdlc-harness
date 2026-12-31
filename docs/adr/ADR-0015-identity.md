---
id: ADR-0015
title: Identity — OIDC sign-in, roles from groups, the squad App for agents and people's GitHub tokens, a key broker for run keys
status: Proposed (M07 spec PR; accepted by the owner's merge)
date: 2026-12-30
---

# ADR-0015 — Identity

Replaces sdlc-harness ADR-0016 (an identity exchange beside the gateway), which was not carried (`docs/adr/README.md`).

## Context
People use two surfaces, the console and the `sdlc` CLI, and both reach the control API (SDD §6.4, §11). Roles come
from identity-provider groups, mapped in a placeholder configuration until an identity provider is chosen (D-18,
REQ-CON-001), and every API call is authorised by role. Agents act as the squad's GitHub App, and people approve under
their own identities (REQ-APR-003). In regulated, the person who answers a paused call must not be the run's
requester (REQ-APR-004).

sdlc-harness ADR-0016 built a TypeScript exchange because its people and CI jobs held per-person and per-squad gateway
keys, and only a holder of the gateway's master key could mint them. Here no person or job holds a gateway key: each
run gets a key of its own from the key broker (SDD §10.1, §12, REQ-SEC-008). The exchange's remaining jobs come later:
- the GitHub Actions entry point is M13's;
- so is the Jira write log;
- signed identity for gateway-hosted cloud MCP servers comes when those servers do.

Facts about the pinned gateway (LiteLLM v1.104.3, from ADR-0016's reading of the image):
- JWT and OIDC authentication of callers is an enterprise feature;
- tags on keys need a licence, but metadata does not;
- a virtual key's `allowed_routes` is enforced without a licence, and only a `proxy_admin` caller can set it.

## Decision
1. **Sign-in is OIDC.** The local stack runs Dex as a placeholder identity provider, with placeholder users and
   groups (D-18). The API is the OIDC client; a later identity provider replaces Dex's configuration only. `up.sh`
   generates Dex's client secrets into `SDLC_SECRETS_DIR`, as it does the stack's other secrets; none is committed.
2. **The console signs in through the API**, using the authorisation-code flow with PKCE. The API keeps the tokens.
   The browser holds only a session cookie: `HttpOnly`, `Secure` and `SameSite=Strict`. Every state-changing request
   also carries an anti-CSRF header. No token reaches the console's JavaScript.
3. **The CLI signs in with the device flow.** `sdlc login` runs the OAuth device authorisation grant against the
   identity provider. The CLI keeps the refresh token in a file only the user can read, under the user's config
   folder, and sends the short-lived ID token as a bearer token. ID tokens last 15 minutes. The API checks each bearer
   token before every call: issuer, audience (the CLI's client only; the console's tokens never leave the API),
   signature against the provider's keys, and expiry. An error fetching or reading the provider's keys denies the
   call (fails closed). Only the run commands use the API in M07 (D-91).
4. **A person's identity** is the ID token's `preferred_username`. Dex's placeholder users set it to the person's
   GitHub login, so the console identity, the squad file's logins (operators, approvers) and GitHub reviews name
   people alike. Records name people by it: `requestedBy`, the answer to a paused call, memory deletions. Sessions and
   stored tokens are keyed by the token's issuer and subject (`iss`, `sub`), which never change, and keep
   `preferred_username` beside them. An identity provider that cannot supply it reopens this decision when it is
   chosen (D-18).
5. **Roles come from the `groups` claim**, mapped by `governance/roles.yaml` (ADR-0014, schema `role-map`). The API
   reads the file from this repository's default branch when it starts, and again whenever the branch's head moves,
   which it checks each minute *(reading)*. CODEOWNERS gives the file to platform admins. A read that fails, or a
   file that is missing or invalid, makes every route refuse except sign-in and sign-out until a read succeeds
   (fails closed).
   - A person in several mapped groups has the highest of their roles, in requirements §2's order.
   - A person with no mapped group has no role: every route refuses them except sign-in and sign-out.
   - Until M13, v1 has one squad, so roles hold across the API; M13 scopes them per squad.
   - Every route declares the least role it needs, and a test checks every route against the role matrix
     (REQ-CON-001).
6. **People's GitHub tokens are user tokens of the squad App** (D-93). A person authorises the squad App through
   GitHub's web flow from the console. The squad App is installed on the onboarded repositories, so its user token
   reaches only what both the person and the installation can reach; it expires and is refreshed.
   These bullets are the author's reading of the owner's choice (D-93):
   - At connect the API refuses the token unless its GitHub login equals the person's `preferred_username`,
     compared casefolded, as GitHub compares logins.
   - The API keeps each token encrypted at rest (AES-GCM, with a key from the secret store) on its own volume,
     keyed by (`iss`, `sub`).
   - When the person disconnects GitHub in the console, the API revokes the token at GitHub, then deletes it.
     Signing out of a session (console or CLI) does neither, because the token is shared by the person's sessions.
   - It uses the token only in routes that act for that person: reading reviews that wait on them, and answering a
     clarification as them. It never writes a review with it: people approve on GitHub themselves
     (REQ-APR-003).
   - The worker never reads a person's token: an agent's actions use the squad App's installation tokens
     (REQ-SEC-007, REQ-APR-003).
7. **Run keys come from a key broker.** The broker is a small service beside the gateway, built in `sdlc_worker`
   (`sdlc_worker.broker`, so credential code stays in `sdlc_worker` and `sdlc_api`, D-39), and run as its own
   container with only its own secret and, read-only, the rendered gateway config mounted. It sits on a network
   only the worker and the gateway join: the worker reaches it, and it reaches only the gateway.
   - It holds a scoped admin key: a `proxy_admin` virtual key whose `allowed_routes` are the key routes it calls
     (`/key/generate`, `/key/delete`, `/key/info`), with an expiry. `docker/up.sh` mints it from the master key, and
     re-mints it before it expires (a runbook step). The master key is held only by the gateway and `up.sh`, for
     that bootstrap.
   - **The route list stops mistakes, not an attacker** (sdlc-harness ADR-0016): a `proxy_admin` caller of
     `/key/generate` can mint an unrestricted key, so the broker's key, and a compromised broker, are as strong as
     the master key. The controls are the broker's own minting code, its isolated container and network, and the
     scoped key's expiry.
   - The broker mints each run's key within the limits it is given, and checks each limit against what it trusts:
     the register and MCP registry the gateway's config was rendered from (D-94), and a per-run budget ceiling in
     its own configuration, which a platform admin sets:
     - the run's models, each in the register (SDD §12);
     - its MCP grants, each in the registry;
     - its budget as `max_budget`: the run budget the worker asks for (the node's `budgetUsd`, else
       `budgets.perRunUsd`, SDD §6.7) less the run's spend so far, so a key minted at a resume does not reset the
       limit; refused above the broker's ceiling;
     - an expiry of the container's wall time (D-88) plus 15 minutes *(reading)*. A pause revokes the key and a
       resume or a container restart mints a new one, so a capped run keeps its model access until it ends;
     - run metadata (`metadata` needs no licence, unlike tags), with a marker naming the broker.
   - The broker sets the key's role, `allowed_routes` and team itself; the caller cannot choose them. The team is
     the squad's, which carries the squad budget at the gateway (REQ-RUN-013). It deletes only keys that carry its
     marker.
   - The broker checks membership of the register and registry, not the agent's own grants: the worker compiles
     those from `definitions/` and policy checks every call (SDD §9), so a compromised worker can reach no more than
     the register, the registry and the ceiling allow.
   - The worker holds only a credential to call the broker. REQ-SEC-008's "minted by the worker" reads as: the
     worker has the broker mint it (D-98).
8. **Service credentials** stay as in SDD §10.1, in the secret store:
   - The worker reads the squad App's key, which it also uses for submodule fetches scoped to the declared
     repositories (D-94, *reading*), its credential to call the broker, and the hash of the API's credential.
   - The API reads the config App's key, the OIDC client secret, the squad App's OAuth client secret (for people's
     user tokens), the tokens' encryption key, the session-signing key and its credential to call the worker.
   - **The API calls the worker** to hand on run requests, answers and resumes. The worker's endpoint is on a network
     only the API and the worker join (run containers and the gateway do not), and it refuses a call without the API's
     credential (fails closed). The API acknowledges a request, answer or resume to the person only after the worker has
     recorded it (a request committed to the change branch, an answer or resume written to the run volume), so a restart
     loses none (NFR-013).
   - The broker reads its scoped admin key and the hash of the worker's credential.
9. **GitHub Actions** are M13's. That covers the Actions OIDC token, verified by the API (issuer, repository,
   workflow), and actors who must be the squad's operators (REQ-RUN-011). `via: actions` in a run request is
   reserved for it.

## Consequences
- **No gateway key per person.** A person's gateway use goes through runs.
- **MCP identity for later servers.** The interactive MCP identity (carried REQ-MCP-005, per person × squad) is
  re-decided when a gateway-hosted server needs a person's identity. In v1, headless runs use the squad's service
  identity.
- **The console gets its session in M08.** M07 builds the sign-in routes and the session, and the role matrix test
  covers them.
- **Open check for the build: what a minted key can carry.** Upstream found `allowed_routes` enforced on virtual
  keys. The build tests, against the pinned image, that the broker never mints a key with `proxy_admin`, open
  routes or another squad's team, whatever the worker asks for.
- **Dex's groups.** Dex's static users carry groups from the release that added them (dexidp/dex PR #4456), so the
  local stack pins a Dex release with that change and needs no directory service. The build confirms the field
  against the pinned image.
- **Rotation.** Rotating each secret is a tested runbook step (REQ-SEC-007): the squad and config App keys, the OIDC
  secret, the squad App's OAuth client secret, the encryption key, which re-encrypts stored tokens, the session key,
  which ends every session, the broker's scoped key, the worker's broker credential and the API's worker credential.
