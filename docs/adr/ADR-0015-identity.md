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
   groups (D-18). The API is the OIDC client; a later identity provider replaces Dex's configuration only.
2. **The console signs in through the API**, using the authorisation-code flow with PKCE. The API keeps the tokens.
   The browser holds only a session cookie: `HttpOnly`, `Secure` and `SameSite=Strict`. Every state-changing request
   also carries an anti-CSRF header. No token reaches the console's JavaScript.
3. **The CLI signs in with the device flow.** `sdlc login` runs the OAuth device authorisation grant against the
   identity provider. The CLI keeps the refresh token in a file only the user can read, under the user's config
   folder, and sends the short-lived ID token as a bearer token. ID tokens last 15 minutes. The API checks each token
   before every call: issuer, audience (the console's or the CLI's client), signature against the provider's keys,
   and expiry. Only the run commands use the API in M07 (D-91).
4. **A person's identity** is the ID token's `preferred_username`. Dex's placeholder users set it to the person's
   GitHub login, so the console identity, the squad file's logins (operators, approvers) and GitHub reviews name
   people alike. Records name people by it: `requestedBy`, the answer to a paused call, memory deletions. An identity
   provider that cannot supply it reopens this decision when it is chosen (D-18).
5. **Roles come from the `groups` claim**, mapped by `governance/roles.yaml` (ADR-0014, schema `role-map`).
   - A person in several mapped groups has the highest of their roles, in requirements §2's order.
   - A person with no mapped group has no role: every route refuses them except sign-in and sign-out.
   - Until M13, v1 has one squad, so roles hold across the API; M13 scopes them per squad.
   - Every route declares the least role it needs, and a test checks every route against the role matrix
     (REQ-CON-001).
6. **People's GitHub tokens are user tokens of the squad App** (D-93). A person authorises the squad App through
   GitHub's web flow from the console. The squad App is installed on the onboarded repositories, so its user token
   reaches only what both the person and the installation can reach; it expires and is refreshed.
   - The API keeps each token encrypted at rest (AES-GCM, with a key from the secret store) on its own volume,
     keyed by the person's identity.
   - It deletes the token at sign-out.
   - It uses the token only in routes that act for that person: reading reviews that wait on them, and answering a
     clarification as them.
   - The worker never reads a person's token: an agent's actions use the squad App's installation tokens
     (REQ-SEC-007, REQ-APR-003).
7. **Run keys come from a key broker.** The broker is a small service beside the gateway, built in `sdlc_worker`
   (`sdlc_worker.broker`, so credential code stays in `sdlc_worker` and `sdlc_api`, D-39), and run as its own
   container with only its own secret mounted.
   - It holds a scoped admin key: a `proxy_admin` virtual key whose `allowed_routes` are the key routes it calls
     (`/key/generate`, `/key/delete`, `/key/info`), with an expiry. `docker/up.sh` mints it from the master key, and
     the master key stays only for that bootstrap.
   - The broker mints each run's key within the limits it is given:
     - the run's models (SDD §12);
     - its MCP grants;
     - its budget as `max_budget`;
     - run metadata (`metadata` needs no licence, unlike tags).
   - The worker holds only a credential to call the broker.
8. **Service credentials** stay as in SDD §10.1, in the secret store:
   - The worker reads the squad App's key, which it also uses for submodule fetches scoped to the declared
     repositories (D-94).
   - The API reads the config App's key, the OIDC client secret and the tokens' encryption key.
   - The broker reads its scoped admin key.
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
- **Open check for the build: Dex's groups.** Do Dex's placeholder users carry groups? If its static users cannot,
  the local stack uses a Dex connector that does (for example LDAP against a test directory container), with the
  same placeholder groups.
- **Rotation.** Rotating each secret is a tested runbook step (REQ-SEC-007): the squad and config App keys, the OIDC
  secret, the encryption key, which re-encrypts stored tokens, and the broker's scoped key.
